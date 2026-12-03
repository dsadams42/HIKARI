# Phase I Codex artifact workflow rehearsals

On December 3, 2026, two authorized Codex CLI 0.147.0 requests used fictional task objectives, abstract artifact ports, and the HIKARI capability catalog. Each request used the unpinned CLI default model, a read-only ephemeral session with native tools disabled, and a budget of one reasoning call, zero tool calls, zero retries, and 120 seconds. The requests contained no source data. Both sessions made zero acquisition calls.

| Case | Result | Reported tokens, input / output | Elapsed |
| --- | --- | --- | --- |
| Two-step coverage plan and acquisition brief | Structured response remained unresolved. It included a launch authorization question and used four input or deliverable names inconsistent with the artifact contracts. | 13,371 / 642 | 15.063 s, monotonic clock |
| Single-step coverage plan, after a worked binding example was added | The proposal bound `coverage_counts` to the capability input `coverage_summary`, set `limit` to 4, and declared `ranked_for_review` from `rank_gaps.plan`. The exact draft compiled to input binding, gap ranking, and human review. | 13,589 / 138 | 5.414 s, estimated from request and response log timestamps |

Both runs reported zero cached input tokens. The cases differ in graph size and provider requirements, so the outcomes do not isolate the effect of the prompt change.

## Recorded evidence

The run directories are local, ignored artifacts. Each contains the typed brief, backend request and response, formulation result, and provenance. The second also contains the exact candidate, compile-only preview, offline pilot fixture, and reviewed export. [Capability inventory](capability_inventory.json)

- Two-step draft with unresolved bindings. [Provenance](../runs/capability-expansion-20261203T131646Z-597da62e/provenance.json) · [Offline binding diagnosis](../runs/capability-expansion-20261203T131646Z-597da62e/offline-diagnosis.json)
- Single-step draft and compile-only preview. [Provenance](../runs/capability-expansion-20261203T131932Z-e040f10e/provenance.json) · [Candidate package](../runs/capability-expansion-20261203T131932Z-e040f10e/candidate-package.json) · [Compiled graph](../runs/capability-expansion-20261203T131932Z-e040f10e/compile-only-preview.json)
- Offline pilot of the unchanged single-step candidate. [Provenance](../runs/capability-expansion-20261203T131932Z-e040f10e/offline-execution/provenance.json) · [Fictional counts](../runs/capability-expansion-20261203T131932Z-e040f10e/offline-execution/coverage-counts.csv) · [Reviewed export](../runs/capability-expansion-20261203T131932Z-e040f10e/offline-execution/ranked-for-review.json)

## Offline pilot

The second candidate had SHA-256 `6fd0654fb269dd49079b17ba870ae10c8c18c21faa8f1fb2234e3bdb30f1810b`. The compile-only harness initially omitted the required `ScientificTask.parameters` field. The local preview was rebuilt with `parameters={}` from the saved response. The submitted response and package were unchanged.

The unchanged package received bounded pilot authorization in a separate local lifecycle registry. Seven fictional count rows produced four ranked gaps. The hand-checked expected and observed results were Pollen West with 12 missing labels, Fern Yard with 7, Orchid House with 6, and Moss Bed with 4. One gap fell outside the four-result limit, one row met its target, and one row had an empty eligible population. Export was blocked while the artifact was awaiting review. After the fixture results and input lineage were checked, the accepted export matched the persisted draft. The workflow recorded zero reasoning and tool calls. This was a development fixture check.

The [tracked coverage example](../examples/artifact-workflows/coverage/package.json) preserves the successful candidate and synthetic counts. The [runbook](operator_runbook.md#artifact-workflows) reproduces the preview, approval, pause, resume, review and export without either ignored run directory or a Codex call.

## Reproducing the checks

The live rehearsals began with `codex --version` and `codex login status`. The Python capture harnesses were supplied to `.venv/Scripts/python.exe -` through PowerShell standard input and were not saved as standalone scripts. They invoked `propose_artifact_workflow` with `CodexCliBackend` and saved the exact outbound `ReasoningRequest`, structured response, available token usage, and event types. A newly authorized model repeat can load an archived request with `ReasoningRequest.model_validate_json`, create the same `CodexCliConfig` with `model=None` and `timeout_seconds=120`, and dispatch it once via `CodexCliBackend.reason`. The default model and a new response can vary. The current formulation entry point uses the current catalog and prompt.

The compile-only result can be checked without a backend call from the saved package.

```powershell
@'
from pathlib import Path

from hikari.compiler.compiler import ProjectExecutionCompiler
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.core.capability_registry import default_capability_registry
from hikari.projects.loader import load_project_package, package_digest

run = Path("runs/capability-expansion-20261203T131932Z-e040f10e")
package = load_project_package(run / "candidate-package.json")
task = ScientificTask(task_id="artifact-preview", objective=package.objective, parameters={})
result = ProjectExecutionCompiler(default_capability_registry()).compile(
    package, task, approval=ExecutionApproval.EXPERIMENTAL,
)
assert package_digest(package) == "6fd0654fb269dd49079b17ba870ae10c8c18c21faa8f1fb2234e3bdb30f1810b"
assert result.workflow is not None
assert [operation.operation_id for operation in result.workflow.operations] == [
    "artifact-inputs", "rank_gaps", "artifact-review",
]
'@ | uv run python -
```

The local pilot can be inspected through its saved HIKARI run data.

```powershell
uv run hikari artifacts status --workspace runs/capability-expansion-20261203T131932Z-e040f10e/offline-execution/workspace --run-id codex-formulated-coverage
uv run python scripts/capability_inventory.py --check
```
