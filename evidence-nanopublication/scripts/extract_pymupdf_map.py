#!/usr/bin/env python3
"""Build a page- and box-located candidate source map with PyMuPDF.

This is an alternative first pass, not proof of visible text, reading order,
OCR completeness, table structure or scientific meaning.
"""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

from build_source_map import CAPTION, _heading, parse_pages
from prepare_notes import candidate_heading


def digest_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.pdf-map-', suffix='.tmp', delete=False) as stream:
            name = stream.name
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def kind(text):
    first = text.splitlines()[0] if text else ''
    caption = CAPTION.match(first)
    if caption:
        label = (caption.group(1) or caption.group(2)).casefold()
        return 'table_caption_candidate' if label.startswith('table') or label == '表' else 'figure_caption_candidate'
    if len(text.splitlines()) == 1 and _heading(first):
        return 'heading_candidate'
    return 'text'


def order_columns(blocks, width, height):
    """Conservatively order likely double-column pages; retain all blocks."""
    middle, tolerance = width / 2, width * .03
    body = [b for b in blocks if .05 * height < b['bbox'][1] < .94 * height
            and .18 * width < b['bbox'][2] - b['bbox'][0] < .49 * width]
    left = [b for b in body if b['bbox'][2] <= middle + tolerance]
    right = [b for b in body if b['bbox'][0] >= middle - tolerance]
    if len(left) < 2 or len(right) < 2:
        return blocks, False
    barriers = [b for b in blocks if b['bbox'][0] < middle < b['bbox'][2]
                and b['bbox'][2] - b['bbox'][0] >= .55 * width
                and b['bbox'][3] - b['bbox'][1] <= .20 * height]
    barriers.sort(key=lambda b: (b['bbox'][1], b['bbox'][0]))
    barrier_ids = {id(b) for b in barriers}
    bands = [[] for _ in range(len(barriers) + 1)]
    for block in blocks:
        if id(block) in barrier_ids:
            continue
        midpoint = (block['bbox'][1] + block['bbox'][3]) / 2
        band = sum((b['bbox'][1] + b['bbox'][3]) / 2 < midpoint for b in barriers)
        bands[band].append(block)
    ordered = []
    for index, band in enumerate(bands):
        band.sort(key=lambda b: (0 if (b['bbox'][0] + b['bbox'][2]) / 2 < middle else 1,
                                 b['bbox'][1], b['bbox'][0]))
        ordered.extend(band)
        if index < len(barriers):
            ordered.append(barriers[index])
    return ordered, True


def group_lines(lines, page_no):
    """Split explicit and short, visually bold leading headings from body text."""
    groups, pending = [], []

    def flush():
        if pending:
            groups.append((pending[:], False))
            pending.clear()

    index = 0
    while index < len(lines):
        line = lines[index]
        proposal = {'text': line['text'], 'type': 'heading_candidate' if _heading(line['text']) else 'text',
                    'locator': {'page': page_no}, 'flags': []}
        if candidate_heading(proposal):
            flush()
            groups.append(([line], True))
            index += 1
            continue
        if line['bold'] and not pending:
            end = index
            while end < len(lines) and lines[end]['bold']:
                end += 1
            heading_text = ' '.join(x['text'] for x in lines[index:end]).strip()
            if (end < len(lines) and 4 <= len(heading_text) <= 180
                    and not CAPTION.match(heading_text) and not re.search(r'[.!?。；;:]$', heading_text)):
                groups.append((lines[index:end], True))
                index = end
                continue
        pending.append(line)
        index += 1
    flush()
    return groups


def mark_repeated_margins(result):
    seen = defaultdict(set)
    heights = {p['page']: p.get('height') for p in result['pages']}
    for block in result['blocks']:
        page = block['locator']['page']
        box = block['locator']['bbox']
        height = heights.get(page)
        if not height or not box or not (box[1] <= height * .09 or box[3] >= height * .91):
            continue
        key = re.sub(r'\s+', ' ', re.sub(r'\d+', '#', block['text'].casefold())).strip()
        if key:
            seen[key].add(page)
    repeated = {key for key, pages in seen.items() if len(pages) >= 2}
    for block in result['blocks']:
        page = block['locator']['page']
        box, height = block['locator']['bbox'], heights.get(page)
        key = re.sub(r'\s+', ' ', re.sub(r'\d+', '#', block['text'].casefold())).strip()
        if height and box and (box[1] <= height * .09 or box[3] >= height * .91) and key in repeated:
            if 'repeated_margin_candidate' not in block['flags']:
                block['flags'].append('repeated_margin_candidate')


