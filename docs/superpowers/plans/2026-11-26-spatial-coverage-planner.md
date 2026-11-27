# Spatial Coverage Planner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a deterministic, project-configurable vector spatial coverage planner that identifies and ranks location-dependent collection gaps and feeds them into HIKARI's bounded repeated-collection workflow.

**Architecture:** A new `hikari.coverage.spatial` module uses Shapely and pyproj behind immutable HIKARI contracts. `CoverageObjective` optionally carries a spatial policy; `CoverageService` embeds the resulting report and typed gaps, while `CollectionCoordinator` translates selected spatial gaps into geographically bounded discovery objectives. Project packages and the capability registry control activation, and projects without a spatial policy preserve current behavior.

**Tech Stack:** Python 3.12, Pydantic 2.x, Shapely 2.x, pyproj 3.x, SQLite-backed existing collection state, pytest.

**Spec:** `docs/superpowers/specs/2026-11-26-spatial-coverage-planner-design.md`

## Global Constraints

- Keep generalized source free of PDT-, OASIS-, and domain-specific geographic assumptions.
- Geometry, CRS transformation, cell assignment, metrics, and ranking must be deterministic.
- Runtime reasoning sessions receive typed spatial results and never direct Shapely, pyproj, filesystem, SQL, or executable-code access.
- Source coordinates remain WGS84; the analysis CRS is explicit, validated, and versioned in the project package.
- Spatial coverage never promotes scientific observations or overrides validation/review state.
- Invalid, outside, unsupported, rejected, or boundary-ambiguous observations cannot silently satisfy confirmed spatial coverage.
- Existing packages without `spatial_policy` must compile and execute unchanged.
- Development fixtures are integration evidence, not independent GEOINT or scientific validation.

## Review Focus

- Antimeridian-crossing, polar, self-invalid, or untransformable study areas must fail explicitly; Task 2 adds rejection tests.
- A tiny cell size over a large study area must hit `max_cells` before allocating a grid; Task 2 adds a budget test.
- Points exactly on cell boundaries or with uncertainty crossing a boundary must remain provisional; Task 2 tests both cases.
- Unsupported/rejected observations and missing or invalid coordinates must not satisfy coverage; Task 3 tests filtering through real coverage service inputs.
- Spatial follow-up objectives must remain within the approved study area and cannot be enlarged by evidence text or model output; Task 5 tests objective construction and malicious evidence.
- Stable cell and gap identifiers must survive process restart and collection order changes; Tasks 2 and 5 test determinism and persisted resume.

---

### Task 1: Spatial policy and report contracts

**Files:**
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Modify: `src/hikari/coverage/models.py`
- Modify: `src/hikari/resolution/models.py`
- Test: `tests/coverage/test_spatial_models.py`

**Interfaces:**
- Consumes: existing `Coordinate`, `Polygon`, `KnowledgeStatus`, `CoverageRecord`, and `CoverageReport` conventions.
- Produces: `SpatialPriorityZone`, `SpatialCoveragePolicy`, `SpatialCellStatus`, `SpatialCoverageCell`, `SpatialCoverageGap`, and `SpatialCoverageReport`; extends `CoverageRecord.coordinate`, `CoverageRecord.spatial_resolution_status`, `CoverageObjective.spatial_policy`, and `CoverageReport.spatial_report`.

- [ ] **Step 1: Add failing contract tests**

Test that:

- a valid policy accepts an EPSG analysis CRS, positive cell size, thresholds, and bounded priority-zone weights;
- duplicate priority-zone identifiers, non-projected CRS, unsafe numeric values, and incompatible policy fields fail validation;
- cell, gap, and report models serialize to JSON and retain WGS84 centroids/bounds, observation IDs, metrics, reasons, weights, warnings, and stable digests;
- old `CoverageObjective`, `CoverageRecord`, and `CoverageReport` JSON without spatial fields still validates.

