---
name: evidence-nanopublication
description: Extract atomic, verbatim-quoted claims from a paper into a contract-compliant result.json plus local Nanopublication draft graphs. Use when a task asks for claim/evidence extraction, nanopublications, provenance graphs, or a machine-checkable reading result from /input/case.json.
version: 2.2.0
---

# Evidence nanopublication

Turn one paper into a small set of **atomic claims**, each tied to a **verbatim quote** and a
**page/section/paragraph locator**, then emit `result.json` that satisfies the case's
`output_contract` and, when useful, unsigned local draft graphs (head / assertion /
provenance / publication-info).

The evaluator runs three hidden cases. It rewards a result that follows the case contract,
contains faithful and sufficient claims, can be checked without trusting you, and shows a
measurable process gain. It punishes invented quotes, invented metadata, and prose delivered
instead of files.

## Hard contract

- Read `/input/case.json` and `/input/task.md` **first**. `case.json` may define an
  `output_contract`; the contract wins over this skill's canonical schema.
- Write deliverables to `/app/output/`. `result.json` must exist, must reproduce the original
  `case_id`, and must contain every field the contract requires.
- Keep `/app/work/` as evidence: source map, candidates, reviewed claims, audit.
- Budget: 900 s, 64 requests, 16384 tokens. Do not read the whole paper into the prompt.
- Never invent a quote, page number, DOI, author, sample size, or benchmark number.
- Resolve the script directory once; relative `scripts/...` breaks when cwd is `/app/work`:
  ```bash
  S=/skills/weekly-skill/scripts
  [ -d "$S" ] || S=$(dirname "$(find /skills -name np_probe.py -print -quit)")
  ```
- Do not assume the input filename:
  ```bash
  INPUT=$(python $S/np_input.py --input-dir /input)
  ```

## Five-minute route

```bash
python $S/doctor.py --input-dir /input --out /app/output      # env, file, contract, write test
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
  --out /app/work/candidates.jsonl --max 60
# read candidates.jsonl, choose and rewrite atomic claims into agent_claims.jsonl
python $S/np_prepare.py assemble --work /app/work/work.json \
  --candidates /app/work/candidates.jsonl --claims /app/work/agent_claims.jsonl \
  --out /app/work/work.json
python $S/np_result.py finish --work /app/work/work.json \
  --map paper1=/app/work/source.json --case /input/case.json --out /app/output
python $S/np_result.py contract-check --case /input/case.json --result /app/output/result.json
python $S/preflight.py --root /app/output
```

`finish` writes `result.json`, `audit.json`, `coverage.json`, `result_report.md` and
`drafts/`. If `audit.json` has errors, fix the work file and rerun; never hand-edit
`result.json`. Add `NANOPUB_DETERMINISTIC=1` when you want byte-identical reruns.

## 1. Probe before extracting

`doctor.py` answers what does not need a model: Python version, PDF engine, `%PDF` header,
encryption, text-layer coverage, `case_id`, contract presence, output writability. Stop and
report if it says `blocked`.

`np_probe.py` reports page count, text-layer coverage, whether OCR is needed, the contract
location and required fields, task keywords and declared platform resources. Heed it:

- `no_text_layer` / `partial_text_layer`: do not pretend extraction worked. Use a platform
  OCR/rendering tool or a human transcription, save page text, then
  `build_ocr_map.py --pages-dir DIR --pdf paper.pdf` (or `--json` / `--text` with
  `--- PAGE n ---` markers) and map that text with `source_type=ocr_text`. Record the OCR
  risk in `limitations`.
- No `output_contract`: follow `/input/task.md` and the canonical schema. Keep `case_id` and
  `status`.
- Contract present: list its required keys and satisfy them before polishing prose.

## 2. Map the source, not the vibes

`extract_pymupdf_map.py` writes an `evidence-source-map/v1` with page, page label, section,
top-level section, paragraph ordinal, bbox, line ids and review flags. Blocks are candidates;
lines remain the atomic source of truth. If the PDF text layer is broken, prefer the OCR map
over fabricating a clean source.

`build_source_map.py FILE --type text` does the same for `.txt`/`.md` with character offsets,
page markers (`--- PAGE n ---`) and per-section paragraph numbering. Use it for OCR output,
transcripts, or cases whose input is Markdown.

## 3. Choose claims that the case actually asks for

Aim for **12–30 claims** on a research article, **6–15** on a short case. Cover the question,
the methods that determine interpretation, the main results with numbers, and the stated
limitations. Stop when further claims repeat the same evidence.

Each claim must be one testable statement: one subject, one relation, one object plus
qualifiers; direction and negation preserved; all numbers, units, denominators, group labels,
timepoints and comparators kept; no upgrade from association to causation, from in vitro to
in vivo, or from one experiment to a population. Figure- and table-only values are not
guessed: either read them and say so, or mark the claim `unsupported` with the reason.