def extract(pdf_path, out, selected_pages=None):
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError as exc:
            raise ValueError('PyMuPDF is unavailable; use the pdfplumber fallback or an available platform tool.') from exc
    result = {
        'schema_version': 'evidence-source-map/v1', 'source_type': 'pdf_layout',
        'source_name': pdf_path.name, 'source_sha256': digest_file(pdf_path),
        'engine': 'pymupdf', 'extraction_status': 'in_progress', 'page_count': None,
        'scope': {'selected_pages': selected_pages}, 'pages': [], 'blocks': [],
        'coverage': {'pages_needing_review': [], 'unprocessed_pages': []},
        'warnings': ['Text, heading and reading order are candidates; inspect the actual pages.',
                     'Image-only pages, tables, math and superscripts may require visual inspection or OCR.'],
        'summary': {},
    }
    current_section = None
    top_section = None
    paragraph_no = 0
    inline_heading = re.compile(r'^(Abstract|Summary|Keywords|References|Acknowledgments)\b[:\uff1a]?',
                                re.IGNORECASE)

    def section_label(raw):
        """Short, quotable section label; long heading candidates are not sections."""
        text = re.sub(r'\s+', ' ', (raw or '')).strip().strip(':.,;')
        if not text or len(text) > 90:
            return None
        if len(text) > 60:
            parts = text.split(' ')
            text = ' '.join(parts[:8]).rstrip(',;:-')
        return text or None
    with fitz.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError('PDF is encrypted or requires a password.')
        result['page_count'] = len(doc)
        if selected_pages and selected_pages[-1] > len(doc):
            raise ValueError('Requested page exceeds the PDF page count.')
        targets = selected_pages or list(range(1, len(doc) + 1))
        for page_no in targets:
            try:
                page = doc[page_no - 1]
                try:
                    page_label = (page.get_label() or '').strip() or str(page_no)
                except Exception:
                    page_label = str(page_no)
                flags = getattr(fitz, 'TEXTFLAGS_DICT', 71) & ~getattr(fitz, 'TEXT_PRESERVE_IMAGES', 4)
                page_data = page.get_text('dict', flags=flags, sort=True)
                source_blocks = [b for b in page_data.get('blocks', []) if b.get('type') == 0]
                source_blocks, two_columns = order_columns(source_blocks, page.rect.width, page.rect.height)
                wide_exists = any((b['bbox'][2] - b['bbox'][0]) > page.rect.width * .5 for b in source_blocks)
                page_ids, text_count = [], 0
                for source_block in source_blocks:
                    line_records = []
                    for line in source_block.get('lines', []):
                        spans = line.get('spans', [])
                        text = ''.join(span.get('text', '') for span in spans).strip()
                        if not text:
                            continue
                        super_spans = []
                        for span in spans:
                            if span.get('flags', 0) & getattr(fitz, 'TEXT_FONT_SUPERSCRIPT', 1):
                                super_spans.append({'text': span.get('text', ''),
                                                    'bbox': [round(x, 1) for x in span.get('bbox', [])]})
                        span_chars = sum(len(span.get('text', '').strip()) for span in spans)
                        bold_chars = sum(len(span.get('text', '').strip()) for span in spans
                                         if span.get('flags', 0) & getattr(fitz, 'TEXT_FONT_BOLD', 16))
                        line_records.append({'text': text, 'bbox': line['bbox'], 'small': super_spans,
                                             'bold': bool(span_chars and bold_chars / span_chars >= .8)})
                    for group, heading_candidate in group_lines(line_records, page_no):
                        block_id = f'p{page_no}-b{len(page_ids) + 1:04d}'
                        bbox = [round(min(x['bbox'][0] for x in group), 1), round(min(x['bbox'][1] for x in group), 1),
                                round(max(x['bbox'][2] for x in group), 1), round(max(x['bbox'][3] for x in group), 1)]
                        super_spans = [span for line in group for span in line['small']]
                        block_flags = []
                        if super_spans:
                            block_flags.append('small_glyph_requires_visual_review')
                        if wide_exists and bbox[2] < page.rect.width * .28 and bbox[2] - bbox[0] < page.rect.width * .25:
                            block_flags.append('sidebar_candidate')
                        text = '\n'.join(line['text'] for line in group)
                        block_type = 'heading_candidate' if heading_candidate else kind(text)
                        label = section_label(text) if block_type == 'heading_candidate' else None
                        if label:
                            current_section, paragraph_no = label, 0
                            if not re.match(r'^\d+\.\d', label):
                                top_section = label
                        else:
                            inline = inline_heading.match(text)
                            if inline:
                                current_section = inline.group(1).capitalize()
                                top_section, paragraph_no = current_section, 0
                            if block_type == 'text':
                                paragraph_no += 1
                        page_ids.append(block_id)
                        text_count += len(text)
                        result['blocks'].append({'id': block_id, 'type': block_type, 'text': text,
                                                 'locator': {'page': page_no, 'page_label': page_label,
                                                             'section': current_section,
                                                             'top_section': top_section,
                                                             'paragraph': paragraph_no or None, 'bbox': bbox,
                                                             'line_ids': [f'{block_id}-l{i}' for i in range(1, len(group) + 1)]},
                                                 'flags': block_flags, 'small_glyph_candidates': super_spans,
                                                 'verification': 'unverified'})
                sparse = text_count < 80
                result['pages'].append({'page': page_no, 'width': page.rect.width, 'height': page.rect.height,
                                        'block_ids': page_ids, 'sparse_text': sparse, 'characters': text_count,
                                        'layout': 'two_column_candidate' if two_columns else 'unclassified',
                                        'needs_visual_review': sparse or two_columns, 'error': None})
            except Exception as exc:
                result['pages'].append({'page': page_no, 'block_ids': [], 'sparse_text': True,
                                        'needs_visual_review': True, 'error': str(exc) or type(exc).__name__})
                result['warnings'].append(f'Page {page_no} failed: {str(exc) or type(exc).__name__}')
            result['coverage']['unprocessed_pages'] = [n for n in targets if n not in {p['page'] for p in result['pages']}]
            result['coverage']['pages_needing_review'] = sorted(set(result['coverage']['unprocessed_pages']) |
                {p['page'] for p in result['pages'] if p.get('needs_visual_review')})
            if len(result['pages']) % 5 == 0:
                mark_repeated_margins(result)
                write_atomic(out, result)
        text_pages = [p for p in result['pages'] if p.get('characters', 0) >= 80]
        empty_pages = [p['page'] for p in result['pages'] if p.get('characters', 0) < 40]
        failed_pages = [p['page'] for p in result['pages'] if p.get('error')]
        result['summary'] = {'pages_with_text': len(text_pages), 'pages_without_text': len(empty_pages),
                             'pages_without_text_list': empty_pages, 'failed_pages': failed_pages,
                             'needs_ocr': bool(result['page_count'] and not text_pages)}
        if not text_pages:
            result['extraction_status'] = 'no_text_layer'
            result['warnings'].append('No usable text layer was found; render/OCR the pages or deliver an honest partial result.')
        elif empty_pages or failed_pages:
            result['extraction_status'] = 'partial_text_layer'
            result['warnings'].append('Some pages have no usable text layer; they need visual inspection or OCR.')
        else:
            result['extraction_status'] = 'first_pass_complete'
        mark_repeated_margins(result)
        write_atomic(out, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--pages', help='Optional PDF page indices such as 1-3,5; defaults to all pages.')
    args = parser.parse_args()
    try:
        if args.pdf.resolve() == args.out.resolve():
            raise ValueError('Output must not overwrite the input PDF.')
        result = extract(args.pdf, args.out, parse_pages(args.pages) if args.pages else None)
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'PDF source map failed: {exc}')
    print(f"Source map: {len(result['pages'])} pages, {len(result['blocks'])} candidate blocks; {args.out}")


if __name__ == '__main__':
    main()
