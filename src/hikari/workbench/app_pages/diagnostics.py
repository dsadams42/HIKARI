from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from hikari.core.capability_registry import default_capability_registry
from hikari.workbench.shared import PROJECT_ROOT, workbench_root
from hikari.workbench.viewmodels import diagnostics


status = diagnostics(workbench_root())
st.subheader("Local runtime status", icon=":material/monitor_heart:")
left, middle, right, web = st.columns(4)
left.metric("Codex CLI", "Available" if status["codex_available"] else "Unavailable")
middle.metric(
    "Implemented capabilities",
    f"{status['implemented_capabilities']} / {status['registered_capabilities']}",
)
right.metric(
    "Firecrawl live access",
    "Authorized"
    if status["firecrawl_credential_present"] and status["firecrawl_authorized"]
    else "Blocked",
)
web.metric(
    "Codex web search",
    "Available" if status["codex_web_available"] else "Unavailable",
)
st.caption(f"Project-scoped workbench storage: {status['workspace']}")

multilingual = status["multilingual"]
st.subheader("Local multilingual runtime", icon=":material/translate:")
language, translation, models = st.columns(3)
language.metric(
    "Language detection", "Available" if multilingual["lingua_available"] else "Unavailable"
)
translation.metric(
    "Local translation",
    "Available"
    if multilingual["ctranslate2_available"]
    and multilingual["sentencepiece_available"]
    else "Unavailable",
)
models.metric("Installed routes", len(multilingual["installed_models"]))
if multilingual["installed_models"]:
    st.dataframe(
        pd.DataFrame(multilingual["installed_models"]),
        hide_index=True,
        width="stretch",
    )
else:
    st.info(
        "No checksum-validated translation routes are installed. Ordinary English-only "
        "workflows remain available; multilingual packages will report a missing route."
    )
    st.code(
        "hikari models plan-install --workspace <workspace> --entry-id m2m100-418m-int8\n"
        "hikari models install --workspace <workspace> --entry-id m2m100-418m-int8 "
        "--authorize-download",
        language="shell",
    )
    st.caption(
        "No model is downloaded during routine startup. Review the transfer and disk plan, "
        "then explicitly authorize the one-time installation. Later launches reuse and "
        "verify the local model."
    )
if multilingual["error_type"]:
    st.warning(
        "The approved model catalog or installation manifest could not be read "
        f"({multilingual['error_type']}). No local path or credential is displayed."
    )

if status["firecrawl_credential_present"] and not status["firecrawl_authorized"]:
    st.info(
        "A Firecrawl credential is present, but HIKARI live transfer authorization is "
        "not enabled. The credential value is never displayed.",
        icon=":material/lock:",
    )
elif not status["firecrawl_credential_present"]:
    st.warning(
        "No Firecrawl credential is configured. Local and replay acquisition remain available.",
        title="Live provider blocked",
    )

if status["codex_web_available"]:
    st.info(
        "Codex live web search is available through the local Codex CLI. Every collection "
        "still requires explicit per-run authorization; retrieved text is provisional and "
        "model-mediated rather than a byte-exact page snapshot.",
        icon=":material/travel_explore:",
    )

st.subheader("Generalized capability registry", icon=":material/account_tree:")
capabilities = default_capability_registry().definitions()
st.dataframe(
    pd.DataFrame(
        [
            {
                "capability": item.capability_id,
                "status": item.status.value,
                "operations": ", ".join(item.supported_operations),
                "limitations": " ".join(item.limitations),
            }
            for item in capabilities
        ]
    ),
    hide_index=True,
    width="stretch",
)

ledger_path = PROJECT_ROOT / "docs" / "phase_iii_completion_ledger.json"
if not ledger_path.is_file():
    ledger_path = PROJECT_ROOT / "docs" / "phase_iii_completion_ledger.yaml"
st.subheader("Phase III completion ledger", icon=":material/checklist:")
if ledger_path.is_file():
    if ledger_path.suffix == ".json":
        st.json(json.loads(ledger_path.read_text(encoding="utf-8")), expanded=False)
    else:
        st.code(ledger_path.read_text(encoding="utf-8"), language="yaml")
else:
    st.warning("The machine-readable Phase III completion ledger was not found.")

st.subheader("Security boundaries", icon=":material/security:")
st.markdown(
    """
- The workbench binds to localhost by default.
- Uploads are stored only beneath the configured workbench root.
- Project identifiers are validated before constructing filesystem paths.
- Codex transfer requires an explicit operator checkbox for each adaptation or collection action.
- Live acquisition requires both a provider credential and separate HIKARI authorization.
- Holdout references are not browsable from this interface.
"""
)

