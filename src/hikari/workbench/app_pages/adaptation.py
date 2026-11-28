from __future__ import annotations

import json

import streamlit as st

from hikari.adaptation.single_pass import AdaptationError, SinglePassAdapter
from hikari.core.capabilities import IMPLEMENTED_CAPABILITIES
from hikari.core.capability_registry import default_capability_registry
from hikari.persistence.database import Database
from hikari.initialization.formulation import FormulationError, ProjectFormulationService
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.initialization.service import ProjectInitializationService
from hikari.projects.lifecycle import PackageLifecycleRegistry, PackageState
from hikari.projects.loader import load_project_package, package_digest
from hikari.workbench.shared import (
    codex_backend,
    ingest_project,
    list_projects,
    package_paths,
    project_root,
)


projects = list_projects()
if not projects:
    st.info("Add demonstrations before starting adaptation.", icon=":material/info:")
    st.stop()

project_id = st.selectbox(
    "Project",
    projects,
    index=projects.index(st.session_state.selected_project)
    if st.session_state.selected_project in projects
    else 0,
    key="adaptation_project",
)
st.session_state.selected_project = project_id
root = project_root(project_id)
request_path = root / "initialization-request.json"
initialization_request = (
    ProjectInitializationRequest.model_validate_json(
        request_path.read_text(encoding="utf-8")
    )
    if request_path.is_file()
    else None
)
if initialization_request is not None:
    st.info(
        f"Initialization mode: {initialization_request.mode.value.replace('_', ' ')}",
        icon=":material/route:",
    )

with st.form("adaptation_run", border=True):
    project_name = st.text_input(
        "Scientific project name",
        value=project_id.replace("-", " ").title(),
        key="adaptation_project_name",
    )
    model = st.text_input(
        "Codex model override",
        help="Leave blank to use the locally configured Codex default.",
        key="adaptation_model",
    )
    authorized = st.checkbox(
        "I authorize transfer of these synthetic or approved demonstration summaries to Codex.",
        key="adaptation_authorized",
    )
    adapt = st.form_submit_button(
        "Begin bounded project initialization",
        type="primary",
        icon=":material/psychology:",
        width="stretch",
    )

if adapt:
    try:
        backend = codex_backend(
            root,
            authorized=authorized,
            model=model or None,
        )
        capabilities = default_capability_registry()
        with st.spinner("Learning an inspectable candidate package…"):
            if initialization_request is None:
                collection = ingest_project(project_id)
                outcome = SinglePassAdapter(backend, capabilities).adapt(
                    collection,
                    project_name=project_name,
                    output_directory=root / "adaptation-current",
                )
                report_payload = outcome.report.model_dump(mode="json")
            else:
                collection = (
                    ingest_project(project_id)
                    if initialization_request.mode
                    in {OnboardingMode.DEMONSTRATION_DRIVEN, OnboardingMode.HYBRID}
                    else None
                )
                initialized = ProjectInitializationService(
                    formulation_service=ProjectFormulationService(backend, capabilities),
                    demonstration_adapter=SinglePassAdapter(backend, capabilities),
                ).initialize(initialization_request, collection=collection)
                destination = root / "initialization-current"
                destination.mkdir(parents=True, exist_ok=True)
                (destination / "project-package.json").write_text(
                    json.dumps(
                        initialized.package.model_dump(mode="json"),
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                (destination / "knowledge-ledger.json").write_text(
                    json.dumps(
                        initialized.ledger.model_dump(mode="json"),
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                report_payload = {
                    "mode": initialized.mode.value,
                    "formulation": initialized.formulation_report.model_dump(mode="json")
                    if initialized.formulation_report is not None
                    else None,
                    "adaptation": initialized.adaptation_report.model_dump(mode="json")
                    if initialized.adaptation_report is not None
                    else None,
                }
    except (AdaptationError, FormulationError, OSError, ValueError) as exc:
        st.error(str(exc), title="Adaptation did not complete")
    else:
        st.success(
            "Candidate package and knowledge ledger were generated.",
            title="Adaptation complete",
            icon=":material/check_circle:",
        )
        st.json(report_payload, expanded=False)

packages = package_paths(project_id)
if packages:
    st.subheader("Project-package library", icon=":material/library_books:")
    selected_path = st.selectbox(
        "Package file", packages, format_func=lambda path: str(path.relative_to(root))
    )
    package = load_project_package(selected_path)
    st.table(
        [
            {"Attribute": "Project", "Information": package.name},
            {"Attribute": "Version", "Information": package.package_version},
            {"Attribute": "Digest", "Information": package_digest(package)},
            {
                "Attribute": "Required capabilities",
                "Information": ", ".join(package.required_capabilities),
            },
            {
                "Attribute": "Unresolved requirements",
                "Information": str(len(package.unresolved)),
            },
            {
                "Attribute": "Capability gaps",
                "Information": str(len(package.capability_gaps)),
            },
        ],
        border="horizontal",
        width="content",
        alt="Selected project package summary",
    )
    with st.expander("Inspect package knowledge", icon=":material/visibility:"):
        st.json(package.model_dump(mode="json"), expanded=False)

    actor = st.text_input("Local reviewer identifier", key="package_reviewer")
    rationale = st.text_input(
        "Approval rationale",
        key="package_rationale",
        placeholder="Approved for supervised synthetic experimentation.",
    )
    if st.button(
        "Approve and select for supervised experimentation",
        icon=":material/verified:",
        type="primary",
        key="approve_package",
        disabled=not actor or not rationale,
    ):
        try:
            lifecycle = PackageLifecycleRegistry(Database(root / "lifecycle.sqlite3"))
            descriptor = lifecycle.register(package)
            if descriptor.state is PackageState.CANDIDATE:
                descriptor = lifecycle.validate(
                    descriptor.package_digest, actor=actor, rationale=rationale
                )
            if descriptor.state is PackageState.VALIDATED:
                available_capabilities = set(IMPLEMENTED_CAPABILITIES)
                if package.location_resolution_policy is not None:
                    available_capabilities.add("geocoding")
                descriptor = lifecycle.mark_executable(
                    descriptor.package_digest,
                    available_capabilities=available_capabilities,
                    actor=actor,
                    rationale=rationale,
                )
            if descriptor.state is PackageState.EXECUTABLE:
                descriptor = lifecycle.approve(
                    descriptor.package_digest, actor=actor, rationale=rationale
                )
            lifecycle.select_for_execution(
                descriptor.package_digest, actor=actor, rationale=rationale
            )
        except (OSError, ValueError, RuntimeError) as exc:
            st.error(str(exc), title="Package approval failed")
        else:
            st.success(
                f"Package {package.package_version} is active for supervised experiments.",
                title="Package selected",
            )
