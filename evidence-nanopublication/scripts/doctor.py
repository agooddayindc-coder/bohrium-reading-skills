#!/usr/bin/env python3
"""Check the environment and the inputs before spending a single model request.

A run has a fixed budget: 64 requests, 900 seconds. Discovering at request 30 that the
PDF is encrypted, or that the output directory is read-only, is an expensive way to learn
it. This script answers the questions that do not need a model:

* is the Python new enough, and is a layout engine available?
* can the input be read at all (exists, non-empty, `%PDF` header, not encrypted)?
* does the paper have a text layer, or does it need OCR?
* is `case.json` parseable, does it carry a case id, does it declare an output contract?
* can the output directory be written?

    python doctor.py --input-dir /input --out /app/output
    python doctor.py --input /input/paper.pdf --json /app/work/doctor.json

Exit codes: 0 = ready, 2 = blocking problem found, 1 = usage error.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

CHECKS = []


def record(name, status, detail, fix=''):
    CHECKS.append({'check': name, 'status': status, 'detail': detail, 'fix': fix})


def check_python():
    major, minor = sys.version_info[:2]
    if (major, minor) >= (3, 10):
        record('python', 'ok', f'{major}.{minor}')
    else:
        record('python', 'blocked', f'{major}.{minor} < 3.10',
               'the scripts use match-free syntax but rely on 3.10 typing behaviour; upgrade or use 3.10+')


def check_engine():
    try:
        import pymupdf
        record('pdf_engine', 'ok', f'pymupdf {getattr(pymupdf, "__version__", "unknown")}')
        return pymupdf
    except ImportError:
        pass
    try:
        import fitz
        record('pdf_engine', 'ok', f'fitz {getattr(fitz, "__doc__", "")[:40]}')
        return fitz
    except ImportError:
        record('pdf_engine', 'degraded',
               'no pymupdf/fitz',
               'extract_pdf.py falls back to pdfplumber or plain text with reduced layout fidelity; '
               'scanned PDFs then need build_ocr_map.py')
        return None


def find_input(input_dir):
    directory = Path(input_dir)
    if not directory.is_dir():
        record('input_dir', 'blocked', f'{directory} is not a directory', 'pass the directory that holds case.json')
        return None
    candidates = [p for p in sorted(directory.iterdir())
                  if p.is_file() and p.suffix.lower() in ('.pdf', '.txt', '.md', '.markdown')]
    if not candidates:
        record('input_file', 'blocked', 'no .pdf/.txt/.md in the input directory',
               'the evaluator supplies the material; check the mount')
        return None
    chosen = candidates[0]
    record('input_file', 'ok' if len(candidates) == 1 else 'note',
           f'{chosen.name}' + ('' if len(candidates) == 1 else f' (also: '
                               + ', '.join(p.name for p in candidates[1:]) + ')'))
    return chosen


def check_file(path, engine):
    path = Path(path)
    if not path.is_file():
        record('file_readable', 'blocked', f'{path} does not exist', 'check the path')
        return None
    try:
        size = path.stat().st_size
    except OSError as exc:
        record('file_readable', 'blocked', str(exc), 'check permissions')
        return None
    if size == 0:
        record('file_readable', 'blocked', '0 bytes', 'an empty file is not an empty paper; re-fetch it')
        return None
    record('file_readable', 'ok', f'{size} B')
    if path.suffix.lower() != '.pdf':
        record('text_layer', 'ok', 'text/markdown input; no PDF layout step needed')
        return None
    try:
        head = path.read_bytes()[:5]
    except OSError as exc:
        record('file_readable', 'blocked', str(exc), 'check permissions')
        return None
    if not head.startswith(b'%PDF'):
        record('pdf_header', 'blocked', f'starts with {head!r}', 'not a PDF; check the file type')
        return None
    record('pdf_header', 'ok', 'valid %PDF header')
    if engine is None:
        record('text_layer', 'unknown', 'no PDF engine available to inspect pages',
               'install pymupdf, or treat the case as OCR-only')
        return None
    try:
        with engine.open(str(path)) as doc:
            if doc.needs_pass:
                record('encrypted', 'blocked', 'PDF requires a password',
                       'ask for an unlocked copy; do not guess content')
                return None
            pages = len(doc)
            text_pages = 0
            for page in doc:
                if len(page.get_text('text').strip()) >= 40:
                    text_pages += 1
    except Exception as exc:  # corrupt or unsupported file
        record('pdf_open', 'blocked', f'{type(exc).__name__}: {exc}',
               'the file may be truncated or corrupt; re-fetch it')
        return None
    if pages == 0:
        record('text_layer', 'blocked', '0 pages', 'corrupt PDF')
    elif text_pages == 0:
        record('text_layer', 'ocr_needed', f'0/{pages} pages carry text',
               'run build_ocr_map.py on transcribed/OCR page text and map it as source_type=ocr_text')
    elif text_pages < pages:
        record('text_layer', 'partial', f'{text_pages}/{pages} pages carry text',
               'process the text pages, OCR the gap, and say so in limitations')
    else:
        record('text_layer', 'ok', f'{text_pages}/{pages} pages carry text')
    return {'pages': pages, 'text_pages': text_pages}


def check_case(input_dir, explicit=None):
    path = Path(explicit) if explicit else Path(input_dir) / 'case.json'
    if not path.is_file():
        record('case_json', 'note', f'{path} not found',
               'follow task.md and the canonical schema; keep case_id and status')
        return None
    try:
        case = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, json.JSONDecodeError) as exc:
        record('case_json', 'blocked', f'cannot parse: {exc}', 'the contract cannot be honoured without it')
        return None
    case_id = next((case.get(k) for k in ('case_id', 'caseId', 'id', 'task_id', 'slug')
                    if isinstance(case.get(k), str) and case.get(k).strip()), None)
    record('case_json', 'ok' if case_id else 'blocked', f'case_id={case_id!r}',
           '' if case_id else 'pass --case-id from task.md; never invent one')
    contract = case.get('output_contract') or case.get('outputContract') or case.get('contract')
    if contract:
        record('output_contract', 'ok', 'declared; result.json must satisfy it')
    else:
        record('output_contract', 'note', 'none declared',
               'use the canonical schema in references/output-contract.md')
    return case


def check_output(out_dir):
    out = Path(out_dir)
    try:
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=str(out), delete=True) as handle:
            handle.write(b'ok')
    except OSError as exc:
        record('output_writable', 'blocked', str(exc), 'choose a writable output directory')
        return
    record('output_writable', 'ok', str(out))
    existing = [p.name for p in out.iterdir()]
    if existing:
        record('output_state', 'note', f'{len(existing)} existing item(s): '
               + ', '.join(existing[:6]),
               'finish overwrites its own files; other files are left alone')


def check_disk():
    free = shutil.disk_usage(Path.cwd()).free
    record('disk_free', 'ok' if free > 50 * 1024 * 1024 else 'note',
           f'{free / 1024 / 1024:.0f} MB free', '' if free > 50 * 1024 * 1024 else 'low disk space for maps and drafts')


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--input-dir', type=Path, help='Directory holding case.json and the material.')
    parser.add_argument('--input', type=Path, help='Explicit material path.')
    parser.add_argument('--case', type=Path, help='Explicit case.json path.')
    parser.add_argument('--out', type=Path, help='Output directory to test.')
    parser.add_argument('--json', type=Path, help='Write the report here.')
    args = parser.parse_args()

    check_python()
    record('cwd', 'ok', os.getcwd())
    engine = check_engine()
    path = args.input or (find_input(args.input_dir) if args.input_dir else None)
    if path is None and not args.input_dir:
        record('input_file', 'note', 'no input given', 'pass --input-dir /input or --input <file>')
    if path is not None:
        check_file(path, engine)
    if args.input_dir or args.case:
        check_case(args.input_dir, args.case)
    if args.out:
        check_output(args.out)
    check_disk()

    blocking = [item for item in CHECKS if item['status'] == 'blocked']
    width = max(len(item['check']) for item in CHECKS)
    for item in CHECKS:
        print(f"  {item['status']:8} {item['check'].ljust(width)}  {item['detail']}")
        if item['fix']:
            print(f"  {'':8} {' '.ljust(width)}  -> {item['fix']}")
    print(f"\ndoctor: {len(blocking)} blocking, "
          f"{sum(1 for c in CHECKS if c['status'] in ('note', 'degraded', 'partial'))} to note")

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({'checks': CHECKS}, ensure_ascii=False, indent=2) + '\n',
                             encoding='utf-8')
    return 0 if not blocking else 2


if __name__ == '__main__':
    sys.exit(main())
