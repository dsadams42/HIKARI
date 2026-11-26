"""Repository-backed reconstruction of complete scientific lineage."""

from __future__ import annotations

from dataclasses import dataclass

from hikari.persistence.database import Database


@dataclass(frozen=True)
class PersistedLineage:
    observation_ids: tuple[str, ...]
    derivation_ids: tuple[str, ...]
    evidence_fragment_ids: tuple[str, ...]
    artifact_ids: tuple[str, ...]
    package_digests: tuple[str, ...]
    workflow_run_ids: tuple[str, ...]
    rule_ids: tuple[str, ...]
    translation_ids: tuple[str, ...] = ()
    translation_interpretation_ids: tuple[str, ...] = ()


def reconstruct_lineage(database: Database, observation_id: str) -> PersistedLineage:
    observations: set[str] = set()
    derivations: list[str] = []
    fragments: set[str] = set()
    artifacts: set[str] = set()
    packages: set[str] = set()
    runs: set[str] = set()
    rules: set[str] = set()
    active: set[str] = set()
    translations: set[str] = set()
    interpretations: set[str] = set()

    with database.connect() as connection:
        def visit(current: str) -> None:
            if current in active:
                raise ValueError(f"cyclic persisted derivation lineage at {current}")
            if current in observations:
                return
            row = connection.execute(
                "SELECT * FROM scientific_observations WHERE observation_id = ?",
                (current,),
            ).fetchone()
            if row is None:
                raise ValueError(f"lineage references unknown observation: {current}")
            active.add(current)
            observations.add(current)
            packages.add(row["package_digest"])
            runs.add(row["workflow_run_id"])
            if row["scientific_rule_id"]:
                rules.add(row["scientific_rule_id"])
            for fragment in connection.execute(
                "SELECT fragment_id FROM observation_fragments WHERE observation_id = ?",
                (current,),
            ):
                fragments.add(fragment["fragment_id"])
            for translation in connection.execute(
                "SELECT translation_id FROM observation_translations WHERE observation_id = ?",
                (current,),
            ):
                translations.add(translation["translation_id"])
            for interpretation in connection.execute(
                """SELECT interpretation_id FROM observation_translation_interpretations
                WHERE observation_id = ?""",
                (current,),
            ):
                interpretations.add(interpretation["interpretation_id"])
            derivation = connection.execute(
                "SELECT * FROM derivations WHERE output_observation_id = ?",
                (current,),
            ).fetchone()
            if derivation is not None:
                derivations.append(derivation["derivation_id"])
                rules.add(derivation["rule_id"])
                packages.add(derivation["package_digest"])
                runs.add(derivation["workflow_run_id"])
                for fragment in connection.execute(
                    "SELECT fragment_id FROM derivation_fragments WHERE derivation_id = ?",
                    (derivation["derivation_id"],),
                ):
                    fragments.add(fragment["fragment_id"])
                inputs = connection.execute(
                    """
                    SELECT input_observation_id FROM derivation_inputs
                    WHERE derivation_id = ? ORDER BY input_observation_id
                    """,
                    (derivation["derivation_id"],),
                ).fetchall()
                for input_row in inputs:
                    visit(input_row["input_observation_id"])
            active.remove(current)

        visit(observation_id)
        for fragment_id in fragments:
            row = connection.execute(
                "SELECT artifact_id FROM evidence_fragments WHERE fragment_id = ?",
                (fragment_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"lineage references unknown fragment: {fragment_id}")
            artifacts.add(row["artifact_id"])

    return PersistedLineage(
        observation_ids=tuple(sorted(observations)),
        derivation_ids=tuple(derivations),
        evidence_fragment_ids=tuple(sorted(fragments)),
        artifact_ids=tuple(sorted(artifacts)),
        package_digests=tuple(sorted(packages)),
        workflow_run_ids=tuple(sorted(runs)),
        rule_ids=tuple(sorted(rules)),
        translation_ids=tuple(sorted(translations)),
        translation_interpretation_ids=tuple(sorted(interpretations)),
    )


__all__ = ["PersistedLineage", "reconstruct_lineage"]
