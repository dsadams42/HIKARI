from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/report_phase_ix_diagnostics.py"
PRESERVED = ROOT / "benchmarks/phase_ix/failure-accounting.json"


def test_failure_accounting_regenerates_with_resolved_receipts(tmp_path):
    output = tmp_path / "report.json"
    subprocess.run([sys.executable, str(SCRIPT), "--output", str(output)], check=True)
    assert output.read_bytes() == PRESERVED.read_bytes()
    report = json.loads(output.read_text(encoding="utf-8"))

    def check_receipt_pointers(node):
        if isinstance(node, list):
            for item in node:
                check_receipt_pointers(item)
        if isinstance(node, dict):
            if "receipt" in node and "pointer" in node:
                source = json.loads(
                    (ROOT / node["receipt"]).read_text(encoding="utf-8")
                )
                for segment in node["pointer"].split("/")[1:]:
                    source = (
                        source[int(segment)]
                        if isinstance(source, list)
                        else source[segment]
                    )
            for item in node.values():
                check_receipt_pointers(item)

    check_receipt_pointers(report)
    assert report["study_readiness"]["independent_decisions"] == []
    cases = {case["case_id"]: case for case in report["cases"]}
    assert set(cases) == {
        "ismaning-attendance",
        "conrad-complete-scenario",
        "conrad-missing-analyst-input",
        "hamburg-repeat",
        "census-cycle09",
        "houston-harvey",
    }

    def treatment(case, treatment_id):
        return next(
            run
            for run in cases[case]["treatments"]
            if run["treatment_id"] == treatment_id
        )

    exact = treatment("ismaning-attendance", "viii-exact-publisher")
    assert exact["records"][0]["value"] == 50
    assert exact["records"][0]["disposition"] == "unresolved_interpretation"
    live = treatment("ismaning-attendance", "viii-live-retrieval")
    assert live["resources"]["runtime_reported_tokens"] == 42979
    assert live["resources"]["acquisition_cli_reported_tokens"] == 107444

    complete = treatment("conrad-complete-scenario", "viii-fixed-evidence-formula")
    assert [record["value"] for record in complete["records"]] == [283, 350.92]
    missing = treatment(
        "conrad-missing-analyst-input", "viii-replay-withheld-parameter"
    )
    assert [record["value"] for record in missing["records"]] == [283, None]
    assert missing["records"][1]["disposition"] == "explicit_abstention"
    assert missing["resources"]["fresh_reasoning_calls"] == 0
    assert missing["resources"]["archived_responses_replayed"] == 6
    assert missing["resources"]["runtime_reported_tokens"] is None

    repeat = treatment("hamburg-repeat", "viii-hikari-replay")
    assert [record["value"] for record in repeat["records"]] == [94, None]
    assert repeat["counts"]["roster_targets"] == 2
    census = treatment("census-cycle09", "viii-acquired-reference-replay")
    assert len(census["records"]) == 22
    assert census["counts"]["complete_records"] == 0
    assert census["counts"]["partial_records"] == 1
    assert census["counts"]["qualified_reference_features"] == 4
    assert census["counts"]["scientific_geographic_links"] == 0

    timeout = treatment("houston-harvey", "viii-exact-timeout")
    assert timeout["records"] == []
    assert timeout["resources"]["runtime_reported_tokens"] is None
    houston = treatment("houston-harvey", "viii-exact-retry")
    assert houston["counts"]["assembly_input_rows"] == 6
    assert houston["counts"]["published_product_rows"] == 0
    assert (
        report["unavailable_study_metrics"]["cost_per_independently_accepted_record"]
        is None
    )
