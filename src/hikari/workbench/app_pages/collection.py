from __future__ import annotations

import json
import uuid

import streamlit as st

from hikari.acquisition.models import AcquisitionBudget
from hikari.acquisition.replay import ReplayAcquisitionProvider
from hikari.application.services import EvidenceInput, ResearchApplication
from hikari.compiler.models import ExecutionApproval, ScientificTask
from hikari.discovery.service import DiscoveryObjective
from hikari.projects.loader import load_project_package
from hikari.workbench.shared import (
    PROJECT_ROOT,
    codex_backend,
    list_projects,
    media_type,
    package_paths,
    project_root,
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
packages = package_paths(project_id)
if not packages:
    st.warning(
        "No learned package is available. Run adaptation before collection.",
        title="Package required",
    )
    st.stop()

package_path = st.selectbox(
    "Project package",
    packages,
    format_func=lambda path: str(path.relative_to(root)),
    key="collection_package",
)
mode = st.segmented_control(
    "Acquisition mode",
    ["Local", "Replay", "Live"],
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
elif mode == "Live":
    st.warning(
        "Live acquisition is not enabled in the workbench without an explicitly authorized "
        "provider. Use Local or Replay mode; no external request will be made.",
        title="Live mode blocked",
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
        disabled=mode != "Replay",
        help="Comma-separated project terms used by deterministic replay discovery.",
    )
    preferred_categories = st.text_input(
        "Preferred source categories",
        placeholder="institutional_report",
        key="collection_categories",
        disabled=mode != "Replay",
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
    run = st.form_submit_button(
        "Launch supervised task",
        type="primary",
        icon=":material/play_arrow:",
        width="stretch",
        disabled=mode == "Live",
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
        backend = codex_backend(
            root / "execution",
            authorized=authorized,
            model=model or None,
        )
        application = ResearchApplication(
            root / "execution", extraction_backend=backend
        )
        task = ScientificTask(
            task_id=task_id,
            objective=objective.strip(),
            parameters=parsed_parameters,
        )
        run_id = f"run-{uuid.uuid4().hex[:16]}"
        with st.spinner("Executing bounded scientific workflow…"):
            if mode == "Replay":
                if replay_corpus is None:
                    raise ValueError("replay corpus selection is unavailable")
                provider = ReplayAcquisitionProvider(
                    replay_corpus,
                    cache_root=root / "execution" / "acquisition-cache",
                    budget=AcquisitionBudget(
                        max_requests=10,
                        max_results=20,
                        max_bytes=2_000_000,
                    ),
                )
                discovery_result = application.execute_discovery(
                    load_project_package(package_path),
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
                    ),
                    run_id=run_id,
                    approval=ExecutionApproval.EXPERIMENTAL,
                )
                result = discovery_result.execution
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
                    load_project_package(package_path),
                    task,
                    evidence,
                    run_id=run_id,
                    approval=ExecutionApproval.EXPERIMENTAL,
                )
    except (OSError, TypeError, ValueError) as exc:
        st.error(str(exc), title="Scientific task failed")
    else:
        st.session_state.last_run_id = result.workflow.run_id
        st.success(
            f"Run {result.workflow.run_id} reached {result.workflow.state.value}.",
            title="Scientific workflow recorded",
            icon=":material/check_circle:",
        )
        st.json(result.workflow.model_dump(mode="json"), expanded=False)
