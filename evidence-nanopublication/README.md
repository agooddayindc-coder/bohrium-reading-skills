# evidence-nanopublication

A Bohrium Playground Skill that turns a paper into **atomic, verbatim-quoted claims** plus a
contract-compliant `result.json` and unsigned local Nanopublication drafts.

Built for the 阅读14 / Nanopublication reading challenge. Usable for any claim-and-evidence
extraction task that supplies a paper, a `case.json` and an output contract.

The design bet is narrow and deliberate: **a claim is only worth exporting if a reviewer can
make it fail.** So every claim carries a quote that must occur verbatim in a mapped block, a
locator that reaches the page and paragraph, a granularity verdict with reason codes, and a
sufficiency verdict with the missing pieces named. What a machine cannot check is written
down as a review basis instead of being implied.

## What it does

1. **Reconnaissance** — `doctor.py` checks the environment and the inputs; `np_probe.py`
   reads `case.json`, `task.md` and the text layer, and says plainly when OCR is needed.
2. **Source mapping** — page, page label, section, top-level section, paragraph, bbox and
   character offsets for every block. No silent truncation, no invented text.
3. **Claim preparation** — sentence candidates with verbatim quotes, number lists and
   structural hints; assembly validates candidate ids and attaches locators.
4. **Criteria** — a deterministic granularity verdict (`atomic` / `review` / `compound` with
   G-codes) and an evidence-sufficiency verdict (`sufficient` / `thin` / `padded` with
   E-checks), both implemented in `scripts/np_criteria.py` and documented in
   [`references/method.md`](references/method.md).
5. **Audit** — exact quotation, numbers, duplicate and opposed claims, entity terms absent
   from the quote, semantic-review state. Errors block drafts; advisory notes are recorded
   without suppressing an otherwise exact claim.
6. **Delivery** — `result.json` with `case_id`, the contract's fields and a machine-readable
   `verification` block, plus `audit.json`, `coverage.json`, `result_report.md` and a quad
   graph as a JSON array of quad records.
7. **Self-check** — `preflight.py` validates the submission against the host's file limits
   *before* upload, which is the failure that already cost an entire attempt once.

## Quick start

```bash
S=/skills/weekly-skill/scripts
[ -d "$S" ] || S=$(dirname "$(find /skills -name np_probe.py -print -quit)")
python $S/doctor.py --input-dir /input --out /app/output            # environment + inputs
INPUT=$(python $S/np_input.py --input-dir /input)
python $S/np_probe.py --input "$INPUT" --case /input/case.json \
  --task /input/task.md --out /app/work/probe.json
case "$(printf %s "${INPUT##*.}" | tr 'A-Z' 'a-z')" in
  pdf) python $S/extract_pymupdf_map.py "$INPUT" --out /app/work/source.json ;;
  *)   python $S/build_source_map.py "$INPUT" --type text --out /app/work/source.json ;;
esac
python $S/nanopub_workflow.py init --map paper1=/app/work/source.json \
  --case /input/case.json --out /app/work/work.json
python $S/np_prepare.py candidates --map paper1=/app/work/source.json \
  --out /app/work/candidates.json --max 60
# read candidates.json, write /app/work/agent_claims.json
python $S/np_prepare.py assemble --work /app/work/work.json \
  --candidates /app/work/candidates.json --claims /app/work/agent_claims.json \
  --out /app/work/work.json
python $S/np_result.py finish --work /app/work/work.json \
  --map paper1=/app/work/source.json --case /input/case.json --out /app/output
python $S/np_result.py contract-check --case /input/case.json \
  --result /app/output/result.json
python $S/preflight.py --root /app/output
```

`finish` writes `result.json`, `audit.json`, `coverage.json`, `result_report.md` and
`drafts/` (`claims.json`, `claims.rows.json`, `nanopubs.quads.json`). If `audit.json` has
errors, fix the work file and rerun; never hand-edit `result.json`.

## Output files

| file | content |
|---|---|
| `result.json` | contract-shaped result: `case_id`, `status`, `status_reason`, `sources`, `claims[]`, `coverage`, `audit_summary`, `contract_check`, `verification`, `limitations`, `unresolved` |
| `audit.json` | every finding with severity, code, claim id and detail |
| `coverage.json` | result-like blocks with no bound claim, by section |
| `result_report.md` | one-page human summary |
| `drafts/nanopubs.quads.json` | an array of quad records: subject, predicate, object, literal flag, graph, claim id |
| `drafts/claims.json` / `claims.rows.json` | reviewed claims with `draft_id` and resolved locations, as one object and as one record per claim |

**Why `.json` and not `.nq` or `.jsonl`.** Two attempts were discarded at preflight for a
file extension: `.nq` in attempt 132140 and `.jsonl` in attempt 133608. Neither reached the
sandbox. Everything delivered is therefore `.json`, `.md`, `.py` or `.txt` — the quad graph
is a JSON array — and real N-Quads are one command away:

