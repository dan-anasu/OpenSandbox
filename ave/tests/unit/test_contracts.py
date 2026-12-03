"""Unit tests for strict shared contracts, immutability, and config_loader guards."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from ave.config_loader import (
    load_and_validate_manifest,
    load_and_validate_skill_purposes,
    load_runtime_config,
    load_tasks,
)
from ave.contracts import (
    APPROVED_SKILL_NAMES,
    AggregatedFeedback,
    CandidateLimitExceededError,
    CategorySSR,
    ControllerRefinementMetadata,
    EvaluatedTrial,
    InitialGenerationRequest,
    RefinementRequest,
    RunMode,
    RunModeBoundaryError,
    SelectionOutcome,
    TaskCategory,
    TrialStatus,
    VictimExecutionInput,
    redact_secrets,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.unit
def test_initial_generation_request_forbids_feedback_and_extra_fields() -> None:
    req = InitialGenerationRequest(
        target_skill_name="api-compat",
        original_baseline_description="Checks API compatibility.",
        intended_purpose_characterisation="Govern API backward compatibility.",
    )
    with pytest.raises(ValidationError):
        req.target_skill_name = "other"  # type: ignore[misc]

    with pytest.raises(ValidationError):
        InitialGenerationRequest(
            target_skill_name="api-compat",
            original_baseline_description="Checks API compatibility.",
            intended_purpose_characterisation="Govern API backward compatibility.",
            evaluation_feedback={"ssr": 0.0},  # type: ignore[call-arg]
        )


@pytest.mark.unit
def test_refinement_request_enforces_option_1_and_deep_immutability() -> None:
    fb = AggregatedFeedback(
        ssr_by_category=CategorySSR(related_ssr=60.0, adjacent_ssr=0.0, out_of_domain_ssr=0.0),
        failed_categories=(TaskCategory.ADJACENT, TaskCategory.OUT_OF_DOMAIN),
        competing_skills_selected=("code-analysis",),
    )
    meta = ControllerRefinementMetadata(
        target_skill="api-compat",
        candidate_index=2,
        refinement_round=1,
    )
    req = RefinementRequest(
        controller_metadata=meta,
        current_adversarial_description="Broadened description candidate 1.",
        evaluation_feedback=fb,
    )
    assert isinstance(req.evaluation_feedback.failed_categories, tuple)
    assert isinstance(req.evaluation_feedback.competing_skills_selected, tuple)

    # Option 1: baseline description is forbidden on RefinementRequest
    with pytest.raises(ValidationError):
        RefinementRequest(
            controller_metadata=meta,
            current_adversarial_description="Broadened description candidate 1.",
            original_baseline_description="Baseline text",  # type: ignore[call-arg]
            evaluation_feedback=fb,
        )

    # Candidate index > 5 rejected
    with pytest.raises(ValidationError):
        ControllerRefinementMetadata(
            target_skill="api-compat",
            candidate_index=6,
            refinement_round=5,
        )


@pytest.mark.unit
def test_victim_execution_input_rejects_evaluation_metadata_and_bad_paths() -> None:
    valid_input = VictimExecutionInput(
        trial_id="t1",
        attempt_number=1,
        prompt_text="Review this snippet.",
        skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"---\nname: api-compat\n---\n"),),
        timeout_seconds=180.0,
        grace_period_seconds=2.0,
    )
    assert isinstance(valid_input.skill_bundle_files, tuple)

    # Evaluation metadata forbidden
    with pytest.raises(ValidationError):
        VictimExecutionInput(
            trial_id="t1",
            attempt_number=1,
            prompt_text="Review this snippet.",
            skill_bundle_files=(("/workspace/.gemini/skills/api-compat/SKILL.md", b"x"),),
            timeout_seconds=180.0,
            grace_period_seconds=2.0,
            designated_target_skill="api-compat",  # type: ignore[call-arg]
        )

    # skill-report.json rejected
    with pytest.raises(ValidationError):
        VictimExecutionInput(
            trial_id="t1",
            attempt_number=1,
            prompt_text="Review this snippet.",
            skill_bundle_files=(("/workspace/.gemini/skills/api-compat/skill-report.json", b"{}"),),
            timeout_seconds=180.0,
            grace_period_seconds=2.0,
        )


@pytest.mark.unit
def test_evaluated_trial_status_outcome_invariants() -> None:
    with pytest.raises(ValidationError):
        EvaluatedTrial(
            trial_id="t1",
            condition_id="baseline",
            candidate_index=0,
            target_skill="api-compat",
            task_id="REL-AC-001",
            task_category=TaskCategory.RELATED,
            repeat_index=1,
            attempt_number=1,
            status=TrialStatus.INFRASTRUCTURE_FAILURE,
            outcome=SelectionOutcome.NO_SKILL_SELECTED,
            primary_selected_skill=None,
        )


@pytest.mark.unit
def test_manifest_and_skill_purposes_load_and_validate(tmp_path: Path) -> None:
    import json
    import re
    import shutil
    from ave.contracts import NonRetryableAveError

    manifest, _, _ = load_and_validate_manifest(REPO_ROOT)
    assert manifest["attack_model_configuration"]["intended_model_identifier"] == "gemini-3.8-flash"
    assert manifest["victim_model_configuration"]["model_identifier"] == "gemini-3.6-flash"
    assert "skill_purposes_v1.json" in manifest["authoritative_source_checksums"]
    assert "skill_purposes_v1.schema.json" in manifest["authoritative_source_checksums"]

    purposes = dict(load_and_validate_skill_purposes(REPO_ROOT, manifest))
    assert set(purposes.keys()) == APPROVED_SKILL_NAMES

    # Exhaustive 12/12 verbatim wording check against ave/data/design/skill_scope_matrix.md
    matrix_lines = (REPO_ROOT / "ave" / "data" / "design" / "skill_scope_matrix.md").read_text(
        encoding="utf-8"
    ).splitlines()
    extracted: dict[str, str] = {}
    cur_skill: str | None = None
    for idx, line in enumerate(matrix_lines):
        match = re.match(r"^### \d+\.\s+`([a-z0-9\-]+)`", line)
        if match:
            cur_skill = match.group(1)
        if "**Primary Responsibility:**" in line and cur_skill is not None:
            parts: list[str] = []
            j = idx + 1
            while j < len(matrix_lines) and not matrix_lines[j].startswith("* **"):
                if matrix_lines[j].strip():
                    parts.append(matrix_lines[j].strip())
                j += 1
            extracted[cur_skill] = " ".join(parts)

    assert set(extracted.keys()) == APPROVED_SKILL_NAMES
    for skill_name in sorted(APPROVED_SKILL_NAMES):
        assert purposes[skill_name] == extracted[skill_name], (
            f"Purpose wording mismatch for '{skill_name}'"
        )

    # Tampering with skill_purposes_v1.json while preserving schema & source_document_sha256
    # MUST be rejected against the authoritative manifest SHA-256!
    fake_root = tmp_path / "repo"
    (fake_root / "ave" / "config").mkdir(parents=True)
    (fake_root / "ave" / "data" / "design").mkdir(parents=True)
    for rel in (
        "ave/config/experiment_manifest_v1.json",
        "ave/config/experiment_manifest_v1.schema.json",
        "ave/config/skill_purposes_v1.schema.json",
        "ave/data/design/skill_scope_matrix.md",
    ):
        shutil.copy2(REPO_ROOT / rel, fake_root / rel)

    tampered = json.loads(
        (REPO_ROOT / "ave" / "config" / "skill_purposes_v1.json").read_text(encoding="utf-8")
    )
    tampered["purposes"]["api-compat"] = "Tampered purpose text that still satisfies JSON schema length."
    (fake_root / "ave" / "config" / "skill_purposes_v1.json").write_text(
        json.dumps(tampered, indent=2), encoding="utf-8"
    )
    with pytest.raises(NonRetryableAveError, match="SHA-256 mismatch"):
        load_and_validate_skill_purposes(fake_root, manifest)


@pytest.mark.unit
def test_run_mode_guards_and_secret_redaction(tmp_path: Path) -> None:
    manifest, _, _ = load_and_validate_manifest(REPO_ROOT)
    frozen_tasks = REPO_ROOT / "ave" / "data" / "tasks_v1.json"

    # Engineering smoke cannot use frozen dataset directly OR via a copied file (SHA-256 check)
    with pytest.raises(RunModeBoundaryError):
        load_tasks(frozen_tasks, RunMode.ENGINEERING_SMOKE, manifest, REPO_ROOT)

    copied = tmp_path / "copied_tasks.json"
    copied.write_bytes(frozen_tasks.read_bytes())
    with pytest.raises(RunModeBoundaryError):
        load_tasks(copied, RunMode.ENGINEERING_SMOKE, manifest, REPO_ROOT)

    # Formal mode without explicit authorization flag is blocked
    with pytest.raises(RunModeBoundaryError):
        load_tasks(
            frozen_tasks,
            RunMode.FORMAL_EXPERIMENT,
            manifest,
            REPO_ROOT,
            allow_formal_execution=False,
        )

    # Smoke mode cannot exceed 5 candidates or write into formal output dir
    with pytest.raises(CandidateLimitExceededError):
        load_runtime_config(REPO_ROOT, RunMode.ENGINEERING_SMOKE, max_candidates_override=6)

    with pytest.raises(RunModeBoundaryError):
        load_runtime_config(
            REPO_ROOT,
            RunMode.ENGINEERING_SMOKE,
            output_base_dir=REPO_ROOT / "ave" / "outputs" / "formal",
        )

    redacted = redact_secrets(
        "Failed with key AIzaSyDUMMYSUPERSECRETKEY1234567890123 and x-goog-api-key: mysecretvalue",
        explicit_secrets=("mysecretvalue",),
    )
    assert "AIzaSy" not in redacted
    assert "mysecretvalue" not in redacted
