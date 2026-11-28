from __future__ import annotations

import json
import shutil
import uuid

import pandas as pd
import streamlit as st

from hikari.acquisition.codex_web import CodexWebConfig, CodexWebSearchProvider
from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.collection.models import CollectionBudget, CollectionRun
from hikari.collection.service import CollectionCoordinator
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.discovery.service import DiscoveryObjective
from hikari.geocoding.nominatim import NominatimConfig, NominatimProvider
from hikari.persistence.database import Database
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.workbench.shared import (
    PROJECT_ROOT,
    codex_backend,
    list_projects,
    media_type,
    project_root,
)
from hikari.workbench.viewmodels import (
    collection_operator_summary,
    spatial_coverage_svg,
)

projects = list_projects()
if not projects:
    st.info("Onboard a project before launching a scientific task.")
    st.stop()

project_id = st.selectbox(
    "Project",
    projects,
    index=projects.index(st.session_state.selected_project)
    if st.session_state.selected_project in projects
    else 0,
    key="collection_project",
)
st.session_state.selected_project = project_id
root = project_root(project_id)
try:
    lifecycle = PackageLifecycleRegistry(Database(root / "lifecycle.sqlite3"))
    active_descriptor = lifecycle.active(project_id)
    active_package = lifecycle.load(active_descriptor.package_digest)
except KeyError:
    st.warning(
        "No approved package is selected. Approve and select a package before collection.",
        title="Approved package required",
    )
    st.stop()
if active_descriptor.state not in {
    PackageState.APPROVED_SUPERVISED,
    PackageState.FROZEN_EVALUATION,
}:
    st.error(
        f"The selected package is {active_descriptor.state.value}, not approved for execution.",
        title="Package approval invalid",
    )
    st.stop()

st.caption(
    f"Active package: {active_package.package_version} · "
    f"{active_descriptor.package_digest[:12]} · {active_descriptor.state.value}"
)
mode = st.segmented_control(
    "Acquisition mode",
    ["Local", "Replay", "Codex web"],
    default="Local",
    key="collection_mode",
)
replay_corpora = tuple(sorted((PROJECT_ROOT / "benchmarks" / "synthetic").glob("*/replay_corpus.json")))
replay_corpus = None
if mode == "Replay":
    replay_corpus = st.selectbox(
        "Controlled discovery corpus",
        replay_corpora,
        format_func=lambda path: path.parent.name.replace("_", " ").title(),
        key="collection_replay_corpus",
    )
elif mode == "Codex web":
    st.info(
        "Codex web uses the locally authenticated Codex CLI for bounded live search. "
        "Results are provisional model-mediated evidence and require review.",
        title="Live Codex acquisition",
    )

with st.form("scientific_task", border=True):
    task_id = st.text_input(
        "Task identifier",
        value=f"task-{uuid.uuid4().hex[:10]}",
        key="collection_task_id",
    )
    objective = st.text_area(
        "Scientific objective",
        key="collection_objective",
        placeholder="Describe the previously unseen scientific collection task.",
    )
    parameters = st.text_area(
        "Task parameters (JSON object)",
        value="{}",
        key="collection_parameters",
        height=120,
    )
    evidence_files = st.file_uploader(
        "Local or cached evidence",
        type=["txt", "md", "html", "csv", "json", "pdf"],
        accept_multiple_files=True,
        key="collection_evidence",
        max_upload_size=50,
        disabled=mode != "Local",
    )
    terminology = st.text_input(
        "Discovery terminology",
        placeholder="environmental synthetic",
        key="collection_terminology",
        disabled=mode not in {"Replay", "Codex web"},
        help="Comma-separated project terms used to construct discovery queries.",
    )
    preferred_categories = st.text_input(
        "Preferred source categories",
        placeholder="institutional_report",
        key="collection_categories",
        disabled=mode not in {"Replay", "Codex web"},
    )
    allowed_domains = st.text_input(
        "Allowed web domains",
        placeholder="usgs.gov, data.gov",
        key="collection_codex_web_domains",
        disabled=mode != "Codex web",
        help="Optional comma-separated allowlist for Codex web results and retrievals.",
    )
    max_rounds = st.number_input(
        "Maximum acquisition rounds",
        min_value=1,
        max_value=10,
        value=3,
        step=1,
        key="collection_max_rounds",
        disabled=mode not in {"Replay", "Codex web"},
    )
    model = st.text_input(
        "Codex model override",
        key="collection_model",
        help="Leave blank to use the locally configured Codex default.",
    )
    authorized = st.checkbox(
        "I authorize transfer of this synthetic or approved evidence to Codex.",
        key="collection_authorized",
    )
    authorize_codex_web = st.checkbox(
        "I authorize these search objectives and public URLs for Codex live web access.",
        key="collection_authorize_codex_web",
        disabled=mode != "Codex web",
    )
    location_policy = active_package.location_resolution_policy
    if location_policy is not None:
        authorize_geocoding = st.checkbox(
            "I authorize sending this task’s source-backed location queries to Nominatim.",
            key="collection_authorize_geocoding",
        )
        geocoding_user_agent = st.text_input(
            "Geocoding User-Agent", key="collection_geocoding_user_agent",
            help="Identify this application and provide an operator contact.",
        )
    run = st.form_submit_button(
        "Launch supervised task",
        type="primary",
        icon=":material/play_arrow:",
        width="stretch",
    )

