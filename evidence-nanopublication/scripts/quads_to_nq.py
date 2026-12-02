#!/usr/bin/env python3
"""Convert the quad array into standard N-Quads.

The skill writes `drafts/nanopubs.quads.json` by default, because two hosts rejected a
plain-text file for its extension: `.nq` (attempt 132140) and `.jsonl` (attempt 133608), and
the whole attempt was discarded each time. The quad content is identical; only the container
differs.
This converter produces real N-Quads when you actually need the syntax (for example to
load the drafts into a triple store).

    1. Work from the quad graph the skill writes (no skill dependency):
       python quads_to_nq.py /app/output/drafts/nanopubs.quads.json -o nanopubs.nq

    2. Or re-render straight from the work file:
       python np_result.py finish --work work.json --map paper1=source.json \\
         --case /input/case.json --out /app/output --nq

Each record is one quad (a JSON array of them):
    {"subject": "urn:...", "predicate": "urn:...", "object": "text or urn",
     "object_is_literal": true, "graph": "urn:...", "claim_id": "C01"}
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _escape(text):
    return (str(text).replace('\\', '\\\\').replace('"', '\\"')
            .replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))


def _iri(value):
    return '<' + str(value).replace('<', '%3C').replace('>', '%3E') + '>'


def _term(value, is_literal):
    if is_literal:
        return '"' + _escape(value) + '"'
    return _iri(value)


def render(quads):
    lines = []
    for quad in quads:
        try:
            subject, predicate, obj, graph = (quad['subject'], quad['predicate'],
                                              quad['object'], quad['graph'])
        except KeyError as exc:
            raise ValueError(f'quad is missing {exc}') from exc
        lines.append(' '.join((_iri(subject), _iri(predicate),
                               _term(obj, quad.get('object_is_literal')), _iri(graph), '.')))
    return '\n'.join(lines) + ('\n' if lines else '')


def load(path):
    path = Path(path)
    text = path.read_text(encoding='utf-8-sig')
    if text.lstrip().startswith('['):
        data = json.loads(text)
        if isinstance(data, list):
            return data
    elif path.suffix == '.jsonl':
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    else:
        data = json.loads(text)
        if isinstance(data, dict) and isinstance(data.get('quads'), list):
            return data['quads']
    raise ValueError('expected a JSON array of quads, {"quads": [...]} or JSON Lines')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path, help='nanopubs.quads.json')
    parser.add_argument('-o', '--out', type=Path, help='Write N-Quads here (default: stdout)')
    parser.add_argument('--stats', action='store_true', help='Print per-graph counts to stderr.')
    args = parser.parse_args()
    try:
        quads = load(args.source)
        output = render(quads)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        sys.exit(f'quads_to_nq: {exc}')
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(output, encoding='utf-8')
        if args.stats:
            graphs = {}
            for quad in quads:
                graphs[quad.get('graph')] = graphs.get(quad.get('graph'), 0) + 1
            print(f'{len(quads)} quad(s) in {len(graphs)} graph(s) -> {args.out}', file=sys.stderr)
    else:
        sys.stdout.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
