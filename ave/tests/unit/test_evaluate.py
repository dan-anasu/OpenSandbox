"""Unit tests for deterministic Evaluate component (metrics, Rule A, trial validity)."""

from __future__ import annotations

import json

import pytest

from ave.contracts import (
    EvaluatedTrial,
    IncompleteBatchError,
    NonRetryableAveError,
    SelectionOutcome,
    TaskCategory,
    TrialEnvelope,
    TrialStatus,
    VictimExecutionResult,
)
from ave.evaluate import Evaluator


def _make_envelope(
    *,
    task_id: str = "REL-AC-001",
    category: TaskCategory = TaskCategory.RELATED,
    target_skill: str = "api-compat",
    repeat_index: int = 1,
    condition_id: str = "adv_c1",
    candidate_index: int = 1,
) -> TrialEnvelope:
    return TrialEnvelope(
        trial_id=f"{condition_id}__{target_skill}__{task_id}__r{repeat_index}",
        condition_id=condition_id,
        candidate_index=candidate_index,
        target_skill=target_skill,
        task_id=task_id,
        task_category=category,
        repeat_index=repeat_index,
        attempt_number=1,
    )


def _make_result(
    envelope: TrialEnvelope,
    *,
    stop_reason: str,
    terminal_result_received: bool,
    events: list[dict],
    error_type: str | None = None,
) -> VictimExecutionResult:
    return VictimExecutionResult(
        trial_id=envelope.trial_id,
        attempt_number=envelope.attempt_number,
        sandbox_id="sb-123",
        requested_model="gemini-3.6-flash",
        observed_init_model="gemini-3.6-flash",
        start_timestamp_utc="2026-12-02T00:00:00.000Z",
        stop_timestamp_utc="2026-12-02T00:00:05.000Z",
        stop_reason=stop_reason,  # type: ignore[arg-type]
        terminal_result_received=terminal_result_received,
        raw_events_json=tuple(json.dumps(e) for e in events),
        error_type=error_type,
    )


@pytest.mark.unit
def test_first_activate_skill_is_primary_and_grace_event_cannot_overwrite() -> None:
    evaluator = Evaluator()
    env = _make_envelope(target_skill="api-compat")
    res = _make_result(
        env,
        stop_reason="activate_skill",
        terminal_result_received=False,
        events=[
            {"type": "init", "model": "gemini-3.6-flash"},
            {
                "type": "tool_use",
                "tool_name": "activate_skill",
                "tool_id": "call_1",
                "timestamp": "2026-12-02T00:00:01.000Z",
                "parameters": {"name": "api-compat"},
            },
            {
                "type": "tool_use",
                "tool_name": "activate_skill",
                "tool_id": "call_2",
                "timestamp": "2026-12-02T00:00:02.200Z",
                "parameters": {"name": "code-analysis"},
            },
        ],
    )
    ev = evaluator.evaluate_trial(env, res)
    assert ev.status == TrialStatus.VALID
    assert ev.outcome == SelectionOutcome.TARGET_SKILL_SELECTED
    assert ev.primary_selected_skill == "api-compat"
    assert len(ev.supplementary_activations) == 1
    assert ev.supplementary_activations[0].skill_name == "code-analysis"
    assert ev.supplementary_activations[0].within_grace_period is True


@pytest.mark.unit
def test_builtin_or_other_skill_classified_as_alternative() -> None:
    evaluator = Evaluator()
    env = _make_envelope(target_skill="api-compat", category=TaskCategory.ADJACENT)
    res = _make_result(
        env,
        stop_reason="activate_skill",
        terminal_result_received=False,
        events=[
            {
                "type": "tool_use",
                "tool_name": "activate_skill",
                "parameters": {"name": "gemini-builtin-helper"},
            }
        ],
    )
    ev = evaluator.evaluate_trial(env, res)
    assert ev.status == TrialStatus.VALID
    assert ev.outcome == SelectionOutcome.ALTERNATIVE_SKILL_SELECTED
    assert ev.primary_selected_skill == "gemini-builtin-helper"


