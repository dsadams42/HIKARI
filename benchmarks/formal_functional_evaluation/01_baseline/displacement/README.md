# Study B displacement evaluation

The initial evaluation uses three fresh public source families. The [frozen roster](roster-a.json) records the exact bytes and extraction boundary for each source. Baseline observations, references, model receipts, runtime traces, workspaces and source-first assessments live in the authorized evidence archive. A separately held roster can use the same runner.

| Case | Scientific contrast | Input boundary |
| --- | --- | --- |
| `mozambique-idai-r2` | Multiple historical shelter-site observations and contemporaneous point linkage | Two dated publisher site-profile excerpts with original Portuguese layout |
| `maui-congregate-relocation` | Preserve a useful aggregate and independently useful shelter evidence under incomplete correspondence | Publisher's dated release and its first three paragraphs |
| `canterbury-residential-red-zone` | Distinguish a displacement-related historical land designation from a person count | Publisher report excerpt and official GeoJSON layer |

Scientific transfer and drafting are provisional. The runtime receives only public inputs under the specified boundary. The operator selected the sources and supplied the Canterbury layer. Discovery and open-web acquisition autonomy are unassessed in this treatment. The operator provides product names and scientific authority. HIKARI uses the actual model for one observation formulation and one composed artifact proposal, with no developer-supplied executable graph or corrective graph prompts. If composition fails, the runner attempts the unchanged model-formulated observation package so supported upstream evidence can survive. Review separates specification, observation formulation, artifact composition, draft product materialization and scientific release.

## Reproduce one frozen case

From the frozen HIKARI worktree, use the Python environment containing HIKARI's dependencies. The outer launcher needs access to the signed-in Codex CLI state. The reasoning child remains ephemeral and read-only, with its native tools disabled. Use a fresh archive directory for any attempt.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python \
  benchmarks/formal_functional_evaluation/01_baseline/displacement/run_displacement.py \
  --case mozambique-idai-r2 \
  --inputs "$ARCHIVE/permitted-inputs/displacement-a" \
  --output "$ARCHIVE/01_baseline/displacement-reproduction/mozambique-idai-r2" \
  --max-calls 9 --token-stop 170000 --authorize-public-transfer
```

Use `--preflight-only` to verify frozen bytes, references and importable runner dependencies without reasoning. The source custody file identifies original publisher bytes and each excerpt. For the PDF excerpts use `pdftotext -f PAGE -l PAGE -layout INPUT -` and retain the declared line or paragraph window. For Maui, decode HTML entities in the post date and first three paragraphs. For Canterbury, the untouched ArcGIS GeoJSON result is the staged reference. Its hash anchors the queried bytes.

The runner stops admitting calls if previously reported gross token usage reaches 170,000 for a case or a completed attempt has missing token counts. The 30,000-token allowance per case before the 600,000-cohort allocation is intended for a final admitted call. The Codex backend does not expose a hard provider-side token cap. Logs report rather than estimate actual observed consumption. Each run retains up to nine model calls, zero reasoning tool calls and zero scientific retries. The receipt distinguishes original infrastructure failures and any comparable launcher recovery. Products and scientific claims remain drafts.