- [ ] **Step 2: Run contract tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/coverage/test_spatial_models.py -q`

Expected: FAIL because the spatial models and fields do not exist.

- [ ] **Step 3: Add pinned vector dependencies**

Add `shapely>=2.1,<3` and `pyproj>=3.7,<4` to base dependencies and refresh `uv.lock`.

- [ ] **Step 4: Implement immutable contracts**

Implement in `src/hikari/coverage/models.py`:

- `SpatialPriorityZone(zone_id: str, polygon: Polygon, weight: float)` with weight in `[0, 10]`.
- `SpatialCoveragePolicy(policy_id: str, version: str, study_area: Polygon, analysis_crs: str = "EPSG:6933", cell_size_m: float, max_cells: int = 10_000, minimum_supported_observations_per_cell: int = 1, maximum_distance_to_supported_observation_m: float | None = None, priority_zones: tuple[SpatialPriorityZone, ...] = (), count_reviewed_only: bool = False, knowledge_status: SpatialPolicyStatus)`.
- Typed cell, gap, and report models defined by the design.
- Backward-compatible optional fields on existing coverage contracts.

Define `SpatialPolicyStatus` locally with the same epistemic values used by project knowledge to
avoid a circular dependency from coverage models back into project models. Use
`pyproj.CRS.from_user_input` during policy validation and require a projected analysis CRS.

- [ ] **Step 5: Run tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/coverage/test_spatial_models.py tests/coverage/test_gap_collection.py -q`

Expected: PASS.

- [ ] **Step 6: Commit**

```powershell
git add pyproject.toml uv.lock src/hikari/coverage/models.py src/hikari/resolution/models.py tests/coverage/test_spatial_models.py
git commit -m "feat: define spatial coverage contracts"
```

### Task 2: Deterministic vector spatial planner

**Files:**
- Create: `src/hikari/coverage/spatial.py`
- Modify: `src/hikari/coverage/__init__.py`
- Test: `tests/coverage/test_spatial_planner.py`

**Interfaces:**
- Consumes: `SpatialCoveragePolicy` and `tuple[CoverageRecord, ...]` from Task 1.
- Produces: `SpatialCoveragePlanner.assess(policy: SpatialCoveragePolicy, records: tuple[CoverageRecord, ...]) -> SpatialCoverageReport`.

- [ ] **Step 1: Add failing stable-grid tests**

Create controlled mid-latitude fixtures and assert:

- square cells are aligned to a deterministic projected-CRS origin, clipped to the study area, and receive stable identifiers independent of record order;
- cell centroids and bounds are returned in WGS84;
- a repeated call produces byte-equivalent JSON and the same policy/report digests.
- a grid estimate above `max_cells` fails before cell allocation.

- [ ] **Step 2: Run stable-grid tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/coverage/test_spatial_planner.py -q`

Expected: FAIL because `SpatialCoveragePlanner` does not exist.

- [ ] **Step 3: Implement geometry conversion and grid generation**

Add private helpers in `src/hikari/coverage/spatial.py` for validated HIKARI polygon-to-Shapely conversion, CRS transformers, deterministic grid bounds, clipping, WGS84 report geometry, and SHA-256 identifiers. Reject invalid/self-intersecting, antimeridian-crossing, unsupported-polar, empty, or failed transformations.

- [ ] **Step 4: Add failing assignment and metric tests**

Test:

- supported interior points count toward exactly one cell;
- cell-boundary points, uncertainty buffers crossing a cell edge, outside points, rejected/unsupported records, and missing coordinates remain excluded or provisional with explicit reasons;
- `count_reviewed_only` excludes drafts;
- count deficits and centroid-distance thresholds produce distinct typed gaps;
- priority-zone intersection affects deterministic ranking without changing scientific status.

- [ ] **Step 5: Run assignment tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/coverage/test_spatial_planner.py -q`

Expected: FAIL on missing assignment, uncertainty, and ranking behavior.

- [ ] **Step 6: Implement assessment and ranking**

Implement `SpatialCoveragePlanner.assess(...)` using projected Shapely geometry and pyproj transformations. Use conservative boundary/uncertainty handling, cell-centroid nearest distance, stable gap IDs, and the ranking order from the design. Emit warnings rather than discarding excluded observations silently.

- [ ] **Step 7: Run planner tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/coverage/test_spatial_planner.py tests/resolution/test_resolution.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```powershell
git add src/hikari/coverage tests/coverage/test_spatial_planner.py
git commit -m "feat: plan deterministic spatial coverage"
```

### Task 3: Aggregate coverage integration

**Files:**
- Modify: `src/hikari/coverage/service.py`
- Modify: `src/hikari/application/services.py`
- Modify: `src/hikari/persistence/repository.py`
- Test: `tests/coverage/test_gap_collection.py`
- Test: `tests/application/test_spatial_coverage.py`

**Interfaces:**
- Consumes: `SpatialCoveragePlanner.assess` from Task 2 and persisted observations/validation/review/spatial-resolution records.
- Produces: `CoverageService.assess(objective, records, *, spatial_report: SpatialCoverageReport | None = None)` with embedded spatial report and spatial gaps mapped into standard `CoverageGap` objects carrying typed spatial targets. Standalone callers may omit the report and receive deterministic planner execution; compiled workflows pass the report produced by the explicit planner operation.

