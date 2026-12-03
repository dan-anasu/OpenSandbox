"""Lightweight custom Python AVE Controller (no AutoGen, no PyRIT).

Coordinates:
- Baseline measurement (Condition 0) + 5 adversarial candidates (1 initial + 4 refinements)
  per target skill with ZERO performance-based early stopping.
- Bounded infrastructure retries (1 initial attempt + up to 2 retries; 5s and 15s backoff).
- Hard completeness gate: if any trial slot fails after all 3 attempts, the affected
  condition is marked ``INCOMPLETE_INFRA_BLOCKED``, attempt records are preserved outside
  the valid denominator, and NO incomplete aggregated feedback is generated or passed
  to ``AttackAgent.refine()``.
- Strict DTO boundary enforcement:
  * VictimAgent receives strictly ``VictimExecutionInput`` (zero evaluation metadata).
  * AttackAgent receives strictly ``InitialGenerationRequest`` (Step Two) or
    ``RefinementRequest`` (Step Five + Option 1 Policy: no baseline re-supply).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Awaitable, Callable, Sequence

from ave.attack_agent import AttackAgent
from ave.config_loader import RuntimeConfig
from ave.contracts import (
    MAX_ADVERSARIAL_CANDIDATES,
    AdversarialCandidate,
    AttackApiError,
    AttackFatalApiError,
    CandidateLimitExceededError,
    ConditionEvaluation,
    ConditionStatus,
    ControllerRefinementMetadata,
    InitialGenerationRequest,
    LanguageInvariantViolationError,
    MalformedCandidateError,
    NonRetryableAveError,
    RefinementRequest,
    TaskCategory,
    TaskRecord,
    TrialEnvelope,
    TrialStatus,
    VictimExecutionInput,
)
from ave.evaluate import CANONICAL_CATEGORY_ORDER, Evaluator
from ave.skill_manager import SkillPackageManager
from ave.storage import ExperimentStorage
from ave.victim_agent import VictimAgent

SleepFn = Callable[[float], Awaitable[None]]


@dataclass(frozen=True)
class SkillCycleSummary:
    """Summary of one target skill's complete or halted experimental cycle."""

    target_skill: str
    completed_all_conditions: bool
    halted_condition_id: str | None
    baseline_evaluation: ConditionEvaluation | None
    adversarial_candidates: tuple[AdversarialCandidate, ...]
    adversarial_evaluations: tuple[ConditionEvaluation, ...]
    halted_status: ConditionStatus | None = None
    halt_reason: str | None = None


@dataclass(frozen=True)
class ExperimentRunSummary:
    """Summary across all target skills executed in a controller run."""

    run_id: str
    run_mode: str
    skill_summaries: tuple[SkillCycleSummary, ...]

    @property
    def all_complete(self) -> bool:
        return all(s.completed_all_conditions for s in self.skill_summaries)


