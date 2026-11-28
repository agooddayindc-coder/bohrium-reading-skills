#!/usr/bin/env python3
"""Check note/source anchors and field coverage; never judges scientific truth."""
import argparse
from collections import Counter
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path


FIELDS = ('research_question', 'data', 'methods', 'findings', 'conclusion', 'limitations')
FIELD_STATUSES = {'pending', 'supported', 'inferred', 'not_reported', 'not_applicable', 'unavailable'}
NOTE_STATUSES = {'source_reported', 'inference', 'uncertain'}
SECTION_STATUSES = {'unreviewed', 'partial', 'reviewed', 'not_applicable'}
CITATION = re.compile(r'\[\s*\d+(?:\s*[,;\-–—]\s*\d+)*\s*\]')
NUMBER = re.compile(r'(?<![A-Za-z0-9_.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])')
MONTHS = {name: str(i) for i, name in enumerate((
    'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
    'september', 'october', 'november', 'december'), 1)}
MONTH = re.compile(r'\b(' + '|'.join(MONTHS) + r')\b(?=\s+(?:\d{1,2}(?:st|nd|rd|th)?[,]?\s+)?\d{4}\b)', re.IGNORECASE)


def normalize(text):
    # NFC keeps superscript/subscript distinctions that NFKC would erase.
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', text)).strip()


def numbers(text):
    cleaned = CITATION.sub(' ', normalize(text))
    found = {m.group().replace(',', '') for m in NUMBER.finditer(cleaned)}
    found.update(MONTHS[m.group(1).casefold()] for m in MONTH.finditer(cleaned))
    return found