- [ ] **Step 1: Add failing coverage-service tests**

Test that a spatial policy:

- embeds the planner report in `CoverageReport`;
- makes aggregate coverage unsatisfied when spatial cells fail even if entity/attribute requirements pass;
- maps spatial gaps to standard coverage gaps without losing cell ID, centroid, bounds, reason, or priority;
- leaves non-spatial coverage output unchanged.

- [ ] **Step 2: Run coverage tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/coverage/test_gap_collection.py tests/application/test_spatial_coverage.py -q`

Expected: FAIL because coverage does not invoke the spatial planner or build coordinates from persisted observations.

- [ ] **Step 3: Implement coverage integration**

Update `CoverageService.assess` to invoke the planner only when `objective.spatial_policy` is present, merge typed spatial gaps deterministically, and retain existing named-unit behavior. Update application and collection record construction to use persisted WGS84 observation context, latest validation disposition, review state, and spatial-resolution decision.

- [ ] **Step 4: Add failing scientific-state filtering tests**

Through `ResearchApplication`, persist supported, rejected, unresolved, outside, invalid-coordinate, and boundary-ambiguous observations. Assert only policy-eligible observations satisfy spatial coverage and every exclusion is inspectable.

- [ ] **Step 5: Run filtering tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/application/test_spatial_coverage.py tests/integration/test_phase_iii_scenarios.py -q`

Expected: FAIL because persisted scientific and spatial states are not yet mapped into planner records.

- [ ] **Step 6: Implement persisted scientific-state mapping**

Build planner records from persisted observation context, latest validation, review state, and
spatial-resolution decisions; preserve exclusion reasons.

- [ ] **Step 7: Run filtering tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/application/test_spatial_coverage.py tests/integration/test_phase_iii_scenarios.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```powershell
git add src/hikari/coverage src/hikari/application/services.py src/hikari/persistence/repository.py tests/coverage tests/application/test_spatial_coverage.py
git commit -m "feat: integrate spatial coverage assessment"
```

### Task 4: Package, capability, adaptation, and compiler integration

**Files:**
- Modify: `src/hikari/core/capabilities.py`
- Modify: `src/hikari/core/capability_registry.py`
- Modify: `src/hikari/projects/models.py`
- Modify: `src/hikari/compiler/compiler.py`
- Modify: `src/hikari/adaptation/single_pass.py`
- Modify: `src/hikari/initialization/schemas.py`
- Modify: `src/hikari/initialization/formulation.py`
- Test: `tests/core/test_capability_registry.py`
- Test: `tests/projects/test_spatial_coverage_policy.py`
- Test: `tests/compiler/test_compiler.py`
- Test: `tests/adaptation/test_single_pass.py`
- Test: `tests/initialization/test_formulation.py`

**Interfaces:**
- Consumes: spatial policy contract from Task 1.
- Produces: registered `spatial_coverage_planning` capability and compiler operation; trusted adaptation/formulation conversion may preserve an explicitly supplied policy or propose a tentative policy without inventing authority.

- [ ] **Step 1: Add failing capability and package tests**

Assert:

- the registry exposes deterministic spatial planner operations and limitations;
- a spatial policy without `spatial_coverage_planning` and `coverage_assessment` is rejected;
- duplicate/invalid priority zones and unapproved tentative completion policy are visible;
- packages without spatial policy remain valid.

- [ ] **Step 2: Run package tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/core/test_capability_registry.py tests/projects/test_spatial_coverage_policy.py -q`

Expected: FAIL because the capability vocabulary and package rules are absent.

- [ ] **Step 3: Register capability and package validation**

Add `spatial_coverage_planning` to the controlled vocabulary and implemented set. Validate required capabilities and policy epistemic status in `ProjectPackage`.

- [ ] **Step 4: Add failing compiler tests**

Assert operation order is `spatial_resolution -> scientific_validation -> spatial_coverage_planning -> coverage_assessment` when applicable; non-spatial workflows remain unchanged; missing capability and tentative-policy approval produce explicit reports.

- [ ] **Step 5: Run compiler tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/compiler/test_compiler.py -q`

Expected: FAIL because the compiler does not emit the spatial planner operation.

- [ ] **Step 6: Implement compiler operation and runtime handler**

Register the operation in `ResearchApplication`, compute the report from persisted state, and pass it to aggregate coverage without allowing reasoning calls or tools.

- [ ] **Step 7: Add failing adaptation/formulation tests**