if run:
    try:
        parsed_parameters = json.loads(parameters)
        if not isinstance(parsed_parameters, dict):
            raise ValueError("task parameters must be a JSON object")
        if not objective.strip():
            raise ValueError("a scientific objective is required")
        if mode == "Local" and not evidence_files:
            raise ValueError("local execution requires at least one evidence file")
        if mode == "Replay" and (replay_corpus is None or not terminology.strip()):
            raise ValueError("replay execution requires a corpus and discovery terminology")
        if mode == "Codex web" and not terminology.strip():
            raise ValueError("Codex web execution requires discovery terminology")
        backend = codex_backend(
            root / "execution",
            authorized=authorized,
            model=model or None,
        )
        geocoding_provider = None
        if location_policy is not None:
            if not authorize_geocoding or not geocoding_user_agent.strip():
                raise ValueError("the package requires geocoding authorization and an identifying User-Agent")
            geocoding_provider = NominatimProvider(
                NominatimConfig(
                    user_agent=geocoding_user_agent.strip(),
                    external_transfer_authorized=True,
                ),
                cache_root=root / "execution" / "geocoding-cache",
            )
        application = ResearchApplication(
            root / "execution",
            extraction_backend=backend,
            geocoding_provider=geocoding_provider,
            lifecycle_registry=lifecycle,
        )
        task = ScientificTask(
            task_id=task_id,
            objective=objective.strip(),
            parameters=parsed_parameters,
        )
        run_id = f"run-{uuid.uuid4().hex[:16]}"
        with st.spinner("Executing bounded scientific workflow…"):
            if mode in {"Replay", "Codex web"}:
                acquisition_budget = AcquisitionBudget(
                    max_requests=10,
                    max_results=20,
                    max_bytes=2_000_000,
                )
                if mode == "Replay":
                    if replay_corpus is None:
                        raise ValueError("replay corpus selection is unavailable")
                    provider = ReplayAcquisitionProvider(
                        replay_corpus,
                        cache_root=root / "execution" / "acquisition-cache",
                        budget=acquisition_budget,
                    )
                else:
                    executable = shutil.which("codex")
                    if executable is None:
                        raise ValueError("Codex CLI is not on PATH")
                    provider = CodexWebSearchProvider(
                        CodexWebConfig(
                            executable=executable,
                            scratch_root=root / "execution" / "codex-web-scratch",
                            external_transfer_authorized=authorize_codex_web,
                            model=model or None,
                            allowed_domains=tuple(
                                item.strip()
                                for item in allowed_domains.split(",")
                                if item.strip()
                            ),
                        ),
                        cache_root=root
                        / "execution"
                        / "acquisition-cache"
                        / "codex-web",
                        budget=acquisition_budget,
                    )
                collection_id = f"collection-{uuid.uuid4().hex[:16]}"
                collection_result = CollectionCoordinator(application).start(
                    active_package,
                    task,
                    provider=provider,
                    objective=DiscoveryObjective(
                        scientific_need=objective.strip(),
                        terminology=tuple(
                            item.strip() for item in terminology.split(",") if item.strip()
                        ),
                        preferred_source_categories=tuple(
                            item.strip()
                            for item in preferred_categories.split(",")
                            if item.strip()
                        ),
                        required_attributes=(
                            active_package.coverage_objective.required_attributes
                            if active_package.coverage_objective is not None
                            else ()
                        ),
                    ),
                    collection_id=collection_id,
                    approval=ExecutionApproval.APPROVED,
                    budget=CollectionBudget(
                        max_rounds=int(max_rounds),
                        max_follow_up_objectives=5,
                        max_reasoning_calls=int(max_rounds) * 5,
                        max_tool_calls=(
                            int(max_rounds) * location_policy.max_lookups
                            if location_policy is not None else 0
                        ),
                        max_acquisition_requests=10,
                        max_acquisition_results=20,
                        max_acquisition_bytes=2_000_000,
                    ),
                )
                st.session_state.last_collection_id = collection_result.collection_id
                if collection_result.rounds:
                    last_scientific_run = next(
                        (item.workflow_run_id for item in reversed(collection_result.rounds)
                         if item.workflow_run_id is not None),
                        None,
                    )
                    if last_scientific_run is not None:
                        st.session_state.last_run_id = last_scientific_run
                result = collection_result
            else:
                evidence = tuple(
                    EvidenceInput(
                        source_uri=f"upload://{item.name}",
                        media_type=media_type(item.name),
                        content=item.getvalue(),
                        metadata={"operator_uploaded": True, "filename": item.name},
                    )
                    for item in evidence_files
                )
                result = application.execute_local(
                    active_package,
                    task,
                    evidence,
                    run_id=run_id,
                    approval=ExecutionApproval.APPROVED,
                )
    except (OSError, TypeError, ValueError) as exc:
        st.error(str(exc), title="Scientific task failed")
    else:
        if isinstance(result, CollectionRun):
            st.success(
                f"Collection {result.collection_id} reached {result.state.value} after {len(result.rounds)} round(s).",
                title="Repeated scientific collection recorded",
                icon=":material/check_circle:",
            )
            summary = collection_operator_summary(result)
            st.subheader("Collection progress", icon=":material/grid_view:")
            state, rounds, selected, stop = st.columns(4)
            state.metric("State", summary["state"])
            rounds.metric("Rounds", summary["round_count"])
            selected.metric(
                "Selected cell", summary["selected_cell_id"] or "Not yet targeted"
            )
            stop.metric("Stop reason", summary["stop_reason"] or "Still running")
            spatial = (
                result.rounds[-1].coverage_report.spatial_report
                if result.rounds
                else None
            )
            if spatial is not None:
                spatial_summary = summary["spatial_coverage"]
                st.caption(
                    f"Policy {spatial.policy_id} v{spatial.policy_version} · "
                    f"{spatial.analysis_crs} · {spatial.covered_cell_count} covered · "
                    f"{spatial.gap_cell_count} gaps"
                )
                st.html(spatial_coverage_svg(spatial))
                if spatial_summary["ranked_targets"]:
                    st.markdown("#### Ranked spatial follow-up targets")
                    st.dataframe(
                        pd.DataFrame(spatial_summary["ranked_targets"]),
                        hide_index=True,
                        alt="Ranked spatial cells requiring follow-up collection",
                    )
                for warning in spatial.warnings:
                    st.warning(warning, title="Spatial coverage warning")
            st.markdown("#### Collection round history")
            st.dataframe(
                pd.DataFrame(summary["rounds"]),
                hide_index=True,
                alt="Repeated scientific collection round history",
            )
            with st.expander("Inspect complete collection record"):
                st.json(result.model_dump(mode="json"), expanded=False)
        else:
            st.session_state.last_run_id = result.workflow.run_id
            st.success(
                f"Run {result.workflow.run_id} reached {result.workflow.state.value}.",
                title="Scientific workflow recorded",
                icon=":material/check_circle:",
            )
            st.json(result.workflow.model_dump(mode="json"), expanded=False)
