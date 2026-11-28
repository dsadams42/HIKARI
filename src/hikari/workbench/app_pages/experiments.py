from __future__ import annotations

import json
import os
import shutil
import uuid

import pandas as pd
import streamlit as st

from hikari.acquisition.base import AcquisitionProvider
from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.firecrawl import FirecrawlConfig, FirecrawlProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.application.experiments import ComparativeExperimentService
from hikari.evaluation.acquisition_providers import (
    AcquisitionComparisonCase,
    compare_acquisition_providers,
    write_acquisition_provider_report,
)
from hikari.evaluation.matching import MatchingConfig
from hikari.evaluation.treatments import (
    ExperimentTreatment,
    TreatmentBudget,
    TreatmentOutput,
    TreatmentSpec,
)
from hikari.workbench.shared import PROJECT_ROOT, workbench_root

portfolio_root = PROJECT_ROOT / "benchmarks" / "synthetic"
manifests: list[dict[str, object]] = []
for path in sorted(portfolio_root.glob("*/manifest.json")):
    payload = json.loads(path.read_text(encoding="utf-8"))
    manifests.append(
        {
            "domain": path.parent.name,
            "adaptation pairs": payload.get("adaptation_pair_count", 0),
            "development tasks": payload.get("development_task_count", 0),
            "holdout tasks": payload.get("holdout_task_count", 0),
            "independently authored": payload.get("independently_authored", False),
        }
    )

st.subheader("Synthetic scientific portfolio", icon=":material/science:")
st.caption(
    "These agent-authored fixtures support integration and regression testing. "
    "They are not independent evidence of scientific generalization."
)
st.dataframe(
    pd.DataFrame(manifests),
    hide_index=True,
    width="stretch",
)

st.subheader("Controlled treatment infrastructure", icon=":material/experiment:")
st.warning(
    "This check exercises treatment isolation, record matching, metric calculation, "
    "and report export using controlled executor outputs. It does not measure Codex "
    "scientific performance.",
    title="Infrastructure check",
)