Assert explicit spatial requirements remain explicit, model-prior grid/threshold proposals remain tentative, unsupported raster/geocoding requests become capability gaps, and no generated policy can add arbitrary CRS pipelines or executable operations.

- [ ] **Step 8: Implement trusted adaptation/formulation conversion**

Convert only schema-validated declarative spatial policy fields. Preserve explicit versus
model-prior origins and surface unsupported requirements as capability gaps.

- [ ] **Step 9: Run integration tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/core/test_capability_registry.py tests/projects/test_spatial_coverage_policy.py tests/compiler/test_compiler.py tests/adaptation/test_single_pass.py tests/initialization/test_formulation.py -q`

Expected: PASS.

- [ ] **Step 10: Commit**

```powershell
git add src/hikari/core src/hikari/projects src/hikari/compiler src/hikari/adaptation src/hikari/initialization src/hikari/application/services.py tests/core tests/projects/test_spatial_coverage_policy.py tests/compiler tests/adaptation/test_single_pass.py tests/initialization/test_formulation.py
git commit -m "feat: compile spatial coverage policies"
```

### Task 5: Location-aware repeated collection and recovery

**Files:**
- Modify: `src/hikari/collection/models.py`
- Modify: `src/hikari/collection/service.py`
- Modify: `src/hikari/collection/store.py`
- Modify: `src/hikari/discovery/service.py`
- Test: `tests/collection/test_spatial_collection.py`
- Test: `tests/integration/test_spatial_collection.py`

**Interfaces:**
- Consumes: standard coverage gaps with typed spatial targets from Task 3.
- Produces: bounded follow-up `DiscoveryObjective` values containing approved cell ID, centroid, bounds, labels, and missing attributes; collection rounds persist spatial report and targeted gaps.

- [ ] **Step 1: Add failing objective-construction tests**

Assert a selected gap adds its exact cell ID, WGS84 centroid/bounds, and missing attributes to the next discovery objective; unrelated source text cannot expand or replace the target; ordinary non-spatial gaps retain current behavior.

- [ ] **Step 2: Run objective tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/collection/test_spatial_collection.py -q`

Expected: FAIL because `_round_objective` does not carry typed spatial targets.

- [ ] **Step 3: Implement bounded spatial follow-up objectives**

Extend `DiscoveryObjective` with an optional immutable spatial target and update collection objective construction. Keep search-query formatting provider-neutral and deterministic.

- [ ] **Step 4: Add failing two-round replay and restart tests**

Create a replay corpus where round one yields supported observations in only part of the study grid and round two contains evidence for the highest-ranked missing cell. Assert:

- round two targets that cell;
- spatial coverage becomes satisfied only after the new supported observation;
- interruption after round one and process restart preserves identical cell/gap IDs and does not repeat completed acquisition;
- no-new-information and budget exhaustion remain explicit.

- [ ] **Step 5: Run integration tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/integration/test_spatial_collection.py -q`

Expected: FAIL because spatial reports and targets are not persisted through collection rounds.

- [ ] **Step 6: Implement persistence/resume integration**

Persist the typed spatial report in each round through existing JSON collection state. Recalculate from all eligible persisted observations after each round and preserve stable identifiers.

- [ ] **Step 7: Run collection tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/collection/test_spatial_collection.py tests/integration/test_spatial_collection.py tests/integration/test_phase_iv_collection.py -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```powershell
git add src/hikari/collection src/hikari/discovery tests/collection/test_spatial_collection.py tests/integration/test_spatial_collection.py
git commit -m "feat: target spatial collection gaps"
```

### Task 6: CLI and workbench visibility

**Files:**
- Modify: `src/hikari/cli.py`
- Modify: `src/hikari/workbench/viewmodels.py`
- Modify: `src/hikari/workbench/app_pages/collection.py`
- Modify: `src/hikari/workbench/app_pages/diagnostics.py`
- Test: `tests/application/test_cli.py`
- Test: `tests/workbench/test_streamlit_workbench.py`
- Test: `tests/workbench/test_spatial_coverage_workbench.py`

**Interfaces:**
- Consumes: spatial policy and report contracts from Tasks 1–5.
- Produces: operator-readable spatial diagnostics, ranked targets, round progression, and a compact dependency-free SVG report projection; no frontend-only scientific logic.

- [ ] **Step 1: Add failing CLI diagnostics tests**

Assert collection status JSON includes policy/version, CRS, grid counts, gap ranks, centroids/bounds, selected cell, warnings, and stop reason without exposing managed paths or raw provider secrets.

- [ ] **Step 2: Run CLI tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/application/test_cli.py -q`

