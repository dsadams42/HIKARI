from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from streamlit.testing.v1 import AppTest

from hikari.workbench.shared import project_root, save_demonstration_pair
from hikari.workbench.viewmodels import diagnostics


APP = Path(__file__).parents[2] / "src" / "hikari" / "workbench" / "app.py"


def test_project_root_rejects_path_traversal(tmp_path: Path) -> None:
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        with pytest.raises(ValueError, match="project identifier"):
            project_root("../holdout")


def test_pair_upload_creates_profiled_internal_manifest(tmp_path: Path) -> None:
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        collection = save_demonstration_pair(
            "synthetic-project",
            input_content=json.dumps(
                {"region": "north", "indicator": "synthetic nitrogen"}
            ).encode(),
            output_content=(
                b"station_id,value,unit\nsynthetic-station-1,4.0,mg/L\n"
            ),
            supplementary_context="All records are synthetic.",
        )

    assert len(collection.demonstrations) == 1
    assert collection.demonstrations[0].task_input.parsed["region"] == "north"
    assert collection.demonstrations[0].task_output.profile is not None
    assert collection.demonstrations[0].task_output.profile["record_count"] == 1
    assert (tmp_path / "projects" / "synthetic-project" / "ingestion").is_dir()


def test_diagnostics_never_exposes_provider_secret(tmp_path: Path) -> None:
    with patch.dict(
        "os.environ",
        {
            "FIRECRAWL_API_KEY": "top-secret-value",
            "HIKARI_AUTHORIZE_FIRECRAWL": "1",
            "HIKARI_AUTHORIZE_CODEX_WEB": "1",
        },
    ):
        payload = diagnostics(tmp_path)

    assert payload["firecrawl_credential_present"] is True
    assert payload["firecrawl_authorized"] is True
    assert payload["codex_web_authorized"] is True
    assert "codex_web_available" in payload
    assert "top-secret-value" not in json.dumps(payload)


def test_collection_page_offers_codex_web_as_distinct_live_provider() -> None:
    page = APP.parent / "app_pages" / "collection.py"
    source = page.read_text(encoding="utf-8")

    assert '"Codex web"' in source
    assert "collection_authorize_codex_web" in source


def test_streamlit_shell_and_pages_render_without_exceptions(tmp_path: Path) -> None:
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(APP), default_timeout=20).run()

    assert not app.exception
    assert app.title[0].value == "Project workspace"
    assert "Generalized by design" in app.caption[0].value


def test_onboarding_page_contains_open_context_prompt(tmp_path: Path) -> None:
    page = APP.parent / "app_pages" / "onboarding.py"
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(page), default_timeout=20).run()

    assert not app.exception
    assert any(
        element.label
        == "Is there anything else you would like HIKARI to know about your project?"
        for element in app.text_area
    )
    control = app.get("segmented_control")[0]
    assert control.options == [
        "Learn from examples",
        "Start with an objective",
        "Combine both",
    ]


def test_objective_onboarding_persists_initialization_request(tmp_path: Path) -> None:
    page = APP.parent / "app_pages" / "onboarding.py"
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(page), default_timeout=20).run()
        app.get("segmented_control")[0].set_value("Start with an objective").run()
        app.text_input(key="onboarding_project_id").set_value("greenfield-project")
        app.text_input(key="onboarding_project_name").set_value("Greenfield project")
        app.text_area(key="onboarding_objective").set_value(
            "Characterize regional scientific sensor datasets for planning."
        )
        app.text_area(key="onboarding_context").set_value(
            "Do not assume restricted datasets are publicly accessible."
        )
        app.form_submit_button[0].click().run()

    assert not app.exception
    request = json.loads(
        (
            tmp_path
            / "projects"
            / "greenfield-project"
            / "initialization-request.json"
        ).read_text(encoding="utf-8")
    )
    assert request["mode"] == "objective_driven"
    assert request["objective"].startswith("Characterize regional")


def test_onboarding_ui_ingests_and_profiles_a_pair(tmp_path: Path) -> None:
    page = APP.parent / "app_pages" / "onboarding.py"
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(page), default_timeout=20).run()
        app.text_input(key="onboarding_project_id").set_value("ui-synthetic")
        app.file_uploader(key="onboarding_input").upload(
            "input.json", b'{"region":"north","indicator":"synthetic nitrogen"}'
        )
        app.file_uploader(key="onboarding_output").upload(
            "output.csv", b"station_id,value,unit\ns-1,4.0,mg/L\n"
        )
        app.text_area(key="onboarding_context").set_value(
            "Synthetic observations only."
        )
        app.button[0].click().run()

    assert not app.exception
    assert (
        tmp_path
        / "projects"
        / "ui-synthetic"
        / "ingestion"
        / "collection-manifest.json"
    ).is_file()
    assert any("Preserved and profiled" in item.value for item in app.success)


@pytest.mark.parametrize(
    "page_name",
    [
        "overview.py",
        "onboarding.py",
        "adaptation.py",
        "collection.py",
        "evidence_review.py",
        "experiments.py",
        "diagnostics.py",
    ],
)
def test_each_workbench_page_handles_an_empty_workspace(
    tmp_path: Path, page_name: str
) -> None:
    page = APP.parent / "app_pages" / page_name
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(page), default_timeout=20).run()

    assert not app.exception


def test_experimental_workbench_runs_controlled_comparison(tmp_path: Path) -> None:
    page = APP.parent / "app_pages" / "experiments.py"
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(page), default_timeout=20).run()
        app.button(key="run_controlled_experiment").click().run()

    assert not app.exception
    reports = tuple((tmp_path / "evaluations").glob("*/evaluation.json"))
    assert len(reports) == 1
    payload = json.loads(reports[0].read_text(encoding="utf-8"))
    assert set(payload["treatments"]) == {
        "t1_schema_only",
        "t2_raw_demonstrations",
        "t3_learned_package",
        "t5_explicit_rule_reference",
    }


def test_experimental_workbench_exposes_separate_acquisition_treatments(
    tmp_path: Path,
) -> None:
    page = APP.parent / "app_pages" / "experiments.py"
    with patch.dict("os.environ", {"HIKARI_WORKBENCH_ROOT": str(tmp_path)}):
        app = AppTest.from_file(str(page), default_timeout=20).run()

    assert not app.exception
    assert any(
        item.value == "Acquisition provider comparison" for item in app.subheader
    )
    assert any(item.label == "Include Codex web" for item in app.checkbox)
    assert any(item.label == "Include Firecrawl" for item in app.checkbox)
    assert any(
        item.label == "Authorize Codex live web requests for this comparison"
        for item in app.checkbox
    )

