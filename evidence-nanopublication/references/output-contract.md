# Output contracts

Hidden cases can describe their deliverable in several ways. Treat `/input/case.json` as
the primary contract and `/input/task.md` as the fallback prose contract. `np_result.py`
discovers a contract under `output_contract`, `output_schema`, `result_schema`,
`required_outputs`, `deliverable_contract`, or `submission_contract`.

## Shape A: JSON Schema (subset)

```json
{"output_contract": {
  "type": "object",
  "required": ["case_id", "status", "claims"],
  "properties": {
    "case_id": {"type": "string"},
    "status": {"enum": ["success", "partial", "failed"]},
    "claims": {"type": "array", "minItems": 3,
      "items": {"type": "object",
        "required": ["claim_id", "text", "evidence"],
        "properties": {"claim_id": {"type": "string"},
                       "evidence": {"type": "array", "minItems": 1}}}}
  }}}
```

The checker supports `type`, `required`, `properties`, `items`, `enum`, `const`,
`minItems`, `maxItems`, `minLength`, `maxLength`, `pattern`, `minimum`, `maximum`,
`oneOf`, `anyOf`, `allOf`, `additionalProperties` (only `false` is enforced as a warning).
Unknown keywords are ignored, not guessed.

The canonical result already satisfies the common shape: `case_id`, `status`, `claims[]`
with `claim_id`, `text`, `evidence[]`. If the schema requires additional properties, see
the adaptation recipe below.

The canonical result also carries fields a contract may not ask for but a reviewer will use:
`verification` (quote/number/granularity/sufficiency counts and the commands to re-check),
`contract_check` (always present, `found: false` when no contract was supplied),
`granularity` / `evidence_sufficiency` per claim, and `source_ref` per claim. They are
additive; a contract that forbids extra keys only warns (`additionalProperties: false` is
reported as `additionalProperties`, not enforced by deletion).

## Shape B: field dictionary

```json
{"output_contract": {
  "case_id": "string",
  "summary": "string",
  "claims": [{"claim": "string", "page": "integer", "quote": "string"}]
}}
```

Here the keys are requirements and the values are illustrative types. The checker reports
missing top-level keys and missing nested keys in list-of-object values. Map new names onto
existing data with `claim_fields`:

```json
{"claim_fields": {"C03": {"claim": "$text", "page": "$evidence.0.page", "quote": "$evidence.0.quote"}}}
```

`claim_fields` is keyed by claim id; a value starting with `$` is a dotted path resolved
against the enriched claim, anything else is a literal. `result_fields` values are literal
(or `$` paths against the result) and are merged last, so `result_fields` can override
`status`. `case_id`, `claims` and `schema_version` cannot be overridden.

## Shape C: prose only

`task.md` says "return JSON with case_id, a list of claims and page numbers". Then:

1. emit the canonical superset (it has all of that plus provenance);
2. keep `status` and `status_reason`;
3. run `contract-check` only if a machine-readable contract exists; otherwise use
   `result_report.md` to show a human the mapping.

## Shape D: unexpected or absent

- Contract is a list of field names: the checker treats string entries as required keys.
- Contract is nested under a wrapper (`{"result": {...}}`): `contract_report` reports the
  unknown shape verbatim. Do not contort the result; add the wrapper keys under
  `result_fields` only if the task clearly demands them, and record the decision in
  `run.notes`.
- No contract: canonical schema, `case_id`, `status`, and a short `limitations` list.

## Required-field recipe

1. Run `finish` once, then `contract-check`; read `failures[].path`.
2. For `$.summary`, add to `work.json`:

   ```json
   "result_fields": {"summary": "This case yields 14 atomic claims covering ..."}
   ```

3. For `$.claims[].source`, add:

   ```json
   "claim_fields": {"C01": {"source": "$evidence.0.source_id"}}
   ```

   Repeat per claim id (or generate the mapping with a tiny loop; `assemble` keeps ids
   stable).

4. Rerun `finish`; `contract_check` in `result.json` should show zero failures.
5. If the contract renames `claims` itself (for example `findings`), keep `claims` and add a
   mirrored `findings` under `result_fields`; never delete the canonical array.

## Status vocabulary conflicts

If the contract enumerates `complete/incomplete` instead of `success/partial/failed`, do not
change the code path. Override in `result_fields`:

```json
"result_fields": {"status": "complete"}
```

and explain the mapping in `run.notes`. The audit summary remains in `audit_summary`, so
nothing is lost.

## What the checker does not do

- It does not validate semantics or truth.
- It does not enforce `additionalProperties: false` as an error (the result is a superset by
  design).
- It resolves local `$ref` pointers (`#/definitions/...`) but not remote schemas or
  conditional `if/then`.
- It does not know the hidden case's rubric. A passing contract check is necessary, not
  sufficient; the claim quality and coverage checks still apply.