Expected: FAIL because spatial report fields are absent from operator output.

- [ ] **Step 3: Implement CLI projection**

Reuse backend report JSON and view models; do not duplicate planner calculations in `cli.py`.

- [ ] **Step 4: Add failing workbench projection tests**

Assert the collection page displays policy status, covered/provisional/gap cells, ranked next targets, warnings, and round history. The SVG helper must escape labels and render only report geometry.

- [ ] **Step 5: Run workbench tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/workbench/test_spatial_coverage_workbench.py tests/workbench/test_streamlit_workbench.py -q`

Expected: FAIL because spatial view models and rendering are absent.

- [ ] **Step 6: Implement workbench view models and compact map**

Add pure view-model and SVG functions under `src/hikari/workbench/viewmodels.py`; present them in collection and diagnostics pages using existing HIKARI styling and review boundaries.

- [ ] **Step 7: Run operator tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/application/test_cli.py tests/workbench -q`

Expected: PASS.

- [ ] **Step 8: Commit**

```powershell
git add src/hikari/cli.py src/hikari/workbench tests/application/test_cli.py tests/workbench
git commit -m "feat: inspect spatial collection coverage"
```

### Task 7: Security, documentation, and integrated verification

**Files:**
- Modify: `README.md`
- Modify: `PLANS.md`
- Modify: `docs/architecture.md`
- Modify: `docs/project_package_contract.md`
- Modify: `docs/operator_runbook.md`
- Modify: `docs/limitations.md`
- Modify: `docs/development_log.md`
- Modify: `docs/phase_iv_completion_ledger.json`
- Create: `tests/security/test_spatial_coverage_boundaries.py`
- Modify: `tests/integration/test_spatial_collection.py`

**Interfaces:**
- Consumes: all implemented spatial planner surfaces.
- Produces: tested operator commands, machine-readable completion evidence, security boundaries, and an honest limitations record.

- [ ] **Step 1: Add failing security tests**

Test malformed CRS definitions, invalid/self-intersecting and antimeridian polygons, negative/huge thresholds, malicious coordinate metadata, evidence attempts to modify study bounds, unsupported raster requests, and collection objectives outside the approved study area.

- [ ] **Step 2: Run security tests and verify RED**

Run: `.venv\Scripts\python.exe -m pytest tests/security/test_spatial_coverage_boundaries.py -q`

Expected: FAIL on any boundary not already enforced.

- [ ] **Step 3: Implement minimal boundary fixes**

Add only the validation and containment checks required by the failing security tests.

- [ ] **Step 4: Run security tests and verify GREEN**

Run: `.venv\Scripts\python.exe -m pytest tests/security/test_spatial_coverage_boundaries.py tests/integration/test_spatial_collection.py -q`

Expected: PASS.

- [ ] **Step 5: Update documentation and completion ledger**

Document exact package JSON, CLI/workbench procedures, implemented geometry operations, dependency licenses, tested replay scenario, scientific caveats, unsupported antimeridian/polar/raster/geocoding cases, and the distinction between spatial completeness and representativeness. Add a new Phase IV ledger gate with actual commands/results only.

- [ ] **Step 6: Run full verification**

Run:

```powershell
.venv\Scripts\python.exe -m pytest -q
uvx ty check src
& tests/verify-project.ps1
git diff --check
```

Expected: all deterministic tests pass; authorization-gated live tests are reported as skipped; source typing passes; project verification passes 103 checks; no whitespace errors.

- [ ] **Step 7: Inspect actual artifacts**

Run the deterministic two-round spatial replay through the CLI and inspect its stored collection JSON, spatial report, selected second-round objective, observations, validations, and evidence lineage. Record paths and limitations in the completion ledger without describing the fixture as independent evaluation.

- [ ] **Step 8: Commit**

```powershell
git add README.md PLANS.md docs tests/security/test_spatial_coverage_boundaries.py tests/integration/test_spatial_collection.py
git commit -m "test: verify spatial gap-driven collection"
```

## Self-review result

- Spec coverage: policy, geometry, uncertainty, ranking, workflow, persistence, collection,
  operator visibility, security, and limitations each map to a task.
- Type consistency: the planner consumes `CoverageRecord` and returns `SpatialCoverageReport`;
  aggregate coverage and collection reuse those exact contracts.
- Backward compatibility: Tasks 1, 3, 4, and 5 explicitly test non-spatial packages and reports.
- Review focus: all five high-risk input classes have named tests in their owning tasks.
- Deferred scope remains explicit: no raster, terrain, routing, geocoding, or independent
  scientific-effectiveness claim.

