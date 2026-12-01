#!/usr/bin/env python3
"""Locate the actual case material under /input without guessing its filename.

The evaluator may name the PDF ``paper.pdf``, ``article.pdf``, or something else,
and a case.json path may be relative to /input. This helper checks common path
keys, then falls back to the only PDF/TXT/MD file in the input directory.

Usage:
  python np_input.py                 # print the path
  python np_input.py --json          # {"path": ..., "kind": "pdf"}
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PATH_KEYS = (
    'paper_path', 'pdf_path', 'paper_file', 'source_path', 'file_path',
    'paper', 'pdf', 'document', 'material', 'article', 'source', 'input', 'file',
)
SUFFIXES = ('.pdf', '.txt', '.md', '.markdown', '.csv')
EXCLUDE_NAMES = {'case.json', 'task.md', 'resources.yaml', 'config.json', 'environment.yaml'}


def candidate_values(node, depth=0):
    if depth > 4:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            normalized = str(key).casefold().replace('-', '_')
            if normalized in PATH_KEYS or normalized.endswith(('_path', '_file')):
                if isinstance(value, str) and value.strip():
                    yield value.strip()
            yield from candidate_values(value, depth + 1)
    elif isinstance(node, list):
        for value in node[:20]:
            yield from candidate_values(value, depth + 1)


def resolve(value, root: Path):
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / path
    try:
        path = path.resolve()
    except OSError:
        return None
    return path if path.is_file() else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-dir', type=Path, default=Path('/input'))
    parser.add_argument('--case', type=Path)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    root = args.input_dir
    if not root.is_dir():
        sys.exit(f'input directory not found: {root}')

    case_path = args.case or (root / 'case.json')
    seen = []
    if case_path.is_file():
        try:
            case = json.loads(case_path.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            case = None
        for value in candidate_values(case):
            path = resolve(value, root)
            if path and path not in seen:
                seen.append(path)

    def rank(path):
        suffix = path.suffix.casefold()
        return (suffix != '.pdf', suffix not in SUFFIXES, -path.stat().st_size, str(path))

    if seen:
        chosen = sorted(seen, key=rank)[0]
    else:
        files = [p for p in root.rglob('*') if p.is_file()
                 and p.suffix.casefold() in SUFFIXES and not p.name.startswith('.')
                 and p.name.casefold() not in EXCLUDE_NAMES]
        if not files:
            sys.exit(f'no PDF/TXT/MD material found under {root}')
        chosen = sorted(files, key=rank)[0]
    kind = 'pdf' if chosen.suffix.casefold() == '.pdf' else 'text'
    if args.json:
        print(json.dumps({'path': str(chosen), 'kind': kind}, ensure_ascii=False))
    else:
        print(chosen)


if __name__ == '__main__':
    main()