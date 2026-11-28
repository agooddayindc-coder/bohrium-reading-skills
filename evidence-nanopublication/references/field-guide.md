# Claim work file and review guide

## Fields

`init` makes a work file containing source identities, source-map hashes, `claims`, `scope`, `unresolved`, `created_at` and optional `extraction_agent`. Fill only metadata inspected in the supplied version. A source has `id`, source and map SHA-256, `title`, `authors` (array), `year`, `version`, `doi`, `url`, and a metadata note. DOI syntax is checked, not resolved; a DOI is not proof of identity. A missing identifier may be represented by the source file's SHA-256 URN in the local export.

Each `claims` entry has:

| Field | Meaning |
| --- | --- |
| `id` | Unique local ID, e.g. `C01`. |
| `text` | One specific scientific statement; retain qualifications and units. |
| `subject`, `relation`, `object` | Subject and object labels plus a controlled relation; do not reverse direction. |
| `relation_detail` | Required with `other`; do not claim a locally generated predicate is an established ontology term. |
| `polarity` | `positive`, `negative`, or `uncertain`. |
| `qualifiers` | Object with relevant population, conditions, comparator, method, time, denominator or values. Leave unknowns explicitly unknown rather than inventing them. |
| `status` | `supported`, `inferred`, `uncertain`, `unsupported`, or `contradicted`. |
| `evidence` | Array of `{source_id, block_id, quote, page, role}`; page may be omitted for text; `role` is `direct`, `indirect`, or `contradicts`. |
| `confidence` | `{level, basis}`, where level is `high`, `medium`, `low`, or `unassessed`; explain evidence and gaps, never invent a probability. |
| `semantic_review` | `{status, basis}`; set status to `reviewed` only after comparing the claim to the actual source, including units and conditions. |
| `resolved_warnings` | Optional map from an audited warning code to a specific explanation of the source review or correction. Do not assert a review that did not happen. |

The script verifies quote membership in an extracted block and page consistency, not scientific entailment or the integrity of the source PDF itself. An N-Quads draft is generated only for records marked `supported`, with a matching direct quote, documented semantic review and no structural errors. Numbers, possible compound claims, glyphs, conflicting evidence and secondary-text warnings block a draft until corrected or explicitly resolved with a reason; this remains a statement by the reviewer, not independent verification. Unsupported, inferred and contradictory records remain in JSON/JSONL; no evidence is discarded.

`claims.json` keeps the source list, all claims, draft IDs and resolved block locators. Each line of `claims.jsonl` independently includes a claim, its referenced source metadata, actual mapped locators and draft ID when one was created. These files are local working results; the agent must adapt them to the current case's required output fields.

## Relation vocabulary

The labels below are local categories, not published ontology identifiers. Choose by the source's actual semantics and retain scope:

| Relation | Intended direction |
| --- | --- |
| `associated_with` | Subject has a reported association with object; no causation implied. |
| `increases`, `decreases` | Subject/intervention changes the object/outcome in the stated comparison and setting. |
| `no_detectable_change` | Under the stated test and conditions, no detectable change was reported; not proof of equivalence. |
| `detected_in` | Subject was detected in the specified sample or population. |
| `measured_as` | Subject/measurement has the stated value and units. |
| `compared_with` | Subject was compared with the stated comparator; does not assert superiority. |
| `used_for` | Subject/tool/method was used for the stated purpose. |
| `predicts` | Source explicitly reports predictive performance/relationship within the stated setting. |
| `has_limitation` | Subject/study has a stated limitation. |
| `other` | Another precise relation, documented in `relation_detail`. |

An observed estimate can be described using `measured_as` even when it has several inseparable numbers (numerator, denominator, percentage, uncertainty); keep them together. Split genuinely separate outcomes, different subjects, directions or independent claims, carrying their individual conditions into each record. Keep conflicting source statements separate and mark their evidence; do not automatically merge them.

## Small synthetic input example

Source UTF-8 text: `examples/synthetic-paper.txt` contains `The assay tested 20 samples.` Map it with `build_source_map.py --type text`; block `s00001` has character offsets. Initialize the work file with source ID `paper1`, then a possible manually reviewed claim is:

```json
{"id":"C01","text":"The assay tested 20 samples.","subject":"the assay","relation":"measured_as","object":"20 samples","polarity":"positive","qualifiers":{"scope":"synthetic excerpt"},"status":"supported","evidence":[{"source_id":"paper1","block_id":"s00001","quote":"The assay tested 20 samples.","role":"direct"}],"confidence":{"level":"medium","basis":"Direct statement in the supplied excerpt; the complete study is unavailable."},"semantic_review":{"status":"reviewed","basis":"Subject and count were compared with the excerpt."}}
```

The example does not establish a real study and is not an official case. Run `check-export` with the same map; `claims.json` retains the record, `audit.json` lists incomplete paper metadata, and `nanopubs.nq` contains a local unsigned draft. If the source says `10 samples`, the quote or numeric inconsistency must be addressed rather than treated as evidence of 20. Never equate a low number of machine warnings with semantic correctness.

## Failure handling

For missing text/OCR/figures or ambiguous claims, record `uncertain` or `unsupported` and explain the actual gap. For an inaccessible source map or changed hash, keep records in JSON but do not export them as supported RDF drafts. If the official output format does not permit a field, preserve as much evidence/status/uncertainty as its contract allows and mention constraints in the required output. For long papers, checkpoint the work file and indicate remaining sections. Maintain competing results rather than turning them into a single unsupported fact.
