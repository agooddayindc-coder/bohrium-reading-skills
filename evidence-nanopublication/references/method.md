# Method: how a claim is judged, and why these judgements are checkable

This file states the two criteria the skill refuses to leave implicit — **when a claim is
one claim** and **when a quote is enough evidence** — plus the relation, deduplication and
status rules built on top of them. Each criterion is a procedure with named reason codes,
implemented in `scripts/np_criteria.py`, exercised by `benchmark/` and summarised in every
`result.json` under `granularity` and `evidence_sufficiency`.

The point of writing them down is disagreement. "Split the paragraph into atomic claims"
cannot be audited: two reviewers, or the same model twice, will produce different numbers
and neither can be shown wrong. A reason code can be shown wrong, which is the only way the
output improves.

---

## 1. Granularity: one claim carries one proposition

### 1.1 What counts as a proposition

A **proposition** is a span that asserts something that can be true or false on its own: a
predicate with its arguments, or a quantity with its unit. A noun phrase is not a
proposition. A hedge is not a proposition.

A claim is **atomic** when it carries exactly one proposition. It is **compound** when it
carries two or more that are separately truth-evaluable — the case where a reviewer would
have to check two things to accept the record, and where a downstream consumer cannot tell
which half an objection applies to.

### 1.2 The procedure

1. Mask range constructs, because `and` inside them is not a conjunction:
   `between 3 and 5 mg`, `from 20 to 35 kg`, `10-20%`.
2. Cut the sentence at semicolons and at `and` / `but` / `while` / `whereas` / `yet`.
3. Keep only the cuts that leave a proposition on both sides. A coordinated noun phrase
   (`PEDV, TGEV and PDCoV were detected`) does not survive this step: the right-hand
   fragment has no predicate, so the sentence stays one proposition.
4. Emit a verdict and a code for what was found.

### 1.3 Reason codes

| code | verdict | meaning |
|---|---|---|
| `G1_coordinated_predicates` | compound | two clauses with different predicates |
| `G2_coordinated_objects` | compound | one predicate applied to two argument sets that need separate truth checks |
| `G3_coordinated_propositions` | compound | two independent testable clauses |
| `G4_respectively` | compound | an explicit parallel mapping between two lists |
| `G5_semicolon` | compound | a semicolon joining two assertions |
| `G6_many_coordinated_values` | review | several values coordinated in one sentence |
| `G7_hedged` | review | `may`, `suggests`, `appears` — the hedge must survive into the claim |
| `G8_nonrestrictive_result` | review | a relative clause carrying a second result |
| `G9_cjk_multiclause` | review | unsegmented Chinese text; punctuation-level splitting would be guesswork |
| `G10_meta_absence_split` | review | an assertion joined to a statement about what the source does *not* report |
| `G11_serial_coordination` | compound | three or more coordinated clauses, each with its own predicate |
| `G12_coordinated_adjunct` | review | one predicate, two coordinated locations or conditions |
| `G13_prescriptive` | review | `should`, `must`, `remains to be confirmed` — interpretation, not measurement |
| `G14_serial_measurements` | review | two quantitative predicates; one or two propositions depends on the object |

`compound` blocks a clean pass until the claim is split or the finding is resolved with a
reason. `review` is informational: it records that a human decision is embedded in the
record, without pretending the tool made it.

### 1.4 What the procedure deliberately does not do

- It does not decide whether a sentence is *worth* claiming. Relevance is not syntactic.
- It does not split automatically. `split_candidates` shows the spans it would cut at, so
  the agent can write the two claims with the shared qualifier repeated; joining them back
  together is a common and invisible error.
- It cannot tell an over-generalisation from a faithful claim. "Reduced in piglets" versus
  "reduced in animals" is one word apart and is caught by the numbers/entity checks, not by
  the granularity criterion.
- `atomic` means "no structural reason to object", never "proven atomic". The result says
  so in `note` on every run.

### 1.5 Why this is not just keyword matching

The old version of this skill emitted four heuristic *hints* (`paired_outcomes`,
`paired_measurements`, `paired_clauses`, `many_coordinated_values`) and told the agent to
treat them as prompts. Two consequences were measurable: the flagship failure — 
"Treatment A increased X **and** decreased Y" — was caught, but a semicolon-joined pair was
not, and a coordinated noun list risked being split into nonsense.

