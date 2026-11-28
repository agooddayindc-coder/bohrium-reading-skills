#!/usr/bin/env python3
"""Search note text and return matching source locations as JSON."""
import argparse
import json
from pathlib import Path
import sys


def search(source_map, work, query):
    needle = query.strip().casefold()
    if not needle:
        raise ValueError('Query must not be empty.')
    blocks = {block['id']: block for block in source_map.get('blocks', [])}
    sections = {section['id']: section for section in work.get('sections', [])}
    results = []
    for note in work.get('notes', []):
        section = sections.get(note.get('section_id'), {})
        evidence = note.get('evidence', [])
        haystack = ' '.join([str(note.get('text', '')), str(note.get('status', '')),
                             str(section.get('heading') or ''),
                             *(str(item.get('quote', '')) for item in evidence)])
        if needle not in haystack.casefold():
            continue
        results.append({'note_id': note.get('id'), 'section': section.get('heading'),
                        'text': note.get('text'), 'status': note.get('status'),
                        'sources': [{'block_id': item.get('block_id'),
                                     'locator': blocks.get(item.get('block_id'), {}).get('locator'),
                                     'quote': item.get('quote')} for item in evidence]})
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_map', type=Path)
    parser.add_argument('notes', type=Path)
    parser.add_argument('--query', required=True)
    args = parser.parse_args()
    try:
        source_map = json.loads(args.source_map.read_text(encoding='utf-8'))
        work = json.loads(args.notes.read_text(encoding='utf-8'))
        print(json.dumps(search(source_map, work, args.query), ensure_ascii=False, indent=2))
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'Notes search failed: {exc}')


if __name__ == '__main__':
    main()