### Granularity: what "atomic" is decided by

`np_criteria.granularity_verdict` returns `atomic` / `review` / `compound` with G-codes
(`references/method.md` has the full table and the guards). The operative rules:

- Two clauses with different predicates → **compound** (`G1`); split, repeating the shared
  comparator and conditions in both.
- One predicate applied to argument sets that need separate truth checks → **compound**
  (`G2`).
- `respectively` (`G4`) or a semicolon between assertions (`G5`) → **compound**.
- Three coordinated clauses each with its own predicate (`G11`) → **compound**.
- Coordinated *noun lists* under one predicate, and range constructs (`between 3 and 5 mg`,
  `from 20 to 35 kg`) stay **atomic** — do not split them into nonsense.
- A hedge (`may`, `suggests`), a relative clause carrying a result, a prescriptive statement
  (`should`, `remains to be confirmed`), or a protocol enumeration (dose, n, duration) →
  **review**: record it, keep the hedge, do not rewrite it into something stronger.
- `compound` blocks a clean export until you split the claim or resolve the finding with a
  true explanation. `review` is informational.

`candidates.jsonl` carries verbatim quotes, a `numbers` list and structural hints. Hints are
prompts to look, not verdicts; a missing hint is not proof of atomicity.

### The review file

`agent_claims.jsonl`, one object per line:

```json
{"candidate_ids":["S0007"],"text":"pAge reached a mean absolute error of 8.48 years.",
 "subject":"pAge","relation":"measured_as","object":"mean absolute error",
 "qualifiers":{"metric":"MAE","value":"8.48 years"},"polarity":"positive",
 "status":"supported","confidence_level":"high",
 "confidence_basis":"Direct numeric sentence on page 4.",
 "review":"Compared subject, metric, value, unit and page with the quote."}
```

`assemble` resolves candidate quotes, attaches page/section/paragraph/bbox, assigns `C01...`,
and rejects unknown candidate ids. If you genuinely reviewed every line as one batch, pass
the same honest basis with `--review-basis "..."`; otherwise put a concrete `review` on each
line. A basis shorter than 20 characters is rejected as `semantic_review_basis_too_generic` —
"checked" is not a review.

`relation` is normalised to: `detects`, `increases`, `decreases`, `no_detectable_change`,
`measured_as`, `associated_with`, `correlates_with`, `compared_with`, `enables`, `inhibits`,
`requires`, `limited_by`, `differs_from`, `suggests`, `supports`, `causes`, `prevents`,
`treats`, `binds`, `activates`, `expressed_in`, `localized_to`, `detected_in`, `used_for`,
`predicts`, `has_limitation`. Unknown free text becomes `other` with `relation_detail`
preserved, not silently dropped. Watch direction: in passive voice the sentence subject is
not the claim subject ("B was reduced by A" → subject A, `decreases`, object B).

## 4. Resolve review findings, honestly

`finish` gates draft export on exact quotation and review state:

- `quote_not_in_source_block` (error): the quote is not verbatim. Copy the exact substring
  from the candidate; do not paraphrase. Soft-hyphen and line-break variants are accepted and
  reported as `quote_matched_after_dehyphenation`.
- `numbers_not_in_evidence` (warning): a number in the claim is absent from the quote.
  Usually a wrong value. Resolve only with a checkable explanation (a flattened superscript,
  a translated date format) in `resolved_warnings`.
- `possible_compound_claim`, `possible_duplicate_claims`, `possible_opposed_claims`: split,
  merge, or explain. Duplicates stay in the audit; only the first is exported.
- `entity_term_absent_from_quote` (info): a word in the subject or object never occurs in the
  quote — a host species, a population, a timepoint. Check it; add evidence that supports it,
  or drop it. Do not delete the qualifier just to silence the check.
- `evidence_sufficiency_review` (info): `missing` lists `entity_anchor` or `numbers`, or the
  quote is padded. Padding means the quote is longer than the claim needs.
- `claim_terms_absent_from_quote`: the quote may be too short. Extend it or lower confidence;
  do not keep a mismatched subject.
- `small_glyph_visual_review`, `sparse_page_requires_review`, `table_region_unverified`,
  `text_crosscheck_needs_review`: advisory. Inspect the rendered page when you can and record
  the limitation; they do not block a draft when the quotation is exact.

Only `quote_not_in_source_block`, `numbers_not_in_evidence`, `possible_compound_claim`,
`possible_duplicate_claims`, missing or invalid fields, and an unresolved review basis block a
clean pass. A `resolved_warnings` entry of at least 20 characters closes a blocking finding
only when the explanation is true. A claim that stays unresolved is still reported in
`result.json` but is not exported as a draft, and `status` becomes `partial`. That is
acceptable and honest; a fake clean pass is not.