```bash
python $S/quads_to_nq.py /app/output/drafts/nanopubs.quads.json -o nanopubs.nq
# or: python $S/np_result.py finish ... --nq
```

## Requirements

- Python 3.10+ (tested on 3.13). The core workflow is standard library only.
- `pymupdf` (import name `pymupdf`, legacy `fitz`) for PDF layout mapping. Without it,
  `extract_pdf.py` falls back to pdfplumber or plain text with reduced layout fidelity, and
  scanned cases must go through `build_ocr_map.py`.
- No network, no signing keys, no publishing. The drafts are deliberately **local,
  unsigned, unpublished** (`urn:local-*`), not nanopublications on a network.

## Design decisions

- **The quote is the unit of trust.** Claims can be wrong; a quote that does not occur in the
  mapped block is detectable. Page, section, paragraph and offsets are derived from the same
  map, so they cannot drift from the quote.
- **Criteria instead of adjectives.** "Atomic" and "sufficient" are procedures with reason
  codes, not instructions. See [`references/method.md`](references/method.md).
- **Failures are data.** A PDF with no text layer gets `no_text_layer`, not a fabricated
  block. An unresolved finding is reported in `status_reason`, not hidden.
- **`partial` means incomplete, not "the paper had a problem".** Findings about the source
  live in `unresolved`; they do not downgrade a complete deliverable.
- **Contract first.** Hidden cases may use JSON Schema, a field dictionary, or only
  `task.md`. The result is a documented superset with a machine-readable `contract_check`;
  `result_fields` / `claim_fields` satisfy unknown shapes without hardcoding one case.
- **Cheap by default.** The agent reads a candidate list, not the paper. On the bundled
  12-page example the 60 candidate quotes total 12 KB against 41 KB of block text.
- **Repeatable by default.** `NANOPUB_DETERMINISTIC=1` pins timestamps, so two runs over the
  same inputs produce byte-identical files and a diff means a real change.

## Repository layout

```
SKILL.md                     operating instructions for the agent
README.md                    this file
CHANGELOG.md                 what changed between versions, and why
LICENSE.txt
GITHUB_URL.txt
references/method.md         granularity and sufficiency criteria, relation rules, boundaries
references/field-guide.md    field dictionary and review vocabulary
references/output-contract.md canonical result schema and contract adaptation
references/failure-modes.md  symptom -> cause -> remedy
scripts/np_criteria.py       the criteria (G/E codes), importable on its own
scripts/np_common.py         text, quoting, offsets, relations
scripts/np_input.py          input discovery from case.json or the input directory
scripts/np_probe.py          material, contract and task reconnaissance
scripts/extract_pymupdf_map.py  PDF layout map; refuses to fake a text layer
scripts/build_source_map.py  text/Markdown map with char offsets and page markers
scripts/build_ocr_map.py     page-located map from OCR/transcription text
scripts/np_prepare.py        candidates, assembly, evidence alignment
scripts/nanopub_workflow.py  init, audit, coverage, quad drafts
scripts/np_result.py         contract-aware result.json, reports, contract check
scripts/doctor.py            environment and input preflight
scripts/preflight.py         submission file-type and size preflight
scripts/quads_to_nq.py       quad array -> N-Quads
scripts/selftest.py          35 offline assertions
scripts/check_examples.py    validates the 24 atomicity examples
benchmark/                   labelled sets, 20 claim samples, 20 questions, measurements, RESULTS.md
examples/minimal-case/       synthetic end-to-end example with a real contract
examples/real-paper/         35-claim worked example on a public paper (result, audit, report, map)
```

## Verification you can run

```bash
python scripts/selftest.py                     # 35 assertions, no network, ~2 s
python scripts/check_examples.py               # 24 labelled atomicity examples
python benchmark/run_benchmark.py              # defect recall, ablations, granularity accuracy
python examples/minimal-case/run_example.py    # the whole route on a synthetic case
python scripts/preflight.py --root .           # file types, sizes, UTF-8, symlinks
```

`benchmark/RESULTS.md` holds the current numbers. They describe the deterministic layer
only: a record that passes every check can still fail to support its claim.

## Provenance and limits

The worked example is built on a public pig-coronavirus qRT-PCR paper (Veterinary Sciences
9(11):634, 2022, DOI 10.3390/vetsci9110634, open access) and retains verbatim English
evidence. It was reviewed locally; it is not an official case answer and says nothing about
the hidden evaluation cases. Synthetic material is labelled as synthetic wherever it
appears.

## License

MIT for the skill text and scripts. The quoted paper remains under its own license; only
short evidence quotes are included.
