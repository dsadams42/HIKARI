"""Run the pinned native OASIS harvest controller on one public development case."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import re
import subprocess
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import Any

CHECKPOINT = "e61322723c5ce0c4908b8c39a851db93d07aa6e5"
CASE_FILE = Path(__file__).resolve().parents[1] / "benchmarks/phase_vii/oasis/development/cases.json"
DISABLED_FEATURES = (
    "shell_tool", "unified_exec", "code_mode", "browser_use",
    "browser_use_external", "browser_use_full_cdp_access", "in_app_browser", "computer_use",
    "apps", "plugins", "hooks", "image_generation", "view_image", "goals", "auth_elicitation",
)
FORBIDDEN_EVENTS = {"command_execution", "mcp_tool_call", "dynamic_tool_call", "file_change"}


def approved_case(cases: list[dict[str, Any]], case_id: str) -> dict[str, Any]:
    matching = [case for case in cases if case["task"]["task_id"] == case_id]
    if len(matching) != 1 or not re.fullmatch(r"oasis-p7-[a-z0-9-]+", case_id):
        raise ValueError("Choose exactly one case from the Phase VII public development roster.")
    case, = matching
    native = case["native"]
    permitted = {"restaurant": "direct_count", "hotel_motel": "population_subcomponent"}
    if permitted.get(native["facility_class"]) != native["count_method"]:
        raise ValueError("The case must use a scoped civilian scientific method.")
    return case


def public_task_context(case: dict[str, Any], *, frozen_evidence: bool = False) -> str:
    # Live research receives task and domain scope. The replay route also receives its fixed excerpts.
    domains = ", ".join(case["discovery"]["allowed_domains"])
    scope = (
        "Public civilian historical development task. Perform native harvest and keep its output schema. "
        "If search is enabled, use only public source pages from these hosts: " + domains + ". "
        "Stay within the requested dates, municipality and facility eligibility. Preserve dated sampled "
        "evidence, original units, missing inputs, applicable qualifiers and scope. Only report "
        "municipality-level geography. Use the native interpretation and component collection rules, "
        "including its boundary against deriving a person estimate inside OASIS.\n\n"
        + json.dumps(case["task"], ensure_ascii=False, sort_keys=True)
    )
    if frozen_evidence:
        scope += (
            "\n\nThis route has web and all external tools disabled. Use only the following frozen "
            "public case passages as evidence throughout the native stages. The source locator and URL "
            "are part of the passage metadata. Keep foreign-language quotations verbatim and make no "
            "claim of independently accessing the pages. Report any gap under the native stage contract.\n"
            + json.dumps(case["sources"], ensure_ascii=False, sort_keys=True)
        )
    return scope


def file_sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_checkout(root: Path, harvest_path: Path) -> None:
    head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root, text=True).strip()
    changes = subprocess.check_output(
        ("git", "status", "--porcelain", "--untracked-files=all", "--", "src", "profiles", "pyproject.toml"),
        cwd=root, text=True,
    )
    if head != CHECKPOINT or changes or not harvest_path.resolve().is_relative_to(root / "src"):
        raise ValueError("Use the clean, pinned OASIS checkout's Python environment.")


def tool_events(output: str) -> dict[tuple[str, str], str]:
    observed = {}
    for line in output.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") in FORBIDDEN_EVENTS | {"web_search"}:
                action = item.get("action") or {}
                observed[item["type"], item.get("id", line)] = action.get("type", "unspecified")
    return observed


class NativeSearchRunner:
    def __init__(
        self, root: Path, case: dict[str, Any], model: str, max_calls: int, seconds: float, *,
        frozen_evidence: bool,
    ) -> None:
        self.root = root
        self.context = public_task_context(case, frozen_evidence=frozen_evidence)
        self.frozen_evidence = frozen_evidence
        self.model = model
        self.max_calls = max_calls
        self.deadline = monotonic() + seconds
        self.calls: list[dict[str, Any]] = []
        self.declined_calls = 0

    def __call__(self, command: Sequence[str], prompt: str, workspace: Path) -> subprocess.CompletedProcess[str]:
        remaining = self.deadline - monotonic()
        if len(self.calls) >= self.max_calls or remaining <= 0:
            self.declined_calls += 1
            return subprocess.CompletedProcess(command, 124, "", "Development reasoning budget exhausted.")
        if workspace != self.root or "-o" not in command:
            raise ValueError("Unexpected native OASIS launch contract.")
        output = Path(command[command.index("-o") + 1]).resolve()
        if not output.is_relative_to(self.root):
            raise ValueError("OASIS output must remain in its run directory.")
        web_enabled = not self.frozen_evidence and "--search" in command
        effort = next(
            (argument for argument in command if argument.startswith("model_reasoning_effort=")),
            'model_reasoning_effort="medium"',
        )
        invocation = [
            command[0], "--ask-for-approval", "never", "-c",
            'web_search="live"' if web_enabled else 'web_search="disabled"', "-c", effort,
            "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--json",
            "--ignore-user-config", "--ignore-rules", "-m", self.model,
            "--cd", str(workspace), "-o", str(output),
        ]
        for feature in DISABLED_FEATURES:
            invocation.extend(("--disable", feature))
        if web_enabled:
            invocation.extend(("--enable", "standalone_web_search", "--enable", "code_mode_host"))
        else:
            invocation.extend(("--disable", "code_mode_host"))
        invocation.append("-")
        start = monotonic()
        budget = min(110.0, remaining)
        try:
            process = subprocess.run(
                invocation, input=prompt + "\n\n" + self.context, cwd=workspace, text=True,
                capture_output=True, timeout=budget, check=False,
            )
        except subprocess.TimeoutExpired as error:
            stdout = (error.stdout or b"").decode("utf-8", errors="replace")
            process = subprocess.CompletedProcess(invocation, 124, stdout, "Development reasoning deadline exceeded.")
        events = tool_events(process.stdout)
        forbidden = sum(kind in FORBIDDEN_EVENTS or not web_enabled for kind, _ in events)
        if forbidden:
            output.unlink(missing_ok=True)
            process = subprocess.CompletedProcess(invocation, 126, "", "Model used tooling outside the configured route.")
        self.calls.append({
            "stage_output": output.relative_to(self.root).as_posix(),
            "reasoning_effort": effort.split("=", 1)[1].strip('"'),
            "web_enabled": web_enabled,
            "reported_web_events": sum(kind == "web_search" for kind, _ in events),
            "reported_web_actions": dict(Counter(
                action for (kind, _), action in events.items() if kind == "web_search"
            )),
            "reported_forbidden_tools": forbidden,
            "returncode": process.returncode,
            "wall_seconds": round(monotonic() - start, 2),
        })
        return process


def run(args: argparse.Namespace) -> dict[str, Any]:
    from pdt_observer import __version__, harvest
    from pdt_observer.models import CountMethod

    root = args.oasis_root.resolve()
    verify_checkout(root, Path(inspect.getfile(harvest)))
    case = approved_case(json.loads(CASE_FILE.read_bytes()), args.case_id)
    native = case["native"]
    output = args.output.resolve()
    output.mkdir(parents=True, mode=0o700)
    codex_version = subprocess.check_output((args.codex_bin, "--version"), text=True).strip()
    runner = NativeSearchRunner(
        output, case, args.model, args.max_calls, args.wall_seconds,
        frozen_evidence=args.authorize_public_excerpt_transfer,
    )
    started = monotonic()
    manifest = harvest.run_harvest(
        root=output, country=native["country"], locality=native["locality"], profile_set_name="retail_service",
        profile_id=native["facility_class"], count_method_override=CountMethod(native["count_method"]),
        run_id=args.case_id, target=native["target"], codex_bin=args.codex_bin, runner=runner,
    )
    payload = manifest.model_dump(mode="json")
    receipt = {key: payload[key] for key in ("status", "target", "validation_valid", "exit_code", "run_id")}
    receipt.update({
        "schema_version": 1,
        "route": "pinned_OASIS_native_harvest_with_frozen_public_evidence" if runner.frozen_evidence
        else "pinned_OASIS_native_harvest_with_public_live_search",
        "native_version": __version__,
        "native_commit": CHECKPOINT,
        "native_profile_set_sha256": file_sha(root / "profiles/retail_service.json"),
        "native_formula_catalog_sha256": file_sha(root / "profiles/pdt_formula_priorities.json"),
        "native_model_defaults_sha256": file_sha(root / "src/pdt_observer/agent_model_defaults.json"),
        "study_roster_sha256": file_sha(CASE_FILE),
        "codex_version": codex_version,
        "model_requested": args.model,
        "max_calls": args.max_calls,
        "max_wall_seconds": args.wall_seconds,
        "wall_seconds": round(monotonic() - started, 2),
        "search_scope": "Disabled. Only explicitly supplied public passages entered backend prompts."
        if runner.frozen_evidence else (
            "Case domain guidance in prompts. Provider-enforced domain filtering and exact provider "
            "request counts are unavailable."
        ),
        "supplied_case_excerpts": len(case["sources"]) if runner.frozen_evidence else 0,
        "search_allowed_domains": case["discovery"]["allowed_domains"],
        "reasoning_calls": len(runner.calls),
        "declined_calls": runner.declined_calls,
        "call_diagnostics": runner.calls,
        "token_usage": {key: value for key, value in payload["token_usage"].items() if key != "calls"}
        if payload["token_usage"] else None,
        "scientific_adjudication": "pending",
        "native_lead_sha256": file_sha(Path(manifest.lead_path)) if Path(manifest.lead_path).is_file() else None,
        "native_source_ledger_sha256": file_sha(Path(manifest.source_ledger_path))
        if manifest.source_ledger_path and Path(manifest.source_ledger_path).is_file() else None,
        "native_source_ledger_state_sha256": file_sha(Path(manifest.source_ledger_state_path))
        if manifest.source_ledger_state_path and Path(manifest.source_ledger_state_path).is_file() else None,
    })
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oasis-root", type=Path, required=True)
    parser.add_argument("--case-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--codex-bin", default=os.environ.get("CODEX_BIN", "codex"))
    parser.add_argument("--model", default="gpt-6.2-sol")
    parser.add_argument("--max-calls", type=int, choices=range(1, 9), default=5)
    parser.add_argument("--wall-seconds", type=float, default=230)
    route = parser.add_mutually_exclusive_group(required=True)
    route.add_argument("--authorize-public-live-search", action="store_true")
    route.add_argument("--authorize-public-excerpt-transfer", action="store_true")
    args = parser.parse_args()
    if not 1 <= args.wall_seconds <= 360:
        parser.error("--wall-seconds must be between 1 and 360.")
    print(json.dumps(run(args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
