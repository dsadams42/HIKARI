# Spatial Coverage Planner Design

## Intent

Add a generalized vector spatial coverage-planning tool to HIKARI so collection can respond to
the locations of observations already acquired. The tool will calculate spatial gaps
deterministically, rank them using project-package policy, and convert selected gaps into bounded
follow-up acquisition objectives. It extends HIKARI's existing spatial resolution and repeated
collection loop without embedding GEOINT- or domain-specific scientific assumptions in the core.

## Goals

- Support project-defined vector study areas and deterministic square-grid coverage units.
- Measure supported observation counts and nearest-observation distance by spatial unit.
- Preserve point uncertainty and avoid treating boundary-ambiguous observations as confirmed
  spatial coverage.
- Produce stable, inspectable spatial gap identifiers, geometries, metrics, and priorities.
- Feed spatial gaps into the existing bounded repeated-collection coordinator.
- Allow learned, objective-driven, hybrid, or human-authored project packages to configure the
  same spatial policy contract.
- Preserve package version, workflow run, observation, validation, and evidence provenance.
- Expose results through programmatic services, the CLI, and workbench diagnostics.

## Non-goals

- Raster, imagery, terrain, line-of-sight, routing, or network analysis.
- Automatic geocoding or a bundled gazetteer.
- General spatial database infrastructure.
- Arbitrary user-supplied spatial expressions or generated executable code.
- Automatically selecting a scientifically valid sampling design without project knowledge or
  human approval.
- Treating spatial completeness as proof of scientific representativeness.

## Anti-goals

- Do not let an LLM perform deterministic geometry or distance calculations.
- Do not silently count observations with invalid coordinates, unresolved spatial identity, or
  boundary-crossing uncertainty as confirmed coverage.
- Do not hardcode geographic regions, sampling densities, or GEOINT-specific terminology.
- Do not rewrite historical spatial reports when a package policy changes.

## Existing foundation

HIKARI already validates WGS84 coordinates, computes Haversine distance, performs point-in-polygon
association, detects overlapping or boundary regions, uses distance during entity resolution, and
supports named geographic-unit coverage gaps. The repeated collection coordinator already turns
coverage gaps into follow-up discovery objectives. These capabilities remain in place.

The missing bridge is a geometry-aware planner that derives coverage units and gaps from the
distribution of supported observations. Today, point-in-polygon decisions and named-unit coverage
are stored separately and are not automatically converted into spatial collection priorities.

## Approaches considered

### 1. Minimal WGS84 extension

Implement grids and thresholds directly using the current dependency-free latitude/longitude
helpers. This minimizes dependencies but becomes fragile for projected cell sizes, clipping,
uncertainty buffers, and larger or higher-latitude study areas.

### 2. Generalized vector spatial coverage planner — selected

Use trusted vector geometry and coordinate-transformation libraries behind HIKARI-owned contracts.
Project packages define study geometry and coverage thresholds. The planner produces stable cells,
metrics, gaps, and follow-up targets. This provides the desired GEOINT collection behavior without
committing HIKARI to a full GIS platform.

### 3. Full geospatial subsystem

Add raster, terrain, network, imagery-footprint, indexing, and advanced sampling support at once.
This is broader than the demonstrated requirement and would obscure whether the basic adaptive
spatial collection loop is scientifically useful.

## Dependencies

- Shapely 2.x for trusted vector construction, intersection, containment, buffering, and clipping.
- pyproj 3.x for explicit CRS validation and transformations.

Both dependencies run inside deterministic HIKARI tools. Runtime reasoning sessions receive typed
results, not direct access to either library. The initial implementation will use an explicitly
configured projected analysis CRS, defaulting to EPSG:6933 for ordinary global mid-latitude
fixtures. Antimeridian-crossing and polar study areas are rejected with an explicit capability
limitation until independently supported and tested.

## Project-package contract

Extend `CoverageObjective` with an optional `spatial_policy`.

`SpatialCoveragePolicy` contains:

- `policy_id` and `version`.
- `study_area`: an EPSG:4326 HIKARI `Polygon`.
- `analysis_crs`: an explicit projected CRS identifier.
- `cell_size_m`: square cell edge length.
- `max_cells`: a hard deterministic grid-generation budget.
- `minimum_supported_observations_per_cell`.
- Optional `maximum_distance_to_supported_observation_m`.
- Optional `SpatialPriorityZone` polygons with bounded declarative weights.
- `count_reviewed_only`: whether only accepted/corrected observations satisfy coverage.
- `knowledge_status`: preserving whether the policy is explicit, confirmed, demonstrated,
  tentative, or unresolved.

A spatial policy requires `spatial_coverage_planning` and `coverage_assessment` capabilities.
If coordinates must first be resolved against configured regions, the package also declares
`spatial_resolution`. Tentative policies may be executed only experimentally and remain subject to
human review; they cannot silently become authoritative completion criteria.

## Spatial observation contract

Extend `CoverageRecord` with an optional typed WGS84 `coordinate` and spatial resolution status.
Collection constructs these values from persisted observations and resolution records rather than
asking the reasoning backend to restate them.

An observation can satisfy a cell only when:

- its scientific validation disposition is supported;
- its review status satisfies the package policy;
- it has a valid WGS84 coordinate;
- its coordinate lies inside the study area; and
- its uncertainty radius does not cross the selected cell boundary.

