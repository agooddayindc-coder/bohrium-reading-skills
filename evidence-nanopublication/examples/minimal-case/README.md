# Minimal case: one paper, one contract, one command

**Everything in this directory is synthetic.** The paper is four paragraphs written for this
example; it is not a real publication and not a case supplied by the evaluator. The outputs
in `expected/` are the actual result of running the skill on it, kept so that a change in
behaviour is visible as a diff.

## What is here

| path | what it is |
|---|---|
| `input/paper.txt` | the synthetic paper, two sections, four sentences worth claiming |
| `input/case.json` | a case file with an `output_contract` (required keys, types, `status` enum) |
| `input/task.md` | the task text a case would supply |
| `run_example.py` | runs the full route and prints the outcome |
| `expected/` | `result.json`, `audit.json`, `coverage.json`, `drafts/` from the last run |

## Run it

```bash
python examples/minimal-case/run_example.py
```

Expected tail:

```text
status: success
claims: 4
contract: found=True failures=0
  C01  p1  decreases            atomic   Compound X reduced mean tumour volume by 38% relative to veh
  C02  p1  no_detectable_change atomic   Body weight did not differ between groups at day 21.
  C03  p1  measured_as          atomic   Compound X was dosed at 20 mg/kg body weight daily for 21 da
  C04  p1  limited_by           atomic   The study did not measure proliferation directly.
```

Refresh the stored outputs with `--keep`. Drop `--slow` off to keep timestamps pinned
(`NANOPUB_DETERMINISTIC=1`), which is why two consecutive runs are byte-identical.

## What this example does *not* show

- It does not show reading. The four claims come from a fixed table keyed by sentence
  markers; an agent normally writes them after reading `candidates.json`.
- It does not show a PDF, a scan, a table or a figure, so it exercises none of the layout
  work. The 35-claim worked example in `../real-paper/` does.
- It is not a scored case and says nothing about the hidden evaluation cases.

## The same route by hand

Each step is a separate command so it can be inspected, rerun or replaced:

```bash
S=scripts
INPUT=$(python $S/np_input.py --input-dir examples/minimal-case/input)
python $S/np_probe.py --input "$INPUT" --case examples/minimal-case/input/case.json \
  --task examples/minimal-case/input/task.md --out work/probe.json
python $S/build_source_map.py "$INPUT" --type text --out work/source.json
python $S/nanopub_workflow.py init --map paper1=work/source.json \
  --case examples/minimal-case/input/case.json --out work/work.json
python $S/np_prepare.py candidates --map paper1=work/source.json \
  --out work/candidates.json --max 20
# write work/agent_claims.json here
python $S/np_prepare.py assemble --work work/work.json --candidates work/candidates.json \
  --claims work/agent_claims.json --out work/work.json
python $S/np_result.py finish --work work/work.json --map paper1=work/source.json \
  --case examples/minimal-case/input/case.json --out output
python $S/np_result.py contract-check --case examples/minimal-case/input/case.json \
  --result output/result.json
```
