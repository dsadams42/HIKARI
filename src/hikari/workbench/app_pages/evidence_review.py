from __future__ import annotations

import json
import uuid

import pandas as pd
import streamlit as st

from hikari.application.services import ResearchApplication
from hikari.collection.store import CollectionStore
from hikari.pilots.service import PilotDemonstrationExporter
from hikari.workbench.shared import (
    list_projects,
    offline_backend,
    project_root,
)
from hikari.workbench.viewmodels import multilingual_observation, observation_rows


projects = list_projects()
if not projects:
    st.info("No projects are available.")
    st.stop()
project_id = st.selectbox(
    "Project",
    projects,
    index=projects.index(st.session_state.selected_project)
    if st.session_state.selected_project in projects
    else 0,
    key="review_project",
)
st.session_state.selected_project = project_id
root = project_root(project_id)
application = ResearchApplication(
    root / "execution", extraction_backend=offline_backend()
)
rows = observation_rows(application.repository)
if not rows:
    st.info("No scientific observations have been generated for this project.")
    st.stop()

st.dataframe(
    pd.DataFrame(rows),
    hide_index=True,
    alt="Scientific observations and review states",
)
observation_id = st.selectbox(
    "Observation",
    [item["observation_id"] for item in rows],
    key="review_observation",
)
observation = application.repository.get_observation(observation_id)
lineage = application.repository.reconstruct_lineage(observation_id)
left, right = st.columns(2)
with left.container(border=True):
    st.subheader("Scientific record", icon=":material/science:")
    st.json(observation.model_dump(mode="json"), expanded=True)
with right.container(border=True):
    st.subheader("Evidence lineage", icon=":material/account_tree:")
    st.json({key: list(value) for key, value in vars(lineage).items()}, expanded=True)

st.subheader("Supporting evidence and validation", icon=":material/source:")
for fragment_id in observation.evidence_fragment_ids:
    fragment = application.repository.get_fragment(fragment_id)
    artifact = application.repository.get_artifact(fragment.artifact_id)
    with st.expander(f"{fragment_id} · {artifact.source_uri}", expanded=True):
        st.json(artifact.model_dump(mode="json"), expanded=False)
        st.json(fragment.location.model_dump(mode="json"), expanded=False)
        st.code(fragment.content, language=None)

if observation.translation_record_ids or observation.translation_interpretation_ids:
    multilingual = multilingual_observation(
        application.repository, observation_id
    )
    st.subheader("Multilingual evidence", icon=":material/translate:")
    st.caption(
        "Original source evidence remains authoritative. Translations and terminology "
        "interpretations are derived aids with separate provenance and review state."
    )
    translation_by_fragment = {
        item["fragment_id"]: item for item in multilingual["translations"]
    }
    for fragment in multilingual["fragments"]:
        translation = translation_by_fragment.get(fragment["fragment_id"])
        original_column, translation_column = st.columns(2)
        with original_column.container(border=True):
            st.markdown("**Original source evidence (authoritative)**")
            st.caption(
                f"{fragment['fragment_id']} · {fragment['source_uri']}"
            )
            st.code(fragment["original_text"], language=None)
        with translation_column.container(border=True):
            st.markdown("**Literal translation (derived aid)**")
            if translation is None:
                st.warning("No persisted literal translation is linked to this fragment.")
            else:
                st.caption(
                    f"{translation['source_language']} → {translation['target_language']} · "
                    f"{translation['provider_id']} · {translation['model_id']}"
                )
                st.code(translation["literal_text"], language=None)
                st.caption(
                    "Model digest: "
                    f"{translation['model_digest']} · License: "
                    f"{translation['license'] or 'not present in active catalog'}"
                )
                for failed in translation["failed_checks"]:
                    st.error(
                        f"Preservation failure: {failed['check_type']}",
                        title="Translation requires review",
                    )
                for warning in translation["warnings"]:
                    st.warning(warning)
    for interpretation in multilingual["interpretations"]:
        with st.expander(
            f"Terminology interpretation · {interpretation['interpretation_id']}",
            expanded=interpretation["review_required"],
        ):
            st.caption("Derived interpretation; the literal translation remains unchanged.")
            st.code(interpretation["interpreted_text"], language=None)
            if interpretation["alternatives"]:
                st.markdown("**Alternative interpretations**")
                for alternative in interpretation["alternatives"]:
                    st.markdown(f"- {alternative}")
            for warning in interpretation["warnings"]:
                st.warning(warning)
