# HIKARI Experiment 005

This is a fixed-evidence study of methodological formulation with objective-only and synthetic task/product supervision. The supervised source passages are fictional in both evaluation partitions. A source-first AI reviewer is independent of package formulation and production requests. Investigator adjudication remains pending.

## Run and archive

The confirmed authority is in [scientific-authority.json](scientific-authority.json). The [protocol](protocol.md) and [environment and custody report](environment-and-custody.md) explain the design, selection, shared authority, and limits. The exact baseline is the consolidated main commit identified in the frozen manifest. Record any change of backend or study material as a new version.

Prepare the public example pairs with the existing CLI. Use the local synthetic roster from authorized study custody when reproducing this run. The public manifest publishes exact task and corpus digests. It keeps exact passages, raw prompts, candidate packages, judgments with quoted evidence and prospective answer content out of the repository.

```powershell
uv sync --frozen --extra dev --extra documents
uv run python -m hikari.cli prepare-episodes --demonstrations benchmarks/phase_vi/oasis/germany-demonstrations --workspace runs/experiment-005/prepared-episodes --project-id oasis-germany-public-demonstrations --products-only --synthetic --preparation-report
uv run python benchmarks/phase_ix/experiment_005/run_study.py freeze --archive runs/experiment-005 --prepared runs/experiment-005/prepared-episodes
uv run python benchmarks/phase_ix/experiment_005/run_study.py run --archive runs/experiment-005 --prepared runs/experiment-005/prepared-episodes
uv run python benchmarks/phase_ix/experiment_005/review_projection_correction.py --archive runs/experiment-005 --prepared runs/experiment-005/prepared-episodes
uv run python benchmarks/phase_ix/experiment_005/run_study.py report --archive runs/experiment-005 --prepared runs/experiment-005/prepared-episodes
uv run python benchmarks/phase_ix/experiment_005/publication.py
uv run python benchmarks/phase_ix/experiment_005/audit_receipts.py --archive runs/experiment-005 --prepared runs/experiment-005/prepared-episodes
```

Report generation first produces local working summaries. Run the publication filter before committing summaries and review the staged files. The provider records, original corpus and prospective reconstructions remain in the local run archive. On Windows, the manifest identifies the actual checked-out text bytes, including the line endings present at freeze.

## Results

- [Final assessment](final-assessment.md)
- [Frozen partition and configuration commitments](frozen-manifest.json)
- [Supervision inventory](supervision-inventory.json)
- [Configuration comparison](configuration-summaries.json) and [initialization and repair outcomes](initialization-and-repair.json)
- [Fixed-evidence development and prospective cells](fixed-evidence-results.json) and [treatment metrics](treatment-metrics.json)
- [Operational resources](resource-accounting.json)
- [Versioned review projection correction](review-projection-correction.md)
