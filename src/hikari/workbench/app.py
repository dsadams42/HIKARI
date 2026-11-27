"""HIKARI local experimental research workbench."""

from pathlib import Path

import streamlit as st

from hikari.workbench.shared import PROJECT_ROOT, list_projects, workbench_root


st.set_page_config(
    page_title="HIKARI research workbench",
    page_icon=":material/science:",
    layout="wide",
)

if "selected_project" not in st.session_state:
    projects = list_projects()
    st.session_state.selected_project = projects[0] if projects else None
if "workbench_root" not in st.session_state:
    st.session_state.workbench_root = str(workbench_root())

emblem = PROJECT_ROOT / "assets" / "branding" / "hikari-emblem.svg"
if emblem.is_file():
    st.logo(str(emblem))

page = st.navigation(
    {
        "Research": [
            st.Page(
                "app_pages/overview.py",
                title="Project workspace",
                icon=":material/home:",
                help="Inspect local HIKARI projects, demonstrations, packages, and scientific records.",
            ),
            st.Page(
                "app_pages/onboarding.py",
                title="Project onboarding",
                icon=":material/upload_file:",
                help="Learn from examples, start with an objective, or combine both sources of project knowledge.",
            ),
            st.Page(
                "app_pages/adaptation.py",
                title="Adaptation and packages",
                icon=":material/psychology:",
                help="Run bounded project adaptation and inspect or approve learned package versions.",
            ),
            st.Page(
                "app_pages/collection.py",
                title="Scientific collection",
                icon=":material/travel_explore:",
                help="Launch supervised scientific tasks using a selected package and controlled evidence.",
            ),
            st.Page(
                "app_pages/evidence_review.py",
                title="Evidence and review",
                icon=":material/fact_check:",
                help="Inspect observations and lineage, record human decisions, and export reviewed data.",
            ),
            st.Page(
                "app_pages/documents.py",
                title="Document intelligence",
                icon=":material/document_scanner:",
                help="Inspect deterministic document, spreadsheet, PDF-layout, and optional OCR tools.",
            ),
            st.Page(
                "app_pages/geocoding.py",
                title="Geocoding",
                icon=":material/add_location_alt:",
                help="Inspect cached, explicitly authorized forward and reverse geocoding.",
            ),
        ],
        "Evaluation": [
            st.Page(
                "app_pages/experiments.py",
                title="Experimental workbench",
                icon=":material/analytics:",
                help="Inspect synthetic portfolios and run the controlled treatment-infrastructure check.",
            ),
            st.Page(
                "app_pages/diagnostics.py",
                title="Settings and diagnostics",
                icon=":material/settings:",
                help="Inspect backend, provider, storage, capability, and security-boundary status.",
            ),
        ],
    },
    position="sidebar",
)

st.title(page.title, icon=page.icon)
st.caption("Generalized by design. Specialized through learning. · v0.1 experimental")
page.run()
