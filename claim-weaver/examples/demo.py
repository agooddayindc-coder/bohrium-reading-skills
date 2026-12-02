#!/usr/bin/env python3
"""Run twenty explicitly fictional cards through the real helper pipeline."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_map import map_source, load_maps, initialize, read_json, write_json
from claim_weaver import produce
from contract import validate_case


def run(out):
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise ValueError('Demo requires an empty output directory.')
    out.mkdir(parents=True, exist_ok=True)
    examples = read_json(ROOT / 'examples' / 'cards.json')['cards']
    source = out / 'fictional-source.txt'
    source.write_text('\n'.join(c['source'] for c in examples) + '\n', encoding='utf-8')
    mp = out / 'source.map.json'
    write_json(mp, map_source(source, 'fiction'))
    maps = load_maps(['fiction=' + str(mp)])
    ledger = initialize('synthetic-claim-weaver-20', maps)
    ledger['extractor'] = 'Claim Weaver synthetic-fixture runner'
    ledger['scope'] = 'Demonstrate 20 fictional assertions; statuses/reviews are authored fixtures, not model benchmark observations.'
    ledger['sources'][0].update(title='Fictional teaching excerpts', authors=['Claim Weaver example authors'],
                                year=2026, version='synthetic-v1', metadata_note='Invented test material, not a published paper.')
    for index, example in enumerate(examples, 1):
        status = example.get('status', 'supported')
        fragments = example.get('fragments', [example['source']])
        bound = []
        for fragment in fragments:
            start = example['source'].index(fragment)
            bound.append({'source_id': 'fiction', 'block_id': f'l{index:06d}', 'start': start,
                          'end': start + len(fragment), 'quote': fragment, 'role': example.get('role', 'direct')})
        claim = {k: example[k] for k in ('id', 'text', 'subject', 'relation', 'object', 'qualifiers')}
        if 'relation_detail' in example:
            claim['relation_detail'] = example['relation_detail']
        claim.update(status=status, polarity=example.get('polarity', 'positive'),
                     evidence=bound,
                     confidence={'level': 'medium' if status == 'supported' else 'low', 'basis': example['lesson']},
                     review={'reviewer': 'Authored synthetic fixture, not an independent model run', 'checks': {
                         'atomicity': example['lesson'],
                         'subject_direction': f"The fixture maps {example['subject']} to {example['object']} via {example['relation']}.",
                         'polarity': f"Keep status {status} and polarity {example.get('polarity', 'positive')}; unsupported fixtures are not accepted facts.",
                         'quantities_units': 'Read exact values and units in this fixture excerpt: ' + example['source'],
                         'scope': 'Retain these fixture qualifiers: ' + json.dumps(example['qualifiers'], ensure_ascii=False),
                         'evidence_sufficiency': 'This authored example binds the stated context fragments; ' + example['lesson']}})
        ledger['claims'].append(claim)
    ledger['coverage'] = [{'requirement': 'Demonstrate all 20 teaching cards including rejected propositions',
                           'status': 'covered', 'claim_ids': [c['id'] for c in examples],
                           'basis': 'All authored cards were mapped and serialized; no claim about official-case performance.'}]
    write_json(out / 'ledger.json', ledger)
    case = {'case_id': ledger['case_id'], 'notice': 'Synthetic interface example only',
            'output_contract': {'type': 'object', 'required': ['case_id', 'status', 'claims', 'sources', 'uncertainty'],
                                'properties': {'case_id': {'const': ledger['case_id']}, 'claims': {'type': 'array', 'minItems': 20, 'maxItems': 20}}}}
    write_json(out / 'case.json', case)
    result, report = produce(ledger, maps, out / 'output', complete=True)
    contract = validate_case(case, result)
    write_json(out / 'contract-check.json', contract)
    print(json.dumps({'notice': 'Synthetic pipeline check, not benchmark scoring', 'cards': len(result['claims']),
                      'eligible_drafts': sum(c['draft_id'] is not None for c in result['claims']),
                      'audit_valid': report['valid'], 'contract': contract['status'], 'status': result['status']}))
    return result, report


if __name__ == '__main__':
    run(sys.argv[1])