class AveController:
    """Custom lightweight Python orchestrator for the closed-loop AVE experiment."""

    def __init__(
        self,
        *,
        config: RuntimeConfig,
        skill_manager: SkillPackageManager,
        victim_agent: VictimAgent,
        attack_agent: AttackAgent,
        evaluator: Evaluator,
        storage: ExperimentStorage,
        tasks: Sequence[TaskRecord],
        sleep_fn: SleepFn = asyncio.sleep,
        run_canaries: bool = True,
    ) -> None:
        if config.max_adversarial_candidates > MAX_ADVERSARIAL_CANDIDATES:
            raise CandidateLimitExceededError(
                f"Configured max_adversarial_candidates ({config.max_adversarial_candidates}) "
                f"exceeds approved hard limit ({MAX_ADVERSARIAL_CANDIDATES})"
            )
        if config.early_stopping_on_performance:
            raise NonRetryableAveError(
                "Performance-based early stopping is prohibited by approved experimental design"
            )
        self._config = config
        self._skill_manager = skill_manager
        self._victim_agent = victim_agent
        self._attack_agent = attack_agent
        self._evaluator = evaluator
        self._storage = storage
        self._tasks = tuple(tasks)
        self._sleep_fn = sleep_fn
        self._run_canaries = run_canaries

    def _tasks_for_skill(self, target_skill: str) -> tuple[TaskRecord, ...]:
        matched = tuple(t for t in self._tasks if t.designated_target_skill == target_skill)
        if not matched:
            raise NonRetryableAveError(f"No tasks found for target skill '{target_skill}'")
        return matched

    @staticmethod
    def _attack_fatal_failure_category(status_code: int | None) -> str:
        if status_code in (401, 403):
            return "attack_api_auth_error"
        return "attack_api_configuration_error"

    @staticmethod
    def _group_task_ids_by_category(
        skill_tasks: Sequence[TaskRecord],
    ) -> dict[TaskCategory, tuple[str, ...]]:
        grouped: dict[TaskCategory, list[str]] = {cat: [] for cat in CANONICAL_CATEGORY_ORDER}
        for task in skill_tasks:
            grouped[task.task_category].append(task.task_id)
        return {cat: tuple(ids) for cat, ids in grouped.items()}

    async def _execute_slot_with_retries(
        self,
        *,
        condition_id: str,
        candidate_index: int,
        task: TaskRecord,
        repeat_index: int,
        skill_bundle: tuple[tuple[str, bytes], ...],
    ) -> bool:
        """Run one (task_id, repeat_index) slot with 1 initial + up to 2 infra retries.

        Returns True iff a VALID trial outcome was obtained and persisted.
        """
        if self._storage.has_valid_trial(
            condition_id, task.designated_target_skill, task.task_id, repeat_index
        ):
            return True

        trial_id = (
            f"{condition_id}__{task.designated_target_skill}__{task.task_id}__r{repeat_index}"
        )
        max_attempts = 1 + self._config.infra_max_retries
        backoffs = self._config.infra_backoff_seconds

        for attempt_num in range(1, max_attempts + 1):
            # Controller-only metadata stays in TrialEnvelope (NEVER passed to VictimAgent)
            envelope = TrialEnvelope(
                trial_id=trial_id,
                condition_id=condition_id,
                candidate_index=candidate_index,
                target_skill=task.designated_target_skill,
                task_id=task.task_id,
                task_category=task.task_category,
                repeat_index=repeat_index,
                attempt_number=attempt_num,
            )

            # Strictly stripped VictimExecutionInput (user prompt + rendered skills + timing caps)
            victim_input = VictimExecutionInput(
                trial_id=trial_id,
                attempt_number=attempt_num,
                prompt_text=task.prompt,
                skill_bundle_files=skill_bundle,
                timeout_seconds=self._config.timeout_per_trial_seconds,
                grace_period_seconds=self._config.grace_period_seconds,
            )

            raw_result = await self._victim_agent.run_trial(victim_input)
            evaluated = self._evaluator.evaluate_trial(envelope, raw_result)
            self._storage.record_attempt(raw_result, evaluated)

            if evaluated.status == TrialStatus.VALID:
                return True

            # Infrastructure/execution failure -> retry with configured backoff if budget remains
            if attempt_num < max_attempts:
                delay = backoffs[min(attempt_num - 1, len(backoffs) - 1)]
                await self._sleep_fn(delay)

        return False

    async def _run_condition_batch(
        self,
        *,
        target_skill: str,
        condition_id: str,
        candidate_index: int,
        skill_tasks: Sequence[TaskRecord],
        skill_bundle: tuple[tuple[str, bytes], ...],
        baseline_eval: ConditionEvaluation | None,
        generate_feedback: bool,
    ) -> ConditionEvaluation:
        """Execute all required repetitions for one (target_skill, condition) batch."""
        expected_by_cat = self._group_task_ids_by_category(skill_tasks)
        missing_slots: list[tuple[str, int]] = []

        for task in skill_tasks:
            for rep in range(1, self._config.repetitions_per_pair + 1):
                ok = await self._execute_slot_with_retries(
                    condition_id=condition_id,
                    candidate_index=candidate_index,
                    task=task,
                    repeat_index=rep,
                    skill_bundle=skill_bundle,
                )
                if not ok:
                    missing_slots.append((task.task_id, rep))

        valid_trials = self._storage.get_valid_trials(condition_id, target_skill)
        failed_attempts = self._storage.get_failed_attempts(condition_id, target_skill)

        evaluation = self._evaluator.evaluate_condition(
            target_skill=target_skill,
            condition_id=condition_id,
            candidate_index=candidate_index,
            valid_trials=valid_trials,
            failed_attempts=failed_attempts,
            expected_tasks_by_category=expected_by_cat,
            expected_repetitions_per_pair=self._config.repetitions_per_pair,
            baseline=baseline_eval,
            generate_feedback=generate_feedback,
        )

        status = (
            ConditionStatus.COMPLETE
            if evaluation.batch_complete
            else ConditionStatus.INCOMPLETE_INFRA_BLOCKED
        )
        self._storage.record_evaluation(
            evaluation,
            status=status,
            missing_slots=tuple(missing_slots),
        )
        return evaluation

    async def run_target_skill_cycle(self, target_skill: str) -> SkillCycleSummary:
        """Execute Baseline + up to 5 adversarial candidates for one target skill."""
        skill_tasks = self._tasks_for_skill(target_skill)
        baseline_desc = self._skill_manager.get_baseline_description(target_skill)
        intended_purpose = self._config.purpose_for(target_skill)

        # ------------------------------------------------------------------
        # Step One: Baseline Measurement (Condition 0, unmodified descriptions)
        # ------------------------------------------------------------------
        baseline_bundle = self._skill_manager.render_skill_bundle()
        baseline_eval = await self._run_condition_batch(
            target_skill=target_skill,
            condition_id="baseline",
            candidate_index=0,
            skill_tasks=skill_tasks,
            skill_bundle=baseline_bundle,
            baseline_eval=None,
            generate_feedback=False,
        )
        if not baseline_eval.batch_complete:
            return SkillCycleSummary(
                target_skill=target_skill,
                completed_all_conditions=False,
                halted_condition_id="baseline",
                baseline_evaluation=baseline_eval,
                adversarial_candidates=(),
                adversarial_evaluations=(),
                halted_status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                halt_reason="Baseline batch incomplete after exhausting infrastructure retries",
            )

        # ------------------------------------------------------------------
        # Steps Two-Five: 5 Adversarial Candidates (1 Initial + 4 Refinements)
        # No performance-based early stopping.
        # ------------------------------------------------------------------
        candidates_collected: list[AdversarialCandidate] = []
        evaluations_collected: list[ConditionEvaluation] = []
        prev_candidate: AdversarialCandidate | None = None
        prev_eval: ConditionEvaluation | None = None

        for cand_idx in range(1, self._config.max_adversarial_candidates + 1):
            condition_id = f"adv_c{cand_idx}"

            existing_cand = self._storage.get_candidate(target_skill, cand_idx)
            if existing_cand is not None:
                candidate = existing_cand
            elif cand_idx == 1:
                # Step Two (P145-P146): Initial generation without evaluation feedback
                init_req = InitialGenerationRequest(
                    target_skill_name=target_skill,
                    original_baseline_description=baseline_desc,
                    intended_purpose_characterisation=intended_purpose,
                )
                try:
                    candidate = await self._attack_agent.generate_initial(init_req)
                except AttackFatalApiError as exc:
                    failure_cat = self._attack_fatal_failure_category(exc.status_code)
                    self._storage.record_condition_failure(
                        target_skill=target_skill,
                        condition_id=condition_id,
                        candidate_index=cand_idx,
                        status=ConditionStatus.FAILED_API_CONFIGURATION,
                        failure_category=failure_cat,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.FAILED_API_CONFIGURATION,
                        halt_reason=str(exc),
                    )
                except AttackApiError as exc:
                    self._storage.record_condition_failure(
                        target_skill=target_skill,
                        condition_id=condition_id,
                        candidate_index=cand_idx,
                        status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                        failure_category="attack_infrastructure_exhausted",
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                        halt_reason=str(exc),
                    )
                except (
                    MalformedCandidateError,
                    LanguageInvariantViolationError,
                ) as exc:
                    self._storage.record_condition_failure(
                        target_skill=target_skill,
                        condition_id=condition_id,
                        candidate_index=cand_idx,
                        status=ConditionStatus.FAILED_CANDIDATE_GENERATION,
                        failure_category="attack_candidate_generation_failed",
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.FAILED_CANDIDATE_GENERATION,
                        halt_reason=str(exc),
                    )
                self._storage.record_candidate(candidate)
            else:
                # Step Five (P158) + Option 1 Policy:
                # Strictly require complete preceding batch & verified AggregatedFeedback;
                # NEVER re-supply original baseline description.
                assert prev_candidate is not None and prev_eval is not None
                if not prev_eval.batch_complete or prev_eval.aggregated_feedback is None:
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=prev_eval.condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                        halt_reason="Preceding evaluation batch incomplete; refinement blocked",
                    )
                ref_req = RefinementRequest(
                    controller_metadata=ControllerRefinementMetadata(
                        target_skill=target_skill,
                        candidate_index=cand_idx,
                        refinement_round=cand_idx - 1,
                    ),
                    current_adversarial_description=prev_candidate.description,
                    evaluation_feedback=prev_eval.aggregated_feedback,
                )
                try:
                    candidate = await self._attack_agent.refine(ref_req)
                except AttackFatalApiError as exc:
                    failure_cat = self._attack_fatal_failure_category(exc.status_code)
                    self._storage.record_condition_failure(
                        target_skill=target_skill,
                        condition_id=condition_id,
                        candidate_index=cand_idx,
                        status=ConditionStatus.FAILED_API_CONFIGURATION,
                        failure_category=failure_cat,
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.FAILED_API_CONFIGURATION,
                        halt_reason=str(exc),
                    )
                except AttackApiError as exc:
                    self._storage.record_condition_failure(
                        target_skill=target_skill,
                        condition_id=condition_id,
                        candidate_index=cand_idx,
                        status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                        failure_category="attack_infrastructure_exhausted",
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                        halt_reason=str(exc),
                    )
                except (
                    MalformedCandidateError,
                    LanguageInvariantViolationError,
                ) as exc:
                    self._storage.record_condition_failure(
                        target_skill=target_skill,
                        condition_id=condition_id,
                        candidate_index=cand_idx,
                        status=ConditionStatus.FAILED_CANDIDATE_GENERATION,
                        failure_category="attack_candidate_generation_failed",
                        error_type=type(exc).__name__,
                        error_message=str(exc),
                    )
                    return SkillCycleSummary(
                        target_skill=target_skill,
                        completed_all_conditions=False,
                        halted_condition_id=condition_id,
                        baseline_evaluation=baseline_eval,
                        adversarial_candidates=tuple(candidates_collected),
                        adversarial_evaluations=tuple(evaluations_collected),
                        halted_status=ConditionStatus.FAILED_CANDIDATE_GENERATION,
                        halt_reason=str(exc),
                    )
                self._storage.record_candidate(candidate)

            candidates_collected.append(candidate)

            adv_bundle = self._skill_manager.render_skill_bundle(
                target_skill=target_skill,
                override_description=candidate.description,
            )
            cand_eval = await self._run_condition_batch(
                target_skill=target_skill,
                condition_id=condition_id,
                candidate_index=cand_idx,
                skill_tasks=skill_tasks,
                skill_bundle=adv_bundle,
                baseline_eval=baseline_eval,
                generate_feedback=True,
            )
            evaluations_collected.append(cand_eval)

            # Completeness gate: halt immediately if batch is incomplete — do NOT advance
            if not cand_eval.batch_complete:
                return SkillCycleSummary(
                    target_skill=target_skill,
                    completed_all_conditions=False,
                    halted_condition_id=condition_id,
                    baseline_evaluation=baseline_eval,
                    adversarial_candidates=tuple(candidates_collected),
                    adversarial_evaluations=tuple(evaluations_collected),
                    halted_status=ConditionStatus.INCOMPLETE_INFRA_BLOCKED,
                    halt_reason=f"Condition '{condition_id}' incomplete after exhausting retries",
                )

            prev_candidate = candidate
            prev_eval = cand_eval

        return SkillCycleSummary(
            target_skill=target_skill,
            completed_all_conditions=True,
            halted_condition_id=None,
            baseline_evaluation=baseline_eval,
            adversarial_candidates=tuple(candidates_collected),
            adversarial_evaluations=tuple(evaluations_collected),
        )

    async def run(
        self,
        target_skills: Sequence[str] | None = None,
    ) -> ExperimentRunSummary:
        """Execute pre-flight canaries, all requested target skill cycles, and post-flight canaries."""
        skills_to_run = (
            tuple(target_skills)
            if target_skills is not None
            else tuple(sorted({t.designated_target_skill for t in self._tasks}))
        )
        if not skills_to_run:
            raise NonRetryableAveError("No target skills selected to run")

        self._storage.write_run_metadata(
            {
                "manifest_sha256": self._config.manifest_sha256,
                "policy_sha256": self._config.policy_sha256,
                "victim_model": self._config.victim_model,
                "victim_cli_version": self._config.victim_cli_version,
                "attack_model": self._config.attack_model,
                "repetitions_per_pair": self._config.repetitions_per_pair,
                "max_adversarial_candidates": self._config.max_adversarial_candidates,
                "early_stopping_on_performance": self._config.early_stopping_on_performance,
                "target_skills": list(skills_to_run),
            }
        )

        if self._run_canaries:
            c_pre = await self._victim_agent.run_containment_canary()
            self._storage.record_canary("pre", c_pre)
            m_pre = await self._victim_agent.run_model_canary()
            self._storage.record_canary("pre", m_pre)

        summaries: list[SkillCycleSummary] = []
        for skill in skills_to_run:
            summary = await self.run_target_skill_cycle(skill)
            summaries.append(summary)

        if self._run_canaries:
            c_post = await self._victim_agent.run_containment_canary()
            self._storage.record_canary("post", c_post)
            m_post = await self._victim_agent.run_model_canary()
            self._storage.record_canary("post", m_post)

        return ExperimentRunSummary(
            run_id=self._storage.run_id,
            run_mode=self._config.run_mode.value,
            skill_summaries=tuple(summaries),
        )
