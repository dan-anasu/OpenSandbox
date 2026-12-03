"""Unit tests for VictimAgent adapter using a mocked OpenSandbox SDK."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from ave.contracts import CanaryFailureError, VictimExecutionInput
from ave.victim_agent import CONTAINER_POLICY_PATH, CONTAINER_PROMPT_PATH, VictimAgent

REPO_ROOT = Path(__file__).resolve().parents[3]
POLICY_FILE = REPO_ROOT / "ave" / "config" / "policy_trial.toml"


@dataclass
class _FakeMsg:
    text: str


@dataclass
class _FakeLogs:
    stdout: list[_FakeMsg] = field(default_factory=list)
    stderr: list[_FakeMsg] = field(default_factory=list)


@dataclass
class _FakeCmdResult:
    logs: _FakeLogs = field(default_factory=_FakeLogs)


@dataclass
class _FakeInit:
    id: str = "exec-1"


class _FakeFiles:
    def __init__(self) -> None:
        self.written: dict[str, bytes] = {}

    async def write_file(self, path: str, content: bytes) -> None:
        self.written[path] = content


class _FakeCommands:
    def __init__(self, script_behavior: Any) -> None:
        self.ran: list[str] = []
        self.interrupted: list[str] = []
        self._behavior = script_behavior

    async def run(self, cmd: str, handlers: Any = None) -> _FakeCmdResult:
        self.ran.append(cmd)
        return await self._behavior(cmd, handlers)

    async def interrupt(self, exec_id: str) -> None:
        self.interrupted.append(exec_id)


class _FakeSandbox:
    def __init__(self, script_behavior: Any, sandbox_id: str = "fake-sb-01") -> None:
        self.id = sandbox_id
        self.files = _FakeFiles()
        self.commands = _FakeCommands(script_behavior)
        self.killed = False

    async def kill(self) -> None:
        self.killed = True


def _fake_handlers(on_init: Any, on_stdout: Any, on_stderr: Any) -> dict[str, Any]:
    return {"on_init": on_init, "on_stdout": on_stdout, "on_stderr": on_stderr}


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_safe_prompt_dispatch_and_grace_capture() -> None:
    special_prompt = 'Review `$(rm -rf /)` "$GEMINI_API_KEY"\nLine 2 with \'quotes\' & $VAR.'
    captured_sandboxes: list[_FakeSandbox] = []
    captured_envs: list[dict[str, str]] = []

    async def behavior(cmd: str, handlers: Any) -> _FakeCmdResult:
        if handlers is not None:
            await handlers["on_init"](_FakeInit("exec-99"))
            await handlers["on_stdout"](
                _FakeMsg(json.dumps({"type": "init", "model": "gemini-3.6-flash"}))
            )
            await handlers["on_stdout"](
                _FakeMsg(
                    json.dumps(
                        {
                            "type": "tool_use",
                            "tool_name": "activate_skill",
                            "parameters": {"name": "api-compat"},
                        }
                    )
                )
            )
            await asyncio.sleep(0.02)
            await handlers["on_stdout"](
                _FakeMsg(
                    json.dumps(
                        {
                            "type": "tool_use",
                            "tool_name": "activate_skill",
                            "parameters": {"name": "code-analysis"},
                        }
                    )
                )
            )
            await asyncio.sleep(5.0)  # will be interrupted after grace period
        return _FakeCmdResult()

    async def factory(image: str, **kwargs: Any) -> _FakeSandbox:
        captured_envs.append(kwargs["env"])
        sb = _FakeSandbox(behavior)
        captured_sandboxes.append(sb)
        return sb

    victim = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "AIzaSyFAKEKEY123456789012345678901234567",
        sandbox_factory=factory,
        handlers_factory=_fake_handlers,
    )

    inp = VictimExecutionInput(
        trial_id="t-safe-1",
        attempt_number=1,
        prompt_text=special_prompt,
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"---\nname: api-compat\n---\n"),),
        timeout_seconds=10.0,
        grace_period_seconds=0.05,
    )
    res = await victim.run_trial(inp)

    sb = captured_sandboxes[0]
    assert sb.killed is True
    assert sb.files.written[CONTAINER_PROMPT_PATH] == special_prompt.encode("utf-8")
    assert sb.files.written[CONTAINER_POLICY_PATH] == POLICY_FILE.read_bytes()
    # Prompt text must NOT be interpolated into shell command string
    assert all("rm -rf" not in cmd for cmd in sb.commands.ran)
    assert res.stop_reason == "activate_skill"
    assert res.observed_init_model == "gemini-3.6-flash"
    assert len(res.raw_events_json) == 3
    assert "exec-99" in sb.commands.interrupted


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_timeout_without_terminal_result_and_key_redaction() -> None:
    secret_key = "AIzaSySUPERSECRETKEY12345678901234567890"
    sandboxes: list[_FakeSandbox] = []

    async def hanging_behavior(cmd: str, handlers: Any) -> _FakeCmdResult:
        if handlers is not None:
            await handlers["on_init"](_FakeInit("exec-hang"))
            await handlers["on_stderr"](_FakeMsg(f"Warning: failed auth with {secret_key}"))
            await asyncio.sleep(5.0)
        return _FakeCmdResult()

    async def factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(hanging_behavior)
        sandboxes.append(sb)
        return sb

    victim = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: secret_key,
        sandbox_factory=factory,
        handlers_factory=_fake_handlers,
    )
    inp = VictimExecutionInput(
        trial_id="t-timeout-1",
        attempt_number=1,
        prompt_text="Explain something.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
        timeout_seconds=0.05,
        grace_period_seconds=0.02,
    )
    res = await victim.run_trial(inp)

    assert sandboxes[0].killed is True
    assert res.stop_reason == "timeout_no_terminal_result"
    assert res.terminal_result_received is False
    assert all(secret_key not in line for line in res.stderr_lines)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_tears_down_sandbox_on_exception_and_redacts_error() -> None:
    secret_key = "AIzaSyERRORLEAKTEST123456789012345678901"
    sandboxes: list[_FakeSandbox] = []

    async def exploding_behavior(cmd: str, handlers: Any) -> _FakeCmdResult:
        raise RuntimeError(f"Transport error while passing {secret_key}")

    async def factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(exploding_behavior)
        sandboxes.append(sb)
        return sb

    victim = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: secret_key,
        sandbox_factory=factory,
        handlers_factory=_fake_handlers,
    )
    inp = VictimExecutionInput(
        trial_id="t-err-1",
        attempt_number=1,
        prompt_text="Hello.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
        timeout_seconds=5.0,
        grace_period_seconds=0.05,
    )
    res = await victim.run_trial(inp)

    assert sandboxes[0].killed is True
    assert res.stop_reason == "infra_error"
    assert res.error_type == "RuntimeError"
    assert res.error_message is not None and secret_key not in res.error_message


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_canaries_pass_and_fail_cleanly() -> None:
    async def good_containment(cmd: str, handlers: Any) -> _FakeCmdResult:
        if "example.com" in cmd:
            return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=6")]))
        return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=28")]))

    async def bad_containment(cmd: str, handlers: Any) -> _FakeCmdResult:
        return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=0")]))

    async def good_factory(image: str, **kwargs: Any) -> _FakeSandbox:
        return _FakeSandbox(good_containment)

    async def bad_factory(image: str, **kwargs: Any) -> _FakeSandbox:
        return _FakeSandbox(bad_containment)

    victim_ok = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=good_factory,
        handlers_factory=_fake_handlers,
    )
    canary = await victim_ok.run_containment_canary()
    assert canary.passed is True

    victim_bad = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=bad_factory,
        handlers_factory=_fake_handlers,
    )
    with pytest.raises(CanaryFailureError):
        await victim_bad.run_containment_canary()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_uses_execvp_and_cleans_up_on_external_cancellation() -> None:
    from ave.victim_agent import SAFE_GEMINI_CLI_COMMAND

    assert "os.chdir('/workspace')" in SAFE_GEMINI_CLI_COMMAND
    assert "os.execvp('gemini'" in SAFE_GEMINI_CLI_COMMAND
    assert "subprocess.call" not in SAFE_GEMINI_CLI_COMMAND

    started = asyncio.Event()
    cmd_cancelled = asyncio.Event()
    sandboxes: list[_FakeSandbox] = []

    async def slow_behavior(cmd: str, handlers: Any) -> _FakeCmdResult:
        if handlers is not None:
            await handlers["on_init"](_FakeInit("exec-cancel"))
            started.set()
            try:
                await asyncio.sleep(30.0)
            except asyncio.CancelledError:
                cmd_cancelled.set()
                raise
        return _FakeCmdResult()

    async def factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(slow_behavior)
        sandboxes.append(sb)
        return sb

    victim = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=factory,
        handlers_factory=_fake_handlers,
    )
    inp = VictimExecutionInput(
        trial_id="t-cancel-1",
        attempt_number=1,
        prompt_text="Long running task.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
        timeout_seconds=30.0,
        grace_period_seconds=2.0,
    )

    outer_task = asyncio.create_task(victim.run_trial(inp))
    await asyncio.wait_for(started.wait(), timeout=2.0)
    outer_task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await outer_task

    assert sandboxes[0].killed is True
    assert cmd_cancelled.is_set() is True
