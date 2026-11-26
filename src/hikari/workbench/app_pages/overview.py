from __future__ import annotations

import pandas as pd
import streamlit as st

from hikari.workbench.shared import list_projects, project_root, workbench_root
from hikari.workbench.viewmodels import project_summary


projects = list_projects()
if not projects:
    st.info(
        "No local projects are present. Add the first paired demonstration in onboarding.",
        title="Ready for a project",
        icon=":material/science:",
    )
else:
    selected = st.selectbox(
        "Active project",
        projects,
        index=(
            projects.index(st.session_state.selected_project)
            if st.session_state.selected_project in projects
            else 0
        ),
        key="overview_project",
    )
    st.session_state.selected_project = selected
    rows = [project_summary(project_root(item)) for item in projects]
    current = next(item for item in rows if item["project_id"] == selected)
    columns = st.columns(3)
    columns[0].metric("Demonstration pairs", current["demonstrations"], border=True)
    columns[1].metric("Package files", current["packages"], border=True)
    columns[2].metric("Scientific observations", current["observations"], border=True)
    st.subheader("Local project inventory", icon=":material/folder_open:")
    st.dataframe(
        pd.DataFrame(rows),
        hide_index=True,
        alt="Local HIKARI project inventory",
    )

st.caption(f"Workbench storage: `{workbench_root()}`")
