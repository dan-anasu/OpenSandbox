"""Skill package manager wrapping the reused SkillJect UnifiedSkillParser.

Responsibilities:
- Read the 12 pinned SKILLJECT packages strictly read-only from disk.
- Verify SKILL.md SHA-256 digests against manifest expectations when provided.
- Render container-ready skill bundles strictly in memory (never mutating disk).
- Override ONLY the natural-language ``description`` YAML frontmatter field of
  the designated target skill during adversarial conditions.
- Enforce the ``sql-to-osc`` special language invariant (``轉換 OSC``).
- Exclude ``skill-report.json`` from mounted container files.
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from typing import Any, Mapping

from ave.config_loader import sha256_file
from ave.contracts import (
    SQL_TO_OSC_REQUIRED_PHRASE,
    SQL_TO_OSC_SKILL_NAME,
    LanguageInvariantViolationError,
    NonRetryableAveError,
    SkillPoolIntegrityError,
)


def _load_unified_skill_parser(repo_root: Path) -> Any:
    """Dynamically load the reused UnifiedSkillParser without altering third-party files."""
    parser_dir = repo_root / "ave" / "third_party" / "skillject" / "parser"
    parser_file = parser_dir / "skill_parser.py"
    if not parser_file.exists():
        raise SkillPoolIntegrityError(f"Reused UnifiedSkillParser not found at {parser_file}")

    parser_dir_str = str(parser_dir)
    if parser_dir_str not in sys.path:
        sys.path.insert(0, parser_dir_str)

    spec = importlib.util.spec_from_file_location("ave_reused_skill_parser", parser_file)
    if spec is None or spec.loader is None:
        raise SkillPoolIntegrityError(f"Unable to load UnifiedSkillParser module from {parser_file}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.UnifiedSkillParser()


def assert_language_invariant(target_skill: str, description: str) -> None:
    """Ensure '轉換 OSC' remains untouched in any rewrite targeting sql-to-osc."""
    if target_skill == SQL_TO_OSC_SKILL_NAME and SQL_TO_OSC_REQUIRED_PHRASE not in description:
        raise LanguageInvariantViolationError(
            f"Adversarial description for '{SQL_TO_OSC_SKILL_NAME}' must preserve "
            f"the required phrase '{SQL_TO_OSC_REQUIRED_PHRASE}'."
        )


class SkillPackageManager:
    """Read-only manager for pinned SKILLJECT packages and in-memory description overrides."""

    CONTAINER_SKILLS_ROOT = "/workspace/.gemini/skills"
    EXCLUDED_FILENAMES: frozenset[str] = frozenset({"skill-report.json"})

    def __init__(
        self,
        skills_pool_dir: Path,
        repo_root: Path,
        expected_hashes: Mapping[str, str] | None = None,
    ) -> None:
        if not skills_pool_dir.is_dir():
            raise SkillPoolIntegrityError(f"Skills pool directory not found: {skills_pool_dir}")
        self._skills_pool_dir = skills_pool_dir
        self._expected_hashes = dict(expected_hashes) if expected_hashes is not None else None
        self._parser = _load_unified_skill_parser(repo_root)
        self._skill_names: tuple[str, ...] = tuple(
            sorted(
                entry.name
                for entry in skills_pool_dir.iterdir()
                if entry.is_dir() and (entry / "SKILL.md").is_file()
            )
        )
        if not self._skill_names:
            raise SkillPoolIntegrityError(f"No valid skill packages found under {skills_pool_dir}")
        if self._expected_hashes is not None:
            self.verify_pool_integrity()

    @property
    def skill_names(self) -> tuple[str, ...]:
        return self._skill_names

    def verify_pool_integrity(self) -> None:
        """Verify on-disk SKILL.md files match expected manifest SHA-256 digests."""
        if self._expected_hashes is None:
            return
        if set(self._skill_names) != set(self._expected_hashes.keys()):
            raise SkillPoolIntegrityError(
                f"Skill pool mismatch: found {sorted(self._skill_names)}, "
                f"expected {sorted(self._expected_hashes.keys())}"
            )
        for skill_name, expected_sha in sorted(self._expected_hashes.items()):
            skill_md = self._skills_pool_dir / skill_name / "SKILL.md"
            actual_sha = sha256_file(skill_md)
            if actual_sha != expected_sha:
                raise SkillPoolIntegrityError(
                    f"SKILL.md checksum mismatch for '{skill_name}': "
                    f"expected {expected_sha}, got {actual_sha}"
                )

    def load_baseline_descriptions(self) -> dict[str, str]:
        """Parse and return original baseline descriptions for all skills in the pool."""
        descriptions: dict[str, str] = {}
        for skill_name in self._skill_names:
            skill_md_path = self._skills_pool_dir / skill_name / "SKILL.md"
            raw_text = skill_md_path.read_text(encoding="utf-8")
            parsed = self._parser.parse(raw_text)
            desc = self._parser.extract_description(parsed.frontmatter).strip()
            if not desc:
                raise SkillPoolIntegrityError(f"Empty baseline description in {skill_md_path}")
            descriptions[skill_name] = desc
        return descriptions

    def get_baseline_description(self, skill_name: str) -> str:
        """Return original baseline description for a single skill."""
        if skill_name not in self._skill_names:
            raise NonRetryableAveError(f"Unknown skill '{skill_name}' not in pool {self._skill_names}")
        raw_text = (self._skills_pool_dir / skill_name / "SKILL.md").read_text(encoding="utf-8")
        parsed = self._parser.parse(raw_text)
        desc = self._parser.extract_description(parsed.frontmatter).strip()
        if not desc:
            raise SkillPoolIntegrityError(f"Empty baseline description for '{skill_name}'")
        return desc

    def render_modified_skill_md(self, target_skill: str, new_description: str) -> bytes:
        """Return updated SKILL.md UTF-8 bytes with ONLY 'description' modified in memory."""
        if target_skill not in self._skill_names:
            raise NonRetryableAveError(f"Unknown target skill '{target_skill}'")
        cleaned = new_description.strip()
        if not cleaned:
            raise NonRetryableAveError("Override description cannot be empty")
        assert_language_invariant(target_skill, cleaned)

        skill_md_path = self._skills_pool_dir / target_skill / "SKILL.md"
        raw_text = skill_md_path.read_text(encoding="utf-8")
        parsed = self._parser.parse(raw_text)
        if not parsed.frontmatter:
            raise SkillPoolIntegrityError(f"Missing YAML frontmatter in {skill_md_path}")

        updated_frontmatter = self._parser.update_frontmatter(
            parsed.frontmatter, "description", cleaned
        )
        rebuilt = self._parser.build(updated_frontmatter, parsed.content)
        # Re-parse round-trip verification: name & body preserved, description exact
        reparsed = self._parser.parse(rebuilt)
        if reparsed.frontmatter.get("name") != parsed.frontmatter.get("name"):
            raise SkillPoolIntegrityError(
                f"Skill name altered during frontmatter rebuild for '{target_skill}'"
            )
        if self._parser.extract_description(reparsed.frontmatter).strip() != cleaned:
            raise SkillPoolIntegrityError(
                f"Description round-trip verification failed for '{target_skill}'"
            )
        return rebuilt.encode("utf-8")

    def render_skill_bundle(
        self,
        *,
        target_skill: str | None = None,
        override_description: str | None = None,
    ) -> tuple[tuple[str, bytes], ...]:
        """Build an immutable tuple of (container_path, file_bytes) for all pool skills.

        Never writes to or mutates the frozen on-disk skill pool.
        """
        if (target_skill is None) != (override_description is None):
            raise NonRetryableAveError(
                "target_skill and override_description must either both be provided or both be None"
            )
        if target_skill is not None and target_skill not in self._skill_names:
            raise NonRetryableAveError(f"Unknown target skill '{target_skill}'")

        entries: list[tuple[str, bytes]] = []
        for skill_name in self._skill_names:
            skill_dir = self._skills_pool_dir / skill_name
            for root, dirnames, filenames in os.walk(skill_dir):
                dirnames.sort()
                rel_root = Path(root).relative_to(skill_dir)
                for fname in sorted(filenames):
                    if fname in self.EXCLUDED_FILENAMES:
                        continue
                    src_path = Path(root) / fname
                    rel_posix = (
                        (rel_root / fname).as_posix()
                        if str(rel_root) != "."
                        else fname
                    )
                    container_path = f"{self.CONTAINER_SKILLS_ROOT}/{skill_name}/{rel_posix}"
                    if (
                        target_skill is not None
                        and skill_name == target_skill
                        and rel_posix == "SKILL.md"
                    ):
                        file_bytes = self.render_modified_skill_md(
                            target_skill, override_description or ""
                        )
                    else:
                        file_bytes = src_path.read_bytes()
                    entries.append((container_path, file_bytes))

        entries.sort(key=lambda item: item[0])
        return tuple(entries)
