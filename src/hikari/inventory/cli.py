"""Operator commands for bounded inventory work."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.inventory.audit import AuditPolicy, audit_inventory
from hikari.inventory.boundaries import BoundaryPolicy, compare_boundary_releases
from hikari.inventory.brief import build_acquisition_brief
from hikari.inventory.catalog import load_catalog
from hikari.inventory.coverage import CoveragePlan, plan_coverage
from hikari.inventory.feasibility import assess_feasibility
from hikari.inventory.tables import read_json
from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository


def add_inventory_commands(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="inventory_command", required=True)
    audit = commands.add_parser("audit", help="compare inventory fields with reviewed observations")
    audit.add_argument("--input", required=True, type=Path)
    audit.add_argument("--policy", required=True, type=Path)
    audit.add_argument("--workspace", required=True, type=Path)
    audit.add_argument("--run-id", required=True)
    audit.add_argument("--output", required=True, type=Path)

    coverage = commands.add_parser("plan", help="rank gaps from a coverage summary")
    coverage.add_argument("--coverage", required=True, type=Path)
    coverage.add_argument("--limit", default=5, type=int)
    coverage.add_argument("--output", required=True, type=Path)

    brief = commands.add_parser("brief", help="research one planned gap and prepare an acquisition handoff")
    brief.add_argument("--plan", required=True, type=Path)
    brief.add_argument("--gap-id")
    brief.add_argument("--workspace", required=True, type=Path)
    brief.add_argument("--output", required=True, type=Path)
    provider = brief.add_mutually_exclusive_group(required=True)
    provider.add_argument("--replay-corpus", type=Path)
    provider.add_argument("--codex-web", action="store_true")
    brief.add_argument("--authorize-external-transfer", action="store_true")
    brief.add_argument("--allowed-domain", action="append", default=[])
    brief.add_argument("--source-limit", type=int, default=3)
    brief.add_argument("--source-export", type=Path, action="append", default=[])
    brief.add_argument("--holdings", type=Path)
    brief.add_argument("--probe-output", type=Path, action="append", default=[])
    boundary = commands.add_parser("boundaries", help="compare two vector boundary releases")
    for option in ("baseline", "candidate", "policy", "output"):
        boundary.add_argument(f"--{option}", required=True, type=Path)
    feasibility = commands.add_parser("feasibility", help="assess proposed methods against dated evidence")
    for option in ("policy", "evidence", "output"):
        feasibility.add_argument(f"--{option}", required=True, type=Path)
    feasibility.add_argument("--workspace", type=Path)


def _run_brief(args: argparse.Namespace) -> dict[str, Any]:
    if args.codex_web and not (args.authorize_external_transfer and args.allowed_domain):
        raise ValueError("Codex web mode requires explicit external transfer approval and an allowed domain.")
    if not args.codex_web and (args.authorize_external_transfer or args.allowed_domain):
        raise ValueError("External transfer approval and allowed domains apply only to Codex web mode.")
    if not 1 <= args.source_limit <= 3:
        raise ValueError("Brief source limit must be between one and three.")
    plan, plan_digest = read_json(args.plan)
    target = CoveragePlan.model_validate(plan).select(args.gap_id)
    catalog = load_catalog(args.source_export, args.holdings, args.probe_output)
    run_directory = Path("inventory-research") / str(uuid4())
    archive = args.workspace / run_directory
    budget = AcquisitionBudget(max_requests=3 + args.source_limit, max_results=27, max_bytes=2 * 1024 * 1024)
    if args.codex_web:
        mode = "codex_web"
        provider = CodexWebSearchProvider(
            CodexWebConfig(
                external_transfer_authorized=True, allowed_domains=tuple(args.allowed_domain),
                timeout_seconds=45,
            ),
            cache_root=archive / "acquisition", budget=budget,
        )
    else:
        mode = "replay"
        provider = ReplayAcquisitionProvider(args.replay_corpus, cache_root=archive / "acquisition", budget=budget)
    report = build_acquisition_brief(
        target, provider=provider, catalog=catalog, archive=archive, mode=mode, source_limit=args.source_limit,
    )
    return {**report, "archive": run_directory.as_posix(), "plan_sha256": plan_digest}


def run_inventory(args: argparse.Namespace) -> dict[str, Any]:
    if args.output.exists():
        raise ValueError("Choose a new output file. Existing reports and source data are preserved.")
    if args.inventory_command == "audit":
        policy, digest = read_json(args.policy)
        report = audit_inventory(
            args.input, AuditPolicy.model_validate(policy), workspace=args.workspace, run_id=args.run_id,
        ).model_dump(mode="json")
        report["policy_sha256"] = digest
    elif args.inventory_command == "plan":
        report = plan_coverage(args.coverage, limit=args.limit).model_dump(mode="json")
    elif args.inventory_command == "boundaries":
        policy, digest = read_json(args.policy)
        report = compare_boundary_releases(
            args.baseline, args.candidate, BoundaryPolicy.model_validate(policy),
        ).model_dump(mode="json")
        report["policy_sha256"] = digest
    elif args.inventory_command == "feasibility":
        repository = None
        if args.workspace:
            database = args.workspace / "hikari.sqlite3"
            if not database.is_file():
                raise ValueError("Supply an existing scientific run workspace.")
            repository = ScientificRepository(Database(database))
        report = assess_feasibility(args.policy, args.evidence, repository=repository).model_dump(mode="json")
    else:
        report = _run_brief(args)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")
    return {"report": str(args.output)}
