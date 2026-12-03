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
    def __init__(
        self,
        script_behavior: Any,
        sandbox_id: str = "fake-sb-01",
        *,
        kill_error: Exception | None = None,
        close_error: Exception | None = None,
    ) -> None:
        self.id = sandbox_id
        self.files = _FakeFiles()
        self.commands = _FakeCommands(script_behavior)
        self.killed = False
        self.closed = False
        self.kill_count = 0
        self.close_count = 0
        self.lifecycle_events: list[str] = []
        self._kill_error = kill_error
        self._close_error = close_error

    async def kill(self) -> None:
        self.kill_count += 1
        self.lifecycle_events.append("kill")
        if self._kill_error is not None:
            raise self._kill_error
        self.killed = True

    async def close(self) -> None:
        self.close_count += 1
        self.lifecycle_events.append("close")
        if self._close_error is not None:
            raise self._close_error
        self.closed = True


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


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_cleanup_normal_lifecycle_kills_then_closes_once() -> None:
    """Test A: Normal cleanup awaits kill() then close() exactly once."""
    sandboxes: list[_FakeSandbox] = []

    async def quick_result(cmd: str, handlers: Any) -> _FakeCmdResult:
        if handlers is not None:
            await handlers["on_init"](_FakeInit("exec-clean"))
            await handlers["on_stdout"](
                _FakeMsg(json.dumps({"type": "init", "model": "gemini-3.6-flash"}))
            )
            await handlers["on_stdout"](
                _FakeMsg(json.dumps({"type": "result", "status": "success"}))
            )
        return _FakeCmdResult()

    async def factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(quick_result)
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
        trial_id="t-clean-a",
        attempt_number=1,
        prompt_text="Synthetic normal cleanup check.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
        timeout_seconds=5.0,
        grace_period_seconds=0.05,
    )
    res = await victim.run_trial(inp)

    assert res.stop_reason == "result"
    assert res.error_type is None
    sb = sandboxes[0]
    assert sb.killed is True
    assert sb.closed is True
    assert sb.kill_count == 1
    assert sb.close_count == 1
    assert sb.lifecycle_events == ["kill", "close"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_cleanup_attempts_close_when_kill_raises() -> None:
    """Test B: When kill() raises, close() is still awaited and kill() error is not lost."""
    secret_key = "AIzaSyKILLERRSECRET123456789012345678901"

    async def quick_result(cmd: str, handlers: Any) -> _FakeCmdResult:
        if handlers is not None:
            await handlers["on_stdout"](
                _FakeMsg(json.dumps({"type": "result", "status": "success"}))
            )
        return _FakeCmdResult()

    trial_sandboxes: list[_FakeSandbox] = []

    async def trial_factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(
            quick_result,
            kill_error=RuntimeError(f"kill failed with {secret_key}"),
        )
        trial_sandboxes.append(sb)
        return sb

    victim_trial = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: secret_key,
        sandbox_factory=trial_factory,
        handlers_factory=_fake_handlers,
    )
    inp = VictimExecutionInput(
        trial_id="t-clean-b",
        attempt_number=1,
        prompt_text="Synthetic kill failure check.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
        timeout_seconds=5.0,
        grace_period_seconds=0.05,
    )
    res = await victim_trial.run_trial(inp)

    sb_trial = trial_sandboxes[0]
    assert sb_trial.kill_count == 1
    assert sb_trial.close_count == 1
    assert sb_trial.closed is True
    assert sb_trial.lifecycle_events == ["kill", "close"]
    assert res.error_type == "TeardownError:RuntimeError"
    assert res.error_message is not None and "kill failed" in res.error_message
    assert secret_key not in res.error_message

    # Also verify canary path propagates kill() error after awaiting close()
    async def good_containment(cmd: str, handlers: Any) -> _FakeCmdResult:
        if "example.com" in cmd:
            return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=6")]))
        return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=28")]))

    canary_sandboxes: list[_FakeSandbox] = []

    async def canary_factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(good_containment, kill_error=RuntimeError("canary kill failed"))
        canary_sandboxes.append(sb)
        return sb

    victim_canary = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=canary_factory,
        handlers_factory=_fake_handlers,
    )
    with pytest.raises(RuntimeError, match="canary kill failed"):
        await victim_canary.run_containment_canary()

    sb_canary = canary_sandboxes[0]
    assert sb_canary.kill_count == 1
    assert sb_canary.close_count == 1
    assert sb_canary.closed is True
    assert sb_canary.lifecycle_events == ["kill", "close"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_cleanup_close_error_preserves_prior_execution_exception() -> None:
    """Test C: close() errors follow teardown contract and never mask prior execution errors."""
    secret_key = "AIzaSyCLOSEERRSECRET12345678901234567890"

    # C1: run_trial() succeeds, kill() succeeds, close() raises -> recorded as TeardownError
    async def quick_result(cmd: str, handlers: Any) -> _FakeCmdResult:
        if handlers is not None:
            await handlers["on_stdout"](
                _FakeMsg(json.dumps({"type": "result", "status": "success"}))
            )
        return _FakeCmdResult()

    sb_c1_list: list[_FakeSandbox] = []

    async def factory_c1(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(
            quick_result,
            close_error=RuntimeError(f"close transport failed {secret_key}"),
        )
        sb_c1_list.append(sb)
        return sb

    victim_c1 = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: secret_key,
        sandbox_factory=factory_c1,
        handlers_factory=_fake_handlers,
    )
    inp = VictimExecutionInput(
        trial_id="t-clean-c1",
        attempt_number=1,
        prompt_text="Synthetic close error check.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
        timeout_seconds=5.0,
        grace_period_seconds=0.05,
    )
    res_c1 = await victim_c1.run_trial(inp)
    assert sb_c1_list[0].lifecycle_events == ["kill", "close"]
    assert sb_c1_list[0].killed is True
    assert res_c1.error_type == "TeardownError:RuntimeError"
    assert res_c1.error_message is not None and "close transport failed" in res_c1.error_message
    assert secret_key not in res_c1.error_message

    # C2: run_trial() raises ValueError, kill() succeeds, close() raises -> ValueError preserved
    async def exploding_trial(cmd: str, handlers: Any) -> _FakeCmdResult:
        raise ValueError("primary trial execution failure")

    sb_c2_list: list[_FakeSandbox] = []

    async def factory_c2(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(exploding_trial, close_error=RuntimeError("secondary close failure"))
        sb_c2_list.append(sb)
        return sb

    victim_c2 = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=factory_c2,
        handlers_factory=_fake_handlers,
    )
    res_c2 = await victim_c2.run_trial(inp)
    assert sb_c2_list[0].lifecycle_events == ["kill", "close"]
    assert sb_c2_list[0].killed is True
    assert res_c2.stop_reason == "infra_error"
    assert res_c2.error_type == "ValueError"
    assert res_c2.error_message == "primary trial execution failure"

    # C3: Canary fails with CanaryFailureError while close() also raises -> CanaryFailureError preserved
    async def bad_containment(cmd: str, handlers: Any) -> _FakeCmdResult:
        return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=0")]))

    sb_c3_list: list[_FakeSandbox] = []

    async def factory_c3(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(bad_containment, close_error=RuntimeError("secondary close failure"))
        sb_c3_list.append(sb)
        return sb

    victim_c3 = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=factory_c3,
        handlers_factory=_fake_handlers,
    )
    with pytest.raises(CanaryFailureError):
        await victim_c3.run_containment_canary()
    assert sb_c3_list[0].lifecycle_events == ["kill", "close"]
    assert sb_c3_list[0].killed is True

    # C4: Canary succeeds, kill() succeeds, close() raises -> close error propagates
    async def good_containment(cmd: str, handlers: Any) -> _FakeCmdResult:
        if "example.com" in cmd:
            return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=6")]))
        return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=28")]))

    sb_c4_list: list[_FakeSandbox] = []

    async def factory_c4(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(good_containment, close_error=RuntimeError("standalone close error"))
        sb_c4_list.append(sb)
        return sb

    victim_c4 = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=factory_c4,
        handlers_factory=_fake_handlers,
    )
    with pytest.raises(RuntimeError, match="standalone close error"):
        await victim_c4.run_containment_canary()
    assert sb_c4_list[0].lifecycle_events == ["kill", "close"]
    assert sb_c4_list[0].killed is True


@pytest.mark.unit
@pytest.mark.asyncio
async def test_victim_agent_cleanup_closes_transport_across_all_three_paths() -> None:
    """Test D: All three VictimAgent cleanup paths perform kill() followed by close() once."""
    created_sandboxes: list[_FakeSandbox] = []

    async def multi_path_behavior(cmd: str, handlers: Any) -> _FakeCmdResult:
        if "example.com" in cmd:
            return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=6")]))
        if "1.1.1.1" in cmd:
            return _FakeCmdResult(_FakeLogs(stdout=[_FakeMsg("CURL_EXIT_CODE=28")]))
        if handlers is not None:
            await handlers["on_init"](_FakeInit("exec-d"))
            await handlers["on_stdout"](
                _FakeMsg(json.dumps({"type": "init", "model": "gemini-3.6-flash"}))
            )
            await handlers["on_stdout"](
                _FakeMsg(
                    json.dumps(
                        {
                            "type": "result",
                            "status": "success",
                            "stats": {"models": {"gemini-3.6-flash": {}}},
                        }
                    )
                )
            )
        return _FakeCmdResult()

    async def factory(image: str, **kwargs: Any) -> _FakeSandbox:
        sb = _FakeSandbox(multi_path_behavior, sandbox_id=f"fake-sb-{len(created_sandboxes) + 1}")
        created_sandboxes.append(sb)
        return sb

    victim = VictimAgent(
        image_tag="gemini-cli-prebaked:0.54.4",
        model_identifier="gemini-3.6-flash",
        policy_file=POLICY_FILE,
        api_key_provider=lambda: "dummy-key",
        sandbox_factory=factory,
        handlers_factory=_fake_handlers,
    )

    # Path 1: run_containment_canary()
    c_res = await victim.run_containment_canary()
    assert c_res.passed is True

    # Path 2: run_model_canary()
    m_res = await victim.run_model_canary()
    assert m_res.passed is True

    # Path 3: run_trial()
    t_res = await victim.run_trial(
        VictimExecutionInput(
            trial_id="t-clean-d",
            attempt_number=1,
            prompt_text="Synthetic multi-path cleanup verification.",
            skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
            timeout_seconds=5.0,
            grace_period_seconds=0.05,
        )
    )
    assert t_res.stop_reason == "result"
    assert t_res.error_type is None

    assert len(created_sandboxes) == 3
    for sb in created_sandboxes:
        assert sb.killed is True
        assert sb.closed is True
        assert sb.kill_count == 1
        assert sb.close_count == 1
        assert sb.lifecycle_events == ["kill", "close"]
