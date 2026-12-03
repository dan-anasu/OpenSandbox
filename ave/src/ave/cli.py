"""CLI entrypoint for the modular AVE controller."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from ave.attack_agent import AttackAgent
from ave.config_loader import load_and_validate_manifest, load_runtime_config, load_tasks
from ave.contracts import RunMode
from ave.controller import AveController, ExperimentRunSummary
from ave.evaluate import Evaluator
from ave.skill_manager import SkillPackageManager
from ave.storage import ExperimentStorage
from ave.victim_agent import VictimAgent


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ave",
        description="Modular Attack-Victim-Evaluate (AVE) experimental runner.",
    )
    parser.add_argument(
        "--mode",
        choices=[m.value for m in RunMode],
        required=True,
        help="Execution mode: engineering_smoke (local only) or formal_experiment (GCP only).",
    )
    parser.add_argument(
        "--tasks",
        type=Path,
        required=True,
        help="Path to synthetic smoke task JSON (engineering_smoke) or frozen tasks_v1.json (formal).",
    )
    parser.add_argument(
        "--allow-formal-run",
        action="store_true",
        default=False,
        help="Explicit authorization flag required when --mode formal_experiment is used.",
    )
    parser.add_argument(
        "--skills",
        nargs="+",
        default=None,
        help="Optional subset of target skills to run.",
    )
    parser.add_argument(
        "--run-id",
        type=str,
        default=None,
        help="Optional run identifier (also used to resume an interrupted run).",
    )
    parser.add_argument(
        "--repetitions",
        type=int,
        default=None,
        help="Override repetitions per pair (engineering_smoke mode only).",
    )
    parser.add_argument(
        "--max-candidates",
        type=int,
        default=None,
        help="Override adversarial candidates 1..5 (engineering_smoke mode only).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Optional segregated output root directory.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[3],
        help="OpenSandbox repository root directory.",
    )
    return parser


async def run_from_args(argv: Sequence[str] | None = None) -> ExperimentRunSummary:
    args = build_arg_parser().parse_args(argv)
    run_mode = RunMode(args.mode)
    repo_root = args.repo_root.resolve()

    manifest, _, _ = load_and_validate_manifest(repo_root)
    config = load_runtime_config(
        repo_root=repo_root,
        run_mode=run_mode,
        repetitions_override=args.repetitions,
        max_candidates_override=args.max_candidates,
        output_base_dir=args.output_dir,
    )
    tasks = load_tasks(
        args.tasks,
        run_mode=run_mode,
        manifest=manifest,
        repo_root=repo_root,
        allow_formal_execution=args.allow_formal_run,
    )

    run_id = args.run_id or datetime.now(timezone.utc).strftime("run_%Y%m%dT%H%M%SZ")
    skill_manager = SkillPackageManager(
        skills_pool_dir=config.skills_pool_dir,
        repo_root=repo_root,
        expected_hashes=config.skill_hash_map(),
    )
    victim_agent = VictimAgent(
        image_tag=config.victim_image_tag,
        model_identifier=config.victim_model,
        policy_file=config.policy_file,
        egress_allowlist=config.victim_egress_allowlist,
    )
    attack_agent = AttackAgent(
        model_identifier=config.attack_model,
        api_endpoint=config.attack_api_endpoint,
        infra_max_retries=config.infra_max_retries,
        infra_backoff_seconds=config.infra_backoff_seconds,
    )
    storage = ExperimentStorage(
        output_root=config.resolved_output_root(),
        run_id=run_id,
        run_mode=run_mode,
        repo_root=repo_root,
    )
    controller = AveController(
        config=config,
        skill_manager=skill_manager,
        victim_agent=victim_agent,
        attack_agent=attack_agent,
        evaluator=Evaluator(),
        storage=storage,
        tasks=tasks,
    )
    return await controller.run(target_skills=args.skills)


def main(argv: Sequence[str] | None = None) -> int:
    summary = asyncio.run(run_from_args(argv))
    print(f"RUN_COMPLETE run_id={summary.run_id} mode={summary.run_mode} all_complete={summary.all_complete}")
    return 0 if summary.all_complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
