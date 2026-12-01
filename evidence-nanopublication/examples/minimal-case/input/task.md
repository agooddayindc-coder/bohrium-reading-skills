# Task (synthetic example)

Read the supplied paper and return atomic, evidence-linked claims.

Required by the contract in `case.json`:

- `case_id` exactly as supplied;
- `status`, `status_reason`;
- `summary` in one or two sentences;
- `claims[]`, each with `text`, `subject`, `relation`, `object`, and `evidence[]` carrying a
  verbatim `quote` and a `page`.

Every quote must occur verbatim in the paper. Report anything the paper does not state as
unresolved rather than filling it in.
