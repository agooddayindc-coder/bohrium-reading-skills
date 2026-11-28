#!/usr/bin/env python3
"""Cross-check candidate PDF blocks against PyMuPDF text in their page boxes.

This is a secondary text-extraction signal, not a visual or semantic proof.
Requires PyMuPDF. Blocks remain in the source map even if no match is found.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import unicodedata


def digest_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def compact(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text).casefold() if ch.isalnum())


def check(pdf_path, source_map, source_map_hash):
    try:
        import pymupdf as fitz
    except ImportError as exc:
        try:
            import fitz
        except ImportError:
            raise ValueError('PyMuPDF is unavailable; inspect candidate blocks with another PDF viewer.') from exc
    if not isinstance(source_map, dict) or not isinstance(source_map.get('blocks'), list):
        raise ValueError('Source map must contain a blocks array.')
    pdf_hash = digest_file(pdf_path)
    expected = source_map.get('source_sha256')
    if expected and expected != pdf_hash:
        raise ValueError('The PDF does not match the source map SHA-256.')
    statuses = []
    with fitz.open(pdf_path) as doc:
        for block in source_map['blocks']:
            locator = block.get('locator', {})
            page_no, box = locator.get('page'), locator.get('bbox')
            item = {'block_id': block.get('id'), 'page': page_no, 'status': 'uncheckable',
                    'lines_checked': 0, 'lines_seen_in_box': 0}
            if not isinstance(page_no, int) or not 1 <= page_no <= len(doc) or not isinstance(box, list) or len(box) != 4:
                statuses.append(item)
                continue
            page = doc[page_no - 1]
            rect = fitz.Rect(box[0] - 2, box[1] - 2, box[2] + 2, box[3] + 2) & page.rect
            if rect.is_empty or rect.is_infinite:
                item['status'] = 'outside_page'
                statuses.append(item)
                continue
            try:
                visible_text = compact(page.get_text('text', clip=rect))
            except Exception as exc:
                item['status'] = 'error'
                item['reason'] = str(exc) or type(exc).__name__
                statuses.append(item)
                continue
            lines = [compact(line) for line in str(block.get('text', '')).splitlines()]
            lines = [line for line in lines if len(line) >= 4]
            item['lines_checked'] = len(lines)
            item['lines_seen_in_box'] = sum(line in visible_text for line in lines)
            if lines:
                item['status'] = ('seen' if item['lines_seen_in_box'] == len(lines) else
                                  'not_seen' if item['lines_seen_in_box'] == 0 else 'partial')
            statuses.append(item)
    return {'schema_version': 'pdf-text-crosscheck/v1', 'source_map_sha256': source_map_hash,
            'source_sha256': pdf_hash, 'method': 'pymupdf-text-in-page-box', 'blocks': statuses,
            'limitations': ['Matching extracted text does not establish actual rendered visibility or scientific meaning.',
                            'Font encoding, clipping, OCR, word order, line wrapping and normalization can cause false matches or misses.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('source_map', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.resolve() in (args.pdf.resolve(), args.source_map.resolve()):
            raise ValueError('Output must not overwrite either input.')
        raw = args.source_map.read_bytes()
        result = check(args.pdf, json.loads(raw.decode('utf-8')), hashlib.sha256(raw).hexdigest())
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'PDF text cross-check failed: {exc}')
    counts = {}
    for item in result['blocks']:
        counts[item['status']] = counts.get(item['status'], 0) + 1
    print(f"PDF text cross-check: {counts}; {args.out}")


if __name__ == '__main__':
    main()
