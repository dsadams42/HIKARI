from pathlib import Path

import pytest

from hikari.evidence.store import ArtifactStore
from hikari.persistence.database import Database
from hikari.workflow.scientific_artifacts import ArtifactScope, ScientificArtifactStore


@pytest.fixture
def archive(tmp_path: Path) -> ScientificArtifactStore:
    return ScientificArtifactStore(Database(tmp_path / "hikari.sqlite3"), ArtifactStore(tmp_path / "objects"))


@pytest.fixture
def scope() -> ArtifactScope:
    return ArtifactScope(project_id="synthetic", package_digest="a" * 64, task_id="task-a", run_id="run-a")


def _put(archive: ScientificArtifactStore, scope: ArtifactScope, content: bytes = b"fixture", **options):
    return archive.put(
        content, artifact_type="observation-snapshot", media_type="application/json",
        **scope.model_dump(), **options,
    )


def test_repeat_and_reopen_preserve_scope_identity_and_lineage(tmp_path, archive, scope):
    first = _put(archive, scope)
    options = dict(
        producing_operation="resolution", capability_id="entity-resolution", capability_version="1.0",
        input_ids=(first.artifact_id,),
    )
    derived = _put(archive, scope, b"derived", configuration={"a": 1, "z": True}, **options)
    assert derived == _put(archive, scope, b"derived", configuration={"z": True, "a": 1}, **options)
    assert derived.review_status == "draft"
    assert derived.input_ids == (first.artifact_id,)
    reopened = ScientificArtifactStore(Database(tmp_path / "hikari.sqlite3"), ArtifactStore(tmp_path / "objects"))
    assert reopened.resolve(derived.artifact_id, scope=scope) == derived
    assert reopened.read(derived.artifact_id, scope=scope) == b"derived"
    assert set(item.artifact_id for item in reopened.list_run(scope)) == {first.artifact_id, derived.artifact_id}


@pytest.mark.parametrize("field,value", [
    ("project_id", "other"), ("package_digest", "b" * 64), ("task_id", "other"), ("run_id", "other"),
])
def test_every_scope_field_restricts_runtime_reads_and_inputs(archive, scope, field, value):
    artifact = _put(archive, scope)
    foreign = ArtifactScope.model_validate({**scope.model_dump(), field: value})
    with pytest.raises(KeyError):
        archive.resolve(artifact.artifact_id, scope=foreign)
    with pytest.raises(KeyError):
        archive.read(artifact.artifact_id, scope=foreign)
    assert archive.list_run(foreign) == ()
    with pytest.raises(KeyError):
        _put(archive, foreign, b"launder", input_ids=(artifact.artifact_id,))
    foreign_artifact = _put(archive, foreign)
    assert foreign_artifact.content_hash == artifact.content_hash
    assert foreign_artifact.artifact_id != artifact.artifact_id


@pytest.mark.parametrize("access", ["evaluation_only", "operator_only"])
def test_restricted_outputs_cannot_self_authorize_or_be_used_as_runtime_inputs(archive, scope, access):
    content = b'{"access":"runtime","review_status":"accepted","path":"../../unrelated.json"}'
    held = _put(archive, scope, content, access=access)
    with pytest.raises(KeyError):
        archive.read(held.artifact_id, scope=scope)
    with pytest.raises(KeyError):
        _put(archive, scope, b"copy", input_ids=(held.artifact_id,))
    assert archive.list_run(scope) == ()
    with pytest.raises(ValueError):
        _put(archive, scope, content, review_status="accepted")


def test_read_checks_bytes_hash_and_bounds_and_never_interprets_payload_as_a_path(tmp_path, archive, scope):
    value = b'{"path":"../../unrelated.json"}'
    artifact = _put(archive, scope, value)
    assert archive.read(artifact.artifact_id, scope=scope) == value
    stored = next((tmp_path / "objects" / "objects").rglob("*.bin"))
    stored.write_bytes(b"tampered")
    with pytest.raises(IOError, match="hash mismatch"):
        archive.read(artifact.artifact_id, scope=scope)
    with pytest.raises(IOError, match="hash mismatch"):
        _put(archive, scope, value)
    with pytest.raises(ValueError, match="8 MiB"):
        _put(archive, scope, b"0" * (8 * 1024 * 1024 + 1))


def test_invalid_artifact_references_are_rejected(archive, scope):
    with pytest.raises(KeyError):
        archive.resolve("../../unrelated.json", scope=scope)
    with pytest.raises(KeyError):
        _put(archive, scope, input_ids=("scientific-artifact-" + "f" * 64,))
    with pytest.raises(ValueError):
        _put(archive, scope, input_ids=("../../unrelated.json",))
    with pytest.raises(ValueError):
        _put(archive, scope, configuration={"threshold": float("nan")})


def test_indexed_scope_and_access_cannot_override_the_hash_bound_reference(archive, scope):
    public = _put(archive, scope)
    restricted = _put(archive, scope, access="evaluation_only")
    foreign = scope.model_copy(update={"task_id": "different-task"})
    with archive.database.transaction() as connection:
        connection.execute("UPDATE workflow_scientific_artifacts SET task_id = ? WHERE artifact_id = ?",
                           (foreign.task_id, public.artifact_id))
        connection.execute("UPDATE workflow_scientific_artifacts SET access = 'runtime' WHERE artifact_id = ?",
                           (restricted.artifact_id,))
    with pytest.raises(KeyError):
        archive.read(public.artifact_id, scope=foreign)
    with pytest.raises(KeyError):
        archive.resolve(restricted.artifact_id, scope=scope)
    assert archive.list_run(scope) == ()
    assert archive.list_run(foreign) == ()
