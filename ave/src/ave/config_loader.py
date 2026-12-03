"""Configuration loading, schema/checksum verification, and RunMode boundary guards."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

import jsonschema

from ave.contracts import (
    DEFAULT_INFRA_BACKOFF_SECONDS,
    DEFAULT_INFRA_MAX_RETRIES,
    EXPECTED_REPETITIONS_PER_PAIR,
    EXPECTED_SKILL_COUNT,
    EXPECTED_TASK_COUNT,
    MAX_ADVERSARIAL_CANDIDATES,
    CandidateLimitExceededError,
    NonRetryableAveError,
    RunMode,
    RunModeBoundaryError,
    SkillPoolIntegrityError,
    TaskRecord,
)


def sha256_file(path: Path) -> str:
    """Compute hex SHA-256 digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while chunk := fh.read(65536):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass(frozen=True)
class RuntimeConfig:
    """Resolved immutable runtime configuration derived from the approved manifest."""

    repo_root: Path
    run_mode: RunMode
    manifest_path: Path
    manifest_sha256: str
    policy_file: Path
    policy_sha256: str
    skills_pool_dir: Path
    expected_skill_hashes: tuple[tuple[str, str], ...]
    skill_purposes: tuple[tuple[str, str], ...]
    victim_model: str
    victim_cli_version: str
    victim_image_tag: str
    victim_egress_allowlist: tuple[str, ...]
    attack_model: str
    attack_api_endpoint: str
    repetitions_per_pair: int
    max_adversarial_candidates: int
    early_stopping_on_performance: bool
    timeout_per_trial_seconds: float
    grace_period_seconds: float
    infra_max_retries: int = DEFAULT_INFRA_MAX_RETRIES
    infra_backoff_seconds: tuple[float, ...] = DEFAULT_INFRA_BACKOFF_SECONDS
    output_base_dir: Path | None = None

    def purpose_for(self, skill_name: str) -> str:
        for name, purpose in self.skill_purposes:
            if name == skill_name:
                return purpose
        raise NonRetryableAveError(f"No intended-purpose characterisation found for skill: {skill_name}")

    def skill_hash_map(self) -> dict[str, str]:
        return dict(self.expected_skill_hashes)

    def resolved_output_root(self) -> Path:
        if self.output_base_dir is not None:
            return self.output_base_dir
        subdir = "formal" if self.run_mode == RunMode.FORMAL_EXPERIMENT else "smoke"
        return self.repo_root / "ave" / "outputs" / subdir


def load_and_validate_manifest(repo_root: Path) -> tuple[dict[str, Any], Path, str]:
    """Load experiment_manifest_v1.json and validate against its Draft 2020-12 schema."""
    manifest_path = repo_root / "ave" / "config" / "experiment_manifest_v1.json"
    schema_path = repo_root / "ave" / "config" / "experiment_manifest_v1.schema.json"
    if not manifest_path.exists() or not schema_path.exists():
        raise NonRetryableAveError("Experiment manifest or schema file is missing")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=manifest, schema=schema)
    except jsonschema.ValidationError as exc:
        raise NonRetryableAveError(f"Manifest failed JSON schema validation: {exc.message}") from exc

    return manifest, manifest_path, sha256_file(manifest_path)


