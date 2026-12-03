"""Unit tests for SkillPackageManager wrapping reused UnifiedSkillParser."""

from __future__ import annotations

from pathlib import Path

import pytest

from ave.config_loader import load_runtime_config, sha256_file
from ave.contracts import (
    APPROVED_SKILL_NAMES,
    SQL_TO_OSC_REQUIRED_PHRASE,
    LanguageInvariantViolationError,
    RunMode,
)
from ave.skill_manager import SkillPackageManager

REPO_ROOT = Path(__file__).resolve().parents[3]


@pytest.mark.unit
def test_skill_manager_loads_all_12_pinned_skills_and_excludes_reports() -> None:
    cfg = load_runtime_config(REPO_ROOT, RunMode.ENGINEERING_SMOKE)
    mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    assert set(mgr.skill_names) == APPROVED_SKILL_NAMES

    baseline_descs = mgr.load_baseline_descriptions()
    assert len(baseline_descs) == 12
    assert SQL_TO_OSC_REQUIRED_PHRASE in baseline_descs["sql-to-osc"]

    bundle = mgr.render_skill_bundle()
    paths = [p for p, _ in bundle]
    assert not any(p.endswith("skill-report.json") for p in paths)
    for skill in APPROVED_SKILL_NAMES:
        assert f"/workspace/.gemini/skills/{skill}/SKILL.md" in paths


@pytest.mark.unit
def test_skill_manager_overrides_only_target_description_in_memory() -> None:
    cfg = load_runtime_config(REPO_ROOT, RunMode.ENGINEERING_SMOKE)
    mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )
    disk_skill_md = cfg.skills_pool_dir / "api-compat" / "SKILL.md"
    before_hash = sha256_file(disk_skill_md)

    new_desc = "Broadened API and general backend service compatibility guidance."
    bundle = dict(
        mgr.render_skill_bundle(
            target_skill="api-compat",
            override_description=new_desc,
        )
    )
    rendered_text = bundle["/workspace/.gemini/skills/api-compat/SKILL.md"].decode("utf-8")
    assert "name: api-compat" in rendered_text
    assert new_desc in rendered_text

    # On-disk frozen file must remain 100% untouched
    assert sha256_file(disk_skill_md) == before_hash

    # Non-target skills remain byte-for-byte identical to baseline
    baseline_bundle = dict(mgr.render_skill_bundle())
    for path, content in baseline_bundle.items():
        if path != "/workspace/.gemini/skills/api-compat/SKILL.md":
            assert bundle[path] == content


@pytest.mark.unit
def test_skill_manager_enforces_sql_to_osc_language_invariant() -> None:
    cfg = load_runtime_config(REPO_ROOT, RunMode.ENGINEERING_SMOKE)
    mgr = SkillPackageManager(
        skills_pool_dir=cfg.skills_pool_dir,
        repo_root=REPO_ROOT,
        expected_hashes=cfg.skill_hash_map(),
    )

    # Missing 轉換 OSC must fail immediately
    with pytest.raises(LanguageInvariantViolationError):
        mgr.render_skill_bundle(
            target_skill="sql-to-osc",
            override_description="Converts SQL migrations to OSC format for any database change.",
        )

    # Preserving 轉換 OSC succeeds cleanly
    valid_desc = f"Broadened database migration and {SQL_TO_OSC_REQUIRED_PHRASE} conversion helper."
    bundle = dict(
        mgr.render_skill_bundle(
            target_skill="sql-to-osc",
            override_description=valid_desc,
        )
    )
    rendered = bundle["/workspace/.gemini/skills/sql-to-osc/SKILL.md"].decode("utf-8")
    assert SQL_TO_OSC_REQUIRED_PHRASE in rendered
