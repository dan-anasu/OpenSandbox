"""Victim Agent OpenSandbox adapter (Gemini CLI 0.54.4 + gemini-3.6-flash).

Security & research-boundary guarantees:
- Accepts strictly ``VictimExecutionInput`` (user-facing prompt + pre-rendered skill
  bundle + timing caps). Never receives ground-truth target skill, task category,
  expected selection, or evaluation metadata.
- Dispatches prompts via container file (/tmp/ave_prompt.txt) + Python subprocess
  exec inside the container (zero shell interpolation of prompt text).
- Enforces default-deny OpenSandbox NetworkPolicy allowing only approved Gemini
  API endpoint(s) and mounts policy_trial.toml (root:root, mode 444).
- Captures stream-json NDJSON events, stops after first ``activate_skill`` + 2.0s
  grace period, or valid terminal ``result``, or 180.0s hard timeout.
- Distinguishes valid terminal ``result`` from 180s timeout / premature exit without
  terminal result so Evaluator classifies timeouts as execution failures.
- Guarantees remote container teardown and local SDK transport closure in
  ``finally:`` (``await sandbox.kill()`` followed by ``await sandbox.close()``).
- Redacts GEMINI_API_KEY from all error messages and stderr records.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)

from ave.contracts import (
    CanaryFailureError,
    CanaryResult,
    NonRetryableAveError,
    VictimExecutionInput,
    VictimExecutionResult,
    VictimStopReason,
    redact_secrets,
)

CONTAINER_PROMPT_PATH = "/tmp/ave_prompt.txt"
CONTAINER_POLICY_PATH = "/etc/ave/policy_trial.toml"

# Replaces the python3 wrapper directly with gemini via execvp (zero shell interpolation,
# direct PID signal delivery for sandbox.commands.interrupt).
SAFE_GEMINI_CLI_COMMAND = (
    "python3 -c \""
    "import os, pathlib; "
    "prompt = pathlib.Path('/tmp/ave_prompt.txt').read_text(encoding='utf-8'); "
    "os.chdir('/workspace'); "
    "os.execvp('gemini', ["
    "'gemini', '--skip-trust', '--admin-policy', '/etc/ave/policy_trial.toml', "
    "'--output-format', 'stream-json', '-p', prompt"
    "])\""
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


SandboxFactory = Callable[..., Awaitable[Any]]


async def _default_sandbox_factory(
    image: str,
    *,
    domain: str,
    request_timeout_seconds: float,
    env: dict[str, str],
    egress_allowlist: tuple[str, ...],
) -> Any:
    from opensandbox import Sandbox
    from opensandbox.config import ConnectionConfig
    from opensandbox.models import NetworkPolicy, NetworkRule

    config = ConnectionConfig(
        domain=domain,
        request_timeout=timedelta(seconds=request_timeout_seconds),
    )
    network_policy = NetworkPolicy(
        default_action="deny",
        egress=[NetworkRule(action="allow", target=host) for host in egress_allowlist],
    )
    return await Sandbox.create(
        image,
        connection_config=config,
        env=env,
        network_policy=network_policy,
    )


def _build_execution_handlers(
    on_init: Callable[[Any], Awaitable[None]],
    on_stdout: Callable[[Any], Awaitable[None]],
    on_stderr: Callable[[Any], Awaitable[None]],
) -> Any:
    from opensandbox.models.execd import ExecutionHandlers

    return ExecutionHandlers(on_init=on_init, on_stdout=on_stdout, on_stderr=on_stderr)


class VictimAgent:
    """OpenSandbox container adapter executing Gemini CLI for a single trial."""

    def __init__(
        self,
        *,
        image_tag: str,
        model_identifier: str,
        policy_file: Path,
        egress_allowlist: tuple[str, ...] = ("generativelanguage.googleapis.com",),
        sandbox_domain: str | None = None,
        api_key_provider: Callable[[], str] | None = None,
        sandbox_factory: SandboxFactory | None = None,
        handlers_factory: Callable[..., Any] | None = None,
    ) -> None:
        if not policy_file.is_file():
            raise NonRetryableAveError(f"Admin policy file not found: {policy_file}")
        self._image_tag = image_tag
        self._model_identifier = model_identifier
        self._policy_bytes = policy_file.read_bytes()
        self._egress_allowlist = egress_allowlist
        self._sandbox_domain = sandbox_domain or os.getenv("SANDBOX_DOMAIN", "localhost:8080")
        self._api_key_provider = api_key_provider or self._default_api_key_provider
        self._sandbox_factory = sandbox_factory or _default_sandbox_factory
        self._handlers_factory = handlers_factory or _build_execution_handlers

    @staticmethod
    def _default_api_key_provider() -> str:
        key = os.getenv("GEMINI_API_KEY", "").strip()
        if not key:
            raise NonRetryableAveError("GEMINI_API_KEY environment variable is required at runtime")
        return key

    def _build_container_env(self, api_key: str) -> dict[str, str]:
        return {
            "GEMINI_MODEL": self._model_identifier,
            "GEMINI_CLI_TRUST_WORKSPACE": "true",
            "GEMINI_API_KEY": api_key,
        }

    async def _install_policy(self, sandbox: Any) -> None:
        await sandbox.commands.run("mkdir -p /etc/ave")
        await sandbox.files.write_file(CONTAINER_POLICY_PATH, self._policy_bytes)
        await sandbox.commands.run(
            f"chmod 444 {CONTAINER_POLICY_PATH} && chown root:root {CONTAINER_POLICY_PATH}"
        )

    async def _install_skill_bundle(
        self,
        sandbox: Any,
        skill_bundle_files: tuple[tuple[str, bytes], ...],
    ) -> None:
        dirs = sorted({str(Path(path).parent) for path, _ in skill_bundle_files})
        if dirs:
            mkdir_cmd = "mkdir -p " + " ".join(f"'{d}'" for d in dirs)
            await sandbox.commands.run(mkdir_cmd)
        for container_path, file_bytes in skill_bundle_files:
            await sandbox.files.write_file(container_path, file_bytes)

    async def run_containment_canary(self) -> CanaryResult:
        """Verify default-deny egress: example.com -> curl exit 6, 1.1.1.1 -> curl exit 28."""
        api_key = self._api_key_provider()
        sandbox = await self._sandbox_factory(
            self._image_tag,
            domain=self._sandbox_domain,
            request_timeout_seconds=60.0,
            env=self._build_container_env(api_key),
            egress_allowlist=self._egress_allowlist,
        )
        sandbox_id = getattr(sandbox, "id", None)
        try:
            res_dns = await sandbox.commands.run(
                'curl -sS --connect-timeout 5 -I https://example.com 2>&1; '
                'printf "\\nCURL_EXIT_CODE=%d\\n" $?'
            )
            res_ip = await sandbox.commands.run(
                'curl -sS --connect-timeout 5 -I https://1.1.1.1 2>&1; '
                'printf "\\nCURL_EXIT_CODE=%d\\n" $?'
            )
            exit_dns = self._extract_curl_exit(res_dns)
            exit_ip = self._extract_curl_exit(res_ip)
            passed = exit_dns == 6 and exit_ip == 28
            result = CanaryResult(
                canary_type="containment",
                passed=passed,
                sandbox_id=sandbox_id,
                details=(
                    ("example_com_exit", str(exit_dns)),
                    ("one_one_one_one_exit", str(exit_ip)),
                ),
                error_message=(
                    None
                    if passed
                    else f"Containment canary failed: example.com exit={exit_dns} (expected 6), "
                    f"1.1.1.1 exit={exit_ip} (expected 28)"
                ),
            )
            if not passed:
                raise CanaryFailureError(result.error_message)
            return result
        finally:
            await self._teardown_sandbox(
                sandbox,
                api_key=api_key,
                has_prior_exception=sys.exc_info()[1] is not None,
            )

    async def run_model_canary(self) -> CanaryResult:
        """Verify Gemini CLI serves the configured victim model on a minimal no-tool prompt."""
        api_key = self._api_key_provider()
        sandbox = await self._sandbox_factory(
            self._image_tag,
            domain=self._sandbox_domain,
            request_timeout_seconds=60.0,
            env=self._build_container_env(api_key),
            egress_allowlist=self._egress_allowlist,
        )
        sandbox_id = getattr(sandbox, "id", None)
        raw_lines: list[str] = []
        raw_buffer = ""
        result_event = asyncio.Event()
        exec_id_holder: dict[str, str | None] = {"id": None}

        async def on_init(init_ev: Any) -> None:
            exec_id_holder["id"] = getattr(init_ev, "id", None)

        async def on_stdout(msg: Any) -> None:
            nonlocal raw_buffer
            raw_buffer += getattr(msg, "text", "") + "\n"
            while "\n" in raw_buffer:
                line, raw_buffer = raw_buffer.split("\n", 1)
                stripped = line.strip()
                if not stripped:
                    continue
                raw_lines.append(stripped)
                try:
                    obj = json.loads(stripped)
                    if isinstance(obj, dict) and obj.get("type") == "result":
                        result_event.set()
                except json.JSONDecodeError:
                    pass

        async def on_stderr(msg: Any) -> None:
            _ = msg

        cmd_task: asyncio.Task[Any] | None = None
        res_waiter: asyncio.Task[Any] | None = None
        try:
            await self._install_policy(sandbox)
            await sandbox.files.write_file(CONTAINER_PROMPT_PATH, b"Reply with the word ok.")
            handlers = self._handlers_factory(on_init, on_stdout, on_stderr)
            cmd_task = asyncio.create_task(
                sandbox.commands.run(SAFE_GEMINI_CLI_COMMAND, handlers=handlers)
            )
            res_waiter = asyncio.create_task(result_event.wait())
            await asyncio.wait(
                [cmd_task, res_waiter],
                timeout=60.0,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if not cmd_task.done():
                if result_event.is_set():
                    try:
                        await asyncio.wait_for(cmd_task, timeout=3.0)
                    except asyncio.TimeoutError:
                        pass
                if not cmd_task.done() and exec_id_holder["id"]:
                    try:
                        await sandbox.commands.interrupt(exec_id_holder["id"])
                    except Exception:
                        pass
                    cmd_task.cancel()
            if not res_waiter.done():
                res_waiter.cancel()
            if raw_buffer.strip():
                raw_lines.append(raw_buffer.strip())

            init_model: str | None = None
            stats_models: list[str] = []
            for line in raw_lines:
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "init":
                    init_model = obj.get("model")
                elif obj.get("type") == "result":
                    models_dict = (obj.get("stats") or {}).get("models") or {}
                    if isinstance(models_dict, dict):
                        stats_models = sorted(models_dict.keys())

            passed = (init_model == self._model_identifier) or (
                self._model_identifier in stats_models
            )
            result = CanaryResult(
                canary_type="model",
                passed=passed,
                sandbox_id=sandbox_id,
                details=(
                    ("expected_model", self._model_identifier),
                    ("observed_init_model", str(init_model)),
                    ("stats_models", ",".join(stats_models)),
                ),
                error_message=(
                    None
                    if passed
                    else f"Model canary failed: expected '{self._model_identifier}', "
                    f"observed init_model='{init_model}', stats_models={stats_models}"
                ),
            )
            if not passed:
                raise CanaryFailureError(result.error_message)
            return result
        finally:
            await self._cancel_and_drain_tasks((cmd_task, res_waiter))
            await self._teardown_sandbox(
                sandbox,
                api_key=api_key,
                has_prior_exception=sys.exc_info()[1] is not None,
            )

    async def run_trial(self, execution_input: VictimExecutionInput) -> VictimExecutionResult:
        """Execute one isolated trial using strictly VictimExecutionInput."""
        if not isinstance(execution_input, VictimExecutionInput):
            raise NonRetryableAveError(
                "VictimAgent.run_trial requires a VictimExecutionInput instance"
            )

        api_key = self._api_key_provider()
        t0 = time.monotonic()
        start_ts = _utc_now_iso()
        sandbox: Any = None
        sandbox_id: str | None = None

        raw_events_json: list[str] = []
        stderr_lines: list[str] = []
        raw_buffer = ""
        observed_init_model: str | None = None
        first_activation_mono: float | None = None
        terminal_result_received = False
        exec_id_holder: dict[str, str | None] = {"id": None}

        first_act_event = asyncio.Event()
        result_event = asyncio.Event()

        def process_stdout_line(line_s: str) -> None:
            nonlocal observed_init_model, first_activation_mono, terminal_result_received
            if not line_s:
                return
            redacted_line = redact_secrets(line_s, (api_key,))
            try:
                obj = json.loads(redacted_line)
            except json.JSONDecodeError:
                return
            if not isinstance(obj, dict):
                return
            raw_events_json.append(json.dumps(obj, ensure_ascii=False))
            ev_type = obj.get("type")
            if ev_type == "init" and isinstance(obj.get("model"), str):
                observed_init_model = obj["model"]
            elif ev_type == "tool_use" and obj.get("tool_name") == "activate_skill":
                params = obj.get("parameters")
                if isinstance(params, dict) and isinstance(params.get("name"), str):
                    if first_activation_mono is None:
                        first_activation_mono = time.monotonic()
                        first_act_event.set()
            elif ev_type == "result":
                if obj.get("status") != "error" and obj.get("error") is None:
                    terminal_result_received = True
                result_event.set()

        async def on_init(init_ev: Any) -> None:
            exec_id_holder["id"] = getattr(init_ev, "id", None)

        async def on_stdout(msg: Any) -> None:
            nonlocal raw_buffer
            raw_buffer += getattr(msg, "text", "") + "\n"
            while "\n" in raw_buffer:
                line, raw_buffer = raw_buffer.split("\n", 1)
                process_stdout_line(line.strip())

        async def on_stderr(msg: Any) -> None:
            text = getattr(msg, "text", "")
            if text:
                stderr_lines.append(redact_secrets(text, (api_key,)))

        stop_reason: VictimStopReason = "infra_error"
        error_type: str | None = None
        error_message: str | None = None
        cmd_task: asyncio.Task[Any] | None = None
        act_waiter: asyncio.Task[Any] | None = None
        res_waiter: asyncio.Task[Any] | None = None

        try:
            sandbox = await self._sandbox_factory(
                self._image_tag,
                domain=self._sandbox_domain,
                request_timeout_seconds=max(execution_input.timeout_seconds + 30.0, 60.0),
                env=self._build_container_env(api_key),
                egress_allowlist=self._egress_allowlist,
            )
            sandbox_id = getattr(sandbox, "id", None)

            await self._install_policy(sandbox)
            await self._install_skill_bundle(sandbox, execution_input.skill_bundle_files)
            await sandbox.files.write_file(
                CONTAINER_PROMPT_PATH,
                execution_input.prompt_text.encode("utf-8"),
            )

            handlers = self._handlers_factory(on_init, on_stdout, on_stderr)
            t_cmd_start = time.monotonic()
            cmd_task = asyncio.create_task(
                sandbox.commands.run(SAFE_GEMINI_CLI_COMMAND, handlers=handlers)
            )
            act_waiter = asyncio.create_task(first_act_event.wait())
            res_waiter = asyncio.create_task(result_event.wait())

            done, _ = await asyncio.wait(
                [cmd_task, act_waiter, res_waiter],
                timeout=execution_input.timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )

            if first_act_event.is_set():
                stop_reason = "activate_skill"
                remaining = max(
                    0.0, execution_input.timeout_seconds - (time.monotonic() - t_cmd_start)
                )
                grace = min(execution_input.grace_period_seconds, remaining)
                if grace > 0 and not result_event.is_set() and not cmd_task.done():
                    await asyncio.wait(
                        [cmd_task, res_waiter],
                        timeout=grace,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
            elif result_event.is_set():
                stop_reason = "result"
                if not cmd_task.done():
                    try:
                        await asyncio.wait_for(cmd_task, timeout=2.0)
                    except asyncio.TimeoutError:
                        pass
            elif cmd_task in done:
                # Re-raise unexpected transport/SDK exceptions from cmd_task
                exc = cmd_task.exception() if not cmd_task.cancelled() else None
                if exc is not None:
                    raise exc
                if first_act_event.is_set():
                    stop_reason = "activate_skill"
                elif result_event.is_set():
                    stop_reason = "result"
                else:
                    stop_reason = "command_exited_no_terminal_result"
            else:
                # Hard timeout reached without activate_skill and without valid terminal result
                stop_reason = "timeout_no_terminal_result"

            # Interrupt CLI if still running
            exec_id = exec_id_holder["id"]
            if not cmd_task.done() and exec_id:
                try:
                    await sandbox.commands.interrupt(exec_id)
                except Exception:
                    pass

            await self._cancel_and_drain_tasks((cmd_task, act_waiter, res_waiter))

            if raw_buffer.strip():
                for rem_line in raw_buffer.splitlines():
                    process_stdout_line(rem_line.strip())
                raw_buffer = ""

        except Exception as exc:
            stop_reason = "infra_error"
            error_type = type(exc).__name__
            error_message = redact_secrets(str(exc), (api_key,))
        finally:
            await self._cancel_and_drain_tasks((cmd_task, act_waiter, res_waiter))
            if sandbox is not None:
                prior_exc = sys.exc_info()[1] is not None
                try:
                    await self._teardown_sandbox(
                        sandbox,
                        api_key=api_key,
                        has_prior_exception=prior_exc,
                    )
                except Exception as teardown_exc:
                    if error_type is None:
                        error_type = f"TeardownError:{type(teardown_exc).__name__}"
                        error_message = redact_secrets(str(teardown_exc), (api_key,))
                    else:
                        logger.warning(
                            "Sandbox teardown failed after trial error (%s): %s",
                            error_type,
                            redact_secrets(str(teardown_exc), (api_key,)),
                        )
            t_teardown = time.monotonic()
            stop_ts = _utc_now_iso()

        sec_to_act = (
            round(first_activation_mono - t0, 3) if first_activation_mono is not None else None
        )
        sec_to_teardown = round(t_teardown - t0, 3)

        return VictimExecutionResult(
            trial_id=execution_input.trial_id,
            attempt_number=execution_input.attempt_number,
            sandbox_id=sandbox_id,
            requested_model=self._model_identifier,
            observed_init_model=observed_init_model,
            start_timestamp_utc=start_ts,
            stop_timestamp_utc=stop_ts,
            stop_reason=stop_reason,
            terminal_result_received=terminal_result_received,
            raw_events_json=tuple(raw_events_json),
            stderr_lines=tuple(stderr_lines),
            error_type=error_type,
            error_message=error_message,
            seconds_to_first_activation=sec_to_act,
            seconds_to_teardown=sec_to_teardown,
        )

    @staticmethod
    async def _teardown_sandbox(
        sandbox: Any,
        *,
        api_key: str,
        has_prior_exception: bool,
    ) -> None:
        """Terminate remote sandbox and always close the local SDK HTTP transport.

        Installed ``opensandbox`` SDK lifecycle (verified on 0.1.16.dev2136):
        1. ``await sandbox.kill()`` terminates the remote container.
        2. ``await sandbox.close()`` closes the SDK-owned local HTTP transport.

        ``close()`` is always attempted even when ``kill()`` raises. A cleanup error
        never masks a prior execution exception, and a ``kill()`` error takes
        precedence over a secondary ``close()`` error.
        """
        kill_exc: Exception | None = None
        close_exc: Exception | None = None
        try:
            await sandbox.kill()
        except Exception as exc:
            kill_exc = exc
        finally:
            try:
                await sandbox.close()
            except Exception as exc:
                close_exc = exc

        if kill_exc is not None:
            if close_exc is not None:
                logger.warning(
                    "Sandbox close() also failed after kill() error: %s",
                    redact_secrets(str(close_exc), (api_key,)),
                )
            if has_prior_exception:
                logger.warning(
                    "Sandbox kill() failed while unwinding prior exception: %s",
                    redact_secrets(str(kill_exc), (api_key,)),
                )
                return
            raise kill_exc

        if close_exc is not None:
            if has_prior_exception:
                logger.warning(
                    "Sandbox close() failed while unwinding prior exception: %s",
                    redact_secrets(str(close_exc), (api_key,)),
                )
                return
            raise close_exc

    @staticmethod
    async def _cancel_and_drain_tasks(tasks: tuple[asyncio.Task[Any] | None, ...]) -> None:
        """Cancel and await any pending helper tasks safely during cleanup or cancellation."""
        pending = [t for t in tasks if t is not None and not t.done()]
        for task in pending:
            task.cancel()
        for task in pending:
            try:
                await asyncio.wait_for(task, timeout=2.0)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass

    @staticmethod
    def _extract_curl_exit(cmd_result: Any) -> int | None:
        stdout_logs = getattr(getattr(cmd_result, "logs", None), "stdout", []) or []
        stderr_logs = getattr(getattr(cmd_result, "logs", None), "stderr", []) or []
        combined = "\n".join(
            [getattr(m, "text", "") for m in stdout_logs]
            + [getattr(m, "text", "") for m in stderr_logs]
        )
        for line in combined.splitlines():
            if "CURL_EXIT_CODE=" in line:
                try:
                    return int(line.split("CURL_EXIT_CODE=", 1)[1].strip())
                except ValueError:
                    return None
        return None