def audit(source_map, notes, source_map_hash=None, visibility=None):
    if not isinstance(source_map, dict) or not isinstance(source_map.get('blocks'), list):
        raise ValueError('Source map must contain a blocks array.')
    if not isinstance(notes, dict) or not isinstance(notes.get('notes'), list) or not isinstance(notes.get('sections'), list):
        raise ValueError('Notes must contain notes and sections arrays.')
    fields = notes.get('fields')
    if not isinstance(fields, dict):
        raise ValueError('Notes must contain a fields object.')

    blocks = {}
    for block in source_map['blocks']:
        if not isinstance(block, dict) or not isinstance(block.get('id'), str) or not block['id'].strip():
            raise ValueError('Each source block needs a nonempty ID.')
        if block['id'] in blocks or not isinstance(block.get('text'), str):
            raise ValueError('Source block IDs must be unique and contain text.')
        blocks[block['id']] = block
    findings = []
    if source_map_hash and notes.get('source_map_sha256') != source_map_hash:
        findings.append({'type': 'source_map_changed', 'detail': 'Reconcile all anchors against the supplied source map.'})
    visibility_by_id = {}
    if visibility is not None:
        if not isinstance(visibility, dict) or not isinstance(visibility.get('blocks'), list):
            raise ValueError('Visibility report must contain a blocks array.')
        if source_map_hash and visibility.get('source_map_sha256') != source_map_hash:
            raise ValueError('Visibility report does not match the source map.')
        if (source_map.get('source_sha256') and visibility.get('source_sha256')
                and source_map['source_sha256'] != visibility['source_sha256']):
            raise ValueError('Visibility report does not match the source PDF.')
        visibility_by_id = {item.get('block_id'): item.get('status') for item in visibility['blocks'] if isinstance(item, dict)}

    sections = {}
    assignments = Counter()
    for section in notes['sections']:
        if not isinstance(section, dict) or not isinstance(section.get('id'), str) or not section['id'].strip():
            raise ValueError('Each section needs a nonempty ID.')
        sid = section['id']
        if sid in sections:
            raise ValueError(f'Duplicate section ID: {sid}')
        section_blocks = section.get('block_ids', [])
        if not isinstance(section_blocks, list) or not all(isinstance(x, str) for x in section_blocks):
            raise ValueError(f'Section {sid} block_ids must be an array of strings.')
        sections[sid] = section
        section_status = section.get('status')
        if not isinstance(section_status, str) or section_status not in SECTION_STATUSES:
            findings.append({'type': 'invalid_section_status', 'section_id': sid})
        elif section_status in ('unreviewed', 'partial'):
            findings.append({'type': 'section_' + section_status, 'section_id': sid})
        elif section_status == 'not_applicable' and not str(section.get('reason') or '').strip():
            findings.append({'type': 'section_status_needs_reason', 'section_id': sid})
        for bid in section_blocks:
            assignments[bid] += 1
            if bid not in blocks:
                findings.append({'type': 'unknown_section_block', 'section_id': sid, 'block_id': bid})
        heading_id = section.get('heading_block_id')
        if heading_id and (heading_id not in blocks or heading_id not in section_blocks):
            findings.append({'type': 'invalid_heading_anchor', 'section_id': sid, 'block_id': heading_id})
        elif heading_id:
            heading, heading_quote = section.get('heading'), section.get('heading_quote')
            source = normalize(blocks[heading_id]['text'])
            valid_inline = (isinstance(heading, str) and isinstance(heading_quote, str)
                            and normalize(heading_quote) in source
                            and normalize(heading).casefold() in normalize(heading_quote).casefold())
            if not isinstance(heading, str) or (normalize(heading) != source and not valid_inline):
                findings.append({'type': 'heading_differs_from_source', 'section_id': sid, 'block_id': heading_id})
            if visibility_by_id.get(heading_id) in ('not_seen', 'outside_page', 'error'):
                findings.append({'type': 'heading_visibility_needs_review', 'section_id': sid, 'block_id': heading_id})
    for bid in sorted(set(blocks) - set(assignments)):
        findings.append({'type': 'unassigned_source_block', 'block_id': bid})
    for bid, count in assignments.items():
        if count > 1:
            findings.append({'type': 'source_block_in_multiple_sections', 'block_id': bid, 'count': count})
    if notes.get('outline_warnings'):
        findings.append({'type': 'outline_candidates_need_review', 'count': len(notes['outline_warnings'])})

    note_ids = set()
    valid_anchor_notes = 0
    for note in notes['notes']:
        if not isinstance(note, dict) or not isinstance(note.get('id'), str) or not note['id'].strip():
            raise ValueError('Each note needs a nonempty ID.')
        nid = note['id']
        if nid in note_ids:
            raise ValueError(f'Duplicate note ID: {nid}')
        note_ids.add(nid)
        text = note.get('text')
        if not isinstance(text, str) or not text.strip():
            findings.append({'type': 'empty_note', 'note_id': nid})
            text = ''
        if not isinstance(note.get('section_id'), str) or note['section_id'] not in sections:
            findings.append({'type': 'unknown_note_section', 'note_id': nid, 'section_id': note.get('section_id')})
        if not isinstance(note.get('status'), str) or note['status'] not in NOTE_STATUSES:
            findings.append({'type': 'invalid_note_status', 'note_id': nid})
        evidence = note.get('evidence')
        if not isinstance(evidence, list):
            raise ValueError(f'Note {nid} evidence must be an array.')
        if not evidence:
            findings.append({'type': 'missing_evidence', 'note_id': nid})
        verified_texts = []
        for index, item in enumerate(evidence):
            if not isinstance(item, dict):
                raise ValueError(f'Note {nid} evidence entries must be objects.')
            bid, quote = item.get('block_id'), item.get('quote')
            if not isinstance(bid, str) or bid not in blocks:
                findings.append({'type': 'unknown_evidence_block', 'note_id': nid, 'block_id': bid})
                continue
            if not isinstance(quote, str) or not quote.strip():
                findings.append({'type': 'empty_evidence_quote', 'note_id': nid, 'block_id': bid})
                continue
            if normalize(quote) not in normalize(blocks[bid]['text']):
                findings.append({'type': 'quote_not_in_source_block', 'note_id': nid, 'block_id': bid})
                continue
            actual_page = blocks[bid].get('locator', {}).get('page')
            if item.get('page') is not None and item['page'] != actual_page:
                findings.append({'type': 'page_mismatch', 'note_id': nid, 'block_id': bid,
                                 'supplied_page': item['page'], 'source_page': actual_page})
            if len(normalize(quote)) < 8:
                findings.append({'type': 'short_evidence_quote', 'note_id': nid, 'block_id': bid})
            if 'small_glyph_requires_visual_review' in blocks[bid].get('flags', []):
                findings.append({'type': 'evidence_glyph_requires_visual_review', 'note_id': nid, 'block_id': bid})
            if visibility_by_id.get(bid) in ('not_seen', 'outside_page', 'partial', 'error'):
                findings.append({'type': 'evidence_visibility_needs_review', 'note_id': nid, 'block_id': bid,
                                 'secondary_status': visibility_by_id[bid]})
            verified_texts.append(quote)
        if verified_texts:
            valid_anchor_notes += 1
            absent = sorted(numbers(text) - numbers(' '.join(verified_texts)))
            if absent:
                findings.append({'type': 'numbers_not_in_evidence', 'note_id': nid, 'values': absent})

    for field in FIELDS:
        value = fields.get(field)
        if not isinstance(value, dict):
            findings.append({'type': 'missing_field', 'field': field})
            continue
        status, ids = value.get('status'), value.get('note_ids')
        if not isinstance(status, str) or status not in FIELD_STATUSES:
            findings.append({'type': 'invalid_field_status', 'field': field})
        if not isinstance(ids, list) or not all(isinstance(x, str) for x in ids):
            raise ValueError(f'Field {field} note_ids must be an array of strings.')
        if status == 'pending':
            findings.append({'type': 'field_pending', 'field': field})
        if status in ('supported', 'inferred') and not ids:
            findings.append({'type': 'field_without_notes', 'field': field})
        for nid in ids:
            if nid not in note_ids:
                findings.append({'type': 'unknown_field_note', 'field': field, 'note_id': nid})
        if status in ('not_reported', 'not_applicable', 'unavailable') and not str(value.get('reason') or '').strip():
            findings.append({'type': 'field_status_needs_reason', 'field': field})
    coverage = source_map.get('coverage', {})
    if not isinstance(coverage, dict):
        raise ValueError('Source-map coverage must be an object.')
    review_pages = coverage.get('pages_needing_review', [])
    if review_pages:
        findings.append({'type': 'source_pages_need_visual_review', 'pages': review_pages})
    if source_map.get('extraction_status') in ('in_progress', 'partial'):
        findings.append({'type': 'source_extraction_incomplete', 'status': source_map['extraction_status']})
    return {
        'status': 'needs_review' if findings else 'no_automated_findings',
        'coverage': {'source_blocks': len(blocks), 'sections': len(sections),
                     'notes': len(note_ids), 'notes_with_matching_quote': valid_anchor_notes,
                     'unassigned_source_blocks': len(set(blocks) - set(assignments))},
        'findings': findings,
        'limitations': [
            'A matching quote and locator do not prove that the note is supported by the evidence.',
            'Numeric checks are approximate review cues, not semantic or statistical validation.',
            'Source maps cover extracted text, not necessarily every word, figure or table in the original document.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_map', type=Path)
    parser.add_argument('notes', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--visibility', type=Path, help='Optional matching secondary PDF text cross-check.')
    args = parser.parse_args()
    try:
        input_paths = [args.source_map.resolve(), args.notes.resolve()]
        if args.visibility:
            input_paths.append(args.visibility.resolve())
        if args.out.resolve() in input_paths:
            raise ValueError('Output must not overwrite an input.')
        raw = args.source_map.read_bytes()
        source_map = json.loads(raw.decode('utf-8'))
        notes = json.loads(args.notes.read_text(encoding='utf-8'))
        visibility = json.loads(args.visibility.read_text(encoding='utf-8')) if args.visibility else None
        result = audit(source_map, notes, hashlib.sha256(raw).hexdigest(), visibility)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'Notes audit failed: {exc}')
    print(f"Notes audit: {result['status']}; {len(result['findings'])} review finding(s); {args.out}")


if __name__ == '__main__':
    main()
