# Changelog

Version numbers track `SKILL.md` frontmatter and `np_common.SKILL_VERSION`. Each entry says
what changed and which failure it was answering.

## 2.2.1 — the second preflight rejection, and the end of that whole class

Attempt 133608 was rejected before it ran, for the second time in two attempts and for the
same reason with a different extension:

```text
outputs/benchmark/claims-20.jsonl 属于不支持的文件类型（unsupported Skill resource）
```

`.nq` was rejected in 132140, `.jsonl` in 133608. My `preflight.py` had guessed the allowlist
and guessed wrong, which is worse than not checking at all: it printed `PASS` on a bundle the
host then discarded. The allowlist is now derived from what actually happened rather than
from what seemed likely:

- **Allowed:** `.md`, `.markdown`, `.txt`, `.json`, `.py` — the types that have survived
  preflight, plus `--allow` for anything a user has tested themselves.
- **Rejected, encoded as blocking:** `.nq`, `.jsonl`, `.ttl`, `.trig`, `.rdf` and the binary
  formats, each with the attempt that proved it.
- **No extensionless files at all:** `LICENSE` is now `LICENSE.txt`. The 132140 rejection
  named only `.nq`; whether the validator stops at the first offender is unknown, so the
  bundle no longer contains anything it has to tolerate.

Everything delivered is now `.json`, `.md`, `.py` or `.txt`:

| was | now |
|---|---|
| `drafts/nanopubs.quads.jsonl` | `drafts/nanopubs.quads.json` (array of quad records) |
| `drafts/claims.jsonl` | `drafts/claims.rows.json` (one record per claim) |
| `candidates.jsonl` | `candidates.json` (array; `.jsonl` still readable on input) |
| `agent_claims.jsonl` | `agent_claims.json` (array; `.jsonl` still readable on input) |
| `benchmark/*.jsonl` | `benchmark/*.json` |
| `LICENSE` | `LICENSE.txt` |

Readers accept both shapes, so an agent that writes JSON Lines by habit still works;
writers emit JSON arrays, so the deliverable cannot be rejected for its extension.

New assertions: the draft directory contains only allowed extensions, and `preflight.py`
blocks both `.nq` and `.jsonl`.

## 2.2.0 — preflight risk, criteria, and evidence of both

**Bundle safety (this is why the version exists).** The previous attempt was rejected before
it ran: a plain-text `.nq` file was not an accepted Skill resource type, and the whole bundle
was discarded without entering the sandbox. Draft graphs are now written as
`drafts/nanopubs.quads.json` (a JSON array of quad records). Raw N-Quads remain available with
`np_result.py finish --nq` or `scripts/quads_to_nq.py`. `scripts/preflight.py` checks file
count, per-file and total size, strict UTF-8, symlinks and extension allowlists before upload,
so the same rejection cannot happen twice for the same reason.

**Criteria instead of adjectives.** New module `scripts/np_criteria.py`:

- `granularity_verdict()` returns `atomic` / `review` / `compound` with reason codes G0–G15
  and `split_candidates`. Two verdicts matter: `compound` blocks export, `review` records a
  judgement that needs a reader.
- `evidence_sufficiency()` returns `sufficient` / `thin` / `padded` with named `missing`
  parts (E1–E4).
- Both are attached to every claim in `result.json` as `granularity` and
  `evidence_sufficiency`, so a reviewer sees the basis, not just the verdict.

This replaced the four structural *hints*, which could not distinguish a coordinated noun
list from two results, and which silently passed semicolon-joined pairs.

**Bugs fixed**

- `sentence_spans` protected abbreviations and decimals by substituting strings of a different
  length, which shifted every later offset. Quotes could therefore begin or end mid-word
  ("weight did not differ" for "Body weight did not differ"), quietly dropping the subject of
  a sentence — and producing false `entity_term_absent_from_quote` findings on correct claims.
  Masking is now one character for one character.
- `numbers()` treated U+2212 minus as a separate number, so a claim written as `-3.148` did
  not match a quote printed as `−3.148`. Both are folded before extraction.
