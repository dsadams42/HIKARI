# Reviewed induction synthetic rehearsal

Station Cedar reports `12 C` in the first bulletin. Its `65 uS/cm` conductance reading appears only in a second bulletin that a targeted search can find. Both attributes are required. The task is complete once one station has both cited fields.

| Stage | Observed result |
| --- | --- |
| First drafted workflow | One discovery round found temperature alone. The declared replay expectation failed. The critique required revision. |
| Revised drafted workflow | Complete-row policy compiled with a cap of three rounds and eight search or retrieval requests. |
| Rehearsal of revision | The second round searched `Station Cedar conductance official report`, acquired the second bulletin, filled the gap, and stopped at one complete row. |
| Approved execution | The same trace behavior was reproduced through lifecycle approval. Both observations were originally drafts, then accepted through the review service by the synthetic scientist fixture. Both preserve source and fragment identifiers. |

The [induction rehearsal trace](rehearsal-trace.json) records the methods sheet, both compiled drafts, the replay results shown to the critique, and the final review binding. The [approved replay result](approved-run.json) records the actual queries, source artifacts, observations, and review status. The materials use fictional `.example` addresses. Reasoning responses are injected for this deterministic comparison. The compiler, acquisition controller, persistence, budgets, and review services are the production implementations.

## Actual Codex rehearsal

The [Codex evidence](codex-evidence.json) records model-backed methods research, design, critique, and execution. One static review cleared a candidate with an executable three-round, six-request policy for scientist inspection. In a separate run, Codex's critique found that the first draft lacked the collection policy. Its revision configured a three-round, eight-request policy. The original rehearsal remained blocked because the test case omitted a required survey-period parameter.

The revised candidate was then replayed independently with `survey_period` bound to `synthetic survey`. Earlier execution attempts exposed an entity-resolution handoff defect and a duplicate model observation identifier. After correcting the handoff and clarifying the observation identifier contract, Codex's replay acquired both bulletins and reached one complete draft row after two rounds, five provider requests, and four reasoning calls. The persisted observations retain their original source evidence. Both workflow rounds still required human review. No scientist acceptance was recorded in the Codex trial.

The public-methods inputs in these trials were frozen fictional fixtures. They establish neither live crawl performance nor independent scientific effectiveness.

Reproduce the integration cases on Windows PowerShell from the repository root with an unused temporary output directory.

```powershell
.venv/Scripts/python.exe -m pytest tests/initialization/test_reviewed_induction.py tests/workbench/test_guided_pilot_collection.py -q --basetemp tmp/reviewed-induction-check
```

Pytest writes `candidate/induction-review.json` for the induction test and `synthetic-result.json` for the approved run. The optional methods-replay test uses a separate public-methods fixture. Neither replay demonstrates live search quality or independent scientific judgment.

## Counterexample-guided induction

The [labeled three-case suite](station-development-suite.json) exercises the first Cedar reading, a Cedar field available only after a targeted follow-up, and Pine, where the bulletin explicitly says conductance was never measured. Each evaluation uses independent runtime storage and the same [frozen replay evidence](station-replay.json).

| Case | Initial draft | Revised draft |
| --- | --- | --- |
| Cedar temperature | Correct value and citation. Entity resolution still required human review. | Supported draft reading of `12 C` with its original citation. |
| Cedar conductance and row quota | Single-pass discovery missed the second bulletin and ended without the required stop. | The controller searched for `Station Cedar conductance official report`, recovered `65 uS/cm`, and stopped at one complete row after two rounds. |
| Pine conductance | Inspected the bulletin and produced no conductance value. | Preserved abstention and the incomplete row after the declared three-round limit. |

The candidate improved from **1 of 3** to **3 of 3** cases. The initial evaluation used six replay provider requests and six reasoning calls across the cases. The revision used 15 requests and 10 reasoning calls. The reasoning responses were injected. The compiler, replay acquisition, bounded collection, persistence, validation, and development scoring ran through HIKARI. The [machine-readable result](counterexample-result.json) includes the actual query path and fragment ID. The final candidate became ready for scientist review.

```powershell
.venv/Scripts/python.exe -m pytest -q tests/initialization/test_counterexample_induction.py tests/workbench/test_guided_pilot_collection.py --basetemp tmp/counterexample-check
```
