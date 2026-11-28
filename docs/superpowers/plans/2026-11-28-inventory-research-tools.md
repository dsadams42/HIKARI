# Inventory research tools implementation plan

**Goal** Extend HIKARI from creating observations to auditing baseline records and directing source research from measured coverage gaps.

- [x] Add bounded CSV/JSON baseline and coverage-summary contracts. Preserve identifiers, input hashes, snapshot versions, actual denominators, and missing values.
- [x] Reconcile baseline fields with reviewed scientific observations from a saved HIKARI run. Keep technical findings separate from scientific verdicts.
- [x] Connect a ranked coverage gap to bounded discovery and an acquisition brief. Consume holdings catalogs, source exports, and metadata probe records from the existing research toolkit as local inputs.
- [x] Exercise the normal CLI routes with synthetic creation, audit, and regional gap scenarios. Keep OASIS comparison, live facility data, production warehouse access, and bulk transfers outside the test.

The first coverage provider is an exported aggregate table. A storage-specific connector can emit the same contract once the operator identifies the inventory, query engine, and permitted scope. HIKARI does not require the other checkout or its Python dependencies at runtime.
