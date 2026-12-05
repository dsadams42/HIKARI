"""Write a local review report from a prepared manifest and optional sidecar names."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile

from hikari.demonstrations.episodes import EpisodeManifest
from hikari.demonstrations.models import DemonstrationCollection
from hikari.demonstrations.products import PRODUCT_BUNDLE_FILENAME, episode_product_context
from hikari.demonstrations.supervision import SupervisionKind
from hikari.evaluation.isolation import _is_link_or_reparse

_SIDE_FOLDER_ROLES = {
    "evidence": "evidence",
    "reviews": "acceptance or rejection",
    "traces": "trajectory",
    "procedures": "procedure",
}
_WORD_ROLES = (
    ("evidence", {"evidence", "source", "sources", "citation", "citations", "snapshot"}),
    ("possible evaluation reference", {"evaluator", "holdout", "heldout", "reference", "references"}),
    ("nested claims", {"claim", "claims"}),
    ("acceptance or rejection", {"acceptance", "rejection", "review", "decisions", "qa", "qc", "qaqc"}),
    ("procedure", {"procedure", "procedures", "protocol", "method", "methods", "strategy", "plan"}),
    ("trajectory", {"trace", "traces", "trajectory", "transcript", "dialogue", "activity", "log"}),
    ("correction", {"correction", "corrections", "corrective", "feedback", "amendment"}),
    ("constraints", {"constraint", "constraints", "criteria", "requirements", "policy"}),
    ("behavior", {"behavior", "behaviour", "status", "metrics", "retries"}),
)


def _label(value: str) -> str:
    """Keep local filenames and labels as inert inline text."""
    literal = escape(value).replace("\n", "&#10;").replace("\r", "&#13;").replace("`", "&#96;")
    return f"`{literal}`"


def _sidecars(folder: Path, paired_names: set[str]) -> list[Path]:
    if _is_link_or_reparse(folder) or not folder.is_dir():
        return []
    files: list[Path] = []
    for path in folder.iterdir():
        if path.name.startswith(".") or path.name in paired_names or _is_link_or_reparse(path):
            continue
        if path.is_file():
            files.append(path.relative_to(folder))
        if path.is_dir() and path.name.casefold() in _SIDE_FOLDER_ROLES:
            for directory, children, names in path.walk(follow_symlinks=False):
                children[:] = [name for name in children if not name.startswith(".")
                               and not _is_link_or_reparse(directory / name)]
                files.extend((directory / name).relative_to(folder) for name in names
                             if not name.startswith(".") and not _is_link_or_reparse(directory / name)
                             and (directory / name).is_file())
    return sorted(files, key=lambda path: path.as_posix())


def _roles(path: Path) -> str:
    words = set(re.findall(r"[a-z0-9]+", path.stem.casefold()))
    roles = [role for role, patterns in _WORD_ROLES if words & patterns]
    folder_role = _SIDE_FOLDER_ROLES.get(path.parts[0].casefold()) if len(path.parts) > 1 else None
    if folder_role and folder_role not in roles:
        roles.append(folder_role)
    if {"evidence", "index"} <= words and "nested claims" not in roles:
        roles.append("nested claims")
    return ", ".join(roles) or "role unresolved"


def _render_report(collection: DemonstrationCollection, manifest: EpisodeManifest) -> str:
    source_root = Path(collection.metadata["source_root"])
    demos = {item.demonstration_id: item for item in collection.demonstrations}
    lines = [
        "# Episode preparation report",
        "",
        f"Report schema 2 for dataset SHA-256 `{manifest.digest}`.",
        f"The manifest contains {manifest.episode_count} task episodes and {manifest.record_count} nested product records.",
        "",
        "The pair associations come from named input and product files in the same folder. Sidecar roles below are",
        "proposals based on filenames and folder names. Confirm their association with the episode and individual",
        "records before declaring supervision. Claim-to-evidence links, acceptance criteria, correction authority,",
        "and whether a trajectory was observed or reconstructed require scientist confirmation. Keep independent",
        "evaluation references separate from adaptation materials. This report reads optional sidecar names only.",
        "",
        "## Task and sidecar inventory",
    ]
    groups: dict[tuple[str, str], set[str]] = defaultdict(set)
    coverage: Counter[SupervisionKind] = Counter()
    product_authorities: Counter[str] = Counter()
    for episode in sorted(manifest.episodes, key=lambda item: demos[item.episode_id].metadata["source_folder"]):
        demo = demos[episode.episode_id]
        name = demo.metadata["source_folder"]
        input_name = demo.task_input.original_name
        product_authority = episode.product_authority
        product_authorities[product_authority.value] += 1
        refs = episode.supervision_artifacts
        present = {ref.kind for ref in refs}
        coverage.update(present)
        groups[("identical parsed task", episode.task_group)].add(name)
        for product in episode.named_products:
            groups[("identical product bytes", product.sha256)].add(name)
        for group in episode.scientific_groups:
            groups[("shared declared scientific group", group)].add(name)
        lines += ["", f"### {_label(name)}", ""]
        if demo.task_output is not None and episode.product is not None:
            output_name = demo.task_output.original_name
            excluded_names = {input_name, output_name}
            lines += [
                f"- {_label(input_name)} paired with {_label(output_name)}. {episode.record_count} product records.",
                f"- Task SHA-256 `{episode.task.sha256}` and product SHA-256 `{episode.product.sha256}`.",
            ]
        else:
            excluded_names = {input_name, PRODUCT_BUNDLE_FILENAME, *(product.relative_path for product in demo.products)}
            lines += [
                f"- {_label(input_name)} paired with {len(episode.products)} named products "
                f"containing {episode.record_count} nested records.",
                f"- Task SHA-256 `{episode.task.sha256}` and bundle SHA-256 `{episode.bundle_sha256}`.",
            ]
            for product in episode.products:
                count = f", {product.record_count} records" if product.record_count is not None else ""
                lines.append(f"- Product {_label(product.name)} ({_label(product.file_format or product.kind)}"
                             f"{count}). SHA-256 `{product.sha256}`.")
            for relationship in episode_product_context(demo)["product_relationships"]:
                label = _label(relationship["kind"])
                cardinality = f" with {_label(relationship['cardinality'])} cardinality" if "cardinality" in relationship else ""
                lines.append(f"- Declared {label} from {_label(relationship['source'])} to "
                             f"{_label(relationship['target'])}{cardinality}.")
        lines += [
            f"- Manifest reference semantics `{episode.reference_semantics.value}`.",
            f"- Historical product authority `{product_authority.value}` with eligibility "
            f"`{product_authority.eligibility.value}`.",
        ]
        if not episode.supervision.products:
            lines.append("- Product withheld from workflow-level training.")
        if episode.evidence is None:
            lines.append("- The manifest has no imported evidence packet. Claim-level support is unresolved.")
        else:
            evidence = episode.evidence
            lines.append(f"- Imported packet reports {evidence.cited_sources} cited sources, "
                         f"{evidence.candidate_claims} candidate claims and {evidence.verified_links} verified links.")
            for label, counts in (("Fidelity", evidence.fidelity_counts), ("Availability", evidence.availability_counts)):
                if counts:
                    lines.append(f"- {label} in the source manifest includes " + ", ".join(
                        f"{count} {_label(category)}" for category, count in sorted(counts.items())
                    ) + ".")
            for source in evidence.cited_source_fingerprints:
                groups[("shared cited source fingerprint", source)].add(name)
            for snapshot in evidence.snapshot_hashes:
                groups[("shared source snapshot hash", snapshot)].add(name)
        files = _sidecars(source_root / name, excluded_names)
        if files:
            declared = {ref.relative_path for ref in refs}
            lines.extend(f"- {_label(path.as_posix())} may supply {_roles(path)}." for path in files
                         if path.as_posix() not in declared)
        else:
            lines.append("- No optional sidecar filenames found in the pair folder or standard sidecar folders.")
        for ref in refs:
            authority = ref.resolved_authority
            label = f" {_label(ref.relative_path)}" if ref.relative_path else ""
            lines.append(f"- Declared{label} {_label(ref.kind.value)} with {_label(ref.origin)} origin, "
                         f"{_label(authority.value)} authority and {_label(authority.eligibility.value)} eligibility. "
                         f"SHA-256 `{ref.sha256}`.")
        missing = set(SupervisionKind) - present
        if missing:
            lines.append("- Undeclared modalities " + ", ".join(_label(kind.value) for kind in sorted(missing)) + ".")

    lines += ["", "## Supervision readiness", "",
              "Link verification concerns the cited evidence connection. Scientific adjudication requires its own declaration.",
              "", "Historical products by declared authority.", ""]
    lines.extend(f"- {_label(authority)} in {count} task episodes." for authority, count in sorted(product_authorities.items()))
    lines += ["", "Task episodes with declared artifacts by modality.", ""]
    lines.extend(f"- {_label(kind.value)} in {coverage[kind]} of {manifest.episode_count} episodes."
                 for kind in SupervisionKind)
    issues = Counter((issue.severity.value, issue.code) for issue in collection.issues)
    if issues:
        lines += ["", "Ingestion issues requiring review.", ""]
        lines.extend(f"- {count} {_label(severity)} entries for {_label(code)}."
                     for (severity, code), count in sorted(issues.items()))
    lines += ["", "## Coverage and potential leakage", "", "Categorical task input coverage by field.", ""]
    if manifest.parameter_value_counts:
        lines.extend(f"- {_label(field)} has {count} distinct values." for field, count in
                     sorted(manifest.parameter_value_counts.items()))
    else:
        lines.append("- No categorical task fields available for this summary.")
    lines += ["", "These counts describe submitted task settings. Evidence coverage and exercised methods need",
              "review of the products and trajectories. Keep nested records together when partitioning episodes.", ""]
    lines.append(f"Byte-identical task/product pairs omitted during ingestion ({manifest.duplicate_pairs}).")
    omitted = sorted(Path(issue.path).name for issue in collection.issues if issue.code == "duplicate_demonstration")
    if omitted:
        lines.append("Omitted folders " + ", ".join(_label(name) for name in omitted) + ".")
    repeated = sorted({(basis, tuple(sorted(names))) for (basis, _), names in groups.items() if len(names) > 1})
    if repeated:
        lines.append("")
        lines.extend(f"- Review for {basis} across " + ", ".join(_label(name) for name in names) + "."
                     for basis, names in repeated)
    lines += ["", "Review related entities, changing source URLs, derivative data and near-duplicates before using",
              "these episodes in a comparison. The checks cover exact fingerprints in the submitted manifest.", ""]
    return "\n".join(lines)


def write_preparation_report(collection: DemonstrationCollection, manifest: EpisodeManifest, workspace: Path) -> Path:
    """Save the local report separately from the manifest and its supervision."""
    report = _render_report(collection, manifest)
    destination = workspace / "episode-preparation-report.md"
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=workspace, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(report)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return destination
