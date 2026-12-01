#!/usr/bin/env python3
"""Check a submission directory against the host's Skill resource limits.

Why this exists
---------------
A bundle can be rejected *before* it runs, and then nothing in the skill matters.
The failure this tool was written for: a `.nq` file shipped as a skill resource was
rejected by a host whose resource type allowlist does not include that extension, and the
whole attempt was discarded without entering the sandbox.

It checks the rules a host states, not the rules it keeps secret:

* at most 50 text files
* each file at most 500 KB
* at most 2 MB in total
* every file decodes as strict UTF-8
* no symbolic links
* no file whose extension is outside the declared allowlist

Usage
-----
    python preflight.py --root /app/submission
    python preflight.py --root . --json out.json --allow .py --allow .jsonl

Exit codes: 0 = pass, 2 = blocking problems, 1 = usage or IO failure.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

MAX_FILES = 50
MAX_FILE_BYTES = 500 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024

# Extensions known to be accepted as Skill text resources. Add more with --allow.
DEFAULT_ALLOWED = {
    '.md', '.markdown', '.txt', '.json', '.jsonl', '.py', '.yaml', '.yml',
    '.csv', '.tsv', '.toml', '.cfg', '.ini', '.sh', '.tex', '.bib', '.html', '.css',
}
# Extensions that have actually caused a rejection, or that are binary formats.
# Extensionless files that hosts do accept; anything else without an extension is flagged.
KNOWN_NAMES = {'LICENSE', 'LICENCE', 'COPYING', 'CHANGELOG', 'NOTICE', 'Makefile', 'Dockerfile'}

KNOWN_RISKY = {
    '.nq': 'N-Quads is plain text but was rejected as an unsupported Skill resource; '
           'ship nanopubs.quads.jsonl instead and convert with quads_to_nq.py',
    '.ttl': 'Turtle is plain text but not in most allowlists',
    '.trig': 'TriG is plain text but not in most allowlists',
    '.rdf': 'RDF/XML extension is usually not allowlisted',
    '.pdf': 'binary; runtime artifacts may be binary, submitted resources may not',
    '.png': 'binary', '.jpg': 'binary', '.zip': 'binary', '.so': 'binary', '.pyc': 'binary',
}


def scan(root, allowed):
    root = Path(root)
    problems, warnings, files, total = [], [], [], 0
    if not root.exists():
        return None, [{'code': 'root_missing', 'detail': f'{root} does not exist'}], [], 0
    for path in sorted(root.rglob('*')):
        if path.is_dir():
            if path.is_symlink():
                problems.append({'code': 'symlink_dir', 'path': str(path.relative_to(root))})
            continue
        rel = str(path.relative_to(root)).replace(os.sep, '/')
        if path.is_symlink():
            problems.append({'code': 'symlink', 'path': rel,
                             'detail': 'symlinks are not accepted'})
            continue
        size = path.stat().st_size
        total += size
        suffix = path.suffix.lower()
        record = {'path': rel, 'bytes': size, 'ext': suffix}
        files.append(record)
        if size > MAX_FILE_BYTES:
            problems.append({'code': 'file_too_large', 'path': rel,
                             'detail': f'{size} B > {MAX_FILE_BYTES} B'})
        if suffix in KNOWN_RISKY:
            problems.append({'code': 'risky_extension', 'path': rel,
                             'detail': KNOWN_RISKY[suffix]})
        elif path.name in KNOWN_NAMES:
            pass
        elif suffix not in allowed:
            warnings.append({'code': 'unlisted_extension', 'path': rel,
                             'detail': f'{suffix or "(none)"} is not in the allowlist; confirm the host accepts it'})
        try:
            raw = path.read_bytes()
            text = raw.decode('utf-8')
            if text.startswith('\ufeff'):
                warnings.append({'code': 'bom', 'path': rel,
                                 'detail': 'starts with a byte-order mark; harmless but avoid it'})
            if '\x00' in text:
                problems.append({'code': 'nul_byte', 'path': rel,
                                 'detail': 'contains NUL; treated as binary by most readers'})
        except UnicodeDecodeError as exc:
            problems.append({'code': 'not_utf8', 'path': rel, 'detail': str(exc)})
        except OSError as exc:
            problems.append({'code': 'unreadable', 'path': rel, 'detail': str(exc)})
    if len(files) > MAX_FILES:
        problems.append({'code': 'too_many_files',
                         'detail': f'{len(files)} files > {MAX_FILES}'})
    if total > MAX_TOTAL_BYTES:
        problems.append({'code': 'total_too_large',
                         'detail': f'{total} B > {MAX_TOTAL_BYTES} B'})
    summary = {'root': str(root), 'files': len(files), 'total_bytes': total,
               'file_limit': MAX_FILES, 'per_file_limit': MAX_FILE_BYTES,
               'total_limit': MAX_TOTAL_BYTES,
               'largest': sorted(files, key=lambda f: -f['bytes'])[:5],
               'problems': problems, 'warnings': warnings,
               'status': 'pass' if not problems else 'blocked'}
    return summary, problems, files, total


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, required=True,
                        help='Directory that will be shipped as the Skill (e.g. the submission dir).')
    parser.add_argument('--allow', action='append', default=[],
                        help='Extra allowed extension, e.g. --allow .jsonl')
    parser.add_argument('--json', type=Path, help='Write the full report here.')
    parser.add_argument('--quiet', action='store_true')
    args = parser.parse_args()

    allowed = set(DEFAULT_ALLOWED)
    for extra in args.allow:
        allowed.add(extra if extra.startswith('.') else '.' + extra)
    try:
        summary, problems, files, total = scan(args.root, allowed)
    except OSError as exc:
        sys.exit(f'preflight failed to read {args.root}: {exc}')
    if summary is None:
        sys.exit(f'preflight: {args.root} does not exist')

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n',
                             encoding='utf-8')
    if not args.quiet:
        print(f"preflight: {summary['files']} file(s), {total} B "
              f"(limits {MAX_FILES} / {MAX_FILE_BYTES} B / {MAX_TOTAL_BYTES} B)")
        for problem in problems:
            where = f" [{problem['path']}]" if problem.get('path') else ''
            print(f"  BLOCKED {problem['code']}{where}: {problem.get('detail', '')}")
        for warning in summary['warnings']:
            where = f" [{warning['path']}]" if warning.get('path') else ''
            print(f"  warn    {warning['code']}{where}: {warning.get('detail', '')}")
        print(f"  status: {summary['status'].upper()}")
    return 0 if not problems else 2


if __name__ == '__main__':
    sys.exit(main())