derivation = application.repository.derivation_for_output(observation_id)
if derivation is not None:
    st.subheader("Derivation and applied rule", icon=":material/function:")
    st.json(derivation.model_dump(mode="json"), expanded=True)
validations = application.repository.validations_for(observation_id)
if validations:
    st.subheader("Validation results", icon=":material/verified:")
    for validation in validations:
        st.json(validation.model_dump(mode="json"), expanded=False)
observation_context = application.repository.get_observation_context(observation_id)
resolutions = tuple(
    item
    for item in application.repository.list_resolutions(
        workflow_run_id=observation_context.workflow_run_id
    )
    if item.target_id in {observation_id, observation.entity_id}
    or item.decision.get("chosen_entity_id") == observation.entity_id
    or item.decision.get("entity_id") == observation.entity_id
)
if resolutions:
    st.subheader("Entity and spatial resolution", icon=":material/location_searching:")
    for resolution in resolutions:
        st.json(resolution.model_dump(mode="json"), expanded=False)

quote_required = application.review.quote_requirement(observation) is not None
with st.form("review_decision", border=True):
    action = st.segmented_control(
        "Decision", ["Accept", "Reject", "Correct", "Defer"], default="Defer"
    )
    reviewer = st.text_input("Local reviewer identifier", key="reviewer_id")
    rationale = st.text_area("Scientific rationale", key="review_rationale")
    corrected_value = st.text_input(
        "Corrected value (JSON)",
        value=json.dumps(observation.value),
        key="review_corrected_value",
        disabled=action != "Correct",
        help="For a correction, enter a valid JSON scalar, object, or array.",
    )
    corrected_unit = st.text_input(
        "Corrected unit",
        value=observation.unit or "",
        key="review_corrected_unit",
        disabled=action != "Correct",
    )
    if quote_required:
        corrected_quote = st.text_area(
            "Corrected supporting quote",
            value=observation.extensions.get("supporting_quote") or "",
            key="review_corrected_quote",
            disabled=action != "Correct",
        )
    decide = st.form_submit_button(
        "Record immutable review decision",
        type="primary",
        icon=":material/fact_check:",
        width="stretch",
    )
if decide:
    try:
        if action is None:
            raise ValueError("select a scientific review decision")
        if action == "Correct":
            replacement = observation.model_copy(
                update={
                    "observation_id": f"{observation_id}-correction-{uuid.uuid4().hex[:10]}",
                    "value": json.loads(corrected_value),
                    "unit": corrected_unit or None,
                    "extensions": {
                        **observation.extensions,
                        **(
                            {"supporting_quote": corrected_quote}
                            if quote_required
                            else {}
                        ),
                    },
                }
            )
            event = application.review.correct(
                observation_id,
                corrected_observation=replacement,
                reviewer_id=reviewer,
                rationale=rationale,
            )
        else:
            event = getattr(application.review, action.lower())(
                observation_id,
                reviewer_id=reviewer,
                rationale=rationale,
            )
    except (OSError, ValueError, RuntimeError) as exc:
        st.error(str(exc), title="Review decision rejected")
    else:
        st.success(
            f"Recorded {event.action.value} for {observation_id}.",
            title="Review saved",
        )

if st.button(
    "Export status-separated records and provenance",
    icon=":material/download:",
    key="review_export",
):
    destination = root / "exports" / "latest"
    try:
        if not st.session_state.get("last_run_id"):
            raise ValueError("select or execute a workflow run before exporting")
        manifest = application.export(
            destination,
            workflow_run_id=st.session_state.last_run_id,
        )
    except (OSError, ValueError) as exc:
        st.error(str(exc), title="Export failed")
    else:
        st.success(f"Exported to {destination}", title="Export complete")
        st.json(manifest.model_dump(mode="json"), expanded=False)

if st.session_state.get("last_collection_id") and st.button(
    "Convert reviewed pilot into a demonstration",
    icon=":material/model_training:",
    key="review_export_pilot",
):
    try:
        pilot = PilotDemonstrationExporter(
            application, CollectionStore(application.database)
        ).export(
            st.session_state.last_collection_id,
            root / "demonstrations",
        )
    except (OSError, ValueError) as exc:
        st.error(str(exc), title="Pilot demonstration export failed")
    else:
        st.success(
            f"Reviewed pilot is available at {pilot.demonstration_directory}.",
            title="Reviewed demonstration created",
        )
