# Multi-product historical episodes

A historical episode contains one scientific task and one or more named products, along with any explicit product relationships, source evidence, procedures, feedback, and reference semantics. Counts describe tasks and nested product records. A tabular row and a geographic feature may describe the same entity and do not add independent training episodes.

## Prepare an episode

Put `input.json`, the unchanged product files, and `products.json` in one episode directory. Place each episode directory under the collection root. The curator supplies the declaration with filenames, types, and any known relationships.

```text
demonstrations/
  example-001/
    input.json
    products.json
    areas.geojson
    measurements.parquet
    report.md
```

```json
{
  "schema_version": 1,
  "products": [
    {
      "name": "areas",
      "kind": "geographic_vector",
      "path": "areas.geojson",
      "primary_key": ["area_id"]
    },
    {
      "name": "measurements",
      "kind": "table",
      "path": "measurements.parquet",
      "sensitive_fields": ["precise_location"]
    },
    {"name": "report", "kind": "report", "path": "report.md"}
  ],
  "relationships": [
    {
      "kind": "foreign_key",
      "source": "measurements",
      "target": "areas",
      "source_keys": ["area_id"],
      "target_keys": ["area_id"],
      "cardinality": "many_to_one"
    },
    {"kind": "unresolved", "source": "report", "target": "areas"}
  ]
}
```

The loader supports these product kinds and files.

| Kind | Files | Deterministic profile |
| --- | --- | --- |
| `table` | CSV, record-array JSON, Parquet | Field types, missing and distinct counts, and up to five representative rows with short scalar values |
| `geographic_vector` | FeatureCollection GeoJSON, GeoParquet 1.0 or 1.1 with WKB geometry | Attribute schema, feature count, recognized CRS identifier, geometry types |
| `report` | UTF-8 TXT or Markdown, PDF | Format and byte length |

A path is relative to the episode directory and can point to a nested file. Product names use lowercase identifiers. Inputs, product declarations, and reserved evidence, review, procedure, and trace locations have separate roles. Files reached through symbolic links, junctions, or parent traversal are rejected. A bundle allows up to eight products and 24 relationships. Individual products are limited to 64 MiB and each bundle's product bytes to 128 MiB. Tabular and geographic profiles apply row, field, and decoded size limits.

A declared relationship can be `foreign_key`, `scientific_correspondence`, `derived_from`, `shared_entity`, `temporal`, `spatial`, or `unresolved`. A relationship can include corresponding source and target field lists and one of `one_to_one`, `one_to_many`, `many_to_one`, or `many_to_many`. Keys name columns in their own product. A foreign key targets the declared primary key of the other product. An unresolved relationship omits keys and cardinality. Declaration validation checks named products and schema fields. Scientific linkage, key uniqueness, coverage, and permissible transformations still require independent checks or researcher adjudication.

```sh
hikari prepare-episodes --workspace prepared --project-id example \
  --demonstrations demonstrations --preparation-report
```

The local collection preserves the original files by artifact hash. The episode manifest supplies task and product fingerprints to the existing partition audit. It also records the bundle fingerprint, product type, reference semantics, declared product authority, and relationships. Local preparation reports list product types and declared relationships with the same review surface used for existing historical episodes. Existing packet and annotations formats remain available for source evidence, procedures, and review feedback. A separate annotations directory binds to the task SHA-256 and, for a named bundle, the manifest's `bundle_sha256` in the annotation's `product_sha256` field.

## Inspect an episode in the Workbench

In **Artifacts**, choose an **Episode folder** and select **Inspect historical episode**. The folder must contain only the task, declaration, and declared products. The Workbench accepts up to 8 MiB per file and a 25 MiB request. It shows each product's schema, keys, geometry types where applicable, and the declared relationships. Inspection runs locally and stores the original product files in the project archive.

To include the profile in a composed proposal, select **Use this project's observation draft** and explicitly authorize the inspected historical product schemas and relationships. This sends the reviewed structural profile and authority, with no source files or row values. Each proposal binds to the exact staged episode. Older single-table examples continue through the guided learning materials controls.

## Exposure and scientific authority

Training selection applies to whole adaptation episodes. Product-only selection removes evidence columns, citations, and source packets. A bounded product view provides separate schemas, profiles, and relationship declarations. It excludes product paths and archive identifiers, report text, binary values, GeoJSON and WKB geometry, coordinates in recognized fields, and user-declared `sensitive_fields`. Geographic attribute profiles omit record values. Declare sensitive fields when names do not identify their contents. Per-episode profile and relationship character budgets preserve each product's identity and indicate schema or link omissions. The exposure receipt records the product names, projection size, and SHA-256. The single-pass adapter can archive the exact product projection sent with a request.

The historical draft and partial-reference defaults remain in effect. Annotations can document authorized supervision for the episode. Development and holdout references are handled by the evaluator; declaring a historical association does not establish an independent scientific reference. The legacy observation workflow adapter requires a scientist-confirmed observation output design when it has only multi-product demonstrations. Artifact workflow bindings define each output product independently.

## Compatibility

Folders containing `input.json` and one `output.csv`, `output.json`, or `output.parquet` continue to work directly. The legacy serialized fields and manifest fingerprints remain stable for collections of legacy pairs. In a named view, such an episode has one product named `output`. Schema version 3 permits both explicit bundles and legacy pairs in one collection. To make existing files part of an explicit named bundle, add a `products.json` declaration with their current paths. The original artifact bytes and their hashes stay unchanged. The new bundle receives its own workflow-level identity.

The products-only compatibility check used the six supplied OASIS episodes on checkpoint `4dbdc37` and Phase V. Both prepared six episodes with 50 CSV records and dataset SHA-256 `c47458e099379957a7fe029585c69707ce5d8298f76c454b03660de4e5fbb88e`. The comparison ran locally and measured preparation compatibility. The original source and curation files remained in their local archive.
