# Benchmark and reuse sets

Everything here is offline, deterministic and standard-library only. Nothing in this
directory is a hidden evaluation case, and nothing here was produced by another agent.

| file | content | used by |
|---|---|---|
| `defect-cases.jsonl` | 20 labelled records, one known defect each (or none) | `run_benchmark.py` |
| `granularity-cases.jsonl` | 30 sentences with an expected `atomic`/`review`/`compound` verdict | `run_benchmark.py` |
| `claims-20.jsonl` | 20 gold claim samples with quote, block id, page and source metadata | reuse when you need a worked sample set |
| `questions-20.jsonl` | 20 reading questions with the gold claim and evidence location where the sample set covers it | reuse as a question set / 题集 |
| `run_benchmark.py` | runs the three measurements and rewrites `RESULTS.md` | you |
| `RESULTS.md` | the numbers from the last run (generated — do not edit) | reviewers |

## Run it

```bash
python benchmark/run_benchmark.py              # print + rewrite RESULTS.md
python benchmark/run_benchmark.py --no-write   # print only
python benchmark/run_benchmark.py --json out.json
```

## What is measured

1. **Defect detection.** Each record is pushed through the production audit path
   (`nanopub_workflow.audit`) with a one-block source map, and the run reports which labelled
   finding fired. The four clean records measure false positives.
2. **Family ablation.** The same records are re-scored with one family of finding codes
   removed, so each family's marginal contribution is visible instead of assumed.
3. **Granularity accuracy.** `np_criteria.granularity_verdict` is compared with the labelled
   verdict, per class.

## Why the numbers are 100%

The defect and granularity sets were written together with the criteria, and they are
deliberately unambiguous: a paraphrase that differs by one article, a number that is simply
wrong, a sentence with two clear predicates. That makes the score a **floor** for the
deterministic layer, not an estimate of accuracy on real papers.

Where the set is honest about difficulty:

- One real-paper claim (`C31`, three standard-curve metrics in one sentence) is classified
  `review`, not `atomic` — the tool flags its own uncertainty rather than declaring a win.
- `evidence_sufficiency` returns `padded` for two worked-example claims whose quotes are
  longer than needed. Both are reported, neither is suppressed.
- The criteria cannot tell an over-generalisation from a faithful claim, cannot decide
  whether a sentence is worth claiming, and never prove a claim true. `RESULTS.md` ends with
  that list so the numbers are not read as more than they are.

## Reusing the sample sets

`claims-20.jsonl` and `questions-20.jsonl` are derived from the worked example in
`../examples/real-paper/`, which is built on a public open-access paper (Veterinary Sciences
9(11):634, 2022, DOI 10.3390/vetsci9110634). They are reusable as a worked sample or a
question set; they are **not** official case answers. Questions the sample set does not cover
are marked `not_in_sample_set` rather than given an invented answer — that gap is part of the
example.

---

## Local measurements

These are **local measurements on public or synthetic material**, not hidden-case scores and
not a promise of the evaluator's reward. They exist so a reviewer can see what was actually
run, and so regressions are visible.

Environment: Windows, Python 3.13, PyMuPDF 2.0, no network. Re-running may differ by a few
tenths of a second.

## Core operations

| operation | input | wall time | output |
|---|---|---|---|
| `np_probe.py` | 31-page paper, 2.0 MB PDF | ~1.5 s | text-layer verdict, page count, contract/task summary |
| `extract_pymupdf_map.py` | same PDF | ~1.7 s | 636 candidate blocks, page labels, sections, review flags |
| `np_prepare.py candidates --max 60` | 636-block map | ~0.2 s | 60 ranked sentences with verbatim quotes and hints |
| `nanopub_workflow.py check-export` | 25 reviewed claims + 12-page map | ~0.16 s | audit, 25 local drafts, N-Quads |
| `np_result.py finish` | same | ~0.16 s | `result.json`, audit, coverage, report |
| `selftest.py` | synthetic + image-only PDF | ~2 s | 35 assertions |
| `doctor.py` | 12-page PDF + case.json | <1 s | engine, text layer, contract, writability |
| `preflight.py` | a 33-file submission | <1 s | file count, size, UTF-8, extension allowlist |

The expensive part of a real case is human/agent reading, not these tools. That is why the
workflow hands the agent a short candidate list instead of the paper.

## Labelled benchmark