- `build_source_map.from_text` produced no `page` at all, so a contract requiring an integer
  page failed on every text input. It now reads `--- PAGE n ---` markers, defaults to page 1,
  and emits `page_label`, `top_section` and per-section `paragraph`.
- `_segments` advanced one character past a coordinator instead of the whole word, leaving
  fragments like `"nd in serum."` and disabling the coordinated-adjunct guard.
- Section labels took any bold line up to 140 characters, so an abstract sentence became the
  section name. Labels are now trimmed to a quotable heading, inline headings (`Abstract:`,
  `Keywords:`) are recognised, and a top-level section is tracked separately so coverage
  counts "3.3 Standard curves" as a results section.
- `contract_check` was omitted entirely when no `case.json` was supplied. It is now always
  present, with `found: false` and a note.

**Result quality**

- Every claim now carries `source_ref` (title, year, DOI, version) and every evidence item
  carries `page`, `page_label`, `section`, `top_section` and `paragraph`.
- New `verification` block in `result.json`: quote/numbers/granularity/sufficiency counts,
  locator completeness, drafts eligible versus written, and the commands to re-check.
- `status` no longer degrades to `partial` because the *source* had an inconsistency.
  Findings about the source stay in `unresolved`; `partial` now means the deliverable is
  incomplete (`incomplete` in the work file, pending review, unsupported claim, contract
  failure). Conflating the two created an incentive to stop reporting inconsistencies.
- `entity_term_absent_from_quote` checks subject and object terms separately, so a fabricated
  qualifier inside an otherwise matching claim is visible.
- `semantic_review_basis_too_generic` rejects a review basis shorter than 20 characters.

**Reliability**

- `scripts/doctor.py`: Python version, PDF engine, `%PDF` header, encryption, text-layer
  coverage, `case_id`, contract presence, output writability, disk space — with a fix line per
  problem and a non-zero exit on anything blocking.
- `NANOPUB_DETERMINISTIC=1` pins `generated_at` / `created_at`, making two runs byte-identical
  (verified: same SHA-256 for `result.json`, `audit.json` and both draft files).
- `finish` deletes a stale `drafts/nanopubs.nq` it did not ask for, so a rerun cannot leave an
  obsolete artefact behind.

**Evidence**

- `benchmark/`: 20 labelled defect records, 30 labelled granularity sentences, 20 claim
  samples and a 20-question set, plus `run_benchmark.py` which reports recall, clean-record
  pass rate, per-family ablation and granularity accuracy, and regenerates `RESULTS.md`.
- `examples/minimal-case/`: synthetic paper with a real `output_contract`, runnable end to end
  (`status: success`, 4 claims, 0 contract failures) and a stored `expected/` for diffing.
- Worked example rebuilt on a freshly extracted map: 35 claims (up from 25), 35/35 eligible
  drafts, 0 audit errors, `status: success`, every claim with page + section + paragraph, and
  coverage 9/15 of result-like blocks.
- `references/method.md`: the criteria, relation-direction rules, dedup rules, status
  semantics, cost accounting with measured byte counts, and an explicit boundary table against
  manual curation, one-shot LLM extraction, OpenIE-style extractors and nanopublication
  tooling.

## 2.1.0

- `result.json` written in one step (`np_result.py finish`) with `case_id`, contract fields,
  coverage, audit summary and limitations.
- Contract discovery and a JSON-Schema-subset / field-dictionary checker with `$`-path
  `result_fields` / `claim_fields` adaptation.
- Atomicity hints broadened; honest `no_text_layer` / `partial_text_layer` states; OCR map
  intake; soft-hyphen and line-break quoting tolerance.
- Candidate path (`np_prepare.py candidates`) so the agent reads quotes, not the paper.
- 33 offline assertions, 24 atomicity examples, first real-paper worked example.

## 2.0.0

- First contract-first result model: `result.json` as a superset of the canonical schema,
  separate `audit.json`, `coverage.json`, `result_report.md`, and local four-graph drafts.

## 1.x

- Initial extraction: verbatim quotes with page/block locators and local N-Quads drafts.
  Produced `claims.json` only — no `result.json`, no `case_id` — which is why the first
  scored attempt lost the completeness points.
