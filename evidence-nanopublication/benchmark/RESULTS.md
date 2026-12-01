# Benchmark results (generated)

Produced by `python benchmark/run_benchmark.py`. Regenerate rather than edit.

## Defect detection

Each record carries one labelled defect, or none. Records are pushed through the
real audit path (`nanopub_workflow.audit`) with a one-block source map.

| defect kind       | detected | n | rate |
|-------------------|----------|---|------|
| clean             | 3        | 3 | 100% |
| compound_claim    | 3        | 3 | 100% |
| duplicate_pair    | 1        | 1 | 100% |
| entity_absent     | 2        | 2 | 100% |
| indirect_status   | 1        | 1 | 100% |
| missing_field     | 2        | 2 | 100% |
| missing_review    | 2        | 2 | 100% |
| paraphrased_quote | 3        | 3 | 100% |
| wrong_number      | 3        | 3 | 100% |

- Recall on labelled defects: **100%**
- Clean records that passed without a content flag: **100%**
- A clean record may still carry informational findings (glyph, padding); the table above counts only falsifiable content defects.

## Marginal contribution of each check family

Scored by removing one family of finding codes and re-counting detections.

| family removed | defects lost | records |
|----------------|--------------|---------|
| quotation      | 3            | 20      |
| numbers        | 3            | 20      |
| granularity    | 3            | 20      |
| sufficiency    | 2            | 20      |
| duplicates     | 1            | 20      |
| schema         | 3            | 20      |

## Granularity criterion accuracy

100% of 30 sentences were classified as labelled.

| class    | correct | n  | rate |
|----------|---------|----|------|
| atomic   | 13      | 13 | 100% |
| compound | 10      | 10 | 100% |
| review   | 7       | 7  | 100% |

## What these numbers do not show

- They do not measure scientific entailment. A sufficient quote can still fail to
  support its claim; only a reader can settle that.
- They are not hidden-case scores and were not produced by another agent.
- The defect set is synthetic and deliberately unambiguous; agreement on it is a
  floor for the deterministic layer, not a ceiling for real papers.
