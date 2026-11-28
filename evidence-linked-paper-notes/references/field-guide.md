# Evidence-linked notes: field guide

## Scope and dependencies

The Skill guides a reading agent; it does not contain a summarizing model. It supports supplied scientific PDF, UTF-8 text and other material readable with the platform's declared tools. Use Python 3.9+ for the helpers. The preferred PDF text mapper and optional text cross-check require PyMuPDF (locally exercised with 2.0); the alternative PDF extractor requires pdfplumber (locally exercised with 0.11.9). The remaining helpers use the Python standard library. Inspect `environment/resources.yaml` for actually installed tools and versions. Do not install or fetch a dependency without an available and permitted source; if unavailable, use the platform reader or return a clearly identified partial result.

Extracted text can miss images, mathematical notation, tables, characters and reading order. The PyMuPDF mapper attempts conservative column ordering and bold-heading candidates; it flags detected double-column pages for visual review and may miss or misclassify some layouts. Scanned PDFs need an available OCR or image reader. Request or use accessible source material when an encrypted or damaged PDF cannot be opened. For long papers, checkpoint, prioritize required scope and explicitly list unread or unverified sections. A successful extraction or a quote match does not verify a scientific claim.

## Working data dictionary

These fields describe the **internal work file**, which must be adapted to the actual case's output contract:

| Field | Meaning |
| --- | --- |
| `paper` | Source name/hash, bibliographic identity when actually available. |
| `scope` | Material type, selected PDF pages and extraction/coverage status. |
| `sections` | Ordered source headings, IDs and block assignments. `reviewed`, `partial`, `unreviewed`, and `not_applicable` describe actual inspection; give a reason for `not_applicable`. A heading-only parent may be preserved. |
| `outline_warnings` | Heading candidates needing manual review. Keep unresolved items; record resolutions and evidence when removed. |
| `fields` | `research_question`, `data`, `methods`, `findings`, `conclusion`, and `limitations`. Each references relevant note IDs. |
| `notes` | Atomic entries with `id`, `section_id`, `text`, a claim status, and one or more `evidence` objects. |
| `evidence` | `block_id`, verbatim `quote`, and optional PDF `page`; use the map for page/box/line or UTF-8 character offsets. Add image, figure or table details only after inspection. |
| `uncertainties` | Conflicts, limitations, missing materials, unresolved glyphs and other follow-up items. |

For each field, use `pending`, `supported`, `inferred`, `not_reported`, `not_applicable`, or `unavailable`. Give reasons for `not_reported`, `not_applicable`, and `unavailable`; reserve `not_reported` for material adequately examined. Notes use `source_reported`, `inference`, or `uncertain`. Explain inference and uncertainty instead of attributing them to authors.

## Complete synthetic example

This example is synthetic and is **not** an official case. From the Skill root:

```bash
python scripts/build_source_map.py examples/synthetic-paper.txt --type text --out work/source_map.json
python scripts/prepare_notes.py work/source_map.json --out work/notes.json
```

The source has one block `s00001`, under section `unsectioned`, with character offsets pointing to `The assay tested 20 samples.` The agent reads the input and fills the created work file. For example, append the following note to `notes`, set the section `status` to `reviewed`, and set `fields.data` to `{ "status": "supported", "note_ids": ["N1"], "reason": "" }`:

```json
{"id":"N1","section_id":"unsectioned","text":"The assay tested 20 samples.","status":"source_reported","evidence":[{"block_id":"s00001","quote":"The assay tested 20 samples."}]}
```

For this tiny excerpt, set the other five fields to `not_reported`, with reason `not stated in the supplied synthetic excerpt` and an empty `note_ids` array. Do not treat those statements as facts about an unseen complete paper. Then run:

```bash
python scripts/audit_notes.py work/source_map.json work/notes.json --out work/audit.json
python scripts/render_notes.py work/source_map.json work/notes.json --out work/notes.md
python scripts/search_notes.py work/source_map.json work/notes.json --query samples
```

The search returns note `N1`, its section, the excerpt and the character locator. The audit checks references and approximate numeric consistency, not whether a conclusion is true. Adapt the result to the actual case schema, rather than submitting this example as an answer.

## Self-check and update

- Check source identity, case ID, requested scope, language and exact output fields; mark partial or unavailable material.
- Inspect heading candidates and original-page order, especially columns, page headers, tables, formulas, image-only pages and superscripts/subscripts. Cross-check suspicious text against the original page; a second text extractor is a clue, not a visual proof.
- For each important claim, verify meaning, conditions, units and the linked excerpt. Distinguish author statements, evidence and inference. Follow figure or table links to the actual figure or table where the task requires it.
- Run the audit; address or retain each warning with its reason. The numeric check is approximate; for instance, derived or formatted quantities can need human review. Reconcile every anchor if the source map changes.
- Preserve section order, evidence links and uncertainty in editable outputs where the case permits. Complete the requested result JSON and other required artifacts, and retain checkpoints for long work.
