# Ledger v1 field dictionary

`init` creates the top-level structure and binds the exact source/map hashes. Fill it using real source content; never replace the ledger with the teaching example.

| Field | Type and meaning |
|---|---|
| `format` | Literal `claim-weaver/ledger/1` |
| `case_id` | Original input identifier |
| `extractor` | Actual extracting agent/person label; not the source author |
| `scope` | Specific requested scope and coverage limits |
| `sources` | Source objects: `id`, `file_sha256`, `map_sha256`, `title`, `authors`, `year`, `version`, `doi`, `metadata_note` |
| `claims` | Claim card objects described below |
| `coverage` | Requirement rows: `requirement`, `status` (`covered`, `partial`, `missing`, `not_applicable`), `claim_ids`, `basis` |
| `issues` | Unresolved items: `kind` (`missing_material`, `uncertainty`, `conflict`, `execution_failure`), `detail`, `next_action` |
| `changes` | Actual changes/reasons; an empty array is valid when no revision occurred |

Source title/year/version/DOI may be null; authors may be empty. Record why. A DOI must be the bare `10.…/…` form and actually present/verified in the permitted material. Syntax checking does not authenticate an identifier. File hashes identify bytes, not a globally recognized paper.

| Claim field | Contract |
|---|---|
| `id` | Unique nonempty local ID such as `C001` |
| `text` | One independently judgeable assertion in the requested language |
| `subject`, `object` | Precise labels, not invented ontology URIs |
| `relation` | One local relation below |
| `relation_detail` | Required explanation when relation is `other` |
| `polarity` | `positive`, `negative`, `uncertain` |
| `qualifiers` | Object holding population, intervention, comparator, time, metric, value, unit and conditions as applicable |
| `status` | `supported`, `inferred`, `uncertain`, `unsupported`, `contradicted` |
| `evidence` | Array of `{source_id, block_id, start, end, quote, role}` |
| `confidence` | `{level: high/medium/low/unassessed, basis: concrete explanation}` |
| `review` | `{reviewer: actual label, checks: {atomicity, subject_direction, polarity, quantities_units, scope, evidence_sufficiency}}`; each check is a source-specific explanation |

Evidence intervals are zero-based `[start,end)` Unicode-codepoint offsets within a mapped block. The optional input `locator`, if present, must exactly equal the map's locator; normally omit it and let export attach verified locations. Multiple fragments can bind one assertion. Roles: `direct`, `indirect`, `contradicts`. An inferred statement is retained in JSON and is not automatically upgraded for RDF export. Confidence is not a calibrated probability.

Supported claim text, subject/object and qualifier values are also checked for decimal numeric tokens absent from their bound quotes (equivalent decimal/scientific notation is normalized). This guard does not understand unit conversion, spelled-out numbers or formulas. For a transformed/derived quantity, retain the calculation and `inferred` status or bind the actual source statement; do not bypass the mismatch with a review note. Numeric membership still cannot detect a value assigned to the wrong group, so semantic review remains necessary.

Local relations:

| Relation | Intended use |
|---|---|
| `associated_with` | Association without causal upgrade |
| `increases`, `decreases` | Directional change within explicit conditions/comparison |
| `measured_as` | Measurement and units, including its interval/denominator |
| `detected_in` | Entity detected in the stated material |
| `no_detectable_difference` | A reported null finding under a specific test |
| `predicts` | Source-supported prediction within its reported task |
| `used_for` | Actual method use, not proof of effectiveness |
| `has_limitation` | Explicit limitation or untested scope |
| `other` | Exact documented relation outside the list |

This is a controlled local vocabulary, not a claim of ontology alignment. TriG reifies the statement and retains polarity/qualifiers; queries must read those fields. `examples/query.sparql` demonstrates the shape.
