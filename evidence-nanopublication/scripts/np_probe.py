#!/usr/bin/env python3
"""Intake probe for one case: inspect the actual files before extracting claims.

Reports what is really in the PDF/text (text layer, gaps, images, page labels),
locates the case output contract, and writes concrete next actions. It does not
extract claims and does not assume the material matches its filename or label.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import np_common as C


def pdf_probe(path):
    info = {'kind': 'pdf', 'path': str(path.resolve()), 'name': path.name,
            'bytes': path.stat().st_size, 'sha256': C.sha_file(path),
            'engine': None, 'page_count': None, 'encrypted': False, 'text_pages': 0,
            'empty_pages': 0, 'pages': [], 'page_labels': [], 'metadata': {},
            'fonts': [], 'warnings': [], 'recommended_actions': []}
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz = None
    if fitz is not None:
        info['engine'] = 'pymupdf'
        with fitz.open(path) as doc:
            if doc.needs_pass:
                info['encrypted'] = True
                info['recommended_actions'].append(
                    'PDF requires a password; record an honest partial result and request the readable copy.')
                return info
            info['page_count'] = doc.page_count
            info['metadata'] = {k: v for k, v in (doc.metadata or {}).items() if v}
            for index in range(min(doc.page_count, 400)):
                page = doc[index]
                text = page.get_text('text') or ''
                chars = len(re.sub(r'\s+', '', text))
                images = len(page.get_images(full=True))
                label = None
                try:
                    label = page.get_label()
                except Exception:
                    label = None
                fonts = []
                try:
                    fonts = sorted({f[3] for f in page.get_fonts() if f and len(f) > 3})
                except Exception:
                    fonts = []
                info['fonts'] = sorted(set(info['fonts']) | set(fonts))
                entry = {'page': index + 1, 'page_label': label, 'chars': chars,
                         'images': images, 'text': chars > 0,
                         'rotated': bool(page.rotation), 'fonts': fonts[:6]}
                info['pages'].append(entry)
                if chars > 0:
                    info['text_pages'] += 1
                else:
                    info['empty_pages'] += 1
                if label:
                    info['page_labels'].append([index + 1, label])
            for entry in info['pages']:
                if entry['chars'] < 40 and entry['images'] > 0:
                    entry['needs_ocr'] = True
            if info['text_pages'] == 0:
                info['warnings'].append('No text layer was found on any page.')
                info['recommended_actions'].append(
                    'Use an available OCR tool/renderer, or deliver a partial result with the unreadable pages listed.')
            elif info['empty_pages']:
                info['warnings'].append(f'{info["empty_pages"]} page(s) have no extractable text.')
                info['recommended_actions'].append(
                    'Render and inspect the empty/image-only pages; use OCR if available, otherwise scope them out.')
            if any(entry.get('rotated') for entry in info['pages']):
                info['warnings'].append('Rotated pages present; reading order needs visual review.')
        return info
    try:
        import pdfplumber
    except ImportError:
        info['warnings'].append('Neither PyMuPDF nor pdfplumber is importable.')
        info['recommended_actions'].append('Report the missing reader rather than installing silently.')
        return info
    info['engine'] = 'pdfplumber'
    with pdfplumber.open(path) as pdf:
        info['page_count'] = len(pdf.pages)
        for index, page in enumerate(pdf.pages[:400], 1):
            text = page.extract_text() or ''
            chars = len(re.sub(r'\s+', '', text))
            entry = {'page': index, 'chars': chars, 'images': len(page.images), 'text': chars > 0}
            info['pages'].append(entry)
            if chars:
                info['text_pages'] += 1
            else:
                info['empty_pages'] += 1
    if info['text_pages'] == 0:
        info['warnings'].append('No text layer was found on any page.')
        info['recommended_actions'].append('Use OCR or deliver a scoped partial result.')
    return info


def text_probe(path):
    raw = path.read_text(encoding='utf-8-sig', errors='replace')
    lines = raw.splitlines()
    headings = [line.strip() for line in lines
                if line.strip() and len(line.strip()) < 90
                and re.match(r'^(?:\d+(?:\.\d+)*\s*)?(abstract|introduction|methods?|results?|discussion|'
                             r'conclusions?|references|摘要|引言|方法|结果|讨论|结论|参考文献)\b',
                             line.strip(), re.IGNORECASE)]
    return {'kind': 'text', 'path': str(path.resolve()), 'name': path.name,
            'bytes': path.stat().st_size, 'sha256': C.sha_file(path),
            'characters': len(raw), 'lines': len(lines), 'headings': headings[:20],
            'warnings': [] if len(raw) > 500 else ['The text is very short; verify that the full material was supplied.'],
            'recommended_actions': []}


def contract_summary(case):
    contract, where = None, None
    if isinstance(case, dict):
        for key in ('output_contract', 'output_schema', 'result_schema', 'required_outputs',
                    'deliverable_contract', 'submission_contract'):
            if key in case:
                contract, where = case[key], key
                break
    if contract is None:
        return {'found': False, 'where': None,
                'note': 'No output_contract key in case.json; follow the canonical result schema and task.md.'}
    required = []
    if isinstance(contract, dict):
        if 'required' in contract and isinstance(contract['required'], list):
            required = contract['required']
        elif 'properties' in contract:
            required = list(contract['properties'])
        else:
            required = [k for k, v in contract.items() if not (isinstance(v, dict) and v.get('required') is False)]
    elif isinstance(contract, list):
        required = [item for item in contract if isinstance(item, str)]
    return {'found': True, 'where': where, 'required_top_level': required,
            'preview': json.dumps(contract, ensure_ascii=False)[:1200]}


def task_summary(task_path):
    if not task_path.exists():
        return None
    text = task_path.read_text(encoding='utf-8-sig', errors='replace')
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {'characters': len(text), 'first_lines': lines[:12],
            'mentions': [w for w in ('page', 'page number', 'claim', 'evidence', 'json', 'table', 'figure',
                                     'DOI', 'counter', 'output_contract', '页', '断言', '证据', '图', '表')
                         if w.casefold() in text.casefold()]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, help='Actual paper/material file (PDF, TXT or MD).')
    parser.add_argument('--case', type=Path, help='Optional /input/case.json.')
    parser.add_argument('--task', type=Path, help='Optional /input/task.md.')
    parser.add_argument('--resources', type=Path, help='Optional environment/resources.yaml.')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        report = {'case_id': None, 'material': None, 'contract': None, 'task': None,
                  'declared_resources': None, 'warnings': [], 'recommended_actions': []}
        case = C.read_json(args.case) if args.case and args.case.exists() else None
        if case:
            report['case_id'] = C.case_id_of(case)
            report['contract'] = contract_summary(case)
        if args.task:
            report['task'] = task_summary(args.task)
            if report['case_id'] is None:
                match = re.search(r'case[_ ]?id\s*[:=]\s*([A-Za-z0-9][\w.-]{2,})',
                                  args.task.read_text(encoding='utf-8-sig', errors='replace'), re.IGNORECASE)
                if match:
                    report['case_id'] = match.group(1)
        if args.resources and args.resources.exists():
            raw = args.resources.read_text(encoding='utf-8-sig', errors='replace')
            report['declared_resources'] = {'path': str(args.resources), 'characters': len(raw),
                                            'lines': raw.splitlines()[:40]}
        if args.input and args.input.exists():
            suffix = args.input.suffix.casefold()
            report['material'] = pdf_probe(args.input) if suffix == '.pdf' else text_probe(args.input)
            report['warnings'] += report['material'].get('warnings', [])
            report['recommended_actions'] += report['material'].get('recommended_actions', [])
        elif args.input:
            report['warnings'].append(f'Input does not exist: {args.input}')
        if report['case_id'] is None:
            report['warnings'].append('case_id not found in case.json; do not invent one.')
        contract = report['contract'] or {}
        if contract.get('found'):
            report['recommended_actions'].append(
                'Map every required output field before writing: ' + ', '.join(contract.get('required_top_level') or [])[:400])
        else:
            report['recommended_actions'].append(
                'No machine-readable contract found; follow task.md and the canonical result schema, and keep case_id and status.')
        C.write_json(args.out, report)
        material = report['material'] or {}
        print(f"Probe: {material.get('kind', 'no material')} "
              f"{material.get('page_count', material.get('characters', ''))} "
              f"({material.get('text_pages', '')} text page(s)); contract="
              f"{'found at ' + str(contract.get('where')) if contract.get('found') else 'none'}; {args.out}")
        return 0
    except (ValueError, OSError, UnicodeError, TypeError) as exc:
        sys.exit(f'Probe failed: {exc}')


if __name__ == '__main__':
    main()