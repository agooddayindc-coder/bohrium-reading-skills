# Field guide

This is the review vocabulary the audit and `result.json` share. It is deliberately small:
a claim is one subject–relation–object statement plus enough qualifiers to keep it true.

## Claim

| field | meaning | common mistake |
|---|---|---|
| `id` / `claim_id` | stable `C01`, `C02`, ... assigned by `assemble` | renumbering by hand breaks draft ids |
| `text` | one-sentence, self-contained claim | two outcomes joined by "and"; pronouns with no referent |
| `subject` | the entity the claim is about | using "it" or "the group" without the paper's label |
| `relation` | what is asserted; normalized to the controlled set below | "affects" when the source says "associated with" |
| `object` | the measured thing or outcome | putting a number in `object` that contradicts the quote |
| `polarity` | `positive`, `negative`, `uncertain`, `none`, `mixed` | reversing direction in a paraphrase |
| `qualifiers` | context that changes meaning: assay, timepoint, dose, n, medium, comparator | dropping "in vitro", "in piglets", "at day 7" |
| `status` | `supported`, `unsupported`, `contradicted` | marking `supported` without a direct quote |
| `confidence` | `level` + `basis` | implying certainty from a single small experiment |
| `evidence[]` | source id, block id, page, section, quote, offsets | one quote stretched across two blocks |
| `identifiers` | local claim URN, optional draft URN | publishing a URN as if it were signed |
| `resolved_warnings` | code → concrete explanation (≥20 chars) | "checked" with no object or page |
| `granularity` | verdict (`atomic`/`review`/`compound`) + reason codes + `split_candidates` | treating `atomic` as proof rather than "no structural objection found" |
| `evidence_sufficiency` | verdict (`sufficient`/`thin`/`padded`) + `missing` list + anchor overlaps | reading `sufficient` as "this quote proves the claim" |
| `source_ref` | title, year, DOI, version for each cited source | making a reader join tables to find which paper a claim came from |

### Relation set

Use these unless the paper forces a finer distinction. Consistency makes the claims easier
to compare across cases.

`increases`, `decreases`, `no_detectable_change`, `measured_as`, `associated_with`,
`correlates_with`, `compared_with`, `predicts`, `detects`, `detected_in`, `enables`,
`inhibits`, `requires`, `limited_by`, `differs_from`, `suggests`, `supports`, `reports`,
`validated_by`, `used_for`, `causes`, `prevents`, `treats`, `binds`, `activates`,
`expressed_in`, `localized_to`, `has_limitation`.
Unknown free-text relations are kept as `other` with `relation_detail`; they are not dropped.

`reports`/`suggests` are for attributed statements and proposals; do not use them to
launder an unsupported causal claim.

## Evidence

- **Verbatim** means the exact substring in the mapped block, including punctuation. The
  audit accepts dehyphenated variants (soft hyphen, PDF line-break hyphenation) and records
  them as info; it does not accept paraphrase.
- **One block per evidence item.** If a claim needs two blocks, it needs two evidence items
  or it is not one claim. A caption plus a table body is still two items with two quotes.
- **Every evidence item carries `page`, `page_label`, `section`, `top_section`, `paragraph`
  and `bbox`** when the map has them. `paragraph` is the ordinal within the current section,
  so `page 8, section 3.7, paragraph 2` locates the sentence without a search.
- **Page and section come from the map.** Do not type a page number from memory; the build
  overwrites missing values from the block locator.
- **Offsets** are present for text/OCR maps and can be checked by slicing the source.
- **Table/figure evidence** is legitimate only when the cell/caption text is in the map;
  otherwise mark the claim `unsupported` and record the visual-review limitation.

## Status vocabulary

| value | when |
|---|---|
| `success` | all required fields present; every claim supported and reviewed; no blocking finding. Findings *about the source* (a label inconsistency, two different reported concentrations) stay in `unresolved` and do not downgrade it. |
| `partial` | the deliverable is incomplete: blocking record error, pending review, unsupported claim, contract failure, or `incomplete` set in the work file with a reason |
| `failed` | no reliable claim possible (no text layer and no OCR, encrypted or corrupt input, empty file) |

Keeping those two ideas apart is deliberate. If reporting an inconsistency inside the paper
forced `partial`, the cheapest route to a clean status would be to stop reporting
inconsistencies.

`status_reason` is one sentence a reviewer can agree with; `limitations` is a list of what
was not checked.

## Atomicity

The full criterion, its reason codes and its known blind spots are in
[`method.md`](method.md). The short version:

- Source: "Treatment A increased X and decreased Y compared with control."
- Bad: one claim asserting both changes.
- Good: two claims, each repeating the shared comparator.

The audit returns a three-valued verdict stored on the claim as `granularity`:

| verdict | audit finding | consequence |
|---|---|---|
| `compound` | `possible_compound_claim` with `reasons` and `split_candidates` | blocks a clean pass until split or resolved |
| `review` | `claim_granularity_review` (info) | recorded, not blocking — a hedge or relative clause needs a reader, not a rewrite |
| `atomic` | none | no structural objection found |

`atomic` is not a certificate. The criterion reasons about spans and predicates; it cannot
tell a faithful generalisation from an over-generalisation, and it does not try.

## Numbers

Check each of these against the quote:

- value and unit (`12%` vs `12 percentage points`; `mg/kg` vs `mg`);
- denominator and population (`9 of 42 samples` vs `9 pigs`);
- group/value pairing (treated 12 days, control 8 days);
- timepoint and assay condition;
- rounding and ranges (`1.21 × 10^9–10^2`, not a single value);
- translated formatting (`10月` vs `October` is a format difference, not a new value).

`numbers_not_in_evidence` fires when the claim's number is absent from the quote. Fix the
number; resolve only when the explanation is checkable.

## Confidence

`level` is about support in this paper, not about scientific truth:

- `high`: direct result sentence with the relevant number and condition;
- `medium`: direct statement, but smaller sample, single assay, or missing effect size;
- `low`: indirect, figure-derived, or scope-transferring statement.

`basis` names what was compared (sentence, table cell, figure panel). "Reviewed" alone is
not a basis.

## Identifiers and RDF

- Claim ids are `urn:local-claim:<hash>`; drafts are `urn:local-nanopub:<hash>`.
- Drafts contain four named graphs: head, assertion, provenance, publication-info.
- They are **unsigned and unpublished**. Do not present them as registered
  nanopublications, and do not add a fake signature or trusty URI.
- `check-export` writes drafts only for claims whose audit is clean and eligible; the rest
  stay visible as claims with their findings.