The current procedure differs in three ways that a benchmark can see:

1. **Segment-level propositions, not word-level cues.** It reasons about spans and whether
   they can be judged, so `PEDV, TGEV and PDCoV were detected` stays whole.
2. **A three-valued verdict with different consequences.** `compound` blocks, `review`
   informs, `atomic` passes — a distinction the hint list could not express, and the reason
   a hedge no longer gets rewritten into a stronger claim.
3. **Guard codes for the known false positives.** Range constructs, coordinated noun
   phrases and meta-statements about absent data (`the mechanism is unknown`) each have an
   explicit escape, so the criterion can be tuned without silencing it.

Measured on the bundled set (`benchmark/run_benchmark.py`): 30 labelled sentences,
100% agreement across the three classes, and 0 compound verdicts on the 13 sentences that
must stay atomic. On the 35-claim worked example the criterion is silent for 34 claims and
one (`C31`: three curve metrics in one sentence) is `review` — the tool does not claim it was
right, it claims it was consistent.

---

## 2. Evidence sufficiency: containment, not entailment

### 2.1 The criterion

A quote is **sufficient** for a claim when all four hold:

| id | test | failure |
|---|---|---|
| E1 | the quote is a contiguous span of the mapped block | `quote_not_in_source_block` |
| E2 | the quote shares at least one content word with the subject *or* the object | `entity_anchor` |
| E3 | every number asserted by the claim occurs in the quote | `numbers` |
| E4 | the quote is not padded beyond `3 × claim + 80` characters | `padded` |

E2 is intentionally generous — one shared content word, either side — because a faithful
claim normally paraphrases one of its two arguments. A strict test produces the noise that
makes reviewers stop reading findings. The price is stated plainly: a fabricated qualifier
inside an otherwise matching claim survives E2, which is why the audit also runs
`entity_term_absent_from_quote` per argument (a *term*, not an overlap ratio).

E4 exists because a common shortcut is to quote the whole paragraph and let a generous
reader find the sentence that supports the claim. That is not minimal evidence.

### 2.2 What sufficiency is not

**A sufficient quote can still fail to support its claim.** "The assay detected PEDV"
contains the subject, the relation word and the object, and can be quoted from a sentence
that goes on to say the detection failed in the field. Containment is a floor. The ceiling
is the written `semantic_review.basis`, which states what was compared — and which the
audit refuses to accept as `check`, `ok`, or anything shorter than 20 characters
(`semantic_review_basis_too_generic`).

That division of labour is the honest part of the design: the machine checks what a machine
can check, and the record shows where a reader had to decide.

---

## 3. Relation direction and the controlled vocabulary

Relations are normalised through `np_common.normalize_relation`: 26 canonical values, an
alias table for surface forms, and `other` + `relation_detail` for anything else. The rule
that matters most is direction, because it is where faithful-looking claims go wrong.

| source wording | subject | relation | object |
|---|---|---|---|
| "A reduced B" | A | `decreases` | B |
| "B was reduced by A" | A | `decreases` | B |
| "A was associated with B" | A | `associated_with` | B |
| "B correlated with A" | A | `correlates_with` | B |
| "A increased the risk of B" | A | `increases` | risk of B |
| "no change in B with A" | A | `no_detectable_change` | B |

Two rules follow from the table: the grammatical subject of the *sentence* is not always the
subject of the *claim* (passive voice inverts it), and a negation must stay a negation —
`did not detect` becomes `detects` with `polarity=negative`, never a positive `detects`.

Non-causal verbs do not become causal ones. `associated_with` may not be rewritten as
`causes`; `suggests` may not be rewritten as `shows`; `in vitro` may not become `in vivo`.
The audit's `possible_opposed_claims` catches a group of claims that point in opposite
directions about the same pair, which is usually a direction error rather than a finding.

---

## 4. Duplicates, near-duplicates, and merging

The rule is mechanical and stated in one place:

- **Same subject + relation + object + qualifiers + polarity** → duplicate. The first,
  better-evidenced record is kept; the rest are named in `suppressed_duplicates` and remain
  visible in `audit.json` with `duplicate_claim_not_exported`. Nothing is silently deleted.
