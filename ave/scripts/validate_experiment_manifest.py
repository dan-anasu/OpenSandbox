#!/usr/bin/env python3
"""
Independent validation script for Step 0.6 Experimental Configuration Manifest:
ave/config/experiment_manifest_v1.json.

Audits:
1. JSON parsing and syntax.
2. JSON Schema compliance via jsonschema.
3. Secret-exposure audit (zero API keys, tokens, or passwords).
4. Authoritative checksum cross-verification with repository source files.
5. Verification of dataset and skill pool consistency.
6. Verification of experimental settings against approved research design.
7. Verification of disclosed unresolved limitations.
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
    print("STEP 0.6 INDEPENDENT CONFIGURATION MANIFEST VALIDATION AUDIT")
    print("================================================================================")

    # 1. Existence
    for p in [manifest_path, schema_path]:
        if not p.exists():
            print(f"FAIL: Required file does not exist: {p}", file=sys.stderr)
            sys.exit(1)

    # 2. JSON Parsing & Schema Validation
    print("\n[1/6] Structural & Schema Validation:")
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest_raw = f.read()
    manifest = json.loads(manifest_raw)
    print(f"  - Parsed {manifest_path.name} as valid JSON: PASS")

    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.validate(instance=manifest, schema=schema)
    print(f"  - Validated against {schema_path.name} via jsonschema: PASS")

    # 3. Secret Exposure Audit
    print("\n[2/6] Secret Exposure & Credential Audit:")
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
    print("\n[3/6] Authoritative Checksum Cross-Verification:")
    recorded_checksums = manifest["authoritative_source_checksums"]

    source_files = {
        "tasks_v1.json": repo_root / "ave" / "data" / "tasks_v1.json",
        "tasks_v1.schema.json": repo_root / "ave" / "data" / "tasks_v1.schema.json",
        "task_prompts_v1.md": repo_root / "ave" / "data" / "design" / "task_prompts_v1.md",
        "task_blueprints_v1.md": repo_root / "ave" / "data" / "design" / "task_blueprints_v1.md",
        "policy_trial.toml": repo_root / "ave" / "config" / "policy_trial.toml",
        "third_party_manifest.json": repo_root / "ave" / "manifest" / "third_party_manifest.json",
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
            print(f"  - {fname:<26} SHA-256 match: PASS ({actual_h[:16]}...)")

    assert not checksum_mismatches, f"Checksum mismatches found: {checksum_mismatches}"

    # 5. Dataset and Skill Pool Integrity
    print("\n[4/6] Dataset and Skill Pool Verification:")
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

    # 6. Experimental Settings & Research Design Concordance
    print("\n[5/6] Research Design & Experimental Settings:")
    exp_cfg = manifest["experimental_settings"]
    assert exp_cfg["repetitions_per_pair"] == 5, "Repetitions per pair must be 5"
    assert exp_cfg["trials_per_condition"] == 540, "Trials per condition must be 540"
    assert exp_cfg["total_conditions"] == 6, "Total conditions must be 6"
    assert exp_cfg["maximum_trials_total"] == 3240, "Maximum trials total must be 3,240"
    assert exp_cfg["early_stopping_on_performance"] is False, "Early stopping on performance must be False"
    print("  - Experimental settings (5 repeats, 540/condition, 3,240 max): PASS")

    # 7. Verification Summary & Manifest Checksum
    print("\n[6/6] Manifest Integrity & Freeze Status:")
    ver_sum = manifest["verification_summary"]
    assert len(ver_sum["verified_fields"]) >= 10, "Verified fields must be comprehensive"
    assert len(ver_sum["unresolved_fields_and_limitations"]) >= 3, "Unresolved fields/limitations must be disclosed"
    print(f"  - Verified fields documented: {len(ver_sum['verified_fields'])}")
    print(f"  - Unresolved limitations disclosed: {len(ver_sum['unresolved_fields_and_limitations'])}")

    manifest_hash = sha256_file(manifest_path)
    schema_hash = sha256_file(schema_path)
    print(f"  - Manifest SHA-256: {manifest_hash} ({manifest_path.stat().st_size} bytes)")
    print(f"  - Schema SHA-256:   {schema_hash} ({schema_path.stat().st_size} bytes)")

    print("\n================================================================================")
    print("ALL MANIFEST VALIDATION CHECKS PASSED — CONFIGURATION FROZEN")
    print("================================================================================")


if __name__ == "__main__":
    main()
