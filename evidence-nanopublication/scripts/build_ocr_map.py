#!/usr/bin/env python3
"""Build a page-located source map from an externally produced OCR/reader text.

Use only when the PDF has no usable text layer and a platform OCR/render tool or a
human transcription produced page text. The OCR text is the quoted source; OCR
errors remain possible and must be recorded. This script does not run OCR.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_source_map import _heading

PAGE_MARK = re.compile(r'^\s*(?:---+\s*)?(?:page|p\.?)\s*(\d+)\s*(?:---+)?\s*$', re.IGNORECASE)


def split_pages(text):
    pages, current, number = [], [], 1
    for line in text.splitlines():
        match = PAGE_MARK.match(line)
        if match:
            if current:
                pages.append((number, '\n'.join(current)))
                current = []
            number = int(match.group(1))
            continue
        current.append(line)
    if current:
        pages.append((number, '\n'.join(current)))
    return pages


def pages_from_dir(directory):
    files = sorted(directory.glob('*.txt'), key=lambda p: [int(x) if x.isdigit() else x
                                                          for x in re.split(r'(\d+)', p.name)])
    pages = []
    for index, path in enumerate(files, 1):
        numbers = re.findall(r'\d+', path.stem)
        page = int(numbers[-1]) if numbers else index
        pages.append((page, path.read_text(encoding='utf-8-sig', errors='replace')))
    return pages


def pages_from_json(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if isinstance(data, dict):
        data = data.get('pages')
    if not isinstance(data, list):
        raise ValueError('OCR JSON must be a pages array or {"pages": [...]}.')
    pages = []
    for index, item in enumerate(data, 1):
        if isinstance(item, str):
            pages.append((index, item))
        elif isinstance(item, dict) and isinstance(item.get('text'), str):
            pages.append((int(item.get('page', index)), item['text']))
        else:
            raise ValueError('Each OCR page needs text and an optional page number.')
    return pages


def build(pages, source_name, pdf_sha256=None):
    blocks, page_items, current_section, paragraph = [], [], None, 0
    for page_no, text in pages:
        ids, offset = [], 0
        start = None
        lines = text.splitlines(keepends=True)
        segments = []
        buffer_start = None
        position = 0
        for line in lines:
            content = line.rstrip('\r\n')
            if not content.strip():
                if buffer_start is not None:
                    segments.append((buffer_start, position))
                    buffer_start = None
            elif _heading(content):
                if buffer_start is not None:
                    segments.append((buffer_start, position))
                    buffer_start = None
                segments.append((position, position + len(content)))
            else:
                if buffer_start is None:
                    buffer_start = position
            position += len(line)
        if buffer_start is not None:
            segments.append((buffer_start, position))
        for seg_start, seg_end in segments:
            raw = text[seg_start:seg_end]
            if not raw.strip():
                continue
            paragraph += 1
            block_id = f'p{page_no}-b{len(ids) + 1:04d}'
            kind = 'heading_candidate' if len(raw.splitlines()) == 1 and _heading(raw.strip()) else 'text'
            if kind == 'heading_candidate' and len(raw.strip()) <= 140:
                current_section = raw.strip()
            ids.append(block_id)
            blocks.append({'id': block_id, 'type': kind, 'text': raw.strip('\n'),
                           'locator': {'page': page_no, 'section': current_section,
                                       'paragraph': paragraph, 'char_start': seg_start,
                                       'char_end': seg_end, 'ocr': True},
                           'flags': ['ocr_text'], 'verification': 'unverified'})
        page_items.append({'page': page_no, 'block_ids': ids, 'sparse_text': not ids,
                           'characters': len(text), 'needs_visual_review': True, 'error': None})
    canonical = json.dumps([[n, t] for n, t in pages], ensure_ascii=False, sort_keys=True)
    return {'schema_version': 'evidence-source-map/v1', 'source_type': 'ocr_text',
            'source_name': source_name, 'source_sha256': hashlib.sha256(canonical.encode('utf-8')).hexdigest(),
            'input_pdf_sha256': pdf_sha256, 'engine': 'external-ocr-or-transcription',
            'extraction_status': 'ocr_text', 'page_count': len(pages),
            'scope': {'selected_pages': None}, 'pages': page_items, 'blocks': blocks,
            'summary': {'pages_with_text': sum(1 for p in page_items if p['block_ids']),
                        'pages_without_text': sum(1 for p in page_items if not p['block_ids']),
                        'needs_ocr': False, 'ocr': True},
            'coverage': {'pages_needing_review': [p['page'] for p in page_items],
                         'unprocessed_pages': []},
            'warnings': ['Text comes from OCR or transcription; character errors, merged columns and lost '
                         'superscripts are possible and need spot checks against the rendered page.',
                         'Quotes are exact for this OCR text, not proof of the underlying PDF glyphs.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--pages-dir', type=Path)
    source.add_argument('--json', type=Path)
    source.add_argument('--text', type=Path)
    parser.add_argument('--pdf', type=Path, help='Original PDF, for an honest provenance hash only.')
    parser.add_argument('--name', help='Source name recorded in the map.')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.pages_dir:
            pages = pages_from_dir(args.pages_dir)
        elif args.json:
            pages = pages_from_json(args.json)
        else:
            pages = split_pages(args.text.read_text(encoding='utf-8-sig', errors='replace'))
        if not pages:
            raise ValueError('No OCR page text was found.')
        duplicate = {n for n in [p[0] for p in pages] if [p[0] for p in pages].count(n) > 1}
        if duplicate:
            raise ValueError(f'Duplicate page numbers: {sorted(duplicate)}')
        pdf_sha = hashlib.sha256(args.pdf.read_bytes()).hexdigest() if args.pdf and args.pdf.exists() else None
        name = args.name or (args.pdf.name if args.pdf else 'ocr-text')
        result = build(pages, name, pdf_sha)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        print(f'OCR source map: {len(pages)} page(s), {len(result["blocks"])} block(s); {args.out}')
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'OCR map failed: {exc}')


if __name__ == '__main__':
    main()