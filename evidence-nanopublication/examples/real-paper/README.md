# Worked example: 35 claims from a public paper

A **worked example**, not an official case answer. It exists so a reviewer can inspect a
complete result, its audit and its source map without running anything, and so a change in
behaviour shows up as a diff.

## Paper

Zhou H, Shi K, Long F, Zhao K, Feng S, Yin Y, Xiong C, Qu S, Lu W, Li Z.
*A Quadruplex qRT-PCR for Differential Detection of Four Porcine Enteric Coronaviruses.*
Veterinary Sciences 2022;9(11):634. DOI
[10.3390/vetsci9110634](https://doi.org/10.3390/vetsci9110634). Open access; short verbatim
quotes are included for verification. The paper remains under its own license.

## Files

| file | contents |
|---|---|
| `result.json` | contract-shaped result: 35 claims, 40 evidence items, `verification` counts, `status: success` |
| `audit.json` | every finding with severity and claim id; 0 errors, 35/35 eligible for local drafts |
| `result_report.md` | the one-page human summary `finish` generates |
| `source_map.json` | `evidence-source-map/v1` from the PDF: page, page label, section, top section, paragraph, bbox, line ids |

`coverage` is inside `result.json`; the quad graph, `claims.json` / `claims.rows.json` and the
work file are produced at runtime by `finish` and are deliberately **not shipped**, to stay
inside the 50-file / 2 MB resource limit. Regenerate them with the commands below.

## What the result shows

- **35 claims**, all `atomic`, all with verbatim English quotes from the mapped blocks.
- **Locators**: 35/35 claims carry page, section, top-level section and paragraph; 40 evidence
  items carry page and paragraph.
- **Coverage**: 9/15 result-like blocks in Results / Discussion / Conclusions / Abstract have a
  bound claim. The six without one are a table dump, two protocol sentences and three
  statement-of-fact sentences — `coverage` inside `result.json` names them instead of hiding
  the gap.
- **Sufficiency**: 32 `sufficient`, 2 `padded` (quote longer than the claim needs), 1 `thin`
  (a superscript exponent flattened in the text layer, resolved with a checked explanation).
- **Granularity**: 34 `atomic`, 1 `review` (`C31`, three standard-curve metrics in one
  sentence — the criterion says it cannot decide, and does not pretend to).
- **Unresolved**: four findings about the source itself (a SADS-CoV / SADA-CoV label
  inconsistency, two different reported concentrations, possible superscript flattening, no
  independent reproduction). They stay in `unresolved`; they do not make the deliverable
  incomplete, and `status` is `success` because every record is supported and reviewed.

## Deliberate limitations

- Scope is the article's claim-bearing text, not every method detail.
- The paper was not independently reproduced; single-source claims stay single-source.
- Superscripts are flagged by the map; spot checks are recorded, not a glyph-level audit.
- Not evidence about the hidden evaluation cases, and must not be copied as their answer.

## Reproduce

```bash
S=/skills/weekly-skill/scripts
python $S/extract_pymupdf_map.py vetsci-09-00634.pdf --out source_map.json
python $S/nanopub_workflow.py init --map paper1=source_map.json --out work.json
# write reviewed claims, then
python $S/np_result.py finish --work work.json --map paper1=source_map.json --out .
```

The original PDF is not redistributed. `source_map.json` is the map produced by
`extract_pymupdf_map.py` on that PDF (12 pages, 169 blocks), so a reviewer can check any quote
against it.
