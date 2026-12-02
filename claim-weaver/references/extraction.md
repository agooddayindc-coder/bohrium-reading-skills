# Scientific extraction decisions

## Atomicity

Ask whether one part can be false while another remains true. If so, split independent outcomes; retain the conditions on both cards. Do not split a single effect estimate from its uncertainty interval, or sever the comparator needed to interpret a difference. Coordinate entities can describe one tested combination; never mechanically split every “and”. An author's hypothesis is an assertion *about the hypothesis*, not an established causal result.

Example (fictional): “At 25 °C, catalyst L increased conversion from 42% to 61%, while selectivity remained 90%.” Produce a conversion comparison card and a selectivity card. Do not relabel the conversion change as 19% relative increase (it is 19 percentage points); do not call unchanged point estimates statistically equivalent.

## Evidence sufficiency

For each subject, outcome, direction, comparator, measurement, unit and condition in the card, identify the fragment supporting it. Add the methods or caption fragment when a results sentence omits the cohort or panel identity. Remove unrelated sentences only after the remaining set still supports all components. If two fragments disagree, preserve both with roles; do not pick whichever fits a desired conclusion. Evidence role means direct, indirect or contradicting relative to the proposed assertion, not “good” or “bad” science.

Exact excerpts preserve minus signs, decimal points, superscripts, symbols and Unicode units. Source-map offsets count Unicode characters, not UTF-8 bytes. For a table, use the row value plus the header/unit/group context; for a plot, examine the panel, axes, uncertainty bars and legend. A caption naming groups cannot support a numerical effect from an unreadable image. Cropped previews and human-readable coordinates belong with runtime artifacts, not in the submitted text-only skill.

## Scope and direction

- Reported association → `associated_with`, not an unsupported causal predicate.
- Intervention outcome → `increases`/`decreases` only with the actual setting and comparison.
- Failed significance test → `no_detectable_difference` with test/context, never proof of zero effect or equivalence.
- Method agreement is not diagnostic accuracy; detection limit is not clinical sensitivity.
- Percentage-point change is not percent relative change. Derived values need an explicit derivation and `inferred` status unless the task distinguishes reported versus calculated values another way.
- Organism, specimen, patient and measurement are different counting units.
- Claims about a specific strain/material/version cannot be generalized to an entire class without evidence.
- Background citations are secondary evidence until the original source is supplied and inspected.

## Reuse, conflicts and identity

Only merge cards with the same subject, relation, object, polarity and qualifiers. Add all distinct supporting fragments; do not double-count identical text. Across versions, keep source identities and version qualifiers. Opposite estimates may reflect different populations or experiments; preserve those distinctions before calling them contradictory. Retractions or corrections require actual evidence; do not guess current publication status from the filename.

## Bounded recovery

If extraction fails, try an actually available alternate reader/OCR once, record what it returned, then deliver the readable portion. A changed file invalidates previously recorded offsets/hash bindings. Re-map and review the changed cards, preserving earlier snapshots. Do not repeat installation/network attempts indefinitely. When metadata are absent, continue with file identity and an explicit missing-field note; provenance completeness remains limited.