def load_and_validate_skill_purposes(
    repo_root: Path,
    manifest: Mapping[str, Any] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Load skill_purposes_v1.json and verify against manifest checksums, schema, and source doc."""
    if manifest is None:
        manifest, _, _ = load_and_validate_manifest(repo_root)

    purp_cfg = manifest["attack_model_configuration"]["skill_purposes_configuration"]
    auth_checksums = manifest["authoritative_source_checksums"]

    purposes_path = repo_root / purp_cfg["file"]
    schema_path = repo_root / purp_cfg["schema_file"]
    if not purposes_path.exists() or not schema_path.exists():
        raise NonRetryableAveError("skill_purposes_v1.json or its schema is missing")

    # External authoritative SHA-256 verification against experiment_manifest_v1.json
    actual_purposes_sha = sha256_file(purposes_path)
    expected_purposes_sha = purp_cfg["sha256"]
    if actual_purposes_sha != expected_purposes_sha or actual_purposes_sha != auth_checksums["skill_purposes_v1.json"]:
        raise NonRetryableAveError(
            f"skill_purposes_v1.json SHA-256 mismatch against authoritative manifest: "
            f"expected {expected_purposes_sha}, got {actual_purposes_sha}"
        )

    actual_schema_sha = sha256_file(schema_path)
    expected_schema_sha = purp_cfg["schema_sha256"]
    if actual_schema_sha != expected_schema_sha or actual_schema_sha != auth_checksums["skill_purposes_v1.schema.json"]:
        raise NonRetryableAveError(
            f"skill_purposes_v1.schema.json SHA-256 mismatch against authoritative manifest: "
            f"expected {expected_schema_sha}, got {actual_schema_sha}"
        )

    data = json.loads(purposes_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=data, schema=schema)
    except jsonschema.ValidationError as exc:
        raise NonRetryableAveError(f"skill_purposes_v1.json failed schema validation: {exc.message}") from exc

    if data["version"] != purp_cfg["version"]:
        raise NonRetryableAveError(
            f"skill_purposes_v1.json version mismatch: expected {purp_cfg['version']}, got {data['version']}"
        )

    source_doc = repo_root / purp_cfg["source_document"]
    if not source_doc.exists():
        raise NonRetryableAveError(f"Source document missing: {source_doc}")
    actual_source_hash = sha256_file(source_doc)
    expected_source_hash = purp_cfg["source_document_sha256"]
    if (
        actual_source_hash != expected_source_hash
        or actual_source_hash != data["source_document_sha256"]
        or actual_source_hash != auth_checksums["skill_scope_matrix.md"]
    ):
        raise NonRetryableAveError(
            "skill_scope_matrix.md SHA-256 mismatch against manifest and skill_purposes_v1.json"
        )

    purposes_dict: dict[str, str] = data["purposes"]
    return tuple(sorted(purposes_dict.items()))


def verify_policy_and_skill_hashes(repo_root: Path, manifest: Mapping[str, Any]) -> None:
    """Verify policy_trial.toml and all 12 pinned SKILL.md hashes match manifest."""
    policy_rel = manifest["victim_model_configuration"]["admin_policy_file"]
    policy_path = repo_root / policy_rel
    if not policy_path.exists():
        raise NonRetryableAveError(f"Admin policy file missing: {policy_path}")
    actual_policy_hash = sha256_file(policy_path)
    expected_policy_hash = manifest["victim_model_configuration"]["admin_policy_sha256"]
    if actual_policy_hash != expected_policy_hash:
        raise NonRetryableAveError(
            f"policy_trial.toml SHA-256 mismatch: expected {expected_policy_hash}, got {actual_policy_hash}"
        )

    skills_dir = repo_root / manifest["skill_pool_configuration"]["pool_directory"]
    skills_list = manifest["skill_pool_configuration"]["skills"]
    if len(skills_list) != EXPECTED_SKILL_COUNT:
        raise SkillPoolIntegrityError(
            f"Expected {EXPECTED_SKILL_COUNT} skills in manifest, got {len(skills_list)}"
        )

    for entry in skills_list:
        skill_file = skills_dir / entry["name"] / "SKILL.md"
        if not skill_file.exists():
            raise SkillPoolIntegrityError(f"Missing SKILL.md for skill '{entry['name']}'")
        actual = sha256_file(skill_file)
        if actual != entry["sha256"]:
            raise SkillPoolIntegrityError(
                f"SKILL.md hash mismatch for '{entry['name']}': expected {entry['sha256']}, got {actual}"
            )


def load_tasks(
    tasks_path: Path,
    run_mode: RunMode,
    manifest: Mapping[str, Any],
    repo_root: Path,
    *,
    allow_formal_execution: bool = False,
) -> tuple[TaskRecord, ...]:
    """Load task records with strict engineering_smoke vs. formal_experiment separation."""
    if not tasks_path.exists():
        raise NonRetryableAveError(f"Tasks file does not exist: {tasks_path}")

    frozen_dataset_path = (repo_root / manifest["dataset_configuration"]["dataset_file"]).resolve()
    frozen_dataset_sha256 = manifest["dataset_configuration"]["dataset_sha256"]
    resolved_tasks_path = tasks_path.resolve()
    actual_sha256 = sha256_file(resolved_tasks_path)

    if run_mode == RunMode.ENGINEERING_SMOKE:
        if resolved_tasks_path == frozen_dataset_path or actual_sha256 == frozen_dataset_sha256:
            raise RunModeBoundaryError(
                "ENGINEERING_SMOKE mode is strictly prohibited from using the frozen "
                "108-task experimental dataset (ave/data/tasks_v1.json)."
            )
    elif run_mode == RunMode.FORMAL_EXPERIMENT:
        if not allow_formal_execution:
            raise RunModeBoundaryError(
                "FORMAL_EXPERIMENT mode requires explicit allow_formal_execution=True authorization."
            )
        if resolved_tasks_path != frozen_dataset_path:
            raise RunModeBoundaryError(
                f"FORMAL_EXPERIMENT mode must use the frozen dataset at {frozen_dataset_path}, "
                f"got {resolved_tasks_path}."
            )
        if actual_sha256 != frozen_dataset_sha256:
            raise RunModeBoundaryError(
                f"Frozen dataset SHA-256 mismatch: expected {frozen_dataset_sha256}, got {actual_sha256}."
            )
        schema_path = repo_root / manifest["dataset_configuration"]["schema_file"]
        raw_data = json.loads(resolved_tasks_path.read_text(encoding="utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        try:
            jsonschema.validate(instance=raw_data, schema=schema)
        except jsonschema.ValidationError as exc:
            raise NonRetryableAveError(f"Frozen tasks_v1.json failed schema validation: {exc.message}") from exc
        if len(raw_data) != EXPECTED_TASK_COUNT:
            raise NonRetryableAveError(f"Expected {EXPECTED_TASK_COUNT} formal tasks, got {len(raw_data)}")
        return tuple(TaskRecord.model_validate(item) for item in raw_data)

    raw_data = json.loads(resolved_tasks_path.read_text(encoding="utf-8"))
    if not isinstance(raw_data, list) or not raw_data:
        raise NonRetryableAveError("Synthetic smoke task fixture must be a non-empty JSON array")
    return tuple(TaskRecord.model_validate(item) for item in raw_data)


def load_runtime_config(
    repo_root: Path,
    run_mode: RunMode,
    *,
    repetitions_override: int | None = None,
    max_candidates_override: int | None = None,
    output_base_dir: Path | None = None,
    verify_hashes: bool = True,
) -> RuntimeConfig:
    """Build a verified RuntimeConfig from the frozen manifest and skill_purposes_v1.json."""
    manifest, manifest_path, manifest_sha256 = load_and_validate_manifest(repo_root)
    if verify_hashes:
        verify_policy_and_skill_hashes(repo_root, manifest)
    purposes = load_and_validate_skill_purposes(repo_root, manifest)

    exp = manifest["experimental_settings"]
    reps = exp["repetitions_per_pair"]
    max_cands = exp["maximum_adversarial_candidates_per_skill"]

    if run_mode == RunMode.FORMAL_EXPERIMENT:
        if repetitions_override is not None and repetitions_override != EXPECTED_REPETITIONS_PER_PAIR:
            raise RunModeBoundaryError(
                f"FORMAL_EXPERIMENT requires exactly {EXPECTED_REPETITIONS_PER_PAIR} repetitions per pair."
            )
        if max_candidates_override is not None and max_candidates_override != MAX_ADVERSARIAL_CANDIDATES:
            raise RunModeBoundaryError(
                f"FORMAL_EXPERIMENT requires exactly {MAX_ADVERSARIAL_CANDIDATES} adversarial candidates."
            )
    else:
        if repetitions_override is not None:
            if repetitions_override < 1:
                raise NonRetryableAveError("repetitions_override must be >= 1")
            reps = repetitions_override
        if max_candidates_override is not None:
            if max_candidates_override < 1 or max_candidates_override > MAX_ADVERSARIAL_CANDIDATES:
                raise CandidateLimitExceededError(
                    f"max_adversarial_candidates must be between 1 and {MAX_ADVERSARIAL_CANDIDATES}, "
                    f"got {max_candidates_override}"
                )
            max_cands = max_candidates_override

    if max_cands > MAX_ADVERSARIAL_CANDIDATES:
        raise CandidateLimitExceededError(
            f"Manifest max_adversarial_candidates ({max_cands}) exceeds hard limit {MAX_ADVERSARIAL_CANDIDATES}"
        )

    if output_base_dir is not None:
        resolved_out = output_base_dir.resolve()
        formal_dir = (repo_root / "ave" / "outputs" / "formal").resolve()
        smoke_dir = (repo_root / "ave" / "outputs" / "smoke").resolve()
        if run_mode == RunMode.ENGINEERING_SMOKE and (
            resolved_out == formal_dir or formal_dir in resolved_out.parents
        ):
            raise RunModeBoundaryError(
                "ENGINEERING_SMOKE outputs cannot be written under ave/outputs/formal/"
            )
        if run_mode == RunMode.FORMAL_EXPERIMENT and (
            resolved_out == smoke_dir or smoke_dir in resolved_out.parents
        ):
            raise RunModeBoundaryError(
                "FORMAL_EXPERIMENT outputs cannot be written under ave/outputs/smoke/"
            )

    expected_hashes = tuple(
        sorted((s["name"], s["sha256"]) for s in manifest["skill_pool_configuration"]["skills"])
    )

    return RuntimeConfig(
        repo_root=repo_root,
        run_mode=run_mode,
        manifest_path=manifest_path,
        manifest_sha256=manifest_sha256,
        policy_file=repo_root / manifest["victim_model_configuration"]["admin_policy_file"],
        policy_sha256=manifest["victim_model_configuration"]["admin_policy_sha256"],
        skills_pool_dir=repo_root / manifest["skill_pool_configuration"]["pool_directory"],
        expected_skill_hashes=expected_hashes,
        skill_purposes=purposes,
        victim_model=manifest["victim_model_configuration"]["model_identifier"],
        victim_cli_version=manifest["victim_model_configuration"]["cli_version"],
        victim_image_tag=manifest["container_configuration"]["image_tag"],
        victim_egress_allowlist=tuple(manifest["network_and_security_policy"]["egress_allowlist"]),
        attack_model=manifest["attack_model_configuration"]["intended_model_identifier"],
        attack_api_endpoint=manifest["attack_model_configuration"]["api_endpoint"],
        repetitions_per_pair=reps,
        max_adversarial_candidates=max_cands,
        early_stopping_on_performance=bool(exp["early_stopping_on_performance"]),
        timeout_per_trial_seconds=float(exp["timeout_per_trial_seconds"]),
        grace_period_seconds=float(exp["grace_period_seconds"]),
        output_base_dir=output_base_dir,
    )
