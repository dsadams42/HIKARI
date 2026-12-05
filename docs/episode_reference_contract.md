# Scientific reference contract

The [research brief](research_brief.md) defines scientific evaluation as an evaluator-owned activity. Development replay and independent study scoring accept reference declarations separately from the execution task. Historical training episodes record reference semantics in the [episode manifest](learning_architecture.md). A curator supplies the evaluation criteria and their authority separately.

## Completeness and authority

`reference_semantics` describes coverage of the declared observation or record keys. Use `exact` for an exhaustive reference and `partial` for a non-exhaustive reference. The default is `partial` in development replay and `exact` in independent study scoring. A listed key still requires its declared outcome under either setting.

Set-valued and constraint-based criteria require a `reference_authority` on their case or task. Its `kind` may be `deterministic`, `authoritative_specification`, `independently_verified`, or `expert_adjudicated`. `reference_id` identifies the curated construction, specification, verification, or decision. Expert-adjudicated references also require `reviewer_id`. The evaluator validates the form of this declaration. The curator is responsible for its scientific provenance. An authority declaration can also accompany a scalar reference or an explicit abstention.

## Development replay

Each expectation identifies an `entity_label`, `attribute_id`, and `outcome` and provides citations as `source_uri` and `quote` pairs. A `supported` outcome takes a scalar `value` and optional `unit`, an alternative set, or a numeric interval. The following fragments illustrate the latter two forms.

```json
{
  "value": {
    "kind": "set_valued",
    "options": [{"value": 4.5, "unit": "mg/L"}, {"value": 4500, "unit": "ug/L"}]
  }
}
```

```json
{
  "value": {"kind": "constraint_based", "minimum": 4.4, "maximum": 4.6},
  "unit": "mg/L"
}
```

An alternative matches a complete value and unit pair. Interval endpoints are inclusive and either endpoint can be omitted. The evaluator uses the unit as declared. Each accepted measurement must have the required citations and clear scientific validation. An `abstain` outcome omits both `value` and `unit` and cites evidence that the run must inspect. Unlisted observations appear in the local evaluator receipt as `unassessed_observations` for partial references. They are recorded as unexpected observations and fail an exact case. The induction loop receives failure categories with the relevant configured field where available.

## Independent study scoring

Each task keeps `records` and its matching configuration. An optional `record_criteria` entry identifies one existing record with a `key` array in matching-key field order. A set-valued criterion specifies a list of correlated alternatives as field overrides on that record. An interval criterion maps evaluated scientific fields to numeric bounds. Other fields retain the record's declared values and matching configuration. For example, with `entity_id` as the matching key, a task can include the following criteria.

```json
{
  "reference_semantics": "partial",
  "reference_authority": {
    "kind": "expert_adjudicated",
    "reference_id": "review-031",
    "reviewer_id": "scientist-2"
  },
  "record_criteria": [
    {
      "kind": "set_valued",
      "key": ["station-a"],
      "alternatives": [{"value": 4.5, "unit": "mg/L"}, {"value": 4500, "unit": "ug/L"}]
    },
    {
      "kind": "constraint_based",
      "key": ["station-b"],
      "intervals": {"value": {"minimum": 4.4, "maximum": 4.6}}
    }
  ]
}
```

The scorer checks each alternative as a whole record and uses the best matching alternative for field-level accuracy. An interval replaces the equality or tolerance check for that field. Citation annotations on the reference record apply to all accepted alternatives. `record_correctness` uses matched records, coverage uses listed references, and provenance uses all predicted records. `unassessed_record_count` identifies unlisted predicted records under a partial reference, and `unexpected_record_count` identifies unlisted predicted records under an exact reference. `assessed_record_correctness` divides correct predictions by the total of matched and unexpected predictions. The reference input and score report belong outside the runtime archive, with the existing evaluator isolation checks for holdout captures.
