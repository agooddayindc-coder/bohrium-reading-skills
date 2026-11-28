# Evidence-linked graph: field and query guide

## Work-file fields

`graph_workflow.py init` creates an `evidence-literature-graph/v1` work file. For each source, fill its `title`, `authors`, `year`, `doi` and `version` from that article's actual metadata; the map and original-input hashes are recorded independently. Unknown metadata stays unknown. `scope`, `unresolved`, `alignments` and `change_log` describe the work performed and limitations. The actual case output schema takes precedence over this working format.

An entity has:

```json
{"id":"N1","label":"Assay X","type":"method","scope":"concept","aliases":["Assay X"],"mentions":[{"source_id":"P1","paragraph_id":"p1","surface":"Assay X","quote":"Assay X measured marker Y in mouse cells."}],"semantic_review":{"status":"reviewed","basis":"The source calls this method Assay X."}}
```

`type` is one of `researcher`, `material`, `method`, `task`, `metric`, `finding`, `molecule`, `organism`, `disease`, `cell_type`, `sample`, `dataset`, `study`, `experiment`, `other`. `scope` is `concept`, `source_instance`, or `unresolved`. Actual `sample`, `dataset`, `study` and `experiment` records use `source_instance` plus `instance_source_id`; keep records from separate articles distinct unless a separate, explicit relationship is justified. Every alias must appear as a surface in a verified mention. For a PDF use `block_id` and actual `page`; for JATS use its original `paragraph_id` and no fabricated page.

An edge has:

```json
{"id":"E1","subject":"N1","relation":"measures","object":"N2","polarity":"positive","conditions":{"population":"mouse cells"},"status":"supported","evidence":[{"source_id":"P1","paragraph_id":"p1","quote":"Assay X measured marker Y in mouse cells.","role":"direct"}],"confidence":{"level":"medium","basis":"Direct report in the supplied paragraph."},"semantic_review":{"status":"reviewed","basis":"Compared direction and population against the source."}}
```

Relations are `uses`, `measures`, `detects`, `evaluates`, `targets`, `associated_with`, `increases`, `decreases`, `inhibits`, `activates`, `compared_with`, `supports`, `contradicts`, `reports`, `has_result`, `has_limitation`, `part_of`, `other`. If `other`, describe the actual relation in `relation_detail`. `polarity` is `positive`, `negative`, or `uncertain`; `status` is `supported`, `inferred`, `uncertain`, `unsupported`, or `contradicted`. Evidence `role` is `direct`, `indirect`, or `contradicts`. Confidence levels are `high`, `medium`, `low`, `unassessed`, always with a basis. These are local categories, not claims that an external ontology identifier has been verified.

For an explicitly reviewed cross-paper concept, record for example `{"node_id":"N1","decision":"merge","source_ids":["P1","P2"],"reason":"Both quoted passages use the same generic method; individual experiment instances remain separate."}`. Each source must also have its own quoted node mention. Record non-merges and ambiguous cases as `do_not_merge` or `uncertain` with a reason. Identical aliases produce review candidates, not automatic merges. Do not assert real-world sameness from a shared abbreviation alone.

The checker requires exact quoted text and actual source IDs; it rejects a supplied PDF page for a JATS paragraph. For edges, `resolved_warnings` may map a flagged code to a specific, truthful review explanation after checking the source. A number mismatch, possible cross-source-instance edge, contradictory evidence or small-glyph warning prevents traversal until reviewed. Syntactic validation does not establish semantic support.

## Synthetic minimal example

The `examples/paper-a.json` and `examples/paper-b.json` inputs are fictional demonstrations, not platform cases. They intentionally reuse the paragraph ID `p1` under different source IDs. Index them independently:

```bash
python scripts/index_jats.py examples/paper-a.json --type json --source-id P1 --out work/p1.json
python scripts/index_jats.py examples/paper-b.json --type json --source-id P2 --out work/p2.json
python examples/build_synthetic.py --p1 work/p1.json --p2 work/p2.json --out work/graph.json
python scripts/graph_workflow.py check-export work/graph.json --map P1=work/p1.json --map P2=work/p2.json --out-dir work/out
python scripts/graph_workflow.py query work/graph.json --map P1=work/p1.json --map P2=work/p2.json --kind find --node 'Assay X' --out work/find.json
python scripts/graph_workflow.py query work/graph.json --map P1=work/p1.json --map P2=work/p2.json --kind neighbors --node N_ASSAY --out work/neighbors.json
python scripts/graph_workflow.py query work/graph.json --map P1=work/p1.json --map P2=work/p2.json --kind path --node N_MARKER --target N_ASSAY --out work/reverse.json
```

The example builder accepts only the two bundled fictional files, verified by file hash; it is not an extractor and must never be used as an answer to a case. The resulting graph keeps the mouse and human conditions on separate edges. The `find` and `neighbors` queries return matches; the reversed path reports `no_supported_path` rather than asserting that no relation exists. For real cases, `init` creates an empty scaffold and the agent reads and fills the actual graph.

## Incremental update format

`update` accepts optional arrays `add_sources`, `add_nodes`, `add_edges`, `attach_mentions`, `alignments`, `resolve_unresolved` and `add_unresolved`, plus an optional `scope_update`. New records need unique IDs. A mention attachment has `{ "node_id": "N1", "mention": { ... }, "alias": "Assay X", "reason": "The two actual passages describe the same generic method." }`. An explicit `scope_update` has `value` and `reason`; a resolved old uncertainty has `item` (the exact old text) and `reason`. Both are recorded in `change_log`, so new scope and uncertainty do not silently retain an obsolete earlier state. The existing node ID and other records remain unchanged, and the tool records the change and alignment; attaching a source-specific sample from another paper is rejected. Supply maps for all old and new sources. The candidate must pass structural checks before it is saved; unresolved scientific questions still require review.

## Query and export boundaries

`find` matches an ID or an exact normalized label/alias and reports ambiguity. `neighbors` returns source-backed incoming/outgoing edges; `path` returns one shortest directed supported path up to four hops, or a search-limit status. Each returned edge carries its conditions and exact source evidence. Absence from the constructed graph is not evidence that a scientific relationship does not exist. `graph.json` keeps all recorded nodes and edges, including uncertainty. GraphML includes parallel directed edges and evidence attributes, with source metadata, alignment decisions and unresolved limits in a graph-level JSON attribute; CSV serializes nested evidence and aliases as JSON strings. The optional standalone `graph.html` shows checked nodes and edges and their source excerpts without connecting to an external service.
