#!/usr/bin/env python3
"""Render a checked claims.json result as a human-reviewable Markdown file."""
import argparse
import json
from pathlib import Path
import sys


def text(value):
    return ' '.join(str(value or '').split()).replace('|', '\\|')


def render(result):
    sources = {s.get('id'): s for s in result.get('sources', [])}
    lines = ['# Evidence-linked claim review', '',
             '> Local extraction drafts. Evidence matches and RDF syntax do not prove the scientific claims.', '',
             f"- Scope: {text(result.get('scope') or 'not stated')}",
             f"- Automated audit: {text(result.get('audit_status') or 'not run')}", '', '## Sources', '']
    for sid, source in sources.items():
        authors = '; '.join(source.get('authors') or []) or 'not recorded'
        lines.append(f"- **{text(sid)}**: {text(source.get('title') or source.get('source_name'))}; "
                     f"{text(authors)}; {text(source.get('year') or 'year unknown')}; "
                     f"DOI {text(source.get('doi') or 'not recorded')}; version {text(source.get('version') or 'unknown')}.")
    lines.extend(['', '## Claims', ''])
    for claim in result.get('claims', []):
        lines.extend([f"### {text(claim.get('id'))}. {text(claim.get('text'))}", '',
                      f"- Status: {text(claim.get('status'))}; polarity: {text(claim.get('polarity'))}",
                      f"- Subject: {text(claim.get('subject'))}; relation: {text(claim.get('relation'))}; "
                      f"object: {text(claim.get('object'))}"])
        if claim.get('relation_detail'):
            lines.append(f"- Relation detail: {text(claim['relation_detail'])}")
        if claim.get('qualifiers'):
            lines.append('- Qualifiers: ' + text(json.dumps(claim['qualifiers'], ensure_ascii=False, sort_keys=True)))
        confidence = claim.get('confidence') or {}
        lines.append(f"- Confidence: {text(confidence.get('level'))} — {text(confidence.get('basis'))}")
        lines.append(f"- Local RDF draft: {text(result.get('draft_ids', {}).get(claim.get('id')) or 'not exported')}")
        for ev in claim.get('evidence', []):
            page = f"PDF p.{ev['page']}" if ev.get('page') is not None else 'text locator in source map'
            lines.append(f"- Evidence ({text(ev.get('role'))}; {text(ev.get('source_id'))}, {text(page)}, "
                         f"{text(ev.get('block_id'))}): {text(ev.get('quote'))}")
        if claim.get('resolved_warnings'):
            lines.append('- Review notes: ' + text(json.dumps(claim['resolved_warnings'], ensure_ascii=False)))
        lines.append('')
    lines.extend(['## Unresolved and scope limits', ''])
    unresolved = result.get('unresolved') or []
    lines.extend('- ' + text(item) for item in unresolved)
    if not unresolved:
        lines.append('- None recorded; check coverage and source completeness.')
    lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('claims', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.claims.resolve() == args.out.resolve():
            raise ValueError('Output must not overwrite the input.')
        data = json.loads(args.claims.read_text(encoding='utf-8'))
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render(data), encoding='utf-8')
    except (ValueError, OSError, UnicodeError, TypeError) as exc:
        sys.exit(f'Claim rendering failed: {exc}')
    print(f'Rendered {len(data.get("claims", []))} claims: {args.out}')


if __name__ == '__main__':
    main()
