# Original Scientific Objective

## What OASIS is built to produce

OASIS is a human-AI evidence-acquisition workbench for public-web observations about people at facilities. Its scientific products are:

- direct, source-backed counts of people present at a named facility;
- source-backed facility characteristics such as employees, rooms, beds, enrollment, visitors, or reported area;
- component bundles showing which PDT formula pathways the available evidence can support;
- transparent allocated facility evidence when regional totals are disaggregated under explicit rules;
- QAQC decisions, evidence lineage, address/geographic enrichment, and analyst-ready exports.

OASIS does **not** compute or store final PDT formula population estimates. Analyst/PDT defaults remain external. Formula support means the evidence can populate a permitted formula pathway, not that OASIS has executed it. Downstream population modeling, calibration, and scientific release remain separate responsibilities.

## Minimum useful observations

| Measurement | Scientific minimum | Desirable enrichment | What it does not require universally |
|---|---|---|---|
| Direct attendance | Named facility, count, population/group meaning, source URL, supporting passage, enough event context to interpret the count | Exact event time, address, coordinates, corroboration | Canonical registry ID, footprint, final PDT calculation |
| Facility employment | Named facility, positive employee count, source-backed facility attribution | Reporting year, workforce definition, address, coordinates | Exact ISO effective date when the source otherwise clearly reports the facility workforce |
| Hotel room inventory | Named hotel, total room count, source URL and passage | Opening/reporting year, address, coordinates | Occupancy defaults, guests-per-room defaults, final derived occupancy population |
| Hospital bed inventory | Named facility, bed count and bed type/scope | Operating status, reporting year, address, coordinates | Final patient population calculation |
| School enrollment | Named school/campus, enrollment value and population scope | Academic year, grade scope, address, coordinates | Final day/night population calculation |
| Other formula component | Named facility, positive value for a catalog argument, semantics, evidence | Compatible date, additional formula arguments, geometry | Complete formula pathway if the partial evidence remains useful and transparently labeled |

## Four distinct notions that must not collapse

1. **Assertion correctness:** the cited source supports the stated value and interpretation.
2. **Formula eligibility:** the observation can bind to an authorized formula argument under the method's conditions.
3. **Product completeness:** the row contains the fields required for a particular output or release profile.
4. **Task attainment:** the collection met the requested quantity, derivation, and workflow objective.

A claim can be correct while formula-ineligible, a formula-supporting component can be product-incomplete, and a task can be under target despite containing valuable observations.

## Authoritative implementation evidence

- OASIS `README.md:11-19,31-49,63-125,147-188,406-465,670-691`
- OASIS `src/pdt_observer/models.py:961-1108,1175-1219`
- OASIS `src/pdt_observer/formulas.py:281-425`
- OASIS `src/pdt_observer/addresses.py:269-342`
- OASIS `profiles/pdt_formula_priorities.json`
