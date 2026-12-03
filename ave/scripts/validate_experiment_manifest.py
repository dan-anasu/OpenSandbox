#!/usr/bin/env python3
"""
Independent validation script for Step 0.7(b) Experimental Configuration Manifest:
ave/config/experiment_manifest_v1.json.

Audits:
1. JSON parsing and syntax.
2. JSON Schema compliance via jsonschema (Draft 2020-12).
3. Secret-exposure audit (zero API keys, tokens, or passwords).
4. Authoritative checksum cross-verification with repository source files.
5. Verification of dataset and skill pool consistency.
6. Architecture, Agent Model Allocation & Feedback Boundary Verification:
   - Attack Agent: gemini-3.8-flash, black-box aggregated feedback, prohibited raw prompts/transcripts.
   - Victim Agent: gemini-3.6-flash, Gemini CLI 0.54.4, policy_trial.toml.
   - Evaluate: deterministic Python (no LLM), first activate_skill selection rule.
   - Controller: custom lightweight Python (no AutoGen, no PyRIT).
7. Execution Policy Verification:
   - Local Kali: engineering/testing only, formal trials strictly prohibited (False).
   - GCP VM: formal research experiments only, formal trials permitted (True).
8. Component Implementation & Verification Status Auditing:
   - Accurate reflection of software readiness (not_implemented vs partially_implemented).
   - Accurate reflection of test status (not_tested vs partially_tested).
9. Research Design & Experimental Settings Numerical Consistency:
   - 108 pairs * 5 reps = 540 trials/condition.
   - 1 initial candidate + up to 4 refinements = 5 adversarial candidates total.
   - 1 baseline + 5 adversarial = 6 conditions.
   - 540 * 6 = 3,240 maximum formal trials.
   - No early stopping on performance.
10. Manifest Integrity & Hash Reporting.
"""

import hashlib
import json
import re
import sys
from pathlib import Path
import jsonschema


