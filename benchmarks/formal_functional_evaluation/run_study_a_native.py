"""Run one frozen Study A task with the pinned, unmodified OASIS harvest controller."""

from __future__ import annotations

import argparse
import inspect
import json
import os
import re
import subprocess
import sys
import traceback
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfile
from time import monotonic
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from run_phase_vii_oasis_native import (  # noqa: E402
    CHECKPOINT,
    DISABLED_FEATURES,
    FORBIDDEN_EVENTS,
    file_sha,
    tool_events,
    verify_checkout,
)

PROFILE_ROUTES = {
    "stadiums": ("recreation_entertainment", "direct_count"),
    "restaurant": ("retail_service", "direct_count"),
    "light_manufacturing": ("commercial", "population_subcomponent"),
    "hotel_motel": ("retail_service", "population_subcomponent"),
    "school_d_12": ("institutions_public_service", "population_subcomponent"),
    "hospital_clinic_with_beds": ("institutions_public_service", "population_subcomponent"),
}
TASK_ID = re.compile(r"study-a-[a-z0-9]+(?:-[a-z0-9]+)*")
HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
SOURCE_LIMIT = 12
SOURCE_BYTES = 2_000_000
SOURCE_SECONDS = 35.0


def write_json(path: Path, payload) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def load_case(path: Path, expected_sha256: str, task_id: str) -> tuple[dict, str]:
    if file_sha(path) != expected_sha256:
        raise ValueError("The task roster does not match its frozen SHA-256.")
    roster = json.loads(path.read_bytes())
    matches = [case for case in roster["cases"] if case["task"]["task_id"] == task_id]
    if len(matches) != 1 or not TASK_ID.fullmatch(task_id) or roster["partition"] not in {"A", "C"}:
        raise ValueError("Select one task from a frozen formal Study A roster.")
    case, = matches
    task = case["task"]
    parameters = task["parameters"]
    native = case["native"]
    domains = case["discovery"]["allowed_domains"]
    if set(case) - {"selection_priority", "task", "native", "discovery"} or set(case["discovery"]) != {"allowed_domains"}:
        raise ValueError("The runtime case must contain only task, native route and publisher scope.")
    if not domains or any(not HOST.fullmatch(host) for host in domains):
        raise ValueError("A task needs a list of public publisher hostnames.")
    if PROFILE_ROUTES.get(native["facility_class"]) != (native["profile_set"], native["count_method"]):
        raise ValueError("The task must preserve a native civilian profile and its configured method.")
    fields = ("country", "locality", "facility_class", "count_method")
    if any(native[field] != parameters[field] for field in fields) or (
        native["target"] != parameters["target_accepted_observations"]
        or native["target"] != parameters["target_distinct_facilities"]
        or native["target"] < 2
    ):
        raise ValueError("The native route and matched task must have the same scope and collection target.")
    context = (
        "Public historical Study A task. Perform native OASIS harvest using the native output schema. "
        "When native search is available, limit evidence to public pages from these publisher hosts: "
        + ", ".join(domains)
        + ". Preserve the scientific measurement and municipality-level geography. Follow the same scientific "
        "authority supplied to all arms while keeping the native acquisition, validation and output contract.\n\n"
        + roster["common_authority"] + "\n\n"
        + json.dumps(task, ensure_ascii=False, sort_keys=True)
    )
    return case, context


