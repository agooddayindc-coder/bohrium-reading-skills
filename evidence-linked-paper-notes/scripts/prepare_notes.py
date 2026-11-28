#!/usr/bin/env python3
"""Create an editable, source-aligned outline for a paper-reading agent.

The outline uses candidate headings from an extracted source map; it does not
summarize the paper or certify that extraction and heading recognition are correct.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata


FIELDS = ('research_question', 'data', 'methods', 'findings', 'conclusion', 'limitations')
INLINE_HEADING = re.compile(r'^\s*(abstract|simple summary|keywords|摘要|关键词)\s*[:：]', re.IGNORECASE)
AFFILIATION = re.compile(r'\b(university|college|institute|hospital|department|school|center for)\b', re.IGNORECASE)


def candidate_heading(block):
    text = block['text'].strip()
    if any(flag in block.get('flags', []) for flag in ('repeated_margin_candidate', 'overlaps_table_candidate')):
        return None
    if 'sidebar_candidate' in block.get('flags', []) and text.casefold().strip(' :：.') not in {
            'abstract', 'introduction', 'methods', 'results', 'discussion', 'conclusion', 'conclusions',
            'references', '摘要', '引言', '结论', '参考文献'}:
        return None
    inline = INLINE_HEADING.match(text)
    if inline:
        return {'heading': inline.group(1), 'heading_quote': inline.group().strip()}
    if block.get('type') != 'heading_candidate' or re.match(r'^(?:19|20)\d{2}\b', text):
        return None
    if re.match(r'^\s*\d+(?:\.\d+)?\s*[×x]\s*10', text, re.IGNORECASE):
        return None
    number = re.match(r'^\s*\d+(?:\.\d+)*\.?\s+(.+)$', text)
    if number:
        body = number.group(1)
        if sum(ch.isalpha() for ch in body) < 3 or len(re.findall(r'\d+(?:\.\d+)?', body)) >= 3:
            return None
        if (block.get('locator', {}).get('page') == 1 and re.match(r'^\s*\d+\s+', text)
                and AFFILIATION.search(text)):
            return None
    return {'heading': text, 'heading_quote': None}


def prepare(source_map, source_map_hash, visibility=None):
    if not isinstance(source_map, dict) or not isinstance(source_map.get('blocks'), list):
        raise ValueError('Source map must contain a blocks array.')
    blocks = source_map['blocks']
    seen = set()
    for block in blocks:
        if not isinstance(block, dict) or not isinstance(block.get('id'), str) or not block['id'].strip():
            raise ValueError('Every source block must have a nonempty ID.')
        if block['id'] in seen:
            raise ValueError(f"Duplicate source block ID: {block['id']}")
        if not isinstance(block.get('text'), str) or not block['text'].strip():
            raise ValueError(f"Source block {block['id']} has no text.")
        seen.add(block['id'])
    visibility_by_id = {}
    if visibility is not None:
        if not isinstance(visibility, dict) or visibility.get('source_map_sha256') != source_map_hash:
            raise ValueError('Visibility report does not match the source map.')
        if (source_map.get('source_sha256') and visibility.get('source_sha256')
                and source_map['source_sha256'] != visibility['source_sha256']):
            raise ValueError('Visibility report does not match the source PDF.')
        if not isinstance(visibility.get('blocks'), list):
            raise ValueError('Visibility report must contain a blocks array.')
        visibility_by_id = {item.get('block_id'): item.get('status') for item in visibility['blocks'] if isinstance(item, dict)}
    sections, warnings, seen_headings = [], [], set()
    current = None
    for block in blocks:
        candidate = candidate_heading(block)
        status = visibility_by_id.get(block['id'])
        reference_item = False
        if (candidate and current and (current.get('heading') or '').casefold().strip(' .:：') in ('references', '参考文献')
                and re.match(r'^\s*\d+[.)]\s+', candidate['heading'])
                and not re.search(r'\bappendix\b|附录', candidate['heading'], re.IGNORECASE)):
            warnings.append({'type': 'numbered_candidate_inside_references', 'block_id': block['id']})
            candidate = None
            reference_item = True
        if candidate and status in ('not_seen', 'outside_page'):
            warnings.append({'type': 'heading_not_seen_in_secondary_extraction', 'block_id': block['id']})
            candidate = None
        if candidate:
            key = unicodedata.normalize('NFKC', candidate['heading']).casefold().strip()
            if key in seen_headings:
                warnings.append({'type': 'duplicate_heading_candidate', 'block_id': block['id']})
                candidate = None
            else:
                seen_headings.add(key)
        if candidate:
            current = {'id': 'sec-' + block['id'], 'heading': candidate['heading'],
                       'heading_quote': candidate['heading_quote'], 'heading_block_id': block['id'],
                       'block_ids': [], 'status': 'unreviewed'}
            sections.append(current)
        elif (block.get('type') == 'heading_candidate' and not reference_item
              and status not in ('not_seen', 'outside_page')):
            warnings.append({'type': 'heading_candidate_needs_review', 'block_id': block['id']})
        if current is None:
            current = {'id': 'unsectioned', 'heading': None, 'heading_block_id': None,
                       'block_ids': [], 'status': 'unreviewed'}
            sections.append(current)
        current['block_ids'].append(block['id'])
    return {
        'schema_version': 'evidence-notes/v1',
        'source_map_sha256': source_map_hash,
        'paper': {'source_name': source_map.get('source_name'),
                  'source_sha256': source_map.get('source_sha256'), 'title': None, 'doi': None},
        'scope': {'source_type': source_map.get('source_type'), 'selection': source_map.get('scope'),
                  'page_count': source_map.get('page_count'),
                  'pages_needing_review': source_map.get('coverage', {}).get('pages_needing_review', []),
                  'extraction_status': source_map.get('extraction_status')},
        'sections': sections, 'outline_warnings': warnings,
        'fields': {name: {'status': 'pending', 'note_ids': [], 'reason': ''} for name in FIELDS},
        'notes': [], 'uncertainties': [],
    }


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.paper-notes-', suffix='.tmp', delete=False) as stream:
            name = stream.name
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.write('\n')
        os.replace(name, path)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_map', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--visibility', type=Path, help='Optional matching secondary PDF text cross-check.')
    parser.add_argument('--resume', action='store_true', help='Keep existing work if the source map is unchanged.')
    args = parser.parse_args()
    try:
        if args.source_map.resolve() == args.out.resolve() or (args.visibility and args.visibility.resolve() == args.out.resolve()):
            raise ValueError('Output must not overwrite an input.')
        raw = args.source_map.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        source_map = json.loads(raw.decode('utf-8'))
        if args.out.exists():
            if not args.resume:
                raise ValueError('Output already exists; use --resume to retain existing work.')
            existing = json.loads(args.out.read_text(encoding='utf-8'))
            if not isinstance(existing, dict) or existing.get('source_map_sha256') != digest:
                raise ValueError('Source map changed; keep existing notes and reconcile their anchors before creating a new work file.')
            print(f"Existing notes retained: {args.out}")
            return
        visibility = json.loads(args.visibility.read_text(encoding='utf-8')) if args.visibility else None
        result = prepare(source_map, digest, visibility)
        write_atomic(args.out, result)
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'Notes preparation failed: {exc}')
    print(f"Prepared {len(result['sections'])} candidate sections from {len(source_map['blocks'])} blocks; {args.out}")


if __name__ == '__main__':
    main()
