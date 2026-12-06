# Workflow Comparisons

## 1. Direct attendance

**OASIS:** Geographer scope -> web discovery -> direct lead with source/quote/count -> QAQC reconstruction -> address/geocode -> analyst review/export. Unknown enrichment can remain pending without changing the claim's truth.

**HIKARI:** task/package binding -> discovery/acquisition -> SourceArtifact -> EvidenceFragment -> Claim/Observation -> semantic and deterministic validation -> entity/spatial resolution -> record assembly -> evaluator requirement -> human review/release.

**Assessment:** HIKARI's provenance and generalized validation are beneficial. Its extra layers become harmful only if absent canonical or output metadata causes a supported attendance claim to be categorized as false rather than partial or unresolved.

## 2. Hotel room inventory

**OASIS:** room count is a searchable component. Occupancy rate, guests per room, employee ratios, and day/night percentages are analyst/PDT defaults. QAQC can mark a formula pathway evidence-complete without calculating its population output.

**HIKARI Experiment 003:** room inventory was also evaluated against an authorized conditional formula whose binding required exact entity, inventory scope, and a source-supported effective date inside a caller window. Failure to bind prevented derivation and could prevent task attainment.

**Assessment:** the room measurement can be scientifically correct even when the experimental derivation is unavailable. Exact temporal binding is appropriate only where the caller's scientific objective requires it.

## 3. Incomplete component collection

**OASIS:** a named facility with positive source-backed component evidence can remain a partial bundle, proceed to address/geometry review, and appear in All Leads. It does not count as model-ready unless the bundle rules and formula support are satisfied.

**HIKARI:** typed observations and evidence remain in the evidence store. Record assembly marks a row partial if required fields are absent and excludes it unless `include_partial` is enabled. Experiment projection can further omit context, and the optimizer does not directly reward useful partials.

**Assessment:** HIKARI has the internal representation needed for correct behavior. The loss occurs at policy boundaries, not at extraction.

## 4. Multiple-facility collection

**OASIS:** target counts drive iterative discovery. Deduplication, facility identity, formula readiness, QAQC, address research, and coverage are domain-specific stages. Under-target work can remain reviewable and may trigger a materially different recovery strategy.

**HIKARI:** a compiled project package determines capabilities, budgets, workflows, required fields, completion rules, and evaluator requirements. This is more adaptable but introduces more possible blocking contracts and more operational failure modes.

**Assessment:** the generalized workflow is legitimately more complex. Scientific treatment comparison must condition on completed execution receipts so runtime instability is not misreported as lower scientific quality.

## Divergence map

| Layer | OASIS | HIKARI | Scientific meaning |
|---|---|---|---|
| Evidence truth | Domain lead/component plus quote | Artifact, fragment, claim, observation | Both can support the same measurement |
| Identity | Facility match within bundle | General entity candidate/resolution graph | Canonical match is an enrichment unless the method requires it |
| Formula | Reports support readiness | Can bind and execute formula | Derivation requires stronger conditions than collection |
| Product | Verified and all-leads views | Assembly policy and typed projection | Release profile must not redefine claim truth |
| Evaluation | Operational QAQC and analyst gate | Sealed source-first reconstruction and task attainment | HIKARI is stronger if correctness and completeness remain separate |
| Learning | Recovery/search steering | Empirical configuration mutation | Optimization must reward useful partial evidence and separate technical failures |
