#!/usr/bin/env python3
"""Validate the synthetic atomicity examples against the structural checker."""
from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import np_common as C

EXAMPLES = Path(__file__).resolve().parent.parent / 'examples' / 'atomicity-examples.json'


def validate(path=EXAMPLES):
    data = json.loads(path.read_text(encoding='utf-8'))
    failures, seen = [], set()
    for item in data.get('examples', []):
        eid = item.get('id')
        if not eid or eid in seen:
            failures.append(f'{eid}: missing or duplicate id')
            continue
        seen.add(eid)
        for key in ('source', 'atomic_claim', 'problematic_claim', 'lesson'):
            if not item.get(key):
                failures.append(f'{eid}: missing {key}')
        expected = set(item.get('expected_hints') or [])
        actual = set(C.atomicity_hints(item.get('problematic_claim', '')))
        if not expected <= actual:
            failures.append(f'{eid}: expected {sorted(expected)}, got {sorted(actual)}')
        atomic_hints = set(C.atomicity_hints(item.get('atomic_claim', '')))
        if {'paired_outcomes', 'paired_measurements', 'paired_clauses'} & atomic_hints:
            failures.append(f'{eid}: atomic claim still has {sorted(atomic_hints)}')
        if not expected and actual:
            failures.append(f'{eid}: unexpected hints {sorted(actual)} for a semantic-only example')
    return failures, len(seen)


if __name__ == '__main__':
    problems, count = validate()
    print(f'{count} examples checked; {len(problems)} problem(s)')
    for problem in problems:
        print(' -', problem)
    sys.exit(1 if problems else 0)