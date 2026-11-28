#!/usr/bin/env python3
"""Construct the documented fictional graph, never a real case answer."""
import argparse
import hashlib
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from graph_workflow import init_graph, read_maps  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--p1', type=Path, required=True)
    parser.add_argument('--p2', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists() or args.out.resolve() in (args.p1.resolve(), args.p2.resolve()):
        sys.exit('Output exists or would overwrite an input.')
    maps = read_maps(['P1=' + str(args.p1), 'P2=' + str(args.p2)])
    for sid, file in [('P1', 'paper-a.json'), ('P2', 'paper-b.json')]:
        expected = hashlib.sha256((ROOT / 'examples' / file).read_bytes()).hexdigest()
        if maps[sid]['map'].get('source_sha256') != expected:
            sys.exit('This example only accepts the two bundled synthetic input files.')
    graph = init_graph(maps)
    for source in graph['sources']:
        source.update(title='Synthetic paper ' + source['id'], authors=['Fictional author'], year=2026,
                      version='synthetic example', doi=None)
    graph['scope'] = 'Fictional example only.'
    graph['unresolved'] = ['These are fictional sentences, not real scientific observations.']

    def mention(sid, surface):
        return {'source_id': sid, 'paragraph_id': 'p1', 'surface': surface,
                'quote': maps[sid]['blocks']['p1']['text']}

    for nid, label, kind in [('N_ASSAY', 'Assay X', 'method'), ('N_MARKER', 'marker Y', 'metric')]:
        graph['nodes'].append({'id': nid, 'label': label, 'type': kind, 'scope': 'concept', 'aliases': [label],
                               'mentions': [mention('P1', label), mention('P2', label)],
                               'semantic_review': {'status': 'reviewed', 'basis': 'The fictional names are identical by example design.'}})
        graph['alignments'].append({'node_id': nid, 'decision': 'merge', 'source_ids': ['P1', 'P2'],
                                    'reason': 'The example states the same generic name in both fictional sources.'})
    for number, sid, population in [(1, 'P1', 'mouse cells'), (2, 'P2', 'human cells')]:
        graph['edges'].append({'id': 'E' + str(number), 'subject': 'N_ASSAY', 'relation': 'measures',
                               'object': 'N_MARKER', 'polarity': 'positive', 'conditions': {'population': population},
                               'status': 'supported', 'evidence': [{'source_id': sid, 'paragraph_id': 'p1',
                               'quote': maps[sid]['blocks']['p1']['text'], 'role': 'direct'}],
                               'confidence': {'level': 'medium', 'basis': 'Direct fictional sentence.'},
                               'semantic_review': {'status': 'reviewed', 'basis': 'Compared the relation and population with the example sentence.'}})
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(graph, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('Wrote fictional example graph:', args.out)


if __name__ == '__main__':
    main()
