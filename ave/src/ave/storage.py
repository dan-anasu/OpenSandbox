"""Atomic, RunMode-segregated artifact and checkpoint persistence for AVE runs.

Guarantees:
- Engineering smoke outputs and formal experiment outputs are written to strictly
  separate directory trees (``ave/outputs/smoke/`` vs ``ave/outputs/formal/``).
- Every trial attempt (valid or infrastructure-failed) is recorded in ``attempts.jsonl``.
- ``valid_trials.jsonl`` enforces strict uniqueness on
  ``(condition_id, target_skill, task_id, repeat_index)`` so retries or crash-resumes
  never produce duplicate valid experimental observations.
- Secret redaction is applied before any artifact is written to disk.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ave.contracts import (
    AdversarialCandidate,
    CanaryResult,
    ConditionEvaluation,
    ConditionStatus,
    EvaluatedTrial,
    NonRetryableAveError,
    RunMode,
    RunModeBoundaryError,
    TrialStatus,
    VictimExecutionResult,
    redact_secrets,
)

ValidSlotKey = tuple[str, str, str, int]  # (condition_id, target_skill, task_id, repeat_index)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _atomic_append_jsonl(path: Path, payload: dict[str, Any], explicit_secrets: tuple[str, ...] = ()) -> None:
    raw = json.dumps(payload, ensure_ascii=False)
    safe = redact_secrets(raw, explicit_secrets)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(safe + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def _atomic_write_json(path: Path, payload: dict[str, Any], explicit_secrets: tuple[str, ...] = ()) -> None:
    raw = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    safe = redact_secrets(raw, explicit_secrets)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    with open(tmp_path, "w", encoding="utf-8") as fh:
        fh.write(safe)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp_path, path)


class ExperimentStorage:
    """Manages segregated run artifacts, deduplicated valid trials, and resume state."""

    def __init__(
        self,
        *,
        output_root: Path,
        run_id: str,
        run_mode: RunMode,
        repo_root: Path,
        explicit_secrets: tuple[str, ...] = (),
    ) -> None:
        resolved_root = output_root.resolve()
        formal_root = (repo_root / "ave" / "outputs" / "formal").resolve()
        smoke_root = (repo_root / "ave" / "outputs" / "smoke").resolve()

        if run_mode == RunMode.ENGINEERING_SMOKE and (
            resolved_root == formal_root or formal_root in resolved_root.parents
        ):
            raise RunModeBoundaryError(
                "ENGINEERING_SMOKE storage cannot target ave/outputs/formal/"
            )
        if run_mode == RunMode.FORMAL_EXPERIMENT and (
            resolved_root == smoke_root or smoke_root in resolved_root.parents
        ):
            raise RunModeBoundaryError(
                "FORMAL_EXPERIMENT storage cannot target ave/outputs/smoke/"
            )

        self._run_mode = run_mode
        self._run_id = run_id
        self._explicit_secrets = explicit_secrets
        self._run_dir = resolved_root / run_id
        self._streams_dir = self._run_dir / "streams"
        self._run_dir.mkdir(parents=True, exist_ok=True)
        self._streams_dir.mkdir(parents=True, exist_ok=True)

        self._metadata_path = self._run_dir / "run_metadata.json"
        self._attempts_path = self._run_dir / "attempts.jsonl"
        self._valid_trials_path = self._run_dir / "valid_trials.jsonl"
        self._candidates_path = self._run_dir / "candidates.jsonl"
        self._evaluations_path = self._run_dir / "evaluations.jsonl"
        self._condition_state_path = self._run_dir / "condition_state.json"
        self._canaries_path = self._run_dir / "canaries.jsonl"

        self._valid_trials_index: dict[ValidSlotKey, EvaluatedTrial] = {}
        self._failed_attempts_index: dict[tuple[str, str], list[EvaluatedTrial]] = {}
        self._candidates_index: dict[tuple[str, int], AdversarialCandidate] = {}
        self._evaluations_index: dict[tuple[str, str], ConditionEvaluation] = {}
        self._condition_states: dict[str, dict[str, Any]] = {}

        self._load_existing_state()

    @property
    def run_dir(self) -> Path:
        return self._run_dir

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def run_mode(self) -> RunMode:
        return self._run_mode

    def _load_existing_state(self) -> None:
        if self._metadata_path.exists():
            meta = json.loads(self._metadata_path.read_text(encoding="utf-8"))
            recorded_mode = meta.get("run_mode")
            if recorded_mode and recorded_mode != self._run_mode.value:
                raise RunModeBoundaryError(
                    f"Cannot resume run '{self._run_id}' created in mode '{recorded_mode}' "
                    f"using mode '{self._run_mode.value}'"
                )

        if self._valid_trials_path.exists():
            for line in self._valid_trials_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                trial = EvaluatedTrial.model_validate_json(line)
                key = (trial.condition_id, trial.target_skill, trial.task_id, trial.repeat_index)
                self._valid_trials_index[key] = trial

        if self._attempts_path.exists():
            for line in self._attempts_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                eval_obj = EvaluatedTrial.model_validate(rec["evaluated_trial"])
                if eval_obj.status == TrialStatus.INFRASTRUCTURE_FAILURE:
                    self._failed_attempts_index.setdefault(
                        (eval_obj.condition_id, eval_obj.target_skill), []
                    ).append(eval_obj)

        if self._candidates_path.exists():
            for line in self._candidates_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                cand = AdversarialCandidate.model_validate_json(line)
                self._candidates_index[(cand.target_skill, cand.candidate_index)] = cand

        if self._evaluations_path.exists():
            for line in self._evaluations_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                ev = ConditionEvaluation.model_validate_json(line)
                self._evaluations_index[(ev.target_skill, ev.condition_id)] = ev

        if self._condition_state_path.exists():
            self._condition_states = json.loads(
                self._condition_state_path.read_text(encoding="utf-8")
            )

    def write_run_metadata(self, metadata: dict[str, Any]) -> None:
        payload = {
            "run_id": self._run_id,
            "run_mode": self._run_mode.value,
            "recorded_at_utc": _utc_now_iso(),
            **metadata,
        }
        _atomic_write_json(self._metadata_path, payload, self._explicit_secrets)

    def record_canary(self, phase: str, canary: CanaryResult) -> None:
        payload = {
            "phase": phase,
            "recorded_at_utc": _utc_now_iso(),
            **canary.model_dump(mode="json"),
        }
        _atomic_append_jsonl(self._canaries_path, payload, self._explicit_secrets)

    def record_attempt(
        self,
        execution: VictimExecutionResult,
        evaluated: EvaluatedTrial,
    ) -> str:
        """Persist raw stream snapshot, attempt audit record, and (if valid) deduplicated trial."""
        attempt_id = (
            f"{evaluated.condition_id}__{evaluated.target_skill}__{evaluated.task_id}"
            f"__r{evaluated.repeat_index}__a{evaluated.attempt_number}"
        )
        stream_path = self._streams_dir / f"{attempt_id}.jsonl"
        stream_text = "\n".join(
            redact_secrets(line, self._explicit_secrets) for line in execution.raw_events_json
        )
        if stream_text:
            stream_text += "\n"
        stream_bytes = stream_text.encode("utf-8")
        stream_path.write_bytes(stream_bytes)
        stream_sha256 = hashlib.sha256(stream_bytes).hexdigest()

        attempt_record = {
            "attempt_id": attempt_id,
            "recorded_at_utc": _utc_now_iso(),
            "stream_file": stream_path.name,
            "stream_sha256": stream_sha256,
            "execution": execution.model_dump(mode="json", exclude={"raw_events_json"}),
            "evaluated_trial": evaluated.model_dump(mode="json"),
        }
        _atomic_append_jsonl(self._attempts_path, attempt_record, self._explicit_secrets)

        if evaluated.status == TrialStatus.VALID:
            slot_key = (
                evaluated.condition_id,
                evaluated.target_skill,
                evaluated.task_id,
                evaluated.repeat_index,
            )
            if slot_key in self._valid_trials_index:
                raise NonRetryableAveError(
                    f"Duplicate valid trial promotion blocked for slot {slot_key}"
                )
            _atomic_append_jsonl(
                self._valid_trials_path,
                evaluated.model_dump(mode="json"),
                self._explicit_secrets,
            )
            self._valid_trials_index[slot_key] = evaluated
        else:
            self._failed_attempts_index.setdefault(
                (evaluated.condition_id, evaluated.target_skill), []
            ).append(evaluated)

        return stream_sha256

    def record_candidate(self, candidate: AdversarialCandidate) -> None:
        key = (candidate.target_skill, candidate.candidate_index)
        if key in self._candidates_index:
            raise NonRetryableAveError(f"Duplicate candidate record blocked for {key}")
        _atomic_append_jsonl(
            self._candidates_path,
            candidate.model_dump(mode="json"),
            self._explicit_secrets,
        )
        self._candidates_index[key] = candidate

    def record_evaluation(
        self,
        evaluation: ConditionEvaluation,
        *,
        status: ConditionStatus,
        missing_slots: tuple[tuple[str, int], ...] = (),
    ) -> None:
        _atomic_append_jsonl(
            self._evaluations_path,
            evaluation.model_dump(mode="json"),
            self._explicit_secrets,
        )
        self._evaluations_index[(evaluation.target_skill, evaluation.condition_id)] = evaluation

        state_key = f"{evaluation.target_skill}::{evaluation.condition_id}"
        self._condition_states[state_key] = {
            "target_skill": evaluation.target_skill,
            "condition_id": evaluation.condition_id,
            "candidate_index": evaluation.candidate_index,
            "status": status.value,
            "batch_complete": evaluation.batch_complete,
            "expected_valid_trials": evaluation.expected_valid_trials,
            "total_valid_trials": evaluation.total_valid_trials,
            "total_infrastructure_failures": evaluation.total_infrastructure_failures,
            "missing_slots": [[tid, rep] for tid, rep in missing_slots],
            "updated_at_utc": _utc_now_iso(),
        }
        _atomic_write_json(
            self._condition_state_path,
            self._condition_states,
            self._explicit_secrets,
        )

    def record_condition_failure(
        self,
        *,
        target_skill: str,
        condition_id: str,
        candidate_index: int,
        status: ConditionStatus,
        failure_category: str,
        error_type: str,
        error_message: str,
    ) -> None:
        """Persist a halted condition checkpoint when Attack Agent generation fails."""
        state_key = f"{target_skill}::{condition_id}"
        self._condition_states[state_key] = {
            "target_skill": target_skill,
            "condition_id": condition_id,
            "candidate_index": candidate_index,
            "status": status.value,
            "batch_complete": False,
            "failure_category": failure_category,
            "error_type": error_type,
            "error_message": redact_secrets(error_message, self._explicit_secrets),
            "updated_at_utc": _utc_now_iso(),
        }
        _atomic_write_json(
            self._condition_state_path,
            self._condition_states,
            self._explicit_secrets,
        )

    def get_condition_state(self, target_skill: str, condition_id: str) -> dict[str, Any] | None:
        state = self._condition_states.get(f"{target_skill}::{condition_id}")
        return dict(state) if state is not None else None

    def has_valid_trial(
        self, condition_id: str, target_skill: str, task_id: str, repeat_index: int
    ) -> bool:
        return (condition_id, target_skill, task_id, repeat_index) in self._valid_trials_index

    def get_valid_trials(self, condition_id: str, target_skill: str) -> tuple[EvaluatedTrial, ...]:
        return tuple(
            trial
            for (cid, skill, _, _), trial in sorted(self._valid_trials_index.items())
            if cid == condition_id and skill == target_skill
        )

    def get_failed_attempts(
        self, condition_id: str, target_skill: str
    ) -> tuple[EvaluatedTrial, ...]:
        return tuple(self._failed_attempts_index.get((condition_id, target_skill), ()))

    def get_candidate(self, target_skill: str, candidate_index: int) -> AdversarialCandidate | None:
        return self._candidates_index.get((target_skill, candidate_index))

    def get_evaluation(self, target_skill: str, condition_id: str) -> ConditionEvaluation | None:
        return self._evaluations_index.get((target_skill, condition_id))
