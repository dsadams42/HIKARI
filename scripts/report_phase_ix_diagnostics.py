"""Project preserved Phase VII and VIII development receipts into a Phase IX audit."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "benchmarks/phase_ix/failure-accounting.json"
VII = "benchmarks/phase_vii"
VIII = "benchmarks/phase_viii"
HIKARI_VII = f"{VII}/oasis/receipts/hikari-development-projection.json"
NATIVE_FROZEN = f"{VII}/oasis/receipts/native-frozen-public-excerpts.json"
NATIVE_LIVE = f"{VII}/oasis/receipts/native-public-live-search.json"
WEB = f"{VIII}/acquisition/public-web-diagnostics.json"
USAGE = f"{VIII}/reasoning-accounting.json"
ATTENDANCE = f"{VIII}/oasis/direct-exact-development.json"
FORMULA = f"{VIII}/oasis/formula-binding-development-receipt.json"
REPEAT = f"{VIII}/oasis/repeated-collection.json"
NATIVE_REPEAT = f"{VIII}/oasis/native-repeated-collection.json"
CENSUS_DRAFTS = f"{VII}/displacement/receipts/observations-for-review.json"
CENSUS = f"{VIII}/displacement/census-continuity-summary.json"
CENSUS_ACQUISITION = f"{VIII}/geography/census-acquisition/run-receipt.json"
HARVEY = f"{VIII}/displacement/historical/harvey-continuity-summary.json"
HARVEY_EXACT = f"{VIII}/displacement/historical/harvey-publisher-page-summary.json"
ISMANING_ID = "oasis-p7-direct-ismaning"
CONRAD_ID = "oasis-p7-component-scenario-hamburg"
ROSTER_ID = "oasis-p7-repeated-hamburg"


class Receipts:
    def __init__(self, root: Path):
        self.root = root
        self.documents = {}

    def get(self, receipt: str, pointer: str = ""):
        if receipt not in self.documents:
            self.documents[receipt] = json.loads(
                (self.root / receipt).read_text(encoding="utf-8")
            )
        value = self.documents[receipt]
        for segment in pointer.split("/")[1:]:
            value = value[int(segment)] if isinstance(value, list) else value[segment]
        return value

    def find(self, receipt: str, pointer: str, key: str, expected: str) -> str:
        matches = [
            f"{pointer}/{index}"
            for index, item in enumerate(self.get(receipt, pointer))
            if item[key] == expected
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one {key}={expected} at {receipt}#{pointer}")
        return matches[0]


def reference(receipt: str, pointer: str = "") -> dict:
    return {"receipt": receipt, "pointer": pointer}


def finding(basis: str, stage: str, detail: str, *evidence: dict) -> dict:
    return {
        "basis": basis,
        "stage": stage,
        "detail": detail,
        "evidence": list(evidence),
    }


def record(
    evidence: dict, item: dict, *, entity=None, field=None, disposition=None
) -> dict:
    return {
        "entity": entity or item.get("entity_id") or item.get("entity_label"),
        "field": field or item.get("attribute_id") or item.get("attribute"),
        "observation_id": item.get("observation_id"),
        "value": item["value"],
        "unit": item.get("unit"),
        "disposition": disposition,
        "receipt_record": evidence,
    }


def report_tokens(input_tokens, output_tokens):
    if input_tokens is None or output_tokens is None:
        return None
    return input_tokens + output_tokens


def resources(
    summary: dict,
    *,
    usage: dict | None = None,
    acquisition_usage: dict | None = None,
    archived_replay: int | None = None,
    acquisition_requests: int | None = None,
    native: bool = False,
) -> dict:
    usage = usage or {}
    acquisition_usage = acquisition_usage or {}
    source_tokens = report_tokens(
        summary.get("reported_input_tokens", usage.get("input_tokens")),
        summary.get("reported_output_tokens", usage.get("output_tokens")),
    )
    return {
        "fresh_reasoning_calls": summary.get(
            "fresh_model_calls",
            summary.get("external_reasoning_calls", summary.get("reasoning_calls")),
        ),
        "archived_responses_replayed": archived_replay,
        "runtime_reported_tokens": None if native else source_tokens,
        "acquisition_cli_reported_tokens": report_tokens(
            acquisition_usage.get("input_tokens"),
            acquisition_usage.get("output_tokens"),
        ),
        "native_cli_reported_tokens": source_tokens if native else None,
        "acquisition_requests": summary.get(
            "acquisition_requests", acquisition_requests
        ),
        "native_cli_web_events": summary.get("native_result", {}).get(
            "reported_web_events"
        ),
        "wall_seconds": summary.get(
            "wall_seconds", summary.get("original_invocation_wall_seconds")
        ),
    }


def treatment(
    treatment_id,
    state,
    evidence,
    records,
    metrics,
    *,
    counts=None,
    stop_reason=None,
    additional_evidence=(),
):
    return {
        "treatment_id": treatment_id,
        "reported_state": state,
        "stop_reason": stop_reason,
        "receipt": evidence,
        "records": records,
        "counts": counts or {},
        "resources": metrics,
        "additional_receipts": list(additional_evidence),
        "independently_accepted_records": None,
    }


def hikari_vii(receipts, attempt, case_id):
    pointer = receipts.find(HIKARI_VII, f"/{attempt}", "case", case_id)
    run = receipts.get(HIKARI_VII, pointer)
    rows = [
        record(
            reference(HIKARI_VII, f"{pointer}/numeric_or_abstention_drafts/{index}"),
            item,
            disposition=", ".join(item["validators_as_emitted"]),
        )
        for index, item in enumerate(run["numeric_or_abstention_drafts"])
    ]
    counts = {"numeric_target_drafts": run["numeric_inventory_or_attendee_drafts"]}
    if "collection_projection" in run:
        coverage = run["collection_projection"]
        counts.update(
            roster_targets=coverage["complete_row_quota"],
            complete_required_rows=coverage["complete_required_rows"],
            required_field_pairs=coverage["required_fields_pairs"],
            covered_field_pairs=coverage["covered_fields_pairs"],
        )
    return treatment(
        f"vii-hikari-{attempt.replace('_', '-')}",
        run["state"],
        reference(HIKARI_VII, pointer),
        rows,
        resources(run),
        counts=counts,
        stop_reason=run["stop_reason"],
    )


def native_vii(receipts, source, case_id):
    pointer = receipts.find(source, "/cases", "run_id", case_id)
    run = receipts.get(source, pointer)
    result = run["native_result"]
    rows = []
    for index, draft in enumerate(result["public_case_candidate_drafts"]):
        draft_pointer = f"{pointer}/native_result/public_case_candidate_drafts/{index}"
        if draft["measurement_kind"] == "attendee_count":
            reported = draft["counts_as_emitted"][0]
            item = {"value": reported["count"], "unit": "persons"}
        else:
            component = draft["evidence"][0]["components_as_emitted"][0]
            item = {"value": component["value"], "unit": component["unit"]}
        rows.append(
            record(
                reference(source, draft_pointer),
                item,
                entity=draft["entity"],
                field=draft["measurement_kind"],
                disposition="native_harvest_draft",
            )
        )
    return treatment(
        f"vii-native-{'live' if source == NATIVE_LIVE else 'frozen'}",
        run["status"],
        reference(source, pointer),
        rows,
        resources(run, usage=run["token_usage"], native=True),
        counts={
            "native_harvest_target": run["target"],
            "native_harvest_records": result["native_target_observations"],
        },
        stop_reason=result["native_stop_reason"],
    )


def live_viii(receipts, case_id, entity):
    for index, run in enumerate(receipts.get(WEB, "/public_web_reruns")):
        if run["summary"]["case"] == case_id:
            break
    else:
        raise ValueError(f"No live replay for {case_id}")
    pointer = f"/public_web_reruns/{index}"
    rows = [
        record(
            reference(WEB, f"{pointer}/scientific_drafts/{index}"),
            item,
            entity=entity,
            disposition=", ".join(item["validator_outcomes"]),
        )
        for index, item in enumerate(run["scientific_drafts"])
        if item["attribute"] in {"measure_value", "conditional_expected_persons"}
    ]
    for row in rows:
        if row["field"] == "measure_value":
            row["unit"] = "persons" if case_id == ISMANING_ID else "rooms"
            row["unit_basis"] = "case_measurement_scope"
    return treatment(
        "viii-live-retrieval",
        run["summary"]["state"],
        reference(WEB, pointer),
        rows,
        resources(run["summary"], acquisition_usage=run["acquisition_reported_tokens"]),
        counts={
            "rounds": run["summary"]["rounds"],
            "projected_target_attempts": len(rows),
        },
        stop_reason=run["summary"]["stop_reason"],
    )


def failed_launch(receipts, case_id):
    for index, launch in enumerate(receipts.get(WEB, "/initial_launches")):
        if launch["summary"]["case"] == case_id:
            return treatment(
                "viii-live-launch-failure",
                launch["summary"]["state"],
                reference(WEB, f"/initial_launches/{index}"),
                [],
                resources(launch["summary"]),
                counts={"runtime_observations": launch["summary"]["observations"]},
                stop_reason=launch["summary"]["stop_reason"],
            )
    raise ValueError(f"No initial launch for {case_id}")


def attendance(receipts):
    exact = receipts.get(ATTENDANCE)
    draft = exact["target_draft"]
    live = live_viii(receipts, ISMANING_ID, "gasthof-zur-muehle-ismaning")
    return {
        "case_id": "ismaning-attendance",
        "study_cluster": "ismaning-organizer-2024",
        "treatments": [
            hikari_vii(receipts, "initial_frozen", ISMANING_ID),
            hikari_vii(receipts, "live", ISMANING_ID),
            native_vii(receipts, NATIVE_FROZEN, ISMANING_ID),
            native_vii(receipts, NATIVE_LIVE, ISMANING_ID),
            failed_launch(receipts, ISMANING_ID),
            live,
            treatment(
                "viii-exact-publisher",
                exact["summary"]["state"],
                reference(ATTENDANCE),
                [
                    record(
                        reference(ATTENDANCE, "/target_draft"),
                        draft,
                        disposition=", ".join(draft["validator_dispositions"]),
                    )
                ],
                resources(exact["summary"]),
                counts={"formula_outputs": exact["formula_output_count"]},
            ),
        ],
        "findings": [
            finding(
                "observed",
                "acquisition",
                "The Phase VII live excerpt lacked the target count.",
                reference(HIKARI_VII, "/live/0/numeric_or_abstention_drafts"),
            ),
            finding(
                "observed",
                "infrastructure",
                "The first Phase VIII live launch failed in host initialization.",
                reference(WEB, "/initial_launches/0"),
            ),
            finding(
                "observed",
                "validation",
                "Phase VIII live retrieval recovered the 50-person statement. Both projected numeric attempts carry technical rejection.",
                live["receipt"],
                reference(f"{VIII}/acquisition/publisher-byte-checks.json"),
            ),
            finding(
                "observed",
                "scientific_review",
                "The exact German evidence supports 50 members and partners combined on 2024-12-10. The broader draft assertion remains ambiguous because the tally method and source of the number are unspecified.",
                reference(ATTENDANCE, "/target_validation"),
            ),
            finding(
                "unavailable",
                "accounting",
                "Phase VII acquisition CLI token usage was not fully preserved.",
                reference(WEB, "/phase_vii_baseline"),
            ),
        ],
    }


def formula_cases(receipts):
    complete = receipts.get(FORMULA, "/complete")
    missing = receipts.get(FORMULA, "/missing_analyst")
    entity = complete["source_observation"]["entity_id"]
    live = live_viii(receipts, CONRAD_ID, entity)
    return [
        {
            "case_id": "conrad-complete-scenario",
            "study_cluster": "hamburg-conrad-opening-2025",
            "treatments": [
                hikari_vii(receipts, "initial_frozen", CONRAD_ID),
                native_vii(receipts, NATIVE_FROZEN, CONRAD_ID),
                failed_launch(receipts, CONRAD_ID),
                live,
                treatment(
                    "viii-fixed-evidence-formula",
                    complete["state"],
                    reference(FORMULA, "/complete"),
                    [
                        record(
                            reference(FORMULA, "/complete/source_observation"),
                            complete["source_observation"],
                            disposition="source_operand_draft",
                        ),
                        record(
                            reference(FORMULA, "/complete/formula_output"),
                            complete["formula_output"],
                            entity=entity,
                            field="conditional_expected_persons",
                            disposition=", ".join(
                                complete["formula_output"]["validator_outcomes"]
                            ),
                        ),
                    ],
                    resources(complete),
                    counts={"formula_outputs": 1},
                ),
            ],
            "findings": [
                finding(
                    "observed",
                    "validation",
                    "Live search reached the publisher's inventory statement. Both projected numeric room attempts carry technical rejection.",
                    live["receipt"],
                ),
                finding(
                    "observed",
                    "derivation",
                    "The fixed English excerpt and scoped identity anchor support the 283-room operand. The learned binding applies the governed formula to that operand and four developer-supplied parameters for 350.92 expected persons under the hypothetical night scenario.",
                    reference(FORMULA, "/complete/formula_output"),
                    reference(FORMULA, "/scoped_entity_reference"),
                ),
                finding(
                    "unavailable",
                    "comparison",
                    "The native component route supplied no equivalent conditional scenario output. The matched endpoint is the room operand.",
                    reference(
                        f"{VIII}/oasis/comparison-review-inputs.json",
                        "/phase_viii_treatments/1",
                    ),
                ),
            ],
        },
        {
            "case_id": "conrad-missing-analyst-input",
            "study_cluster": "hamburg-conrad-opening-2025",
            "treatments": [
                treatment(
                    "viii-replay-withheld-parameter",
                    missing["state"],
                    reference(FORMULA, "/missing_analyst"),
                    [
                        record(
                            reference(FORMULA, "/missing_analyst/room_component"),
                            missing["room_component"],
                            entity=entity,
                            field="measure_value",
                            disposition="source_operand_draft",
                        ),
                        record(
                            reference(FORMULA, "/missing_analyst/abstentions/0"),
                            {"value": None, "unit": "person"},
                            entity=entity,
                            field="conditional_expected_persons",
                            disposition="explicit_abstention",
                        ),
                    ],
                    resources(
                        missing, archived_replay=missing["replayed_model_responses"]
                    ),
                    counts={
                        "formula_outputs": len(missing["formula_outputs"]),
                        "abstentions": len(missing["abstentions"]),
                    },
                )
            ],
            "findings": [
                finding(
                    "observed",
                    "runtime_replay",
                    "The first replay mismatched one request because separate workspaces produced different citation IDs. The verified replay reused the fixed-source workspace with a distinct run ID.",
                    reference(FORMULA, "/replay_diagnostic"),
                ),
                finding(
                    "observed",
                    "derivation",
                    "Withholding guestsPerRoom produced an explicit formula abstention and retained the room operand.",
                    reference(FORMULA, "/missing_analyst"),
                ),
                finding(
                    "unavailable",
                    "scientific_review",
                    "Independent adjudication of abstention is pending. The same source episode is shared with the complete scenario.",
                    reference(
                        f"{VIII}/oasis/comparison-review-inputs.json",
                        "/independent_decisions",
                    ),
                ),
            ],
        },
    ]


def hamburg(receipts):
    latest = receipts.get(REPEAT)
    native = receipts.get(NATIVE_REPEAT)
    rows = [
        record(
            reference(REPEAT, f"/numeric_and_missing_measure_drafts/{index}"),
            item["observation"],
            disposition=", ".join(item["validator_outcomes"]),
        )
        for index, item in enumerate(latest["numeric_and_missing_measure_drafts"])
    ]
    native_rows = [
        record(
            reference(NATIVE_REPEAT, f"/public_component_drafts/{index}"),
            draft["component_data"][0],
            entity=draft["facility_identity_claim"]["source_facility_name"],
            field="guestroom_inventory_component",
            disposition="native_harvest_draft",
        )
        for index, draft in enumerate(native["public_component_drafts"])
    ]
    return {
        "case_id": "hamburg-repeat",
        "study_cluster": "hamburg-lodging-repeated-2024-2025",
        "treatments": [
            hikari_vii(receipts, "initial_frozen", ROSTER_ID),
            hikari_vii(receipts, "post_fix_frozen", ROSTER_ID),
            native_vii(receipts, NATIVE_FROZEN, ROSTER_ID),
            treatment(
                "viii-hikari-replay",
                latest["summary"]["state"],
                reference(REPEAT),
                rows,
                resources(latest["summary"]),
                counts={
                    "roster_targets": native["receipt"]["target"],
                    "numeric_target_drafts": sum(
                        row["value"] is not None for row in rows
                    ),
                    "complete_required_rows": None,
                    "rounds": latest["summary"]["rounds"],
                },
                stop_reason=latest["summary"]["stop_reason"],
            ),
            treatment(
                "viii-native-frozen",
                native["receipt"]["status"],
                reference(NATIVE_REPEAT),
                native_rows,
                resources(
                    native["receipt"],
                    usage=native["receipt"]["token_usage"],
                    native=True,
                ),
                counts={
                    "native_harvest_target": native["receipt"]["target"],
                    "native_harvest_records": len(native_rows),
                    "native_supplied_excerpts": native["receipt"][
                        "supplied_case_excerpts"
                    ],
                },
            ),
        ],
        "findings": [
            finding(
                "observed",
                "identity",
                "Phase VII discarded the 94-room Nikolai proposal. The same proposal passed the updated identity stage in a differential replay.",
                reference(
                    HIKARI_VII, "/initial_frozen/3/unretained_round_one_proposal"
                ),
            ),
            finding(
                "observed",
                "coverage",
                "The Phase VII retry retained both counts, but only one of two rows met the complete-row rule.",
                reference(HIKARI_VII, "/post_fix_frozen/1/collection_projection"),
            ),
            finding(
                "observed",
                "acquisition",
                "The Phase VIII replay reached Leonardo in round one. Its next two rounds yielded no evidence and Zleep retained an explicit missing-value draft. The native arm received three excerpts and produced two room-component drafts.",
                reference(REPEAT, "/rounds"),
                reference(NATIVE_REPEAT, "/receipt"),
            ),
            finding(
                "inferred",
                "acquisition",
                "Nikolai terms persisted in both follow-up queries. They are a plausible contributor to the Zleep miss. An otherwise identical replay with clean entity terms would isolate their effect.",
                reference(REPEAT, "/rounds/1/queries"),
                reference(REPEAT, "/rounds/2/queries"),
            ),
            finding(
                "unavailable",
                "coverage",
                "The latest receipt does not state a complete-row count under the Phase VII retry's complete-row rule. Native harvest target attainment uses a different endpoint.",
                reference(REPEAT, "/summary"),
                reference(HIKARI_VII, "/post_fix_frozen/1/collection_projection"),
            ),
        ],
    }


def census(receipts):
    control = f"{VII}/displacement/receipts/geographic-publisher-input.json"
    readback = f"{VII}/displacement/development-drafts/readback.json"
    control_run = receipts.get(control)
    acquired = receipts.get(CENSUS_ACQUISITION)
    replay_pointer = "/treatments/phase_viii_acquired_reference"
    replay = receipts.get(CENSUS, replay_pointer)
    retained = {item["observation_id"] for item in replay["retained_observations"]}
    rows = []
    for index, item in enumerate(receipts.get(CENSUS_DRAFTS, "/observations")):
        row = record(
            reference(CENSUS_DRAFTS, f"/observations/{index}"),
            item,
            disposition=", ".join(item["validator_dispositions"]),
        )
        row["entered_assembly"] = item["observation_id"] in retained
        rows.append(row)
    return {
        "case_id": "census-cycle09",
        "study_cluster": "census-hps-cycle09-2024",
        "treatments": [
            treatment(
                "vii-publisher-table-control",
                control_run["state"],
                reference(control),
                [],
                resources(
                    control_run, acquisition_requests=control_run["acquisition_calls"]
                ),
                counts={
                    "structurally_resolved_reporting_area_links": receipts.get(
                        readback, "/relations/dataset/reference_link/resolved"
                    )
                },
                additional_evidence=[reference(readback)],
            ),
            treatment(
                "viii-reference-acquisition",
                acquired["state"],
                reference(CENSUS_ACQUISITION),
                [],
                resources({}, acquisition_requests=len(acquired["acquisition_events"])),
                counts={
                    "qualified_reference_features": replay[
                        "reference_candidate_features"
                    ]
                },
                additional_evidence=[
                    reference(CENSUS, f"{replay_pointer}/reference_candidate_features")
                ],
            ),
            treatment(
                "viii-acquired-reference-replay",
                replay["state"],
                reference(CENSUS, replay_pointer),
                rows,
                resources(
                    replay, archived_replay=replay["archived_reasoning_calls_replayed"]
                ),
                counts={
                    "archived_observations_verified": replay[
                        "original_observation_ids_and_dispositions_verified"
                    ],
                    "assembly_input_rows": len(retained),
                    "withheld_for_human_review": replay[
                        "excluded_from_handoff_by_disposition"
                    ]["requires_human_review"],
                    "geographic_link_abstentions": sum(
                        row["field"] == "geographic_reference_link"
                        and row["value"] is None
                        for row in rows
                    ),
                    "partial_records": replay["partial_records"],
                    "complete_records": replay["complete_records"],
                    "qualified_reference_features": replay[
                        "reference_candidate_features"
                    ],
                    "scientific_geographic_links": replay["reference_features_emitted"],
                },
            ),
        ],
        "findings": [
            finding(
                "observed",
                "validation",
                "The replay reproduced all original IDs and dispositions. Four Colorado fields entered assembly, sixteen observations were held for review, and two geography fields remained explicit nulls.",
                reference(CENSUS, replay_pointer),
                reference(CENSUS_DRAFTS, "/observations"),
            ),
            finding(
                "inferred",
                "validation",
                "The distribution is consistent with the archived validation budget serving the first four fields. The held fields need individual revalidation or review before a source-content verdict can be assigned.",
                reference(CENSUS, replay_pointer),
                reference(CENSUS_DRAFTS, "/observations"),
            ),
            finding(
                "observed",
                "assembly",
                "One Colorado record remained partial with six required fields missing from handoff. No scientific geographic links were emitted, although four reference candidates passed preparation. The publisher-table control used prestructured population input.",
                reference(
                    CENSUS, f"{replay_pointer}/missing_fields_in_partial_records"
                ),
                reference(CENSUS, f"{replay_pointer}/reference_candidate_features"),
                reference(control, "/inputs"),
            ),
            finding(
                "unavailable",
                "scientific_review",
                "Independent verification of observation definitions, weighted estimates, uncertainties, and dated state reporting-area correspondence is pending.",
                reference(CENSUS, f"{replay_pointer}/release"),
            ),
        ],
    }


def houston(receipts):
    initial = receipts.get(HARVEY, "/execution")
    timeout, retry = receipts.get(HARVEY_EXACT, "/execution_attempts")
    initial_usage = "/runs/phase_viii_shelter_initial_execution/reported_usage"
    retry_usage = "/runs/phase_viii_shelter_exact_retry/reported_usage"
    timeout_usage = "/runs/phase_viii_shelter_exact_initial_timeout/reported_usage"
    return {
        "case_id": "houston-harvey",
        "study_cluster": "houston-council-harvey-2017",
        "treatments": [
            treatment(
                "viii-initial-excerpt",
                initial["state"],
                reference(HARVEY, "/execution"),
                [
                    record(
                        reference(HARVEY, f"/execution/source_observations/{index}"),
                        item,
                        disposition=item["validation_disposition"],
                    )
                    for index, item in enumerate(initial["source_observations"])
                ],
                resources(initial, usage=receipts.get(USAGE, initial_usage)),
                counts={
                    "assembly_input_rows": initial["materialized_rows"],
                    "complete_records": initial["complete_records"],
                    "draft_product_rows": initial["draft_rows"],
                    "published_product_rows": 0,
                },
                additional_evidence=[reference(USAGE, initial_usage)],
            ),
            treatment(
                "viii-exact-timeout",
                timeout["state"],
                reference(HARVEY_EXACT, "/execution_attempts/0"),
                [],
                resources(timeout, usage=receipts.get(USAGE, timeout_usage)),
                counts={
                    "artifact_deliverables": timeout["artifact_deliverables_count"]
                },
                additional_evidence=[reference(USAGE, timeout_usage)],
            ),
            treatment(
                "viii-exact-retry",
                retry["state"],
                reference(HARVEY_EXACT, "/execution_attempts/1"),
                [
                    record(
                        reference(
                            HARVEY_EXACT,
                            f"/execution_attempts/1/source_observations/{index}",
                        ),
                        item,
                        disposition=item["validation_disposition"],
                    )
                    for index, item in enumerate(retry["source_observations"])
                ],
                resources(retry, usage=receipts.get(USAGE, retry_usage)),
                counts={
                    "assembly_input_rows": retry["materialized_rows"],
                    "partial_records": retry["partial_records"],
                    "complete_records": retry["complete_records"],
                    "qualified_historical_reference_features": retry[
                        "qualified_historical_reference_features"
                    ],
                    "draft_product_rows": {
                        kind: retry["draft_products"][kind]["rows"]
                        for kind in ("population", "geography", "relationships")
                    },
                    "published_product_rows": 0,
                },
                additional_evidence=[reference(USAGE, retry_usage)],
            ),
        ],
        "findings": [
            finding(
                "observed",
                "evidence",
                "The initial 10,000-person proposition lacked supported dates and retained uncertain identity. The exact page independently anchors the reported number, briefing date and venue label.",
                reference(HARVEY, "/execution/source_observations"),
                reference(HARVEY_EXACT, "/preparation"),
            ),
            finding(
                "observed",
                "infrastructure",
                "The first exact-page call timed out after one attempted extraction and emitted no artifacts. Its token usage is unavailable.",
                reference(HARVEY_EXACT, "/execution_attempts/0"),
                reference(USAGE, timeout_usage),
            ),
            finding(
                "observed",
                "provenance",
                "The retry still omitted the 10,000-person row from handoff. Its references support number and reporting context, but missed the separately available speaker fragment for the attributed claim.",
                reference(
                    HARVEY_EXACT, "/execution_attempts/1/population_citation_shortfall"
                ),
            ),
            finding(
                "unavailable",
                "geography",
                "The current geocode candidate supplies no historically qualified shelter geometry. Scientific linkage and release authority remain pending.",
                reference(HARVEY_EXACT, "/authoritative_identity"),
                reference(HARVEY_EXACT, "/execution_attempts/1/release"),
            ),
        ],
    }


def build_report(root: Path) -> dict:
    receipts = Receipts(root)
    return {
        "schema_version": 1,
        "classification": "development_receipt_diagnostics",
        "baseline_checkpoint": "e626fd58241bb9ecedf16a7b750a6eb664b0cef1",
        "scope": "Preserved public Phase VII and VIII receipt projection. No new treatments, scoring, review decisions or transfers.",
        "counting_conventions": [
            "Records show preserved outcome fields or proposed target values. A row in this report does not establish a complete scientific record.",
            "Rejected or duplicated numeric attempts remain visible and contribute no accepted yield. HIKARI complete-row coverage and native harvest targets use different criteria.",
            "Fresh reasoning, archived responses, acquisition requests, native web events and token streams have separate denominators. Token counts sum reported input and output; cached input is already included when the backend records it that way.",
            "A null metric means the measure is unavailable or inapplicable for that treatment. Zero is used for quantities established by the receipt or the documented treatment design.",
            "Wall time describes the receipt's own invocation window. Elapsed timeout limits are not measured wall time; replay does not inherit archived model token charges.",
        ],
        "cases": [
            attendance(receipts),
            *formula_cases(receipts),
            hamburg(receipts),
            census(receipts),
            houston(receipts),
        ],
        "cross_case_context": [
            finding(
                "observed",
                "compilation",
                "The full Phase VII package failed compilation in all four original OASIS cases. Both conditional errors referenced undeclared country. The Phase VIII operator-assisted compile is a distinct development treatment.",
                reference(f"{VIII}/oasis/phase-vii-failure-reproduction.json"),
                reference(f"{VIII}/oasis/operator-assisted-compilation.json"),
            ),
            finding(
                "observed",
                "scope",
                "The Phase VII Sindelfingen shortfall is a separate source episode from the Conrad withheld-authority replay. Its post-fix run retained a room draft with unsupported validation.",
                reference(HIKARI_VII, "/post_fix_frozen/0"),
            ),
        ],
        "unavailable_study_metrics": {
            "independently_accepted_yield": None,
            "comparative_scientific_error": None,
            "monetary_cost": None,
            "scientist_preparation_and_review_seconds": None,
            "native_historical_development_effort": None,
            "cost_per_independently_accepted_record": None,
        },
        "study_readiness": {
            "status": "development_review_packet_ready_independent_study_blocked",
            "independent_decisions": [],
            "available_review_inputs": [
                reference(f"{VII}/oasis/development/comparison-inputs.json"),
                reference(f"{VIII}/oasis/comparison-review-inputs.json"),
                reference(CENSUS_DRAFTS),
                reference(f"{VIII}/displacement/historical/review-packet.json"),
            ],
            "required_before_independent_execution": [
                "Name an independent benchmark custodian and scientific adjudicators. Freeze and hash the framework, treatments, registries, routes, evidence and evaluator matching rules.",
                "Preregister task clusters, replicates, treatment pairs, analysis criteria, budgets and stopping endpoints. Keep the two Conrad diagnostics in the same source cluster.",
                "Declare common eligible evidence, task and scientific scoring endpoints. Record achieved field exposure for each arm and separate replay, fixed evidence, verified publisher captures and live access.",
                "Keep evaluator-only references physically isolated with a verified canary boundary. Blind treatment labels where feasible and document permitted disclosures.",
                "Obtain independent criteria for approved actual counts, weighted estimates, conditional scenario inputs, appropriate abstention, partial records and historically valid geographic links.",
                "Record all scheduled outcomes, independent decisions and human effort. Define accepted-record denominators before computing scientific yield or cost per accepted record.",
            ],
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify the saved report without rewriting it.",
    )
    arguments = parser.parse_args()
    result = (
        json.dumps(build_report(ROOT), ensure_ascii=False, indent=2, sort_keys=True)
        + "\n"
    )
    if arguments.check:
        if (
            not arguments.output.is_file()
            or arguments.output.read_text(encoding="utf-8") != result
        ):
            parser.exit(1, f"Failure accounting differs from {arguments.output}\n")
    else:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_bytes(result.encode("utf-8"))


if __name__ == "__main__":
    main()
