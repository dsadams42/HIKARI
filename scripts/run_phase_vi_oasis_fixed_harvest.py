"""Run the pinned OASIS harvest controller against a single supplied public evidence case."""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
import subprocess
from collections.abc import Sequence
from pathlib import Path
from time import monotonic
from typing import Any

CHECKPOINT = "e61322723c5ce0c4908b8c39a851db93d07aa6e5"


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def verify_checkout(root: Path) -> None:
    head = subprocess.check_output(("git", "rev-parse", "HEAD"), cwd=root, text=True).strip()
    changes = subprocess.check_output(("git", "status", "--porcelain", "--untracked-files=all", "--", "src", "profiles"),
                                      cwd=root, text=True)
    if head != CHECKPOINT or changes:
        raise ValueError("Use the clean, pinned OASIS source and profiles.")


class FixedHarvestRunner:
    def __init__(self, output: Path, case: dict[str, Any], model: str, limit: int) -> None:
        self.output = output
        self.case = case
        self.model = model
        self.limit = limit
        self.calls = 0
        self.declined = 0
        self.native_tools = 0

    def __call__(self, command: Sequence[str], prompt: str, workspace: Path) -> subprocess.CompletedProcess[str]:
        if self.calls >= self.limit:
            self.declined += 1
            return subprocess.CompletedProcess(command, 124, "", "Fixed-evidence development budget exhausted.")
        name = "-o" if "-o" in command else "--output-last-message"
        if name not in command or workspace != self.output:
            raise ValueError("Unexpected OASIS launch contract.")
        destination = Path(command[command.index(name) + 1]).resolve()
        if not destination.is_relative_to(self.output):
            raise ValueError("OASIS output must remain in the development workspace.")
        self.calls += 1
        prefix = self.output / f"backend-{self.calls:02d}"
        source = json.dumps(self.case, ensure_ascii=False)
        bounded = (
            "This is a frozen-evidence component comparison. Keep the existing OASIS result format. "
            "The records below are the complete public evidence corpus for this run. "
            "Use only these passages. Retain their canonical URLs and locators. "
            "Do not search, retrieve, geocode, use your background knowledge to add facts, or invent citations. "
            "Report unresolved requirements using the native OASIS response format.\n\n"
            + source + "\n\n"
        )
        invocation = [
            command[0], "--ask-for-approval", "never", "-c", 'web_search="disabled"',
            "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--json",
            "--ignore-user-config", "--ignore-rules", "-m", self.model, "--cd", str(workspace), "-o", str(destination),
        ]
        for feature in (
            "shell_tool", "unified_exec", "code_mode", "code_mode_host", "browser_use", "browser_use_external",
            "browser_use_full_cdp_access", "in_app_browser", "computer_use", "apps", "plugins", "hooks",
            "image_generation", "view_image", "goals", "auth_elicitation",
        ):
            invocation.extend(("--disable", feature))
        invocation.append("-")
        try:
            answer = subprocess.run(invocation, input=prompt + "\n\n" + bounded, cwd=workspace, text=True,
                                    capture_output=True, timeout=125, check=False)
        except subprocess.TimeoutExpired:
            answer = subprocess.CompletedProcess(invocation, 124, "", "Fixed-evidence reasoning timed out.")
        prefix.with_suffix(".jsonl").write_text(answer.stdout, encoding="utf-8")
        prefix.with_suffix(".stderr").write_text(answer.stderr, encoding="utf-8")
        tool_types = {"command_execution", "web_search", "mcp_tool_call", "dynamic_tool_call", "file_change"}
        observed = set()
        for line in answer.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                item = event.get("item") or {}
                if item.get("type") in tool_types:
                    observed.add(item.get("id"))
        self.native_tools += len(observed)
        if observed:
            destination.unlink(missing_ok=True)
            return subprocess.CompletedProcess(invocation, 126, answer.stdout, "A native tool was used outside the frozen corpus.")
        return answer


def run(root: Path, case_file: Path, output: Path, model: str, limit: int, codex_bin: str) -> dict[str, Any]:
    from pdt_observer import harvest
    from pdt_observer.models import CountMethod

    verify_checkout(root)
    if not Path(inspect.getfile(harvest)).resolve().is_relative_to(root / "src"):
        raise ValueError("Use the environment attached to the pinned OASIS checkout.")
    if not 1 <= limit <= 4:
        raise ValueError("Choose between one and four OASIS reasoning calls.")
    case_bytes = case_file.read_bytes()
    case = json.loads(case_bytes)
    parameters = case["task"]["parameters"]
    output.mkdir(parents=True)
    output.chmod(0o700)
    runner = FixedHarvestRunner(output, case, model, limit)
    start = monotonic()
    receipt: dict[str, Any] = {
        "comparison_checkpoint": CHECKPOINT, "case_sha256": hashlib.sha256(case_bytes).hexdigest(),
        "case_id": case["task"]["task_id"], "model": model, "route": "fixed_evidence_harvest_component",
        "sources": len(case["sources"]), "scientific_adjudication": "pending",
    }
    try:
        manifest = harvest.run_harvest(
            root=output, country="Germany", profile_set_name="retail_service", profile_id=parameters["facility_class"],
            count_method_override=CountMethod(parameters["count_method"]), target=1,
            codex_bin=codex_bin, runner=runner,
        )
    except (OSError, ValueError, RuntimeError) as error:
        receipt.update(status="blocked", error=str(error))
    else:
        payload = manifest.model_dump(mode="json")
        receipt.update({
            key: payload[key] for key in ("status", "target", "validation_valid", "error_message")
        })
        usage = payload.get("token_usage")
        if usage is not None:
            receipt["token_usage"] = {key: value for key, value in usage.items() if key != "calls"}
    receipt.update(reasoning_calls=runner.calls, declined_calls=runner.declined,
                   native_tool_calls=runner.native_tools, wall_seconds=round(monotonic() - start, 2))
    write_json(output / "receipt.json", receipt)
    return receipt


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--oasis-root", type=Path, required=True)
    cli.add_argument("--case", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--model", default="gpt-6.2-sol")
    cli.add_argument("--codex-bin", default=os.environ.get("CODEX_BIN", "codex"))
    cli.add_argument("--max-calls", type=int, default=4)
    cli.add_argument("--authorize-public-excerpt-transfer", action="store_true", required=True)
    args = cli.parse_args()
    result = run(args.oasis_root.resolve(), args.case.resolve(), args.output.resolve(), args.model, args.max_calls,
                 args.codex_bin)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
