# Independent scientific review

A scientific case defines the task, frozen measurement requirements, available original evidence, and applicable authority. An investigator or custodian prepares this case independently of a candidate submission. The case may point to source locations or include preserved excerpts. Typed authority records carry explicit provenance. A versioned reviewer profile describes how to interpret the evidence and measurements. The evaluator checks the profile digest before every stage. An advisory profile supplies reviewer knowledge and cannot grant scientific permission.

## Stage boundaries

| Stage | Inputs | Immutable receipt |
| --- | --- | --- |
| Source reconstruction | Review case, original evidence, reviewer context, approved formula and task parameters | `reconstruction.json` |
| Scientific correspondence | Sealed reconstruction and independently introduced candidate claims and abstentions | `judgment.json` |
| Qualitative diagnosis | Sealed judgment, explicit configuration, and structured trace records | `diagnosis.json` |

Each stage uses its own tool-free backend request. The first-stage interface has no production-submission argument. Construct its measurement descriptors from the frozen task and recognized requirement names. Keep submitted values, candidate-specific hints, calibration answers, and test references out of this input. The second-stage interface has no execution trace or configuration argument. Receipts bind the frozen case, reviewer configuration, and preceding stage digests. Judgment receipts preserve the submitted record, independent reconstruction, measurement correspondence, exact source linkage, field completeness, and separate record, abstention, and task outcomes. An unverified reconstruction prevents scientific acceptance. A receipt digest detects accidental mutation or mismatched inputs. Custody of the underlying evidence, receipts, and accepted profile digest remains an investigator responsibility.

The evaluator checks exact quotes, known identifiers, compatible unit conversions, numeric tolerance authorized by the task, required fields, and duplicate reconstruction anchors. Typed formula evaluation reuses the standard scientific formula executor and its argument authority and compatibility checks. It reconstructs inputs from independently captured observations and authorized case parameters. Published derived values still need an authorized formula identity, exact argument lineage, and matching interpretation. Unknown contexts, unavailable authority, and conflicting requirements can remain explicit. Failed backend responses and invalid citations prevent comparison against an unreliable reconstruction.

Diagnoses preserve the observed scientific failure, the cause category and its certainty, supporting identifiers, a suggested improvement, and scientific constraints. A diagnostic inference about configuration or software requires actual trace pointers before it can be marked established by the evaluator. An external calibration, or engineering and scientific review, must still establish that the cited trace is causally sufficient. Preserve project-policy conflicts for adjudication.

## Reviewer profile and calibration

The initial OASIS/PDT profile is a filtered advisory projection of the publication-safe reviewer package. Its provenance record identifies the checked source artifacts, normalized historical authority fixtures, original package hash, and runtime profile digest. Case-specific references, raw labels, and absolute machine paths remain outside its reasoning payload. Use the task's current approved typed formula snapshot in `ReviewCase.formulas`. The project-specific catalog snapshot does not establish new defaults or current scientific permission.

The separately packaged calibration collection contains historical examples and explicitly synthetic controls. Its comparison labels are AI-assisted findings or fixture expectations. Human agreement and fresh native QAQC agreement are left unmeasured until those reviews are obtained. The evaluator's own calibration does not establish human-level performance. The calibration script stores every case receipt and individual disagreement. It can repeat a case or compare an equivalent presentation against an identical source reconstruction.

Run only with authorization to transfer the selected public or synthetic passages through the configured CLI. Stage reconstruction and judgment require up to two model calls per case. Repeated trials and an optional alternate presentation consume additional calls. The script does not access live sources.

```sh
PYTHONPATH=src python scripts/calibrate_scientific_evaluator.py \
  --context-directory benchmarks/phase_ix/experiment_003/evaluator_context \
  --output /absolute/path/to/an/authorized/new/calibration-run \
  --case calibration-qualified --repeat 2 --compare-presentation \
  --authorize-reviewed-transfer
```

## Adapting the reviewer to another scientific task

A new project can supply source-backed measurement definitions, expected context and units, authorized observation and derivation rules, and examples reserved for calibration. For displacement assessment, the case can name the population definition, geographic entity, time scope, and product fields. The reviewer can then check population-to-geography correspondence and withhold an allocation that lacks authority. The same evaluator models and stage boundaries apply. Use newly sourced independent final tests that do not share task answers with calibration or scientific fitting.

Relevant assets are in the [Experiment 003 reviewer-context directory](../benchmarks/phase_ix/experiment_003/evaluator_context/).
