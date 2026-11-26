from __future__ import annotations

import streamlit as st

from hikari.demonstrations.ingestion import DemonstrationIngestionError
from hikari.initialization.models import OnboardingMode, ProjectInitializationRequest
from hikari.workbench.shared import (
    save_demonstration_pair,
    save_initialization_request,
)


MODE_LABELS = {
    "Learn from examples": OnboardingMode.DEMONSTRATION_DRIVEN,
    "Start with an objective": OnboardingMode.OBJECTIVE_DRIVEN,
    "Combine both": OnboardingMode.HYBRID,
}

st.markdown(
    "Teach HIKARI from prior work, begin with a new scientific objective, or combine "
    "both sources of project knowledge. Every route produces the same inspectable "
    "project-package representation."
)
mode_label = st.segmented_control(
    "Project initialization mode",
    list(MODE_LABELS),
    default="Learn from examples",
    key="onboarding_mode",
    persist_state="session",
)
mode = MODE_LABELS[mode_label or "Learn from examples"]
uses_objective = mode in {OnboardingMode.OBJECTIVE_DRIVEN, OnboardingMode.HYBRID}
uses_examples = mode in {OnboardingMode.DEMONSTRATION_DRIVEN, OnboardingMode.HYBRID}

with st.form("project_onboarding", border=True):
    project_id = st.text_input(
        "Project identifier",
        placeholder="environmental-monitoring",
        key="onboarding_project_id",
    )
    project_name = st.text_input(
        "Scientific project name",
        placeholder="Environmental monitoring",
        key="onboarding_project_name",
        disabled=not uses_objective,
    )
    objective = st.text_area(
        "What scientific information are you trying to acquire, and what do you ultimately intend to do with it?",
        key="onboarding_objective",
        placeholder="Describe the scientific information need and its intended downstream use.",
        height=140,
        disabled=not uses_objective,
    )
    downstream_use = st.text_area(
        "Intended downstream use",
        key="onboarding_downstream_use",
        placeholder="Optional: explain the decision, analysis, or product this information will support.",
        disabled=not uses_objective,
    )
    historical_input = st.file_uploader(
        "Historical task input (JSON)",
        type="json",
        key="onboarding_input",
        max_upload_size=10,
        disabled=not uses_examples,
    )
    historical_output = st.file_uploader(
        "Corresponding historical output (CSV)",
        type="csv",
        key="onboarding_output",
        max_upload_size=25,
        disabled=not uses_examples,
    )
    context = st.text_area(
        "Is there anything else you would like HIKARI to know about your project?",
        key="onboarding_context",
        placeholder=(
            "Optional terminology, scientific background, evidence requirements, "
            "known exceptions, or non-negotiable constraints."
        ),
        height=140,
    )
    supporting = st.file_uploader(
        "Optional supporting materials",
        type=["txt", "md", "json", "csv", "pdf", "html"],
        accept_multiple_files=True,
        key="onboarding_supporting_materials",
        max_upload_size=50,
    )
    submitted = st.form_submit_button(
        "Save project onboarding",
        type="primary",
        icon=":material/add:",
        width="stretch",
    )

if submitted:
    try:
        if not project_id:
            raise ValueError("a project identifier is required")
        collection = None
        if uses_examples:
            if historical_input is None or historical_output is None:
                raise ValueError("example-driven onboarding requires paired JSON and CSV files")
            collection = save_demonstration_pair(
                project_id,
                input_content=historical_input.getvalue(),
                output_content=historical_output.getvalue(),
                supplementary_context=context,
            )
        request = ProjectInitializationRequest(
            project_id=project_id,
            project_name=(project_name.strip() or project_id.replace("-", " ").title()),
            mode=mode,
            objective=objective.strip() or None,
            intended_downstream_use=downstream_use.strip() or None,
            supplementary_context=context.strip() or None,
            supporting_artifact_ids=tuple(item.name for item in supporting),
            demonstration_collection_id=(
                collection.collection_id if collection is not None else None
            ),
        )
        save_initialization_request(
            request,
            supporting_materials=tuple((item.name, item.getvalue()) for item in supporting),
        )
    except (DemonstrationIngestionError, OSError, ValueError) as exc:
        st.error(str(exc), title="Project onboarding rejected")
    else:
        st.session_state.selected_project = project_id
        summary = f"Saved {mode.value.replace('_', ' ')} onboarding for {project_id}."
        if collection is not None:
            summary += f" Preserved and profiled {len(collection.demonstrations)} paired demonstration(s)."
        st.success(
            summary,
            title="Project onboarding ready",
            icon=":material/check_circle:",
        )
        if collection is not None:
            latest = collection.demonstrations[-1]
            with st.container(border=True):
                st.subheader("Deterministic profile", icon=":material/data_object:")
                st.json(
                    {
                        "demonstration_id": latest.demonstration_id,
                        "task_input_profile": latest.task_input.profile,
                        "task_output_profile": latest.task_output.profile,
                        "partition": collection.partition.value,
                    },
                    expanded=False,
                )