if st.button(
    "Run four-treatment infrastructure check",
    type="primary",
    icon=":material/play_arrow:",
    key="run_controlled_experiment",
):
    task = {"region": "synthetic-north"}
    evidence = ({"fragment_id": "f-1", "content": "Synthetic value 4."},)
    output_schema = {"type": "object"}
    budget = TreatmentBudget(max_reasoning_calls=2, max_tool_calls=1)
    specs = (
        TreatmentSpec(
            treatment=ExperimentTreatment.T1_SCHEMA_ONLY,
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T2_RAW_DEMONSTRATIONS,
            demonstrations=(
                {"input": {"region": "synthetic-south"}, "outputs": [{"value": 3}]},
            ),
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T3_LEARNED_PACKAGE,
            project_package={"package_digest": "a" * 64},
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
        TreatmentSpec(
            treatment=ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE,
            project_package={"package_digest": "b" * 64},
            task=task,
            evidence=evidence,
            output_schema=output_schema,
            budget=budget,
        ),
    )

    def controlled_output(
        records: tuple[dict[str, object], ...], *, reasoning_calls: int = 1
    ):
        def execute(_: dict[str, object]) -> TreatmentOutput:
            return TreatmentOutput(
                records=records,
                reasoning_calls=reasoning_calls,
                tool_calls=0,
                runtime_seconds=0.0,
            )

        return execute

    supported: dict[str, object] = {
        "entity_id": "synthetic-station-1",
        "value": 4.0,
        "evidence_fragment_ids": ["f-1"],
        "supported": True,
    }
    experiment_id = f"workbench-check-{uuid.uuid4().hex[:12]}"
    destination = workbench_root() / "evaluations" / experiment_id
    result = ComparativeExperimentService().run(
        experiment_id=experiment_id,
        partition="development",
        specs=specs,
        executors={
            ExperimentTreatment.T1_SCHEMA_ONLY: controlled_output(()),
            ExperimentTreatment.T2_RAW_DEMONSTRATIONS: controlled_output(
                ({**supported, "value": 4.5},)
            ),
            ExperimentTreatment.T3_LEARNED_PACKAGE: controlled_output((supported,)),
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: controlled_output(
                (supported,), reasoning_calls=0
            ),
        },
        references=({
            "entity_id": "synthetic-station-1", "value": 4.0, "evidence_fragment_ids": ["f-1"],
        },),
        matching=MatchingConfig(
            key_fields=("entity_id",),
            evaluated_fields=("value",),
            numerical_tolerances={"value": 0.01},
        ),
        destination=destination,
        package_associations={
            ExperimentTreatment.T3_LEARNED_PACKAGE: "a" * 64,
            ExperimentTreatment.T5_EXPLICIT_RULE_REFERENCE: "b" * 64,
        },
        limitations=(
            "Controlled executor outputs verify evaluation plumbing only; they do not "
            "measure scientific performance.",
        ),
    )
    rows = [
        {"treatment": treatment, **metrics.model_dump(mode="json")}
        for treatment, metrics in result.metrics.items()
    ]
    st.success(f"Wrote inspectable reports to {destination}")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.json(result.model_dump(mode="json"), expanded=False)


st.subheader("Acquisition provider comparison", icon=":material/travel_explore:")
st.caption(
    "Run identical approved public search objectives through separately labelled providers. "
    "These discovery metrics are not combined with scientific correctness metrics."
)
with st.form("acquisition_provider_comparison", border=True):
    queries = st.text_area(
        "Approved public search queries (one per line)",
        placeholder="site:usgs.gov public land cover dataset",
        key="acquisition_comparison_queries",
    )
    relevant_json = st.text_area(
        "Relevant URLs by query (optional JSON object)",
        value="{}",
        key="acquisition_comparison_relevance",
        help="Map each exact query to a list of evaluator-declared relevant public URLs.",
    )
    allowed_domains = st.text_input(
        "Allowed domains",
        placeholder="usgs.gov, data.gov",
        key="acquisition_comparison_domains",
    )
    include_codex = st.checkbox("Include Codex web", value=True)
    authorize_codex = st.checkbox(
        "Authorize Codex live web requests for this comparison",
        key="authorize_comparison_codex_web",
    )
    include_firecrawl = st.checkbox("Include Firecrawl")
    authorize_firecrawl = st.checkbox(
        "Authorize Firecrawl live requests for this comparison",
        key="authorize_comparison_firecrawl",
    )
    result_limit = st.number_input(
        "Results per query",
        min_value=1,
        max_value=10,
        value=3,
        key="acquisition_comparison_limit",
    )
    run_provider_comparison = st.form_submit_button(
        "Run acquisition comparison",
        key="run_acquisition_provider_comparison",
        type="primary",
    )

if run_provider_comparison:
    try:
        query_values = tuple(line.strip() for line in queries.splitlines() if line.strip())
        if not query_values:
            raise ValueError("at least one approved public search query is required")
        relevance = json.loads(relevant_json)
        if not isinstance(relevance, dict):
            raise ValueError("relevant URLs must be a JSON object")
        domains = tuple(item.strip() for item in allowed_domains.split(",") if item.strip())
        cases = tuple(
            AcquisitionComparisonCase(
                case_id=f"query-{index:03d}",
                query=query,
                relevant_uris=frozenset(str(uri) for uri in relevance.get(query, [])),
                limit=int(result_limit),
            )
            for index, query in enumerate(query_values, start=1)
        )
        budget = AcquisitionBudget(
            max_requests=len(cases),
            max_results=len(cases) * int(result_limit),
            max_bytes=1_000_000,
        )
        experiment_id = f"acquisition-comparison-{uuid.uuid4().hex[:12]}"
        destination = workbench_root() / "evaluations" / experiment_id
        providers: dict[str, AcquisitionProvider] = {}
        if include_codex:
            executable = shutil.which("codex")
            if executable is None:
                raise ValueError("Codex CLI is not on PATH")
            providers["codex_web"] = CodexWebSearchProvider(
                CodexWebConfig(
                    executable=executable,
                    scratch_root=destination / "codex-web-scratch",
                    external_transfer_authorized=authorize_codex,
                    allowed_domains=domains,
                ),
                cache_root=destination / "codex-web-cache",
                budget=budget,
            )
        if include_firecrawl:
            providers["firecrawl"] = FirecrawlProvider(
                FirecrawlConfig(
                    api_key=os.environ.get("FIRECRAWL_API_KEY"),
                    external_transfer_authorized=authorize_firecrawl,
                ),
                cache_root=destination / "firecrawl-cache",
                budget=budget,
            )
        if not providers:
            raise ValueError("select at least one acquisition provider")
        comparison = compare_acquisition_providers(
            experiment_id=experiment_id,
            cases=cases,
            providers=providers,
        )
        paths = write_acquisition_provider_report(comparison, destination)
    except (OSError, TypeError, ValueError) as exc:
        st.error(str(exc), title="Acquisition comparison failed")
    else:
        st.success(f"Wrote acquisition comparison to {paths.json_path}")
        st.json(comparison.model_dump(mode="json"), expanded=False)

