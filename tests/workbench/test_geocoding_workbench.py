from pathlib import Path

from streamlit.testing.v1 import AppTest

from hikari.workbench.viewmodels import geocoding_diagnostics


ROOT = Path(__file__).parents[2]


def test_geocoding_diagnostics_is_offline_and_attributed(tmp_path: Path) -> None:
    status = geocoding_diagnostics(tmp_path)
    assert status["provider"] == "nominatim"
    assert status["cached_entries"] == 0
    assert status["requires_explicit_authorization"] is True
    assert "OpenStreetMap" in status["attribution"]


def test_geocoding_page_renders_review_boundaries() -> None:
    page = ROOT / "src" / "hikari" / "workbench" / "app_pages" / "geocoding.py"
    app = AppTest.from_file(str(page), default_timeout=20).run()
    assert not app.exception
    assert any("Geocoding" in item.value for item in app.subheader)
    assert any("candidate" in item.value.lower() for item in app.warning)