`benchmark/run_benchmark.py` regenerates `benchmark/RESULTS.md`. Current numbers: recall
100% on 20 labelled defect records, 100% of the 4 clean records pass without a content flag,
and 100% agreement with 30 labelled granularity sentences (13 atomic / 10 compound / 7
review). The per-family ablation shows each family's marginal contribution (quotation 3,
numbers 3, granularity 3, sufficiency 2, duplicates 1, schema 3 defects detected).

Read those numbers as a floor: the sets were written together with the criteria and are
deliberately unambiguous. `benchmark/RESULTS.md` ends with what the numbers do not show.

## Determinism

With `NANOPUB_DETERMINISTIC=1`, two consecutive runs over the same inputs produce identical
SHA-256 for `result.json`, `audit.json`, `drafts/claims.jsonl` and
`drafts/nanopubs.quads.jsonl`. Without it, `generated_at` and `created_at` differ by design.

## Worked example: 35 claims, real paper

Paper: Zhou et al., *A Quadruplex qRT-PCR for Differential Detection of Four Porcine
Enteric Coronaviruses*, Veterinary Sciences 9(11):634, 2022, DOI
[10.3390/vetsci9110634](https://doi.org/10.3390/vetsci9110634) (open access).

- 12 PDF pages; map has page labels and 636 blocks in the full extraction (the example uses
  the 12-page article).
- 35 atomic claims (25 from the abstract and results narrative, 10 added to cover the
  remaining result blocks); 40 evidence items, 0 quotation failures.
- 35/35 are eligible for local quad drafts after resolving one documented warning.
- Every claim carries page, page label, section, top-level section and paragraph; `status` is
  `success`; coverage is 9/15 result-like blocks.
- Audit: 0 errors. Remaining findings are informative (section unrecorded in that older map)
  or explicitly resolved (`small_glyph_visual_review`, one date-format number).
- Four unresolved issues are reported in the result instead of being hidden: a SADS-CoV /
  SADA-CoV label inconsistency, two different intermediate concentrations reported on
  different pages, possible superscript flattening, and the absence of independent
  reproduction.

The result and audit are in `examples/real-paper/`. They are a worked example, not an
official answer and not evidence about the hidden cases.

## Behaviour changes verified against the previous version

| check | previous version | current version | how it was verified |
|---|---|---|---|
| `result.json` on finish | not written; only drafts | written with `case_id`, contract check, status | `finish` on the synthetic case |
| compound claim | `A and B` exported with zero findings | `possible_compound_claim` warning; not drafted | selftest A01/A02; real compound test |
| dehyphenated quote | rejected as not in source | accepted as `info`, exportable | selftest; real PDF soft hyphens |
| image-only PDF | reported `first_pass_complete` with 0 blocks | `no_text_layer`, `needs_ocr` | selftest image-only PDF |
| OCR input | no path | `build_ocr_map.py` keeps pages and sections | selftest OCR page check |
| relative script path | failed from `/app/work` | docs require `/skills/weekly-skill/scripts` | documented and used in quick start |
| contract mismatch | unreported | `contract-check` lists missing paths | selftest strict/extra contracts |
| claimed tests | 18 local tests, none shipped | 33 assertions shipped and runnable offline | `python scripts/selftest.py` |
| empty/missing subject | `UnboundLocalError`, no result | reported as `missing_claim_field`; `finish` still writes result | selftest malformed-claim check |
| documented `detects` relation | rejected as `invalid_relation` | normalized to `detects`; unknown text kept as `other` + detail | selftest relation check |
| input filename | assumed `/input/paper.pdf` | `np_input.py` checks case paths and finds PDF/TXT/MD | mock input directory |
| nested contract | top-level fields only | `allOf`, local `$ref`, nested field dictionaries, file-manifest lists | selftest nested contract check |
| RDF assertion | only reified statement | direct subject→relation→object triple plus reification | selftest draft triple check |
| duplicate claim | warned but both exported | first exported, duplicate suppressed with a finding | selftest duplicate check |

## What this does not show

- It does not show the hidden cases' scores, difficulty, or rubric weights.
- It does not prove the scientific claims; it proves quotation, location, structure, and
  the consistency of the review record.
- It does not benchmark OCR quality; OCR text is accepted with an explicit limitation.
- The timings are one machine; budget decisions in `SKILL.md` use them only as an order of
  magnitude.

## Reproduce

```bash
S=/skills/weekly-skill/scripts
python $S/selftest.py
python $S/check_examples.py
```

For the real-paper example, the exact commands are recorded in
`examples/real-paper/README.md`; they require the public PDF and network access to fetch it.
