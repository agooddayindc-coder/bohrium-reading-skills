#!/usr/bin/env python3
"""Run the whole route end to end on the synthetic minimal case.

This is the smallest complete invocation: one input paper, one case contract, one command.
It exists so a reviewer can see the interface and the output shape without reading a
2 MB PDF, and so a regression in the route is visible in seconds.

The *claim writing* step here is scripted, not read: it picks four sentences by marker and
writes the claims from a fixed table. That is deliberate — the point of the example is the
route and the contract, not the reading. A real run replaces `agent_claims.jsonl` with
claims an agent wrote after reading `candidates.jsonl`.

    python examples/minimal-case/run_example.py            # run in a temp dir
    python examples/minimal-case/run_example.py --keep     # also refresh expected/
    python examples/minimal-case/run_example.py --slow     # do not set the deterministic flag
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent.parent
SCRIPTS = SKILL / 'scripts'

# Same sentences as the paper, chosen by a marker so the quote always comes from the source.
CLAIMS = [
    ('reduced mean tumour volume', 'Compound X', 'decreases',
     'mean tumour volume relative to vehicle at day 21',
     'Compound X reduced mean tumour volume by 38% relative to vehicle at day 21.',
     {'value': '38%', 'timepoint': 'day 21', 'comparator': 'vehicle'}, 'positive',
     'Direct result sentence; percentage, timepoint, comparator and significance are in the quote.'),
    ('did not differ between groups', 'body weight at day 21', 'no_detectable_change',
     'body weight between groups at day 21',
     'Body weight did not differ between groups at day 21.',
     {'p_value': '0.62', 'timepoint': 'day 21'}, 'negative',
     'The sentence reports the absence of a difference; the negation is preserved.'),
    ('allocated to vehicle or compound X', 'compound X dosing regimen', 'measured_as',
     'the dosing regimen used for the treatment group',
     'Compound X was dosed at 20 mg/kg body weight daily for 21 days to ten mice per group.',
     {'dose': '20 mg/kg', 'duration': '21 days', 'n_per_group': 'ten'}, 'positive',
     'One sentence stating dose, group size and duration; no outcome is claimed from it.'),
    ('did not measure proliferation directly', 'this study', 'limited_by',
     'no direct measurement of proliferation',
     'The study did not measure proliferation directly.',
     {'scope': "the authors' own statement"}, 'negative',
     'The limitation is attributed to the authors; the mechanism is left open.'),
]


def run(command, cwd=None):
    result = subprocess.run(command, capture_output=True, text=True, cwd=cwd)
    if result.returncode != 0:
        raise SystemExit(f"command failed ({result.returncode}): {' '.join(str(c) for c in command)}\n"
                         f"{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--keep', action='store_true',
                        help='Copy the outputs into examples/minimal-case/expected/.')
    parser.add_argument('--slow', action='store_true', help='Do not pin timestamps.')
    args = parser.parse_args()

    if not args.slow:
        os.environ['NANOPUB_DETERMINISTIC'] = '1'
    python = sys.executable
    work = Path(tempfile.mkdtemp(prefix='nanopub-example-'))
    try:
        case = HERE / 'input' / 'case.json'
        material = HERE / 'input' / 'paper.txt'
        print(run([python, str(SCRIPTS / 'doctor.py'), '--input-dir', str(HERE / 'input'),
                   '--case', str(case), '--out', str(work / 'out')]))
        run([python, str(SCRIPTS / 'np_probe.py'), '--input', str(material),
             '--case', str(case), '--task', str(HERE / 'input' / 'task.md'),
             '--out', str(work / 'probe.json')])
        run([python, str(SCRIPTS / 'build_source_map.py'), str(material), '--type', 'text',
             '--out', str(work / 'source.json')])
        run([python, str(SCRIPTS / 'nanopub_workflow.py'), 'init',
             '--map', f'paper1={work / "source.json"}', '--case', str(case),
             '--out', str(work / 'work.json')])
        run([python, str(SCRIPTS / 'np_prepare.py'), 'candidates',
             '--map', f'paper1={work / "source.json"}',
             '--out', str(work / 'candidates.jsonl'), '--max', '20'])

        candidates = [json.loads(line) for line in
                      (work / 'candidates.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
        lines = []
        for marker, subject, relation, obj, text, qualifiers, polarity, basis in CLAIMS:
            match = next((c for c in candidates if marker in c['quote']), None)
            if match is None:
                raise SystemExit(f'marker not found in any candidate: {marker!r}')
            lines.append(json.dumps({
                'candidate_ids': [match['candidate_id']],
                'text': text, 'subject': subject, 'relation': relation, 'object': obj,
                'qualifiers': qualifiers, 'polarity': polarity, 'status': 'supported',
                'confidence_level': 'medium', 'confidence_basis': basis,
                'review': f"Compared with the quoted sentence on page {match['page']}; "
                          'checked direction, numbers and scope.',
            }, ensure_ascii=False))
        (work / 'agent_claims.jsonl').write_text('\n'.join(lines) + '\n', encoding='utf-8')

        run([python, str(SCRIPTS / 'np_prepare.py'), 'assemble',
             '--work', str(work / 'work.json'),
             '--candidates', str(work / 'candidates.jsonl'),
             '--claims', str(work / 'agent_claims.jsonl'),
             '--out', str(work / 'work.json')])
        print(run([python, str(SCRIPTS / 'np_result.py'), 'finish',
                   '--work', str(work / 'work.json'),
                   '--map', f'paper1={work / "source.json"}',
                   '--case', str(case), '--out', str(work / 'out')]))
        print(run([python, str(SCRIPTS / 'preflight.py'), '--root', str(work / 'out')]))

        result = json.loads((work / 'out' / 'result.json').read_text(encoding='utf-8'))
        contract = result.get('contract_check') or {}
        print(f"\nstatus: {result['status']}")
        print(f"claims: {len(result['claims'])}")
        print(f"contract: found={contract.get('found')} failures={len(contract.get('failures') or [])}")
        for claim in result['claims']:
            page = claim['evidence'][0].get('page')
            print(f"  {claim['claim_id']}  p{page}  {claim['relation']:20} "
                  f"{(claim.get('granularity') or {}).get('verdict', '?'):8} "
                  f"{claim['text'][:60]}")

        if args.keep:
            target = HERE / 'expected'
            if target.exists():
                shutil.rmtree(target)
            (target / 'drafts').mkdir(parents=True)
            for name in ('result.json', 'audit.json'):
                shutil.copy2(work / 'out' / name, target / name)
            shutil.copy2(work / 'out' / 'drafts' / 'nanopubs.quads.jsonl',
                         target / 'drafts' / 'nanopubs.quads.jsonl')
            print(f"\ncopied result.json, audit.json and the quad graph to {target}")
        else:
            print(f"\noutputs left in {work}")
        return 0 if not (contract.get('failures') or []) else 2
    finally:
        if not args.keep:
            pass  # keep the temp dir for inspection; it lives in the system temp area


if __name__ == '__main__':
    sys.exit(main())
