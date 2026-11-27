from __future__ import annotations

import pandas as pd
import streamlit as st

from hikari.workbench.viewmodels import document_diagnostics


status = document_diagnostics()
st.subheader("Document intelligence", icon=":material/document_scanner:")
st.caption(
    "Deterministic parsing preserves original artifacts and emits located evidence fragments."
)

spreadsheet, layout, ocr = st.columns(3)
spreadsheet.metric(
    "Spreadsheets", "Available" if status["spreadsheet"]["available"] else "Unavailable"
)
layout.metric(
    "PDF layout", "Available" if status["pdf_layout"]["available"] else "Unavailable"
)
ocr.metric("OCR", "Available" if status["ocr"]["available"] else "Optional")

st.dataframe(
    pd.DataFrame(
        [
            {
                "tool": "Delimited text",
                "formats": "CSV, TSV, semicolon-delimited",
                "status": "available",
            },
            {
                "tool": "Spreadsheets",
                "formats": ", ".join(status["spreadsheet"]["formats"]),
                "status": "available" if status["spreadsheet"]["available"] else "unavailable",
            },
            {
                "tool": "PDF layout and tables",
                "formats": "text-based PDF",
                "status": "available" if status["pdf_layout"]["available"] else "unavailable",
            },
            {
                "tool": "OCR",
                "formats": "image-only PDF",
                "status": "available" if status["ocr"]["available"] else "optional dependencies missing",
            },
        ]
    ),
    hide_index=True,
    width="stretch",
)
if not status["ocr"]["available"]:
    st.info(
        "OCR is intentionally optional. Install the HIKARI OCR extra and Tesseract to enable "
        "it; routine launches do not download or install system OCR software."
    )
st.warning(
    "PDF tables are candidate structures and OCR text is derived evidence. Both require "
    "scientific review before acceptance."
)
