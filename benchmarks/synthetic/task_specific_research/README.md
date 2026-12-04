# Task-specific research replay

This fictional test checks whether pre-design research can select a localized discovery strategy without changing the approved scientific method. The task asks for stadium capacity. Match attendance is a deliberately plausible distractor.

| Place | Generic search | Localized search | Runtime draft |
| --- | --- | --- | --- |
| Germany | `stadium capacity Germany` found no distinct supporting content | `Stadion Zuschauerkapazität Germany` found one distinct supporting source and one duplicate | 18,000 with a preserved evidence fragment |
| Spain | `stadium capacity Spain` found no candidates | `Estadio aforo Spain` found one supporting source | 21,000 after a versioned research refresh and pilot approval |

The two arms had the same provider, public domain policy, and request, result, and byte limits. The test also rejects an unresearched country before spending any acquisition requests. A named-entity follow-up retains the entity name, local terminology, and reviewed country. The non-geographic catalog case verifies that domain research can produce field support without introducing regional execution policy. See the [recorded result](result.json) for the comparison, selected profiles, evidence fragment IDs, and refresh package digests.

Inputs are synthetic and reasoning responses are injected. The discovery, compiler, persistence, lifecycle, and evidence handling run through HIKARI. Live search quality, Codex reasoning quality, independent transfer, and source independence are separate experiments.

```powershell
uv run pytest tests/initialization/test_domain_research.py -q --basetemp tmp/research-proof
Get-ChildItem tmp/research-proof -Recurse -Filter verified-research-result.json
```