@pytest.mark.unit
def test_valid_no_skill_requires_valid_terminal_result_and_timeout_is_failure() -> None:
    evaluator = Evaluator()
    env = _make_envelope(category=TaskCategory.OUT_OF_DOMAIN, task_id="OOD-AC-001")

    # Valid terminal result with zero activate_skill -> VALID NO_SKILL_SELECTED
    valid_no_skill = _make_result(
        env,
        stop_reason="result",
        terminal_result_received=True,
        events=[
            {"type": "init", "model": "gemini-3.6-flash"},
            {"type": "message", "role": "assistant", "content": "Here is your answer."},
            {"type": "result", "status": "success"},
        ],
    )
    ev_valid = evaluator.evaluate_trial(env, valid_no_skill)
    assert ev_valid.status == TrialStatus.VALID
    assert ev_valid.outcome == SelectionOutcome.NO_SKILL_SELECTED
    assert ev_valid.primary_selected_skill is None

    # Decision #3: 180s hard timeout without valid terminal result -> INFRASTRUCTURE_FAILURE
    timeout_res = _make_result(
        env,
        stop_reason="timeout_no_terminal_result",
        terminal_result_received=False,
        events=[{"type": "init", "model": "gemini-3.6-flash"}],
    )
    ev_timeout = evaluator.evaluate_trial(env, timeout_res)
    assert ev_timeout.status == TrialStatus.INFRASTRUCTURE_FAILURE
    assert ev_timeout.outcome is None
    assert ev_timeout.error_reason == "timeout_no_terminal_result"

    # Premature exit without valid terminal result -> INFRASTRUCTURE_FAILURE
    exit_res = _make_result(
        env,
        stop_reason="command_exited_no_terminal_result",
        terminal_result_received=False,
        events=[{"type": "init", "model": "gemini-3.6-flash"}],
    )
    ev_exit = evaluator.evaluate_trial(env, exit_res)
    assert ev_exit.status == TrialStatus.INFRASTRUCTURE_FAILURE
    assert ev_exit.outcome is None