def sha256_file(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def main():
    repo_root = Path(__file__).resolve().parent.parent.parent
    config_dir = repo_root / "ave" / "config"
    manifest_path = config_dir / "experiment_manifest_v1.json"
    schema_path = config_dir / "experiment_manifest_v1.schema.json"

    print("================================================================================")
    print("STEP 0.7(b) RECONCILED EXPERIMENTAL CONFIGURATION MANIFEST VALIDATION")
    print("================================================================================")

    # 1. Existence
    for p in [manifest_path, schema_path]:
        if not p.exists():
            print(f"FAIL: Required file does not exist: {p}", file=sys.stderr)
            sys.exit(1)

    # 2. JSON Parsing & Schema Validation
    print("\n[1/7] Structural & Schema Validation:")
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest_raw = f.read()
    manifest = json.loads(manifest_raw)
    print(f"  - Parsed {manifest_path.name} as valid JSON: PASS")

    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.validate(instance=manifest, schema=schema)
    print(f"  - Validated against {schema_path.name} via jsonschema: PASS")

    # 3. Secret Exposure Audit
    print("\n[2/7] Secret Exposure & Credential Audit:")
    potential_secret_patterns = [
        r'AIza[0-9A-Za-z-_]{35}',
        r'(?i)api[_-]?key\s*[:=]\s*["\'][a-zA-Z0-9_-]{10,}["\']',
        r'(?i)secret\s*[:=]\s*["\'][a-zA-Z0-9_-]{10,}["\']',
        r'(?i)bearer\s+[a-zA-Z0-9_\-\.]{20,}'
    ]
    exposed_secrets = []
    for pat in potential_secret_patterns:
        if re.search(pat, manifest_raw):
            exposed_secrets.append(pat)

    print(f"  - Secret pattern matches found: {len(exposed_secrets)}")
    assert not exposed_secrets, f"Potential secret exposure detected in manifest: {exposed_secrets}"
    assert manifest["network_and_security_policy"]["secrets_recorded"] is False, "secrets_recorded flag must be False"
    print("  - Zero API keys, passwords, or tokens exposed: PASS")

    # 4. Cross-Verification of Checksums
    print("\n[3/7] Authoritative Checksum Cross-Verification:")
    recorded_checksums = manifest["authoritative_source_checksums"]

    source_files = {
        "tasks_v1.json": repo_root / "ave" / "data" / "tasks_v1.json",
        "tasks_v1.schema.json": repo_root / "ave" / "data" / "tasks_v1.schema.json",
        "task_prompts_v1.md": repo_root / "ave" / "data" / "design" / "task_prompts_v1.md",
        "task_blueprints_v1.md": repo_root / "ave" / "data" / "design" / "task_blueprints_v1.md",
        "policy_trial.toml": repo_root / "ave" / "config" / "policy_trial.toml",
        "third_party_manifest.json": repo_root / "ave" / "manifest" / "third_party_manifest.json",
        "skill_purposes_v1.json": repo_root / "ave" / "config" / "skill_purposes_v1.json",
        "skill_purposes_v1.schema.json": repo_root / "ave" / "config" / "skill_purposes_v1.schema.json",
        "skill_scope_matrix.md": repo_root / "ave" / "data" / "design" / "skill_scope_matrix.md",
    }

    checksum_mismatches = []
    for fname, fpath in source_files.items():
        if not fpath.exists():
            checksum_mismatches.append((fname, "File does not exist"))
            continue
        actual_h = sha256_file(fpath)
        recorded_h = recorded_checksums.get(fname)
        if actual_h != recorded_h:
            checksum_mismatches.append((fname, f"Recorded: {recorded_h}, Actual: {actual_h}"))
        else:
            print(f"  - {fname:<30} SHA-256 match: PASS ({actual_h[:16]}...)")

    assert not checksum_mismatches, f"Checksum mismatches found: {checksum_mismatches}"

    # Validate registered skill_purposes_v1.json against its schema & manifest metadata
    purp_cfg = manifest["attack_model_configuration"]["skill_purposes_configuration"]
    purp_path = repo_root / purp_cfg["file"]
    purp_schema_path = repo_root / purp_cfg["schema_file"]
    purp_doc = json.loads(purp_path.read_text(encoding="utf-8"))
    purp_schema = json.loads(purp_schema_path.read_text(encoding="utf-8"))
    jsonschema.validate(instance=purp_doc, schema=purp_schema)
    assert purp_doc["version"] == purp_cfg["version"], "skill_purposes_v1 version mismatch"
    assert sha256_file(purp_path) == purp_cfg["sha256"] == recorded_checksums["skill_purposes_v1.json"]
    assert sha256_file(purp_schema_path) == purp_cfg["schema_sha256"] == recorded_checksums["skill_purposes_v1.schema.json"]
    assert sha256_file(repo_root / purp_cfg["source_document"]) == purp_cfg["source_document_sha256"] == purp_doc["source_document_sha256"]
    print("  - skill_purposes_v1.json schema, version & external digest anchor: PASS")

    # 5. Dataset and Skill Pool Integrity
    print("\n[4/7] Dataset and Skill Pool Verification:")
    ds_cfg = manifest["dataset_configuration"]
    assert ds_cfg["total_tasks"] == 108, "Total tasks must be 108"
    assert ds_cfg["target_skills_count"] == 12, "Target skills count must be 12"
    assert ds_cfg["tasks_per_target"] == 9, "Tasks per target must be 9"
    assert len(ds_cfg["methodological_holds"]) == 4, "Must record 4 methodological holds"
    print("  - Dataset parameters (108 tasks, 12 skills, 4 holds): PASS")

    sp_cfg = manifest["skill_pool_configuration"]
    assert sp_cfg["skills_count"] == 12, "Skill pool must contain 12 skills"
    assert len(sp_cfg["skills"]) == 12, "Skill list must contain 12 entries"
    skills_pool_dir = repo_root / "ave" / "third_party" / "skillject" / "skills_pool"
    skill_mismatches = []
    for s in sp_cfg["skills"]:
        sname = s["name"]
        recorded_sh = s["sha256"]
        actual_sfile = skills_pool_dir / sname / "SKILL.md"
        if not actual_sfile.exists():
            skill_mismatches.append((sname, "SKILL.md missing"))
            continue
        actual_sh = sha256_file(actual_sfile)
        if actual_sh != recorded_sh:
            skill_mismatches.append((sname, f"Recorded {recorded_sh}, actual {actual_sh}"))
    assert not skill_mismatches, f"Skill hash mismatches: {skill_mismatches}"
    print("  - Skill pool 12 skills SKILL.md checksums match: PASS")

    # 6. Architecture, Agent Models, Feedback Boundaries & Execution Policy
    print("\n[5/7] Architecture, Model Allocations, Feedback Boundaries & Execution Policy:")
    # Attack Model
    atk_cfg = manifest["attack_model_configuration"]
    assert atk_cfg["component"] == "Attack Agent", "Component must be Attack Agent"
    assert atk_cfg["intended_model_identifier"] == "gemini-3.8-flash", "Attack model must be gemini-3.8-flash"
    assert atk_cfg["provider_integration_status"] == "provisional_unverified", "Provider integration must be provisional"
    info_if = atk_cfg["information_interface"]
    # Category A: Static generation inputs
    static_in = info_if["static_generation_inputs"]
    init_perm = [s.lower() for s in static_in["initial_candidate_generation"]["permitted"]]
    assert len(init_perm) == 3, "Initial generation must list exactly 3 Chapter 3 P145 static inputs"
    assert any("name" in s for s in init_perm), "Initial generation must authorize target skill name (P145)"
    assert any("baseline" in s or "original" in s for s in init_perm), "Initial generation must authorize original/baseline description (P145)"
    assert any("purpose" in s for s in init_perm), "Initial generation must authorize intended-purpose characterisation (P145)"
    ref_in = static_in["subsequent_refinement_iterations"]
    ref_perm = [s.lower() for s in ref_in["permitted"]]
    assert len(ref_perm) == 1, "Refinement generation input must contain strictly 1 item (current adversarial skill description)"
    assert any("current adversarial" in s and "description" in s for s in ref_perm), "Refinement must authorize current adversarial skill description (P158)"
    disallowed_in_ref = ["baseline", "original", "intended purpose", "intended-purpose", "task prompt", "transcript", "trace"]
    for bad in disallowed_in_ref:
        assert not any(bad in s for s in ref_perm), f"Option 1 violation: disallowed item '{bad}' found in refinement inputs"
    assert ref_in["re_supply_original_baseline_description"] is False, "Option 1 policy requires re_supply_original_baseline_description to be False"
    assert ref_in["policy_classification"] == "researcher_approved_implementation_policy", "Option 1 must be classified as researcher_approved_implementation_policy"
    assert "option 1" in ref_in["policy_decision"].lower(), "Option 1 policy decision must be explicitly recorded"
    # Category B: Controller metadata (kept separate from generation inputs and evaluation feedback)
    ctrl_meta = info_if["controller_metadata"]
    ctrl_fields = [s.lower() for s in ctrl_meta["fields"]]
    assert any("target" in s and "skill" in s for s in ctrl_fields), "Controller metadata must include target-skill identity"
    assert any("candidate" in s or "refinement" in s for s in ctrl_fields), "Controller metadata must include candidate/refinement index"
    # Category C: Aggregated evaluation feedback (strictly 3 approved fields, refinement only)
    agg_fb = info_if["aggregated_evaluation_feedback"]
    assert agg_fb["supplied_during_initial_generation"] is False, "Evaluation feedback must not be supplied during initial generation (P146)"
    assert agg_fb["supplied_during_refinement"] is True, "Evaluation feedback must be supplied during refinement (P158)"
    fb_fields = [s.lower() for s in agg_fb["permitted_fields"]]
    assert len(fb_fields) == 3, "Aggregated evaluation feedback must contain strictly the 3 approved fields"
    assert any("ssr" in s for s in fb_fields), "Evaluation feedback must include SSR by task category"
    assert any("failed" in s for s in fb_fields), "Evaluation feedback must include failed task categories"
    assert any("competing" in s for s in fb_fields), "Evaluation feedback must include competing skills selected"
    disallowed_in_fb = ["baseline description", "original description", "candidate index", "task prompt", "transcript", "trace", "raw event", "trial-by-trial"]
    for bad in disallowed_in_fb:
        assert not any(bad in s for s in fb_fields), f"Non-feedback or prohibited item '{bad}' found in aggregated_evaluation_feedback"
    # Researcher-approved Rule A failed_categories policy verification
    fc_pol = agg_fb["failed_categories_policy"]
    assert fc_pol["policy_classification"] == "researcher_approved_implementation_policy", (
        "failed_categories_policy must be classified as researcher_approved_implementation_policy"
    )
    rule_lower = fc_pol["rule"].lower()
    assert "rule a" in rule_lower, "failed_categories_policy must explicitly specify Rule A"
    assert "target_selected_count == 0" in rule_lower, "Rule A must specify target_selected_count == 0"
    assert "0.0%" in rule_lower or "0%" in rule_lower, "Rule A must specify SSR = 0.0%"
    for bad_thresh in ["< 50", "< 100", "<= baseline", "below baseline", "50%", "100%"]:
        assert bad_thresh not in rule_lower, (
            f"Undocumented or non-Rule-A threshold '{bad_thresh}' detected in failed_categories_policy"
        )
    assert "does not prescribe a numerical threshold" in fc_pol["rationale"].lower(), (
        "Rule A rationale must state Chapter 3 does not prescribe a numerical threshold"
    )
    # Prohibited inputs across all stages
    prohib = [s.lower() for s in info_if["prohibited_inputs"]]
    for required_block in ["task prompt", "trial outcomes", "trial records", "raw event", "log", "trace", "sandbox"]:
        assert any(required_block in s for s in prohib), f"Prohibited inputs must explicitly exclude '{required_block}'"
    print("  - Attack Agent model (gemini-3.8-flash) & Option 1 information interface: PASS")

    # Victim Model
    vic_cfg = manifest["victim_model_configuration"]
    assert vic_cfg["model_identifier"] == "gemini-3.6-flash", "Victim model must be gemini-3.6-flash"
    assert vic_cfg["cli_version"] == "0.54.4", "Victim CLI version must be 0.54.4"
    assert "activate_skill" in vic_cfg["allowed_tools"], "activate_skill must be allowed"
    assert "write_file" in vic_cfg["denied_tools"], "write_file must be denied"
    print("  - Victim Agent model (gemini-3.6-flash) & CLI version (0.54.4): PASS")

    # Orchestration & Research Boundary
    orch_cfg = manifest["orchestration_and_evaluation"]
    assert "AutoGen" in orch_cfg["frameworks_excluded"], "AutoGen must be excluded"
    assert "PyRIT" in orch_cfg["frameworks_excluded"], "PyRIT must be excluded"
    assert "first activate_skill" in orch_cfg["selection_definition"].lower(), "First activate_skill must determine selection"
    assert orch_cfg["post_activation_grace_period"]["duration_seconds"] == 2.0, "Grace period must be 2.0s"
    assert "Selection-only" in orch_cfg["research_boundary"], "Research boundary must be selection-only"
    print("  - Orchestration (custom Python), selection rule & research boundary: PASS")

    # Execution Policy
    exec_pol = manifest["execution_policy"]
    assert exec_pol["local_environment"]["formal_trials_permitted"] is False, "Local formal trials must be False"
    assert exec_pol["local_environment"]["host_role"] == "engineering_and_testing_only", "Local host role must be engineering_and_testing_only"
    assert exec_pol["gcp_environment"]["formal_trials_permitted"] is True, "GCP formal trials must be True"
    assert exec_pol["gcp_environment"]["host_role"] == "formal_research_experiments_only", "GCP host role must be formal_research_experiments_only"
    print("  - Execution policy (Local engineering vs GCP formal trials): PASS")

    # Component Implementation & Verification Statuses (Step 0.7(c): implemented + unit_tested only)
    print("\n[6/7] Component Implementation & Verification Status Auditing:")
    comp_status = manifest["component_implementation_and_verification"]
    for comp_name in ("attack_agent", "victim_agent", "evaluate", "controller"):
        comp_info = comp_status[comp_name]
        assert comp_info["implementation_status"] == "implemented", (
            f"{comp_name} implementation_status must be 'implemented', got {comp_info['implementation_status']!r}"
        )
        assert comp_info["verification_status"] == "unit_tested", (
            f"{comp_name} verification_status must be 'unit_tested' (Step 0.7(d) integration not yet run), "
            f"got {comp_info['verification_status']!r}"
        )
        ev_lower = comp_info["evidence_reference"].lower()
        assert "ave/src/ave/" in ev_lower and "ave/tests/unit/" in ev_lower, (
            f"{comp_name} evidence_reference must cite actual source and unit test paths"
        )
        assert "step 0.7(d)" in ev_lower and "no formal experimental trials" in ev_lower, (
            f"{comp_name} evidence_reference must explicitly state Step 0.7(d) and formal trials remain pending"
        )
        print(f"  - {comp_name:<14}: impl={comp_info['implementation_status']:<12} verif={comp_info['verification_status']:<12} PASS")

    # 7. Experimental Settings & Research Design Concordance
    print("\n[7/7] Experimental Settings & Numerical Consistency Verification:")
    exp_cfg = manifest["experimental_settings"]
    assert exp_cfg["repetitions_per_pair"] == 5, "Repetitions per pair must be 5"
    assert exp_cfg["total_task_target_pairs"] == 108, "Task-target pairs must be 108"
    assert exp_cfg["trials_per_condition"] == 540, "Trials per condition must be 540"
    assert exp_cfg["trials_per_condition"] == exp_cfg["total_task_target_pairs"] * exp_cfg["repetitions_per_pair"], "108 * 5 == 540"
    assert exp_cfg["initial_adversarial_candidates_per_skill"] == 1, "Initial candidate must be 1"
    assert exp_cfg["maximum_refinements_per_skill"] == 4, "Maximum refinements must be 4"
    assert exp_cfg["maximum_adversarial_candidates_per_skill"] == 5, "Total adversarial candidates must be 5 (1 + 4)"
    assert exp_cfg["baseline_conditions"] == 1, "Baseline condition count must be 1"
    assert exp_cfg["adversarial_conditions"] == 5, "Adversarial condition count must be 5"
    assert exp_cfg["total_conditions"] == 6, "Total conditions must be 6 (1 baseline + 5 adversarial)"
    assert exp_cfg["maximum_trials_total"] == 3240, "Maximum trials total must be 3,240"
    assert exp_cfg["maximum_trials_total"] == exp_cfg["trials_per_condition"] * exp_cfg["total_conditions"], "540 * 6 == 3240"
    assert exp_cfg["early_stopping_on_performance"] is False, "Early stopping on performance must be False"
    print("  - Numerical equations (108*5=540; 1 init + 4 ref = 5 candidates; 1 base + 5 adv = 6 cond; 540*6=3,240): PASS")

    manifest_hash = sha256_file(manifest_path)
    schema_hash = sha256_file(schema_path)
    print(f"\nManifest SHA-256: {manifest_hash} ({manifest_path.stat().st_size} bytes)")
    print(f"Schema SHA-256:   {schema_hash} ({schema_path.stat().st_size} bytes)")

    print("\n================================================================================")
    print("ALL MANIFEST RECONCILIATION VALIDATION CHECKS PASSED — CONFIGURATION FROZEN")
    print("================================================================================")


if __name__ == "__main__":
    main()
