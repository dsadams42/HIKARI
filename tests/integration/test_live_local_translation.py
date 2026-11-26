from __future__ import annotations

import os
from pathlib import Path

import pytest

from hikari.multilingual.catalog import ModelCatalog, ModelStore


@pytest.mark.skipif(
    os.getenv("HIKARI_RUN_LOCAL_TRANSLATION") != "1",
    reason="real local translation models are opt-in",
)
def test_two_installed_local_translation_routes_are_available() -> None:
    root = Path(os.environ["HIKARI_MODEL_STORE"])
    catalog = ModelCatalog.from_path(Path(os.environ["HIKARI_MODEL_CATALOG"]))
    store = ModelStore(root, catalog)
    routes = {item.entry.route for item in store.installed_models()}
    assert len(routes) >= 2
    assert len({route[0] for route in routes}) >= 2