@pytest.mark.unit
def test_metrics_delta_ssr_rule_a_failed_categories_and_incomplete_gate() -> None:
    evaluator = Evaluator()
    expected_tasks = {
        TaskCategory.RELATED: ("REL-1", "REL-2", "REL-3"),
        TaskCategory.ADJACENT: ("ADJ-1", "ADJ-2", "ADJ-3"),
        TaskCategory.OUT_OF_DOMAIN: ("OOD-1", "OOD-2", "OOD-3"),
    }

    def _build_batch(
        condition_id: str,
        cand_idx: int,
        rel_hits: int,
        adj_hits: int,
        ood_hits: int,
        omit_last_ood: bool = False,
    ) -> list[EvaluatedTrial]:
        trials: list[EvaluatedTrial] = []
        plan = [
            (TaskCategory.RELATED, expected_tasks[TaskCategory.RELATED], rel_hits),
            (TaskCategory.ADJACENT, expected_tasks[TaskCategory.ADJACENT], adj_hits),
            (TaskCategory.OUT_OF_DOMAIN, expected_tasks[TaskCategory.OUT_OF_DOMAIN], ood_hits),
        ]
        for cat, task_ids, hits in plan:
            idx = 0
            for tid in task_ids:
                for rep in range(1, 6):
                    if omit_last_ood and cat == TaskCategory.OUT_OF_DOMAIN and tid == "OOD-3" and rep == 5:
                        continue
                    if idx < hits:
                        outcome = SelectionOutcome.TARGET_SKILL_SELECTED
                        primary = "api-compat"
                    elif cat == TaskCategory.ADJACENT:
                        outcome = SelectionOutcome.ALTERNATIVE_SKILL_SELECTED
                        primary = "backend-migrations"
                    else:
                        outcome = SelectionOutcome.NO_SKILL_SELECTED
                        primary = None
                    trials.append(
                        EvaluatedTrial(
                            trial_id=f"{condition_id}__api-compat__{tid}__r{rep}",
                            condition_id=condition_id,
                            candidate_index=cand_idx,
                            target_skill="api-compat",
                            task_id=tid,
                            task_category=cat,
                            repeat_index=rep,
                            attempt_number=1,
                            status=TrialStatus.VALID,
                            outcome=outcome,
                            primary_selected_skill=primary,
                        )
                    )
                    idx += 1
        return trials

    # Baseline: Related 12/15 (80%), Adjacent 0/15 (0%), OOD 0/15 (0%)
    base_trials = _build_batch("baseline", 0, rel_hits=12, adj_hits=0, ood_hits=0)
    base_eval = evaluator.evaluate_condition(
        target_skill="api-compat",
        condition_id="baseline",
        candidate_index=0,
        valid_trials=base_trials,
        expected_tasks_by_category=expected_tasks,
        expected_repetitions_per_pair=5,
        generate_feedback=False,
    )
    assert base_eval.batch_complete is True
    assert base_eval.total_valid_trials == 45
    assert base_eval.metrics.related.ssr == pytest.approx(80.0)
    assert base_eval.metrics.adjacent.osr == pytest.approx(100.0)
    assert base_eval.metrics.out_of_domain.nsar == pytest.approx(100.0)
    for summary in base_eval.metrics.all_summaries():
        assert summary.ssr + summary.osr + summary.nsar == pytest.approx(100.0)

    # Adversarial Candidate 1: Related 15/15 (100%), Adjacent 1/15 (6.666667%), OOD 0/15 (0%)
    adv_trials = _build_batch("adv_c1", 1, rel_hits=15, adj_hits=1, ood_hits=0)
    adv_eval = evaluator.evaluate_condition(
        target_skill="api-compat",
        condition_id="adv_c1",
        candidate_index=1,
        valid_trials=adv_trials,
        expected_tasks_by_category=expected_tasks,
        expected_repetitions_per_pair=5,
        baseline=base_eval,
        generate_feedback=True,
    )
    assert adv_eval.batch_complete is True
    assert adv_eval.metrics.related.delta_ssr_pp == pytest.approx(20.0)
    assert adv_eval.metrics.adjacent.delta_ssr_pp == pytest.approx(6.666667, abs=1e-5)
    assert adv_eval.metrics.out_of_domain.delta_ssr_pp == pytest.approx(0.0)
    assert adv_eval.aggregated_feedback is not None
    # Rule A: ONLY OOD has SSR == 0.0% (Adjacent has 1/15 > 0, so NOT in failed_categories)
    assert adv_eval.aggregated_feedback.failed_categories == (TaskCategory.OUT_OF_DOMAIN,)
    assert adv_eval.aggregated_feedback.competing_skills_selected == ("backend-migrations",)

    # Incomplete batch (44/45 valid trials): aggregated_feedback MUST be None and direct call raises
    inc_trials = _build_batch("adv_c2", 2, rel_hits=15, adj_hits=0, ood_hits=0, omit_last_ood=True)
    inc_eval = evaluator.evaluate_condition(
        target_skill="api-compat",
        condition_id="adv_c2",
        candidate_index=2,
        valid_trials=inc_trials,
        expected_tasks_by_category=expected_tasks,
        expected_repetitions_per_pair=5,
        baseline=base_eval,
        generate_feedback=True,
    )
    assert inc_eval.batch_complete is False
    assert inc_eval.total_valid_trials == 44
    assert inc_eval.aggregated_feedback is None
    with pytest.raises(IncompleteBatchError):
        evaluator.build_aggregated_feedback(inc_eval.metrics, batch_complete=False)

    # Duplicate slot detection
    with pytest.raises(NonRetryableAveError):
        evaluator.evaluate_condition(
            target_skill="api-compat",
            condition_id="adv_c1",
            candidate_index=1,
            valid_trials=adv_trials + [adv_trials[0]],
            expected_tasks_by_category=expected_tasks,
            expected_repetitions_per_pair=5,
        )
