from __future__ import annotations

import streamlit as st

from hikari.workbench.shared import workbench_root
from hikari.workbench.viewmodels import geocoding_diagnostics


status = geocoding_diagnostics(workbench_root())
st.subheader("Geocoding", icon=":material/add_location_alt:")
st.caption("Forward and reverse location lookup through a provider-neutral, cached tool.")

provider, cache, rate = st.columns(3)
provider.metric("Provider", "Nominatim")
cache.metric("Cached lookups", status["cached_entries"])
rate.metric("Public rate", "≤ 1 request/second")

st.info(
    "Live lookup is disabled until each operator action explicitly authorizes external "
    "transfer and supplies an identifying User-Agent with contact information."
)
st.warning(
    "Every result is a derived candidate requiring scientific or human review. HIKARI "
    "does not silently promote coordinates, names, or administrative regions."
)
st.markdown(
    f"Attribution: **{status['attribution']}** · License: **{status['license']}**"
)
st.code(
    "hikari geocode forward --workspace <workspace> --query <place> "
    "--user-agent 'HIKARI/0.1 contact=you@example.org' --authorize-external-transfer",
    language="shell",
)