def allowed_url(url: str, hosts: list[str]) -> bool:
    try:
        parts = urlsplit(url)
        return (
            parts.scheme in {"https", "http"}
            and parts.hostname in hosts
            and parts.port in {None, 80, 443}
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


class RecordedSearchRunner:
    def __init__(self, output: Path, context: str, model: str, max_calls: int, seconds: float,
                 token_limit: int, receipt: dict) -> None:
        self.output = output
        self.context = context
        self.model = model
        self.max_calls = max_calls
        self.deadline = monotonic() + seconds
        self.token_limit = token_limit
        self.receipt = receipt
        self.calls: list[dict] = []
        self.declined_calls = 0
        self.reported_tokens = 0

    def update_receipt(self) -> None:
        self.receipt.update({
            "reasoning_calls": len(self.calls), "declined_calls": self.declined_calls,
            "reported_tokens_total": self.reported_tokens,
            "calls_with_reported_usage": sum(call.get("reported_tokens") is not None for call in self.calls),
            "call_diagnostics": self.calls,
        })
        write_json(self.output / "receipt.json", self.receipt)

    def __call__(self, command, prompt: str, workspace: Path) -> subprocess.CompletedProcess[str]:
        from pdt_observer.token_usage import parse_codex_token_usage

        remaining = self.deadline - monotonic()
        if (
            len(self.calls) >= self.max_calls or remaining <= 0
            or self.reported_tokens >= self.token_limit
            or any(call.get("reported_tokens") is None for call in self.calls)
        ):
            self.declined_calls += 1
            self.update_receipt()
            return subprocess.CompletedProcess(command, 124, "", "Formal reasoning allowance exhausted or unmeasured.")
        if workspace != self.output or "-o" not in command:
            raise ValueError("Unexpected native OASIS launch contract.")
        model_output = Path(command[command.index("-o") + 1]).resolve()
        if not model_output.is_relative_to(self.output):
            raise ValueError("OASIS output must remain in its run directory.")
        web_enabled = "--search" in command
        effort = next(
            (argument for argument in command if argument.startswith("model_reasoning_effort=")),
            'model_reasoning_effort="medium"',
        )
        invocation = [
            command[0], "--ask-for-approval", "never", "-c",
            'web_search="live"' if web_enabled else 'web_search="disabled"', "-c", effort,
            "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "--json",
            "--ignore-user-config", "--ignore-rules", "-m", self.model,
            "--cd", str(workspace), "-o", str(model_output),
        ]
        for feature in DISABLED_FEATURES:
            invocation.extend(("--disable", feature))
        if web_enabled:
            invocation.extend(("--enable", "standalone_web_search", "--enable", "code_mode_host"))
        else:
            invocation.extend(("--disable", "code_mode_host"))
        invocation.append("-")
        call_dir = self.output / "codex-calls" / f"{len(self.calls) + 1:02}"
        call_dir.mkdir(parents=True, mode=0o700)
        exact_prompt = (prompt + "\n\n" + self.context).encode()
        (call_dir / "request.txt").write_bytes(exact_prompt)
        write_json(call_dir / "command.json", invocation)
        call = {
            "stage_output": str(model_output.relative_to(self.output)),
            "reasoning_effort": effort.split("=", 1)[1].strip('"'),
            "web_enabled": web_enabled,
            "status": "running",
            "receipt_dir": str(call_dir.relative_to(self.output)),
        }
        self.calls.append(call)
        self.update_receipt()
        started = monotonic()
        try:
            process = subprocess.run(
                invocation, input=exact_prompt, cwd=workspace, capture_output=True,
                timeout=min(110.0, remaining), check=False,
            )
        except subprocess.TimeoutExpired as error:
            process = subprocess.CompletedProcess(invocation, 124, error.stdout or b"", error.stderr or b"")
        (call_dir / "provider-events.jsonl").write_bytes(process.stdout)
        (call_dir / "provider-stderr.log").write_bytes(process.stderr)
        if model_output.is_file():
            copyfile(model_output, call_dir / "native-model-output")
        stdout = process.stdout.decode("utf-8", errors="replace")
        stderr = process.stderr.decode("utf-8", errors="replace")
        events = tool_events(stdout)
        forbidden = sum(kind in FORBIDDEN_EVENTS or not web_enabled for kind, _ in events)
        usage = parse_codex_token_usage(stdout + "\n" + stderr)
        if usage is not None:
            self.reported_tokens += usage[2]
        result_code = process.returncode
        if forbidden:
            model_output.unlink(missing_ok=True)
            result_code = 126
            stderr = "The provider emitted tooling outside the configured route. Raw diagnostics were retained."
        elif process.returncode == 124:
            stderr = "Formal reasoning deadline exceeded. " + stderr
        call.update({
            "status": "returned",
            "reported_tokens": usage[2] if usage is not None else None,
            "reported_web_events": sum(kind == "web_search" for kind, _ in events),
            "reported_web_actions": dict(Counter(action for (kind, _), action in events.items() if kind == "web_search")),
            "reported_forbidden_tools": forbidden,
            "returncode": result_code,
            "wall_seconds": round(monotonic() - started, 2),
        })
        self.update_receipt()
        return subprocess.CompletedProcess(invocation, result_code, stdout, stderr)


def emitted_urls(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if key == "source_url" and isinstance(item, str):
                yield item
            else:
                yield from emitted_urls(item)
    elif isinstance(value, list):
        for item in value:
            yield from emitted_urls(item)


def capture_sources(output: Path, native_paths: list[Path], allowed_hosts: list[str]) -> str:
    """Archive bounded after-run copies of citation targets without feeding them to OASIS."""
    class PublicRedirects(HTTPRedirectHandler):
        max_redirections = 2

        def redirect_request(self, req, fp, code, msg, headers, newurl):
            if not allowed_url(newurl, allowed_hosts):
                raise URLError("Redirect target was outside the frozen publisher scope.")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    destination = output / "source-capture"
    destination.mkdir(mode=0o700)
    urls = []
    for path in native_paths:
        if path.is_file():
            urls.extend(emitted_urls(json.loads(path.read_bytes())))
    urls = list(dict.fromkeys(urls))
    records = []
    remaining_bytes = SOURCE_BYTES
    deadline = monotonic() + SOURCE_SECONDS
    requests = 0
    opener = build_opener(PublicRedirects())
    for url in urls:
        record = {"url": url, "fetched_at": datetime.now(timezone.utc).isoformat()}
        records.append(record)
        remaining = deadline - monotonic()
        if not allowed_url(url, allowed_hosts):
            record["status"] = "out_of_scope"
            continue
        if requests >= SOURCE_LIMIT or remaining_bytes <= 0 or remaining <= 0:
            record["status"] = "archival_allowance_exhausted"
            continue
        requests += 1
        try:
            request = Request(url, headers={"User-Agent": "HIKARI scientific source verification"})
            with opener.open(request, timeout=min(6.0, remaining)) as response:
                record.update({
                    "resolved_url": response.geturl(),
                    "content_type": response.headers.get("Content-Type"),
                    "http_status": response.status,
                })
                if not allowed_url(response.geturl(), allowed_hosts):
                    record["status"] = "out_of_scope"
                    continue
                content = response.read(remaining_bytes + 1)
            if len(content) > remaining_bytes:
                remaining_bytes = 0
                record["status"] = "source_exceeds_remaining_archival_bytes"
                continue
            remaining_bytes -= len(content)
            saved = destination / f"source-{requests:02}.bin"
            saved.write_bytes(content)
            record.update({
                "status": "captured", "path": str(saved.relative_to(output)),
                "sha256": file_sha(saved), "bytes": len(content),
            })
        except (ValueError, URLError, OSError) as error:
            record.update({"status": "retrieval_failed", "error": str(error)})
    manifest = destination / "manifest.json"
    write_json(manifest, {
        "purpose": "Post-run publisher captures for source-first review. Provider view bytes are unavailable.",
        "request_attempts_excluding_redirects": requests,
        "captured_bytes": sum(row.get("bytes", 0) for row in records),
        "sources": records,
    })
    return str(manifest.relative_to(output))


def run(args) -> dict:
    from pdt_observer import __version__, harvest
    from pdt_observer.models import CountMethod

    root = args.oasis_root.resolve()
    verify_checkout(root, Path(inspect.getfile(harvest)))
    case, context = load_case(args.roster, args.roster_sha256, args.task_id)
    native = case["native"]
    output = args.output.resolve()
    output.mkdir(parents=True, mode=0o700)
    started = monotonic()
    manifest_path = output / "harvest_runs" / f"{args.task_id}.json"
    receipt = {
        "schema_version": 1, "task_id": args.task_id, "status": "started",
        "target": native["target"], "manifest_path": str(manifest_path.relative_to(output)),
        "route": "pinned_OASIS_native_harvest_with_public_live_search",
        "native_version": __version__, "native_commit": CHECKPOINT,
        "native_profile_set_sha256": file_sha(root / "profiles" / (native["profile_set"] + ".json")),
        "native_formula_catalog_sha256": file_sha(root / "profiles/pdt_formula_priorities.json"),
        "native_model_defaults_sha256": file_sha(root / "src/pdt_observer/agent_model_defaults.json"),
        "study_roster_sha256": args.roster_sha256,
        "model_requested": args.model, "max_calls": args.max_calls,
        "max_wall_seconds": args.wall_seconds, "stop_new_calls_at_reported_tokens": args.max_reported_tokens,
        "search_allowed_domains": case["discovery"]["allowed_domains"],
        "search_scope": "Shared publisher guidance in prompts. Provider domain filtering and provider-internal "
        "request counts are unavailable. A reported token stop applies between calls.",
        "reported_tokens_total": 0, "reasoning_calls": 0, "scientific_adjudication": "pending",
    }
    write_json(output / "receipt.json", receipt)
    try:
        receipt["codex_version"] = subprocess.check_output((args.codex_bin, "--version"), text=True).strip()
        runner = RecordedSearchRunner(
            output, context, args.model, args.max_calls, args.wall_seconds, args.max_reported_tokens, receipt,
        )
        manifest = harvest.run_harvest(
            root=output, country=native["country"], locality=native["locality"], profile_set_name=native["profile_set"],
            profile_id=native["facility_class"], count_method_override=CountMethod(native["count_method"]),
            run_id=args.task_id, target=native["target"], codex_bin=args.codex_bin, runner=runner,
        )
        payload = manifest.model_dump(mode="json")
        receipt.update({key: payload[key] for key in ("status", "validation_valid", "exit_code", "summary")})
        receipt["token_usage"] = {key: value for key, value in (payload["token_usage"] or {}).items() if key != "calls"}
        for key in ("lead_path", "source_ledger_path", "source_ledger_state_path", "activity_path"):
            native_path = payload.get(key)
            path = Path(native_path) if native_path else None
            receipt[key] = str(path.relative_to(output)) if path and path.is_file() else None
            if receipt[key]:
                receipt[key + "_sha256"] = file_sha(path)
    except Exception:
        receipt.update({"status": "harness_error", "error_path": "harness-error.log"})
        (output / receipt["error_path"]).write_text(traceback.format_exc(), encoding="utf-8")
    receipt["wall_seconds"] = round(monotonic() - started, 2)
    write_json(output / "receipt.json", receipt)
    try:
        source_paths = [
            output / receipt[key] for key in ("lead_path", "source_ledger_path") if receipt.get(key)
        ]
        source_paths.extend(sorted((output / "codex-calls").glob("*/native-model-output")))
        receipt["source_capture_manifest"] = capture_sources(
            output, source_paths, case["discovery"]["allowed_domains"],
        )
    except Exception:
        receipt["source_capture_error_path"] = "source-capture-error.log"
        (output / receipt["source_capture_error_path"]).write_text(traceback.format_exc(), encoding="utf-8")
    write_json(output / "receipt.json", receipt)
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oasis-root", type=Path, required=True)
    parser.add_argument("--roster", type=Path, required=True)
    parser.add_argument("--roster-sha256", required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--codex-bin", default=os.environ.get("CODEX_BIN", "codex"))
    parser.add_argument("--model", required=True)
    parser.add_argument("--max-calls", type=int, choices=range(1, 9), required=True)
    parser.add_argument("--max-reported-tokens", type=int, required=True)
    parser.add_argument("--wall-seconds", type=float, required=True)
    parser.add_argument("--authorize-public-live-search", action="store_true", required=True)
    args = parser.parse_args()
    if not 1 <= args.wall_seconds <= 360 or args.max_reported_tokens < 1:
        parser.error("Use a positive token allowance and a wall ceiling from 1 through 360 seconds.")
    receipt = run(args)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    if receipt["status"] == "harness_error":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