## 5. Build the result the contract wants

`result.json` is a **superset**: `case_id`, `status`, `status_reason`, `sources`, `claims`,
`coverage`, `audit_summary`, `contract_check`, `verification`, `limitations`,
`extraction_metadata`. Each claim carries `claim_id`, `text`, `subject`, `relation`,
`object`, `polarity`, `qualifiers`, `status`, `confidence`, `evidence[]` (source, block, page,
page label, section, paragraph, quote, char offsets when available), `source_ref`,
`granularity`, `evidence_sufficiency`, identifiers and review notes.

`status` is `success`, `partial`, or `failed`:

- `success`: every required output is present, every claim is supported and carries an
  explicit `semantic_review` basis, and no blocking finding is unresolved. Findings *about
  the source* (an inconsistent label, two different reported concentrations) stay in
  `unresolved` and `limitations`; they do not downgrade a complete deliverable.
- `partial`: the deliverable is incomplete — a blocking record error, a pending review, an
  unsupported claim, a contract failure, or `incomplete` set in the work file with a reason.
- `failed`: no reliable claim could be produced (no text layer and no OCR, encrypted or
  corrupt input, empty source). Say why; do not fabricate filler. `finish` still writes a
  `result.json` with the error.

**Contract adaptation.** After `finish`:

```bash
python $S/np_result.py contract-check --case /input/case.json --result /app/output/result.json
```

It understands a JSON-Schema subset (including `allOf`, local `$ref`, nested field
dictionaries) and prints every missing or wrong path. `finish` auto-fills only obviously
derived fields when a contract requires them (`summary`/`overview`, `paper`, `claim_count`,
`evidence_count`, `draft_count`). For other fields:

1. add top-level values under `result_fields` in `work.json`;
2. add per-claim values under `claim_fields`, keyed by claim id; a value starting with `$` is
   a path into the claim (for example `"$evidence.0.quote"`);
3. rerun `finish`. `result_fields` is merged last, so it can also override `status` when the
   case uses another vocabulary.

Do not rename `claims` or drop `case_id`; if the contract demands a different claim key,
mirror it in `claim_fields` and keep the canonical `claims` too.

## 6. Prove completeness and restraint

`coverage.json` lists result-like blocks in result/discussion/abstract sections with no bound
claim, by section (top-level headings are inherited, so "3.3 Standard curves" counts as a
result section). Use it to add missing main results, or write an explicit scope statement in
`scope`/`limitations`. A coverage ratio is a prompt, not a score: figure legends and
reference lists are not claims.

Before finishing:

- [ ] `/app/output/result.json` parses and contains `case_id` and all contract fields.
- [ ] `contract-check` reports zero failures.
- [ ] `audit.json` has zero errors; warnings are fixed or truthfully resolved.
- [ ] Every quote occurs verbatim in its mapped block; every page/section is right.
- [ ] Every number in a claim occurs in its evidence; units and denominators match.
- [ ] No claim upgrades association to causation, in vitro to in vivo, or pilot to population.
- [ ] `status` and `status_reason` match what is actually unresolved; `incomplete` is set if
      the scope was cut.
- [ ] `limitations` names OCR, unseen figures, paywalled supplements and single-source scope
      where relevant.
- [ ] `preflight.py --root /app/output` passes: no file type outside the host's allowlist, no
      oversized file, no symlink. Do not ship `.nq`, `.pdf` or `.png` as Skill resources.

## Files

- `scripts/doctor.py` — environment, input and output preflight.
- `scripts/np_probe.py` — material, contract and task reconnaissance.
- `scripts/np_criteria.py` — the granularity and sufficiency criteria (importable alone).
- `scripts/extract_pymupdf_map.py` — PDF layout map; refuses to fake a text layer.
- `scripts/build_source_map.py` — text/Markdown map with char offsets and page markers.
- `scripts/build_ocr_map.py` — page-located map from OCR/transcription text.
- `scripts/np_prepare.py` — candidate sentences, claim assembly, evidence alignment.
- `scripts/nanopub_workflow.py` — init, coverage, audit, quad drafts.
- `scripts/np_result.py` — contract-aware `result.json`, reports, contract check.
- `scripts/preflight.py` — submission file-type and size limits.
- `scripts/quads_to_nq.py` — JSON Lines quads to N-Quads.
- `scripts/selftest.py` — 35 offline assertions; run it before trusting a change.
- `references/method.md`, `field-guide.md`, `output-contract.md`, `failure-modes.md`.
- `benchmark/` — labelled defect set, granularity set, 20 claim samples, a 20-question set,
  local measurements and `RESULTS.md`.