Invalid, outside, unresolved, or boundary-ambiguous points remain visible in the report but do not
silently satisfy confirmed coverage.

## Planner outputs

`SpatialCoveragePlanner.assess(policy, records)` returns a versioned
`SpatialCoverageReport` containing:

- Stable policy and report digests.
- Generated and clipped grid cells with stable identifiers.
- Supported, provisional, and excluded observation identifiers per cell.
- Observation count, distance from the clipped cell centroid to the nearest supported observation,
  and applicable thresholds.
- Cell status: covered, undersampled, distance gap, ambiguous, or outside.
- Ranked `SpatialCoverageGap` objects.
- Global counts and explicit warnings or unsupported conditions.

Each gap retains:

- Cell identifier and clipped polygon.
- Centroid and bounding coordinates in WGS84.
- Deterministic reason and measured deficit.
- Declarative priority inputs and final score.
- A bounded human-readable follow-up objective.

The distance criterion is explicitly a cell-centroid sampling criterion; it is not represented as
complete areal coverage. A future package may add an independently validated area-coverage method.

Ranking is deterministic: blocking scientific deficits first, then intersecting priority-zone
weight, observation
deficit, nearest-observation distance, and stable cell identifier. No model-generated confidence is
used as a numeric spatial priority.

## Geometry behavior

1. Validate the WGS84 study polygon and reject self-invalid, antimeridian-crossing, or unsupported
   polar geometry.
2. Transform the study area into the configured projected analysis CRS.
3. Generate a stable square grid aligned to a deterministic CRS origin.
   Estimate the cell count first and fail before allocation when `max_cells` would be exceeded.
4. Clip intersecting cells to the study area and discard zero-area intersections.
5. Transform observation coordinates and conservative uncertainty buffers into the analysis CRS.
6. Assign confirmed points to exactly one cell. Points on a boundary or whose uncertainty crosses
   a cell boundary remain provisional and require review.
7. Calculate counts and nearest distances deterministically.
8. Emit gaps for cells that fail either configured criterion.

Grid generation is reproducible from package content and does not depend on collection order.

## Coverage and collection integration

`CoverageService` invokes the spatial planner when a spatial policy exists and embeds the spatial
report in `CoverageReport`. Spatial gaps are mapped to ordinary coverage gaps with a typed spatial
target so existing stop conditions, budgets, persistence, and experiment records continue to work.

`CollectionCoordinator` converts a selected spatial gap into a follow-up `DiscoveryObjective` by
adding:

- the gap's bounded scientific objective;
- its cell identifier;
- WGS84 centroid and bounding box;
- any package-supplied geographic label; and
- the still-missing scientific attributes.

Discovery providers remain responsible only for search and retrieval. They do not decide whether
the spatial objective has been satisfied. After the next scientific workflow finishes, the planner
recalculates the complete report from persisted observations.

## Workflow and capability registry

Add `spatial_coverage_planning` as an implemented generalized capability with deterministic
operations `generate_cells`, `assign_observations`, `measure_coverage`, and `rank_spatial_gaps`.
The compiler places it after spatial resolution and scientific validation and before aggregate
coverage assessment. Packages without a spatial policy retain their existing workflows unchanged.

## Persistence and provenance

Spatial policy remains immutable inside the project-package version. Collection rounds persist the
spatial report, selected spatial gap identifiers, and resulting discovery objective. Stable cell
identifiers allow reports from different rounds to be compared without rewriting prior state.
Observation and evidence lineage remains in existing scientific persistence; the spatial report
references observation identifiers rather than duplicating scientific records.

## Operator experience

The CLI and workbench expose:

- Spatial policy and analysis CRS.
- Study-area and grid summary.
- Covered, provisional, and missing cells.
- Ranked next spatial targets and the reason each was selected.
- Collection progress across rounds.
- Explicit warnings for invalid, outside, ambiguous, or unsupported geometry.

The initial workbench view may use a tabular cell report and compact SVG map generated from report
geometry. It will not introduce a full interactive GIS dependency.

## Security and scientific boundaries

- CRS identifiers, thresholds, and weights are validated declarative values.
- No arbitrary geometry expressions, Python, SQL, shell, or provider code is accepted.
- Geometry and transformation failures stop or mark the relevant target unresolved.
- Retrieved evidence cannot alter spatial policy or expand collection bounds.
- Coordinates extracted by reasoning remain draft scientific observations until validation and
  review; spatial planning does not confer scientific validity.
- Follow-up objectives remain within the approved study area and collection budgets.

## Verification

Deterministic tests will demonstrate:

- Stable projected grid generation and clipped cells.
- Identification and ranking of unsampled cells.
- Minimum-count and maximum-distance criteria.
- Conservative treatment of boundary and uncertainty-crossing observations.
- Exclusion of unsupported, rejected, invalid, or outside observations.
- Project-package and compiler validation.
- Spatial report persistence across restart.
- A replay collection in which round one leaves a spatial gap and round two targets and resolves it.
- Unchanged behavior for projects without spatial policy.
- Rejection of malformed CRS values, antimeridian geometry, unsafe thresholds, and malicious
  evidence instructions.

These are implementation and integration claims only. Development-authored spatial fixtures do not
establish independent scientific validity or real-world GEOINT effectiveness.

