from __future__ import annotations

import streamlit as st

from hikari.demonstrations.ingestion import DemonstrationIngestionError
from hikari.workbench.shared import save_demonstration_pair


st.markdown(
    "Add one historical task input and its corresponding scientific output. "
    "HIKARI generates the internal manifest and deterministic profiles."
)

with st.form("demonstration_pair", border=True):
    project_id = st.text_input(
        "Project identifier",
        placeholder="environmental-monitoring",
        key="onboarding_project_id",
    )
    historical_input = st.file_uploader(
        "Historical task input (JSON)",
        type="json",
        key="onboarding_input",
        max_upload_size=10,
    )
    historical_output = st.file_uploader(
        "Corresponding historical output (CSV)",
        type="csv",
        key="onboarding_output",
        max_upload_size=25,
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
    submitted = st.form_submit_button(
        "Add demonstration pair",
        type="primary",
        icon=":material/add:",
        width="stretch",
    )

if submitted:
    if not project_id or historical_input is None or historical_output is None:
        st.error(
            "Project identifier, JSON input, and CSV output are required.",
            title="Incomplete demonstration",
        )
    else:
        try:
            collection = save_demonstration_pair(
                project_id,
                input_content=historical_input.getvalue(),
                output_content=historical_output.getvalue(),
                supplementary_context=context,
            )
        except (DemonstrationIngestionError, OSError, ValueError) as exc:
            st.error(str(exc), title="Demonstration rejected")
        else:
            st.session_state.selected_project = project_id
            st.success(
                f"Preserved and profiled {len(collection.demonstrations)} paired demonstration(s).",
                title="Demonstration accepted",
                icon=":material/check_circle:",
            )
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
