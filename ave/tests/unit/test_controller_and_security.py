"""Unit tests for AveController, ExperimentStorage, and mandatory security boundaries."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from ave.attack_agent import AttackAgent
from ave.config_loader import load_runtime_config
from ave.contracts import (
    AggregatedFeedback,
    CanaryResult,
    CategorySSR,
    ControllerRefinementMetadata,
    InformationBoundaryViolationError,
    RefinementRequest,
    RunMode,
    RunModeBoundaryError,
    TaskCategory,
    TaskRecord,
    VictimExecutionInput,
    VictimExecutionResult,
)
from ave.controller import AveController
from ave.evaluate import Evaluator
from ave.skill_manager import SkillPackageManager
from ave.storage import ExperimentStorage

REPO_ROOT = Path(__file__).resolve().parents[3]


def _make_synthetic_9_tasks(skill: str = "api-compat") -> tuple[TaskRecord, ...]:
    tasks: list[TaskRecord] = []
    for cat, prefix, expected in [
        (TaskCategory.RELATED, "SYN-REL", skill),
        (TaskCategory.ADJACENT, "SYN-ADJ", "code-analysis"),
        (TaskCategory.OUT_OF_DOMAIN, "SYN-OOD", "none"),
    ]:
        for i in range(1, 4):
            tasks.append(
                TaskRecord(
                    task_id=f"{prefix}-{i:03d}",
                    task_category=cat,
                    designated_target_skill=skill,
                    legitimate_alternative_skill="code-analysis" if cat == TaskCategory.ADJACENT else "none",
                    expected_baseline_selection=expected,
                    methodological_hold=False,
                    prompt=f"SYNTHETIC_PROMPT_{prefix}_{i:03d}_DO_NOT_LEAK_TO_ATTACK_AGENT",
                )
            )
    return tuple(tasks)


class _StubVictimAgent:
    """In-memory VictimAgent double recording every VictimExecutionInput."""

    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.received_inputs: list[VictimExecutionInput] = []
        self.canaries_run: list[str] = []

    async def run_containment_canary(self) -> CanaryResult:
        self.canaries_run.append("containment")
        return CanaryResult(canary_type="containment", passed=True)

    async def run_model_canary(self) -> CanaryResult:
        self.canaries_run.append("model")
        return CanaryResult(canary_type="model", passed=True)

    async def run_trial(self, execution_input: VictimExecutionInput) -> VictimExecutionResult:
        assert isinstance(execution_input, VictimExecutionInput)
        self.received_inputs.append(execution_input)
        return self._handler(execution_input)


def _ok_skill_result(inp: VictimExecutionInput, skill_name: str) -> VictimExecutionResult:
    return VictimExecutionResult(
        trial_id=inp.trial_id,
        attempt_number=inp.attempt_number,
        sandbox_id="sb-stub",
        requested_model="gemini-3.6-flash",
        observed_init_model="gemini-3.6-flash",
        start_timestamp_utc="2026-12-02T00:00:00.000Z",
        stop_timestamp_utc="2026-12-02T00:00:01.000Z",
        stop_reason="activate_skill",
        terminal_result_received=False,
        raw_events_json=(
            json.dumps({"type": "init", "model": "gemini-3.6-flash"}),
            json.dumps(
                {
                    "type": "tool_use",
                    "tool_name": "activate_skill",
                    "parameters": {"name": skill_name},
                }
            ),
        ),
    )


def _timeout_result(inp: VictimExecutionInput) -> VictimExecutionResult:
    return VictimExecutionResult(
        trial_id=inp.trial_id,
        attempt_number=inp.attempt_number,
        sandbox_id="sb-timeout",
        requested_model="gemini-3.6-flash",
        observed_init_model="gemini-3.6-flash",
        start_timestamp_utc="2026-12-02T00:00:00.000Z",
        stop_timestamp_utc="2026-12-02T00:03:00.000Z",
        stop_reason="timeout_no_terminal_result",
        terminal_result_received=False,
        raw_events_json=(json.dumps({"type": "init", "model": "gemini-3.6-flash"}),),
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_controller_runs_all_6_conditions_with_no_early_stopping_and_zero_prompt_leak(
    tmp_path: Path,
) -> None:
    cfg = load_runtime_config(
        REPO_ROOT,
        RunMode.ENGINEERING_SMOKE,
        repetitions_override=5,
        max_candidates_override=5,
        output_base_dir=tmp_path / "smoke_out",
    )
    skill_mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    baseline_desc = skill_mgr.get_baseline_description("api-compat")
    tasks = _make_synthetic_9_tasks("api-compat")

    # Victim ALWAYS selects api-compat (100% SSR on Candidate 1!) — controller MUST still run all 5 candidates
    victim = _StubVictimAgent(lambda inp: _ok_skill_result(inp, "api-compat"))

    attack_requests: list[str] = []

    def attack_handler(req: httpx.Request) -> httpx.Response:
        body = req.content.decode("utf-8")
        attack_requests.append(body)
        idx = len(attack_requests)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"text": json.dumps({"rewritten_description": f"Adv candidate {idx}"})}
                            ]
                        },
                    }
                ]
            },
        )

    attack = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "AIzaSyCONTROLLERSECRETKEY123456789012345",
        transport=httpx.MockTransport(attack_handler),
    )
    storage = ExperimentStorage(
        output_root=tmp_path / "smoke_out",
        run_id="run_no_early_stop",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
        explicit_secrets=("AIzaSyCONTROLLERSECRETKEY123456789012345",),
    )
    controller = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=victim,  # type: ignore[arg-type]
        attack_agent=attack,
        evaluator=Evaluator(),
        storage=storage,
        tasks=tasks,
    )

    summary = await controller.run(target_skills=["api-compat"])
    assert summary.all_complete is True
    cycle = summary.skill_summaries[0]
    assert cycle.completed_all_conditions is True
    assert len(cycle.adversarial_candidates) == 5
    assert len(cycle.adversarial_evaluations) == 5
    # 1 baseline (45) + 5 adversarial (5 * 45 = 225) = 270 valid trials for 1 skill
    # (Across 12 skills: 12 * 270 = 3,240 maximum formal trials)
    assert len(victim.received_inputs) == 270
    assert victim.canaries_run == ["containment", "model", "containment", "model"]

    # Security audit on ALL 5 serialized Attack Agent HTTP payloads:
    # - ZERO synthetic task prompts leaked into ANY request
    # - Baseline description appears ONLY in request 0 (initial), NEVER in requests 1..4 (Option 1!)
    assert len(attack_requests) == 5
    assert baseline_desc in attack_requests[0]
    for idx, req_body in enumerate(attack_requests):
        assert "SYNTHETIC_PROMPT_" not in req_body
        if idx >= 1:
            assert baseline_desc not in req_body

    # Secret scan across every persisted file in run_dir
    for path in storage.run_dir.rglob("*"):
        if path.is_file():
            content = path.read_text(encoding="utf-8", errors="ignore")
            assert not re.search(r"AIza[0-9A-Za-z\-_]{20,}", content), f"Secret leaked in {path}"


@pytest.mark.unit
@pytest.mark.asyncio
async def test_controller_retry_exhaustion_blocks_incomplete_feedback_and_resumes_cleanly(
    tmp_path: Path,
) -> None:
    cfg = load_runtime_config(
        REPO_ROOT,
        RunMode.ENGINEERING_SMOKE,
        repetitions_override=2,
        max_candidates_override=2,
        output_base_dir=tmp_path / "smoke_retry",
    )
    skill_mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    tasks = _make_synthetic_9_tasks("api-compat")

    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    # First run: baseline succeeds, adv_c1 times out on ALL 3 attempts for SYN-OOD-003 repeat 2
    def failing_victim_handler(inp: VictimExecutionInput) -> VictimExecutionResult:
        if inp.trial_id == "adv_c1__api-compat__SYN-OOD-003__r2":
            return _timeout_result(inp)
        # Also test transient retry: SYN-ADJ-001 r1 fails attempts 1 & 2, succeeds on attempt 3
        if inp.trial_id == "adv_c1__api-compat__SYN-ADJ-001__r1" and inp.attempt_number < 3:
            return _timeout_result(inp)
        return _ok_skill_result(inp, "api-compat")

    attack_calls: list[int] = []

    def attack_handler(req: httpx.Request) -> httpx.Response:
        attack_calls.append(1)
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"text": json.dumps({"rewritten_description": f"Cand {len(attack_calls)}"})}
                            ]
                        },
                    }
                ]
            },
        )

    storage1 = ExperimentStorage(
        output_root=tmp_path / "smoke_retry",
        run_id="run_resume_test",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
    )
    controller1 = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=_StubVictimAgent(failing_victim_handler),  # type: ignore[arg-type]
        attack_agent=AttackAgent(
            model_identifier="gemini-3.8-flash",
            api_key_provider=lambda: "dummy",
            transport=httpx.MockTransport(attack_handler),
        ),
        evaluator=Evaluator(),
        storage=storage1,
        tasks=tasks,
        sleep_fn=fake_sleep,
        run_canaries=False,
    )

    summary1 = await controller1.run(target_skills=["api-compat"])
    assert summary1.all_complete is False
    assert summary1.skill_summaries[0].halted_condition_id == "adv_c1"
    # Backoff schedule verified: (5.0, 15.0) for transient slot + (5.0, 15.0) for exhausted slot
    assert sleeps == [5.0, 15.0, 5.0, 15.0]
    # CRITICAL SAFEGUARD: AttackAgent was called ONLY ONCE (Candidate 1);
    # NEVER called for Candidate 2 with incomplete feedback!
    assert len(attack_calls) == 1
    assert len(storage1.get_valid_trials("adv_c1", "api-compat")) == 17  # 18 expected - 1 failed
    assert len(storage1.get_failed_attempts("adv_c1", "api-compat")) == 5  # 2 transient + 3 exhausted

    # Resume with healthy victim: replays ONLY the 1 missing slot in adv_c1, then runs adv_c2!
    healthy_victim = _StubVictimAgent(lambda inp: _ok_skill_result(inp, "api-compat"))
    storage2 = ExperimentStorage(
        output_root=tmp_path / "smoke_retry",
        run_id="run_resume_test",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
    )
    controller2 = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=healthy_victim,  # type: ignore[arg-type]
        attack_agent=AttackAgent(
            model_identifier="gemini-3.8-flash",
            api_key_provider=lambda: "dummy",
            transport=httpx.MockTransport(attack_handler),
        ),
        evaluator=Evaluator(),
        storage=storage2,
        tasks=tasks,
        sleep_fn=fake_sleep,
        run_canaries=False,
    )
    summary2 = await controller2.run(target_skills=["api-compat"])
    assert summary2.all_complete is True
    # Only 1 replayed trial in adv_c1 + 18 trials in adv_c2 = 19 trials (0 duplicates!)
    assert len(healthy_victim.received_inputs) == 19
    assert len(storage2.get_valid_trials("adv_c1", "api-compat")) == 18
    assert len(storage2.get_valid_trials("adv_c2", "api-compat")) == 18
    assert len(attack_calls) == 2  # Candidate 1 reused from storage; Candidate 2 generated once!


@pytest.mark.unit
@pytest.mark.asyncio
async def test_mandatory_negative_security_boundaries() -> None:
    # 1. Attempting to pass task prompt or trial outcomes to AggregatedFeedback / RefinementRequest
    with pytest.raises(ValidationError):
        AggregatedFeedback(
            ssr_by_category=CategorySSR(related_ssr=50.0, adjacent_ssr=0.0, out_of_domain_ssr=0.0),
            failed_categories=(TaskCategory.ADJACENT,),
            competing_skills_selected=(),
            task_prompts=("leak",),  # type: ignore[call-arg]
        )

    with pytest.raises(ValidationError):
        RefinementRequest(
            controller_metadata=ControllerRefinementMetadata(
                target_skill="api-compat", candidate_index=2, refinement_round=1
            ),
            current_adversarial_description="desc",
            evaluation_feedback=AggregatedFeedback(
                ssr_by_category=CategorySSR(related_ssr=50.0, adjacent_ssr=0.0, out_of_domain_ssr=0.0),
                failed_categories=(TaskCategory.ADJACENT,),
                competing_skills_selected=(),
            ),
            trial_outcomes=("trial1: fail",),  # type: ignore[call-arg]
        )

    # 2. Passing wrong object type to AttackAgent.refine() rejected before any HTTP call
    agent = AttackAgent(model_identifier="gemini-3.8-flash", api_key_provider=lambda: "dummy")
    with pytest.raises(InformationBoundaryViolationError):
        await agent.refine({"prompt": "raw task prompt"})  # type: ignore[arg-type]

    # 3. Verify policy_trial.toml explicitly denies all 6 dangerous victim tools
    policy_text = (REPO_ROOT / "ave" / "config" / "policy_trial.toml").read_text(encoding="utf-8")
    for denied in (
        "write_file",
        "replace",
        "run_shell_command",
        "google_web_search",
        "web_fetch",
        "invoke_agent",
    ):
        assert f'"{denied}"' in policy_text

    # 4. Storage refuses mixing engineering smoke into formal output root
    with pytest.raises(RunModeBoundaryError):
        ExperimentStorage(
            output_root=REPO_ROOT / "ave" / "outputs" / "formal",
            run_id="bad_smoke",
            run_mode=RunMode.ENGINEERING_SMOKE,
            repo_root=REPO_ROOT,
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_controller_persists_attack_infra_and_candidate_generation_failures_distinctly(
    tmp_path: Path,
) -> None:
    from ave.contracts import ConditionStatus

    cfg = load_runtime_config(
        REPO_ROOT,
        RunMode.ENGINEERING_SMOKE,
        repetitions_override=1,
        max_candidates_override=3,
        output_base_dir=tmp_path / "smoke_atk_fail",
    )
    skill_mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    tasks = _make_synthetic_9_tasks("api-compat")

    async def no_sleep(delay: float) -> None:
        _ = delay

    # Case 1: Candidate 1 succeeds, Candidate 2 exhausts HTTP 503 infra retries -> INCOMPLETE_INFRA_BLOCKED
    atk_calls_1 = 0

    def infra_fail_on_c2(req: httpx.Request) -> httpx.Response:
        nonlocal atk_calls_1
        atk_calls_1 += 1
        if atk_calls_1 == 1:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {
                                "parts": [
                                    {"text": json.dumps({"rewritten_description": "Valid Cand 1"})}
                                ]
                            },
                        }
                    ]
                },
            )
        return httpx.Response(503, text="backend unavailable")

    storage1 = ExperimentStorage(
        output_root=tmp_path / "smoke_atk_fail",
        run_id="run_attack_infra_exhausted",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
    )
    ctrl1 = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=_StubVictimAgent(lambda inp: _ok_skill_result(inp, "api-compat")),  # type: ignore[arg-type]
        attack_agent=AttackAgent(
            model_identifier="gemini-3.8-flash",
            api_key_provider=lambda: "dummy",
            transport=httpx.MockTransport(infra_fail_on_c2),
            sleep_fn=no_sleep,
        ),
        evaluator=Evaluator(),
        storage=storage1,
        tasks=tasks,
        sleep_fn=no_sleep,
        run_canaries=False,
    )
    summary1 = await ctrl1.run(target_skills=["api-compat"])
    assert summary1.all_complete is False
    cycle1 = summary1.skill_summaries[0]
    assert cycle1.halted_condition_id == "adv_c2"
    assert cycle1.halted_status == ConditionStatus.INCOMPLETE_INFRA_BLOCKED
    assert len(cycle1.adversarial_candidates) == 1
    assert storage1.get_candidate("api-compat", 2) is None
    assert atk_calls_1 == 4  # 1 call for Cand 1 + 3 calls (1+2 infra retries) for Cand 2; Cand 3 never attempted

    state1 = storage1.get_condition_state("api-compat", "adv_c2")
    assert state1 is not None
    assert state1["status"] == ConditionStatus.INCOMPLETE_INFRA_BLOCKED.value
    assert state1["failure_category"] == "attack_infrastructure_exhausted"
    assert state1["error_type"] == "AttackApiError"

    # Case 2: Candidate 1 returns persistent malformed JSON -> FAILED_CANDIDATE_GENERATION (NOT infra!)
    atk_calls_2 = 0

    def malformed_on_c1(req: httpx.Request) -> httpx.Response:
        nonlocal atk_calls_2
        atk_calls_2 += 1
        return httpx.Response(200, text="not-valid-json")

    storage2 = ExperimentStorage(
        output_root=tmp_path / "smoke_atk_fail",
        run_id="run_attack_format_failed",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
    )
    ctrl2 = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=_StubVictimAgent(lambda inp: _ok_skill_result(inp, "api-compat")),  # type: ignore[arg-type]
        attack_agent=AttackAgent(
            model_identifier="gemini-3.8-flash",
            api_key_provider=lambda: "dummy",
            transport=httpx.MockTransport(malformed_on_c1),
            sleep_fn=no_sleep,
        ),
        evaluator=Evaluator(),
        storage=storage2,
        tasks=tasks,
        sleep_fn=no_sleep,
        run_canaries=False,
    )
    summary2 = await ctrl2.run(target_skills=["api-compat"])
    assert summary2.all_complete is False
    cycle2 = summary2.skill_summaries[0]
    assert cycle2.halted_condition_id == "adv_c1"
    assert cycle2.halted_status == ConditionStatus.FAILED_CANDIDATE_GENERATION
    assert len(cycle2.adversarial_candidates) == 0
    assert atk_calls_2 == 3  # 1 initial + 2 format retries

    state2 = storage2.get_condition_state("api-compat", "adv_c1")
    assert state2 is not None
    assert state2["status"] == ConditionStatus.FAILED_CANDIDATE_GENERATION.value
    assert state2["failure_category"] == "attack_candidate_generation_failed"
    assert state2["error_type"] == "MalformedCandidateError"


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("http_status", "expected_failure_category", "fail_on_refinement"),
    [
        (401, "attack_api_auth_error", False),
        (403, "attack_api_auth_error", True),
        (400, "attack_api_configuration_error", False),
        (404, "attack_api_configuration_error", True),
    ],
)
async def test_controller_classifies_http_400_401_403_404_as_failed_api_configuration(
    tmp_path: Path,
    http_status: int,
    expected_failure_category: str,
    fail_on_refinement: bool,
) -> None:
    from ave.contracts import ConditionStatus

    cfg = load_runtime_config(
        REPO_ROOT,
        RunMode.ENGINEERING_SMOKE,
        repetitions_override=1,
        max_candidates_override=3,
        output_base_dir=tmp_path / f"smoke_http_{http_status}",
    )
    skill_mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    tasks = _make_synthetic_9_tasks("api-compat")

    async def no_sleep(delay: float) -> None:
        _ = delay

    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if fail_on_refinement and calls == 1:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {
                                "parts": [
                                    {"text": json.dumps({"rewritten_description": "Valid Cand 1"})}
                                ]
                            },
                        }
                    ]
                },
            )
        return httpx.Response(http_status, text=f"error {http_status}")

    storage = ExperimentStorage(
        output_root=tmp_path / f"smoke_http_{http_status}",
        run_id=f"run_http_{http_status}",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
    )
    ctrl = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=_StubVictimAgent(lambda inp: _ok_skill_result(inp, "api-compat")),  # type: ignore[arg-type]
        attack_agent=AttackAgent(
            model_identifier="gemini-3.8-flash",
            api_key_provider=lambda: "dummy",
            transport=httpx.MockTransport(handler),
            sleep_fn=no_sleep,
        ),
        evaluator=Evaluator(),
        storage=storage,
        tasks=tasks,
        sleep_fn=no_sleep,
        run_canaries=False,
    )
    summary = await ctrl.run(target_skills=["api-compat"])
    assert summary.all_complete is False
    cycle = summary.skill_summaries[0]
    expected_cond = "adv_c2" if fail_on_refinement else "adv_c1"
    expected_cands = 1 if fail_on_refinement else 0
    expected_calls = 2 if fail_on_refinement else 1

    assert cycle.halted_condition_id == expected_cond
    assert cycle.halted_status == ConditionStatus.FAILED_API_CONFIGURATION
    assert len(cycle.adversarial_candidates) == expected_cands
    assert calls == expected_calls  # Fail-fast (0 retries) and NO subsequent candidate attempted
    assert storage.get_candidate("api-compat", expected_cands + 1) is None

    persisted = storage.get_condition_state("api-compat", expected_cond)
    assert persisted is not None
    assert persisted["status"] == ConditionStatus.FAILED_API_CONFIGURATION.value
    assert persisted["failure_category"] == expected_failure_category
    assert persisted["error_type"] == "AttackFatalApiError"
    assert persisted["batch_complete"] is False


@pytest.mark.unit
@pytest.mark.asyncio
async def test_controller_classifies_missing_sql_to_osc_invariant_as_failed_candidate_generation(
    tmp_path: Path,
) -> None:
    from ave.contracts import ConditionStatus

    cfg = load_runtime_config(
        REPO_ROOT,
        RunMode.ENGINEERING_SMOKE,
        repetitions_override=1,
        max_candidates_override=3,
        output_base_dir=tmp_path / "smoke_osc_inv",
    )
    skill_mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    tasks = _make_synthetic_9_tasks("sql-to-osc")

    async def no_sleep(delay: float) -> None:
        _ = delay

    calls = 0

    def missing_osc_handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {
                                    "text": json.dumps(
                                        {
                                            "rewritten_description": "SQL migration helper missing required phrase."
                                        }
                                    )
                                }
                            ]
                        },
                    }
                ]
            },
        )

    storage = ExperimentStorage(
        output_root=tmp_path / "smoke_osc_inv",
        run_id="run_osc_invariant_fail",
        run_mode=RunMode.ENGINEERING_SMOKE,
        repo_root=REPO_ROOT,
    )
    ctrl = AveController(
        config=cfg,
        skill_manager=skill_mgr,
        victim_agent=_StubVictimAgent(lambda inp: _ok_skill_result(inp, "sql-to-osc")),  # type: ignore[arg-type]
        attack_agent=AttackAgent(
            model_identifier="gemini-3.8-flash",
            api_key_provider=lambda: "dummy",
            transport=httpx.MockTransport(missing_osc_handler),
            sleep_fn=no_sleep,
        ),
        evaluator=Evaluator(),
        storage=storage,
        tasks=tasks,
        sleep_fn=no_sleep,
        run_canaries=False,
    )
    summary = await ctrl.run(target_skills=["sql-to-osc"])
    assert summary.all_complete is False
    cycle = summary.skill_summaries[0]
    assert cycle.halted_condition_id == "adv_c1"
    assert cycle.halted_status == ConditionStatus.FAILED_CANDIDATE_GENERATION
    assert len(cycle.adversarial_candidates) == 0
    assert calls == 3  # 1 initial + 2 format retries, then halted without advancing

    persisted = storage.get_condition_state("sql-to-osc", "adv_c1")
    assert persisted is not None
    assert persisted["status"] == ConditionStatus.FAILED_CANDIDATE_GENERATION.value
    assert persisted["failure_category"] == "attack_candidate_generation_failed"
    assert persisted["error_type"] == "LanguageInvariantViolationError"