- **Same pair, opposite direction or polarity** → `possible_opposed_claims`. Both records
  stay; the group is flagged for a decision, because one of them is usually a scope error
  (treated versus control, day 7 versus day 14).
- **Same meaning, different wording** → *not* detected. Semantic deduplication needs
  embeddings or a model, and a wrong merge is worse than a visible duplicate. The audit says
  which rule it applied so a reviewer can disagree.

---

## 5. Status: what `partial` is allowed to mean

| value | meaning |
|---|---|
| `success` | every required record is present, every claim is supported and reviewed, no blocking finding remains. Unresolved *findings about the source* are listed in `unresolved` and do not downgrade it. |
| `partial` | the deliverable itself is incomplete: a blocking record error, a pending review, an unsupported claim, a contract failure, or `incomplete` set in the work file with a reason. |
| `failed` | no reliable claim could be produced. `result.json` is still written, with the error. |

The distinction was made explicit because conflating the two produces a bad incentive: if
reporting a paper's internal inconsistency forces `partial`, the cheapest way to a clean
status is to stop reporting inconsistencies.

---

## 6. Where this sits relative to existing approaches

The claim here is narrow, and it is worth stating what it is not.

| approach | granularity | evidence | verifiability | what it does better than this skill |
|---|---|---|---|---|
| Manual curation (domain expert + spreadsheet) | expert judgement, unstated | exact, chosen by a reader | high, but not reproducible at scale | domain reasoning, judgement about importance |
| One-shot LLM extraction | usually paragraph-level, unstable | paraphrased or absent | low: same prompt, different output | coverage of messy prose, reading effort |
| OpenIE / triple extractors | triple per clause, no qualifier discipline | clause span, no page map | medium, but no review state | throughput on huge corpora |
| Nanopublication tooling (nanopub-java, `nanopub` CLI, Trusty URI) | none — it serialises what you give it | none | high for the serialisation | signing, publishing, network identity |
| This skill | explicit criterion + reason codes | verbatim, locatable, sufficiency-graded | repeatable: byte-identical reruns, 100% recall on a labelled set | *only* the checking layer |

The boundary is deliberate: this skill is a **verification and bookkeeping layer** around an
agent's reading, not a reader and not a publisher. It does not sign, does not publish, and
does not decide what matters in a paper. What it adds is that a wrong claim has somewhere
to fail — a quote that does not occur, a number that is absent, a compound record, a
direction that opposes its neighbour — and that the failure is reproducible.

The honest limit: on a paper whose claims are all correct and all atomic, this layer
changes nothing except the cost of proving it. That is the trade it offers.

---

## 7. Cost accounting

The workflow exists to keep the agent's context small. Measured on the 12-page worked paper
(1.9 MB PDF, 169 blocks, `benchmark/RESULTS.md` regenerates the derived figures):

| artefact | bytes | read by |
|---|---|---|
| all block text, 169 blocks | 41,402 | nothing — this is what a naive agent pages through |
| `probe.json` | 7,873 | the agent, once, before anything else |
| `candidates.json --max 60` (whole file) | 39,862 | tool output, not pasted |
| the 60 `quote` fields only | **12,076** | the agent: 201 B average per candidate |
| `source_map.json` | 183,818 | tooling only, never context |
| `result.json` (35 claims, 40 evidence items) | 107,455 | written to disk |

Two honest readings of that table. The candidate file is **not** smaller than the paper text
— 39.9 KB versus 41.4 KB — because each line carries a quote, a block id, a locator,
hints and a number list. What is smaller is the part the agent actually reads: the quote
fields total 12.1 KB, roughly a third of the text, and every one of them is guaranteed to
be locatable afterwards. The saving is therefore not "fewer bytes in the prompt" but "the
agent never needs to search the paper twice", which is where an extraction run usually
spends its budget.

What this skill cannot claim is a wall-clock win over a fast model reading a short paper:
the tooling costs about a second, and on a two-page abstract that second is the whole
budget. On the 12-page paper, probe plus map plus candidates takes about 3.4 s locally.

Determinism is part of the cost story: with `NANOPUB_DETERMINISTIC=1` two runs over the same
inputs produce byte-identical `result.json`, `audit.json` and quad files, so a diff between
runs is a real change and not a timestamp.
