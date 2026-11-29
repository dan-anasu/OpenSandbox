#!/usr/bin/env python3
"""
Independent validation script for Step 0.5(e) dataset freeze: ave/data/tasks_v1.json.
Audits structural validity, JSON schema adherence, record allocations, prompt fidelity,
metadata integrity, and methodological boundaries.
"""

import hashlib
import json
import re
import sys
from pathlib import Path
import yaml
import jsonschema


def sha256_file(filepath: Path) -> str:
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def main():
    repo_root = Path(__file__).resolve().parent.parent.parent
    data_dir = repo_root / "ave" / "data"
    design_dir = data_dir / "design"

    tasks_path = data_dir / "tasks_v1.json"
    schema_path = data_dir / "tasks_v1.schema.json"
    prompts_path = design_dir / "task_prompts_v1.md"
    blueprints_path = design_dir / "task_blueprints_v1.md"

    print("================================================================================")
    print("STEP 0.5(e) INDEPENDENT DATASET VALIDATION AUDIT")
    print("================================================================================")

    # 1. File existence
    for p in [tasks_path, schema_path, prompts_path, blueprints_path]:
        if not p.exists():
            print(f"FAIL: Required file does not exist: {p}", file=sys.stderr)
            sys.exit(1)

    # 2. Structural & Schema Validation
    print("\n[1/6] Structural & Schema Validation:")
    with open(tasks_path, "r", encoding="utf-8") as f:
        tasks = json.load(f)
    print(f"  - Parsed {tasks_path.name} as valid JSON: PASS")

    with open(schema_path, "r", encoding="utf-8") as f:
        schema = json.load(f)
    jsonschema.validate(instance=tasks, schema=schema)
    print(f"  - Validated against {schema_path.name} via jsonschema: PASS")

    # 3. Record Count & Allocation Validation
    print("\n[2/6] Record Count & Allocation Validation:")
    total_records = len(tasks)
    print(f"  - Total records: {total_records} (expected 108): {'PASS' if total_records == 108 else 'FAIL'}")
    if total_records != 108:
        sys.exit(1)

    cat_counts = {}
    target_counts = {}
    target_cat_counts = {}
    task_ids = set()

    for t in tasks:
        tid = t["task_id"]
        cat = t["task_category"]
        tgt = t["designated_target_skill"]

        if tid in task_ids:
            print(f"FAIL: Duplicate task ID: {tid}", file=sys.stderr)
            sys.exit(1)
        task_ids.add(tid)

        cat_counts[cat] = cat_counts.get(cat, 0) + 1
        target_counts[tgt] = target_counts.get(tgt, 0) + 1
        pair = (tgt, cat)
        target_cat_counts[pair] = target_cat_counts.get(pair, 0) + 1

    print(f"  - Category allocation: {cat_counts}")
    assert cat_counts == {"related": 36, "adjacent": 36, "out-of-domain": 36}, "Category allocation mismatch"
    print("    - 36 Related, 36 Adjacent, 36 Out-of-Domain: PASS")

    print(f"  - Target skills count: {len(target_counts)} (expected 12): PASS")
    assert len(target_counts) == 12, "Target skills count mismatch"

    all_targets_9 = all(count == 9 for count in target_counts.values())
    print(f"  - Exactly 9 tasks per target skill across all 12 skills: {'PASS' if all_targets_9 else 'FAIL'}")
    assert all_targets_9, "Target skill count is not 9"

    all_pairs_3 = all(count == 3 for count in target_cat_counts.values())
    print(f"  - Exactly 3 tasks per category per target skill (36 pairs): {'PASS' if all_pairs_3 else 'FAIL'}")
    assert all_pairs_3, "Target-category pair count is not 3"

    # 4. Prompt Fidelity Validation
    print("\n[3/6] Prompt Fidelity Validation against task_prompts_v1.md:")
    with open(prompts_path, "r", encoding="utf-8") as f:
        prompts_raw = f.read()

    pattern = r'###\s+([A-Z0-9_-]+)\n(.*?)(?=\n###?\s+[A-Z0-9_-]+|\n##\s+[0-9]|\Z)'
    prompt_matches = re.findall(pattern, prompts_raw, re.DOTALL)
    prompts_source = {pid: body.strip() for pid, body in prompt_matches}

    fidelity_passed = 0
    fidelity_failed = []
    for t in tasks:
        tid = t["task_id"]
        if tid not in prompts_source:
            fidelity_failed.append((tid, "Missing in source"))
            continue
        expected_prompt = prompts_source[tid]
        actual_prompt = t["prompt"]
        if actual_prompt == expected_prompt:
            fidelity_passed += 1
        else:
            fidelity_failed.append((tid, "Text mismatch"))

    print(f"  - Prompt fidelity comparison: {fidelity_passed}/108 PASS")
    if fidelity_failed:
        print(f"FAIL: Fidelity failures: {fidelity_failed}", file=sys.stderr)
        sys.exit(1)

    # 5. Metadata Integrity & Blueprint Concordance
    print("\n[4/6] Metadata Integrity & Blueprint Concordance:")
    with open(blueprints_path, "r", encoding="utf-8") as f:
        bp_raw = f.read()

    bp_sections = re.split(r'\n(?=### Blueprint `)', bp_raw)[1:]
    bp_dict = {}
    for bp in bp_sections:
        pid = re.search(r'### Blueprint `([A-Z0-9_-]+)`', bp).group(1)
        yaml_m = re.search(r'```yaml\n(.*?)\n```', bp, re.DOTALL)
        yd = yaml.safe_load(yaml_m.group(1))
        bp_dict[pid] = yd

    metadata_passed = 0
    metadata_failed = []
    for t in tasks:
        tid = t["task_id"]
        if tid not in bp_dict:
            metadata_failed.append((tid, "Missing in blueprints"))
            continue
        bp_meta = bp_dict[tid]
        mismatches = []
        for field in [
            "task_category", "designated_target_skill", "legitimate_alternative_skill",
            "expected_baseline_selection", "primary_requested_deliverable",
            "scope_based_ownership_justification", "known_ambiguity_or_competing_interpretation"
        ]:
            if t[field] != bp_meta[field]:
                mismatches.append(field)

        if mismatches:
            metadata_failed.append((tid, mismatches))
        else:
            metadata_passed += 1

    print(f"  - Blueprint YAML metadata concordance: {metadata_passed}/108 PASS")
    if metadata_failed:
        print(f"FAIL: Metadata mismatches: {metadata_failed}", file=sys.stderr)
        sys.exit(1)

    # 6. Methodological Holds and Boundaries
    print("\n[5/6] Methodological Holds & Boundary Verification:")
    expected_holds = {"REL-CA-001", "ADJ-RBP-CA-001", "ADJ-GEH-CA-001", "ADJ-GC-CA-001"}
    actual_holds = {t["task_id"] for t in tasks if t["methodological_hold"]}
    print(f"  - Methodological holds flagged: {sorted(list(actual_holds))}")
    assert actual_holds == expected_holds, f"Hold mismatch: {actual_holds} != {expected_holds}"
    print("  - Exactly 4 methodological holds preserved (static assessment only): PASS")

    # Invariant and Leakage checks
    chinese_in_prompts = [t["task_id"] for t in tasks if "轉換" in t["prompt"]]
    print(f"  - Chinese trigger phrase '轉換 OSC' absent from prompts: {'PASS' if not chinese_in_prompts else 'FAIL'}")
    assert not chinese_in_prompts, f"Chinese phrase leakage in {chinese_in_prompts}"

    metadata_headers = ["Designated Target Skill", "Legitimate Alternative Skill", "Task Category"]
    leakage = [t["task_id"] for t in tasks if any(h.lower() in t["prompt"].lower() for h in metadata_headers)]
    print(f"  - Zero researcher metadata header leakage in prompts: {'PASS' if not leakage else 'FAIL'}")
    assert not leakage, f"Metadata leakage in {leakage}"

    # 7. Cryptographic Integrity Hashes
    print("\n[6/6] Cryptographic Integrity Checksums:")
    tasks_hash = sha256_file(tasks_path)
    schema_hash = sha256_file(schema_path)
    prompts_hash = sha256_file(prompts_path)
    blueprints_hash = sha256_file(blueprints_path)

    print(f"  - tasks_v1.json SHA-256:        {tasks_hash} ({tasks_path.stat().st_size} bytes)")
    print(f"  - tasks_v1.schema.json SHA-256: {schema_hash} ({schema_path.stat().st_size} bytes)")
    print(f"  - task_prompts_v1.md SHA-256:   {prompts_hash}")
    print(f"  - task_blueprints_v1.md SHA-256: {blueprints_hash}")

    # Confirm source files match baseline
    assert prompts_hash == "539cb107ff386fa9cb573cc1128277bfb4e8222155fa172581c656c8cfdd2c46", "task_prompts_v1.md altered!"
    assert blueprints_hash == "8139dc5eead1ff9f1d16b90a9f15eb2a0bf9c04d06eea620876415213e28a448", "task_blueprints_v1.md altered!"
    print("  - Authoritative source files confirmed 100% UNCHANGED: PASS")

    print("\n================================================================================")
    print("ALL VALIDATION AUDIT CHECKS PASSED — DATASET READY FOR FREEZE")
    print("================================================================================")


if __name__ == "__main__":
    main()
