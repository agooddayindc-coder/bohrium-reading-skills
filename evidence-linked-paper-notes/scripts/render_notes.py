#!/usr/bin/env python3
"""Render an evidence-notes work file as a readable Markdown companion."""
import argparse
from html import escape
import json
from pathlib import Path
import sys


def inline(value):
    return escape(' '.join(str(value or '').split()), quote=False)


def render(source_map, work):
    blocks = {block['id']: block for block in source_map.get('blocks', [])}
    sections = work.get('sections', [])
    notes = work.get('notes', [])
    paper = work.get('paper', {})
    lines = ['# ' + inline(paper.get('title') or paper.get('source_name') or 'Paper notes'), '',
             f"- Source: {inline(paper.get('source_name') or 'not recorded')}",
             f"- DOI: {inline(paper.get('doi') or 'not recorded')}",
             '- Source page numbers are PDF page indices unless otherwise stated.', '',
             '## Research card', '']
    for field, data in work.get('fields', {}).items():
        ids = ', '.join(inline(x) for x in data.get('note_ids', [])) or '—'
        reason = inline(data.get('reason'))
        lines.append(f"- **{inline(field)}**: {inline(data.get('status') or 'pending')} · {ids}" + (f' · {reason}' if reason else ''))
    lines.extend(['', '## Notes in source order', ''])
    rendered = set()
    for section in sections:
        heading = section.get('heading') or 'Unsectioned material'
        lines.extend(['### ' + inline(heading), ''])
        section_status = inline(section.get('status') or 'unreviewed')
        reason = inline(section.get('reason'))
        lines.extend([f"_Section review: {section_status}_" + (f' · {reason}' if reason else ''), ''])
        members = [note for note in notes if note.get('section_id') == section.get('id')]
        if not members:
            lines.extend(['_No notes recorded for this section._', ''])
        for note in members:
            lines.extend(note_lines(note, blocks))
            rendered.add(note.get('id'))
    remaining = [note for note in notes if note.get('id') not in rendered]
    if remaining:
        lines.extend(['### Unassigned notes', ''])
        for note in remaining:
            lines.extend(note_lines(note, blocks))
    uncertainties = work.get('uncertainties', [])
    lines.extend(['## Uncertainties and unresolved items', ''])
    if uncertainties:
        lines.extend('- ' + inline(item) for item in uncertainties)
    else:
        lines.append('- No unresolved items recorded; verify coverage and source quality.')
    lines.append('')
    return '\n'.join(lines)


def note_lines(note, blocks):
    result = [f"- **{inline(note.get('id'))}** [{inline(note.get('status'))}]: {inline(note.get('text'))}"]
    for item in note.get('evidence', []):
        block = blocks.get(item.get('block_id'), {})
        locator = block.get('locator', {})
        if 'page' in locator:
            location = f"PDF p.{locator['page']}"
        elif 'char_start' in locator:
            location = f"chars {locator['char_start']}–{locator.get('char_end', '?')}"
        else:
            location = 'location unresolved'
        result.append(f"  - Evidence: {inline(item.get('block_id'))} · {inline(location)} · {inline(item.get('quote'))}")
    result.append('')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source_map', type=Path)
    parser.add_argument('notes', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.resolve() in (args.source_map.resolve(), args.notes.resolve()):
            raise ValueError('Output must not overwrite either input.')
        source_map = json.loads(args.source_map.read_text(encoding='utf-8'))
        notes = json.loads(args.notes.read_text(encoding='utf-8'))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render(source_map, notes), encoding='utf-8')
    except (ValueError, OSError, UnicodeError) as exc:
        sys.exit(f'Notes rendering failed: {exc}')
    print(f'Rendered notes: {args.out}')


if __name__ == '__main__':
    main()
