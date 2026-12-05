import json

from hikari.cli import main


def _pair(root, folder_name, method="manual", value=3):
    folder = root / folder_name
    folder.mkdir(parents=True)
    (folder / "input.json").write_text(json.dumps({"method": method}), encoding="utf-8")
    (folder / "output.csv").write_text(f"reading\n{value}\n", encoding="utf-8")
    return folder


def _prepare(source, workspace, capsys, *, report=True, products_only=True):
    args = ["prepare-episodes", "--workspace", str(workspace), "--demonstrations", str(source),
            "--project-id", "stations"]
    if products_only:
        args.append("--products-only")
    if report:
        args.append("--preparation-report")
    result = main(args)
    captured = capsys.readouterr()
    assert result == 0, captured.err
    return json.loads(captured.out)


def test_report_suggests_filename_roles_without_changing_manifest_supervision(tmp_path, capsys):
    source = tmp_path / "pairs"
    pair = _pair(source, "north")
    hidden_content = "The sidecar body is private and must not appear in the filename inventory."
    for relative_name in ("method.md", "corrections.txt", "evidence/claim-index.json", "evidence/random.json",
                          "reviews/qa-decisions.json", "traces/activity.log"):
        path = pair / relative_name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(hidden_content, encoding="utf-8")

    baseline = tmp_path / "baseline"
    baseline_receipt = _prepare(source, baseline, capsys, report=False)
    assert "preparation_report" not in baseline_receipt
    assert not (baseline / "episode-preparation-report.md").exists()

    with_report = tmp_path / "with-report"
    receipt = _prepare(source, with_report, capsys)
    report_path = with_report / "episode-preparation-report.md"
    assert receipt["preparation_report"] == str(report_path)
    report = report_path.read_text(encoding="utf-8")
    assert "input.json" in report and "output.csv" in report
    for path, role in (("method.md", "procedure"), ("corrections.txt", "correction"),
                       ("evidence/claim-index.json", "nested claims"), ("evidence/random.json", "evidence"),
                       ("reviews/qa-decisions.json", "acceptance or rejection"),
                       ("traces/activity.log", "trajectory")):
        assert any(path in line and role in line for line in report.splitlines())
    assert hidden_content not in report
    assert "scientist confirmation" in report
    assert receipt["dataset_sha256"] == baseline_receipt["dataset_sha256"]
    episode, = json.loads((with_report / "training-episodes.json").read_text())["episodes"]
    assert episode["supervision"] == {"products": True, "grounded": False, "procedure": False,
                                      "corrective": False, "contrastive": False, "constraints": False,
                                      "behavioral": False}
    assert not episode["feedback"] and not episode["trajectory"] and not episode["methods"]


def test_report_groups_matching_inputs_and_products_and_excludes_linked_sidecars(tmp_path, capsys):
    source = tmp_path / "pairs"
    north = _pair(source, "north")
    _pair(source, "north-repeat")
    _pair(source, "east", method="manual", value=4)
    _pair(source, "west", method="automated")
    private = tmp_path / "held-out"
    private.mkdir()
    (private / "unseen-acceptance.json").write_text("held out", encoding="utf-8")
    (north / "reviews").symlink_to(private, target_is_directory=True)
    (north / "traces").mkdir()
    (north / "traces/linked.json").symlink_to(private / "unseen-acceptance.json")

    workspace = tmp_path / "workspace"
    _prepare(source, workspace, capsys)
    report = (workspace / "episode-preparation-report.md").read_text(encoding="utf-8")
    assert "Byte-identical task/product pairs omitted during ingestion" in report
    assert "north-repeat" in report
    assert any("identical parsed task" in line and "east" in line and "north" in line
               for line in report.splitlines())
    assert any("identical product bytes" in line and "north" in line and "west" in line
               for line in report.splitlines())
    assert any("method" in line and "2 distinct values" in line for line in report.splitlines())
    assert "unseen-acceptance" not in report and "linked.json" not in report
    assert str(source) not in report and str(private) not in report


def test_report_describes_imported_provenance_and_flags_reused_citation(tmp_path, capsys):
    source = tmp_path / "pairs"
    cited_uri = "https://example.org/evidence"
    for pair in (_pair(source, "north"), _pair(source, "south", value=8)):
        evidence = pair / "evidence"
        evidence.mkdir()
        (evidence / "source-manifest.json").write_text(json.dumps({"schema_version": 2, "sources": [{
            "source_id": "source-1", "cited_uri": cited_uri, "provider": "fixture",
            "fidelity": "normalized_source", "status": "cited",
        }]}), encoding="utf-8")
        (evidence / "source-evidence-index.json").write_text(
            '{"schema_version": 2, "claims": [], "citation_scopes": [], "evidence_links": []}', encoding="utf-8",
        )

    workspace = tmp_path / "workspace"
    _prepare(source, workspace, capsys, products_only=False)
    report = (workspace / "episode-preparation-report.md").read_text(encoding="utf-8")
    assert "0 verified links" in report
    assert "Fidelity" in report and "normalized_source" in report
    assert "Availability" in report and "`cited`" in report
    assert any("shared cited source fingerprint" in line and "north" in line and "south" in line
               for line in report.splitlines())
    assert cited_uri not in report
