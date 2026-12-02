# Failure modes and remedies

The audit is designed to fail visibly. This table maps the common failures to the smallest
honest fix. Do not silence a check you have not addressed.

## Source and extraction

| symptom | cause | remedy |
|---|---|---|
| `no_text_layer`, 0 blocks | scanned/image-only PDF | OCR or transcribe pages; `build_ocr_map.py --pages-dir`; record the OCR limitation. Never invent blocks. |
| `partial_text_layer` | some pages have no glyphs | process the text pages; list missing pages in `limitations`; OCR only the gap. |
| blocks look like one column but text is interleaved | two-column PDF read across columns | use the layout map's bbox/line order, or narrow page scope; check a rendered page. |
| `repeated_margin_candidate` | running header/footer | excluded from claim choice; if used, quote from the body block. |
| `sparse_page_requires_review` | plate, figure, or blank page | mark the page as not claim-bearing; do not fabricate content. |
| PDF has a text layer but glyphs are wrong | bad ToUnicode/CMap | inspect the rendered page; treat OCR text as the source of record. |
| file is Markdown or JSON, not PDF | wrong extractor | `build_source_map.py --type text`; keep offsets. |
| input filename is not `/input/paper.pdf` | evaluator used another name | `np_input.py --input-dir /input` resolves case paths and the only PDF/TXT/MD. |
| citations and superscripts everywhere | `small_glyph_requires_visual_review` | check the rendered page; citation superscripts can be resolved with a concrete note. |
| `PDF is encrypted or requires a password` | access-controlled file | do not guess content. Report `status=failed` with that reason and ask for an unlocked copy; `doctor.py` flags it before extraction. |
| PDF opens but yields 0 blocks and 0 pages | corrupt download or truncated file | check the byte size and the `%PDF` header; re-fetch or report failure. A zero-byte file is not an empty paper. |
| claim needs a figure and its caption | evidence spanning two blocks | two evidence items with two quotes (`role=direct` for the caption sentence; `role=indirect` for the panel reading), plus a `limitations` note that the panel was read visually. Never quote a figure mark as if it were text. |
| claim needs a table split across two pages | table continues on the next page | one evidence item per page, both quoted; if the header row is only on the first page, say so in `qualifiers`. |
| input file missing or unreadable | wrong path, permission denied | `np_input.py --input-dir /input` reports what it found; `doctor.py` checks readability. Fail visibly. |

## Claim and quote

| symptom | cause | remedy |
|---|---|---|
| `quote_not_in_source_block` | paraphrase, ellipsis, or wrong block | copy the candidate's exact substring; split the quote rather than joining two blocks. |
| `quote_matched_after_dehyphenation` (info) | soft hyphen or PDF line-break hyphen | acceptable; keep the claim. Optionally replace with the raw substring. |
| `numbers_not_in_evidence` | wrong value, unit, or translated format | fix the number; resolve only with a verifiable explanation (e.g. `10月` vs `October`). |
| `claim_terms_absent_from_quote` | quote too short or subject drift | extend the quote to the clause carrying the subject, or correct the claim. |
| `entity_term_absent_from_quote` | a word in the subject or object never appears in the quote (a host species, a population, a timepoint) | check each listed term; if the paper does support it elsewhere, add that evidence item. Do not delete the qualifier to silence the check. |
| `evidence_sufficiency_review` (info) | `missing` lists `entity_anchor`, `numbers`, or the quote is padded | fix what is listed; padding means the quote is longer than the claim needs. |
| `semantic_review_basis_too_generic` | the review basis is shorter than 20 characters (`checked`, `ok`) | say what was compared: which page, which numbers, which direction. |
| `possible_compound_claim` | two outcomes joined by and/while | split into one claim per outcome, repeating the shared comparator. |
| `possible_duplicate_claims` | same assertion twice | keep the better-evidenced one; the audit suppresses the duplicate draft and names the kept record. |
| `possible_opposed_claims` | direction conflict | one of them is wrong or scope differs (group/timepoint); resolve explicitly. |
| `missing_claim_field` (subject/object/text) | extraction left a slot empty | fill it from the quote; `finish` still writes a result instead of crashing. |
| `invalid_relation` | empty relation | supply one; documented values such as `detects` are normalized, and unknown text becomes `other` with `relation_detail`. |
| `semantic_review_pending` | no review basis was supplied | add a concrete `review` to the claim line; do not claim a review that did not happen. |
| `section_unrecorded` (info) | map has no headings | do not invent a section; leave null and rely on page/block. |

## Result and contract

| symptom | cause | remedy |
|---|---|---|
| `case_id must reproduce ...` | case.json lacked `case_id` and none was supplied | read it from task.md; pass `--case-id`; never guess. |
| contract failure `missing required key` | contract uses another vocabulary | add `result_fields` / `claim_fields`, rerun `finish`. |
| contract failure on `status` enum | different status words | override status in `result_fields`, keep the audit visible. |
| `status=failed` with empty claims | no viable source | explain in `status_reason`; deliver the empty structured result, not prose. |
| `status=partial` after all checks pass | a blocking record error, pending review, unsupported claim, contract failure, or `incomplete` set | make the reason specific. Findings about the source go in `unresolved`, not in the status. |
| host rejects the bundle before it runs | a file type outside the host's allowlist — `.nq` (attempt 132140) and `.jsonl` (attempt 133608) were both rejected | run `preflight.py --root <submission>`, which now encodes exactly that allowlist: ship `.json`, `.md`, `.py`, `.txt` only, and convert quads with `quads_to_nq.py` when real N-Quads are needed. |
| evaluator asks for `/app/output/result.json` and finds Markdown | wrong delivery path | always write files; `result_report.md` is a supplement. |

## Process

| symptom | cause | remedy |
|---|---|---|
| `scripts/...` not found | cwd is `/app/work`, skill is at `/skills/weekly-skill` | use absolute paths or `S=/skills/weekly-skill/scripts`. |
| 900 s exceeded | reading the whole paper or one claim per request | use candidates and batch claims; probe first; stop at 12–30 claims. |
| 16k token overflow | pasting page text into the prompt | read `candidates.json` only; quote from the file. |
| `init` refuses to overwrite | work file already exists | choose a new path or move the old file aside; never delete evidence. |
| output folder has stale files | previous run | write to a fresh `/app/output` subdirectory or remove only files you created. `finish` deletes a stale `drafts/nanopubs.nq` it did not request, so a rerun cannot leave an old artefact behind. |
| two runs differ by a timestamp | `generated_at` / `created_at` | `NANOPUB_DETERMINISTIC=1` pins them to the epoch; reruns then produce byte-identical files and a diff means a real change. |

## Honesty rules that override everything

- A claim you cannot verify is `unsupported` with a reason, not `supported` with a guess.
- A page you did not see is `null`, not a plausible number.
- An OCR passage is labeled OCR, not treated as the PDF's authoritative text.
- A local draft is `urn:local-*`, unsigned, and not described as published.
- A limitation stated by the authors stays attributed (`the authors report ...`), not
  promoted to an independent finding.