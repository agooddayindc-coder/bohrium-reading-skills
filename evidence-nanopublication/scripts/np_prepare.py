#!/usr/bin/env python3
"""Speed helpers: propose candidate sentences, align claims to exact source spans,
and assemble reviewed claims without retyping quotations.

candidates  -> work/candidates.json (verbatim sentence + block + page + hints)
assemble    -> merge compact reviewed claim lines into work.json using candidate
               quotations, so quotes cannot drift from the source text
align       -> find the best exact sentence for claims that lack evidence
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import np_common as C


LEGEND = re.compile(
    r'^\s*(?:\([A-Za-z]\)|[A-Za-z]\)|left,|right,|top,|bottom,|data in|error bars|'
    r'scale bar|means?\s*(?:±|\+/-)|values are|shown as|denoted|ns\b|\*+\s*p\s*[<=])',
    re.IGNORECASE)


def candidate_rows(mappings, max_rows=60, pages=None, min_chars=45):
    rows = []
    for sid, mapping in mappings.items():
        for block in mapping['blocks'].values():
            if not C.is_usable_block(block):
                continue
            if 'sidebar_candidate' in (block.get('flags') or []):
                continue
            page = C.page_of(block)
            if pages and page not in pages:
                continue
            text = block['text']
            if len(text.strip()) < min_chars:
                continue
            for start, end in C.sentence_spans(text):
                quote = text[start:end].strip()
                if len(quote) < min_chars or len(quote.split()) < 7:
                    continue
                while quote and not quote[-1].isalnum() and quote[-1] not in '.!?%])':
                    quote = quote[:-1]
                if LEGEND.search(quote) or '±' in quote[:40]:
                    continue
                hint = C.RESULT_HINT.search(quote)
                kind = 'result' if hint else ('method' if re_method(quote) else 'background')
                rows.append({'candidate_id': None, 'source_id': sid, 'block_id': block['id'],
                             'page': page, 'section': C.section_of(block),
                             'kind': kind, 'quote': quote, 'text': quote,
                             'fragment': quote[:1].islower(),
                             'hints': C.atomicity_hints(quote),
                             'numbers': sorted(C.numbers(quote))[:8]})
    rows.sort(key=lambda r: (r['page'] if isinstance(r['page'], int) else 10 ** 6,
                             r['block_id'], r['quote'][:20]))
    if max_rows and len(rows) > max_rows:
        # Keep result-like, sentence-initial candidates first.
        rows.sort(key=lambda r: (r['kind'] != 'result', r['fragment'], r['kind'] != 'method'))
        rows = rows[:max_rows]
        rows.sort(key=lambda r: (r['page'] if isinstance(r['page'], int) else 10 ** 6,
                                 r['block_id'], r['quote'][:20]))
    for index, row in enumerate(rows, 1):
        row['candidate_id'] = f'S{index:04d}'
    return rows


def re_method(text):
    import re
    return bool(re.search(r'\b(?:were|was|using|performed|incubated|prepared|collected|'
                          r'extracted|measured|calculated|analy[sz]ed|stained|cultured)\b', text, re.IGNORECASE))


def write_candidates(rows, out):
    path = Path(out)
    if path.suffix.lower() == '.jsonl':      # opt-in only; the platform rejects .jsonl resources
        path.write_text('\n'.join(json.dumps(row, ensure_ascii=False) for row in rows) + '\n',
                        encoding='utf-8')
    else:
        path.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    result = {'candidate_count': len(rows),
              'result_candidates': sum(1 for r in rows if r['kind'] == 'result'),
              'method_candidates': sum(1 for r in rows if r['kind'] == 'method'),
              'with_atomicity_hints': sum(1 for r in rows if r['hints']),
              'note': 'Verbatim candidate sentences. Review each one; split compound findings and '
                      'reject sentences that are not scientific claims. Not a claim list and not an answer.'}
    C.write_json(Path(out).with_suffix('.summary.json'), result)
    return result


def read_records(path):
    """Read a JSON array or JSON Lines file. Both are accepted on input."""
    text = Path(path).read_text(encoding='utf-8-sig')
    if text.lstrip().startswith('['):
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError('A JSON array of records is required.')
        return data
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def load_candidates(path):
    rows = {}
    for row in read_records(path):
        if not isinstance(row, dict) or not C.is_string(row.get('candidate_id')):
            raise ValueError('Each candidate record needs a candidate_id.')
        rows[row['candidate_id']] = row
    return rows


def _new_id(used, prefix='C'):
    index = 1
    while f'{prefix}{index:02d}' in used:
        index += 1
    return f'{prefix}{index:02d}'


def assemble(work, candidates, claim_lines, source_id='paper1', review_basis=''):
    used = {claim['id'] for claim in work['claims'] if isinstance(claim, dict) and claim.get('id')}
    added = 0
    for line in claim_lines:
        if not isinstance(line, dict):
            raise ValueError('Agent claim lines must be JSON objects.')
        ids = line.get('candidate_ids') or ([line['candidate_id']] if line.get('candidate_id') else [])
        evidence = []
        pages = []
        sections = []
        for cid in ids:
            row = candidates.get(cid)
            if not row:
                raise ValueError(f'Unknown candidate_id: {cid}')
            evidence.append({'source_id': row.get('source_id') or source_id,
                             'block_id': row['block_id'], 'quote': row['quote'],
                             'page': row.get('page'), 'section': row.get('section'),
                             'role': line.get('role') or 'direct'})
            if row.get('page') is not None:
                pages.append(str(row['page']))
            if row.get('section'):
                sections.append(row['section'])
        for ev in line.get('evidence') or []:
            evidence.append(ev)
        if not evidence:
            raise ValueError('A claim needs candidate_ids or explicit evidence.')
        claim_id = line.get('id') or _new_id(used)
        if claim_id in used:
            raise ValueError(f'Duplicate claim id in agent claims: {claim_id}')
        used.add(claim_id)
        pages_text = ', '.join(dict.fromkeys(pages)) or 'the supplied source'
        review = line.get('review') or line.get('semantic_review_basis') or review_basis
        relation, relation_text = C.normalize_relation(line.get('relation') or 'other')
        claim = {
            'id': claim_id,
            'text': line.get('text'),
            'subject': line.get('subject'),
            'relation': relation,
            'relation_detail': line.get('relation_detail') or (relation_text if relation == 'other' else None),
            'object': line.get('object'),
            'polarity': line.get('polarity', 'positive'),
            'qualifiers': line.get('qualifiers') or {},
            'status': line.get('status', 'supported'),
            'section': line.get('section') or (sections[0] if sections else None),
            'evidence': evidence,
            'confidence': {'level': line.get('confidence_level', 'medium'),
                           'basis': line.get('confidence_basis') or
                                    f'Direct quotation from page(s) {pages_text}; full study not reproduced.'},
            'semantic_review': ({'status': 'reviewed', 'basis': review,
                                 'checks': line.get('checks') or ['subject', 'direction', 'numbers', 'qualifiers']}
                                if C.is_string(review) else
                                {'status': 'pending',
                                 'basis': 'Auto-assembled from the quoted sentence; no semantic review basis was supplied.',
                                 'checks': line.get('checks') or ['subject', 'direction', 'numbers', 'qualifiers']}),
            'resolved_warnings': line.get('resolved_warnings') or {},
        }
        for key in ('text_original', 'notes', 'translation'):
            if line.get(key):
                claim[key] = line[key]
        work['claims'].append(claim)
        added += 1
    return added


def align(work, mappings, threshold=0.5, only_missing=True, pages=None):
    report = []
    for claim in work.get('claims', []):
        has_direct = any(ev.get('role') == 'direct' and ev.get('quote') for ev in claim.get('evidence') or [])
        if only_missing and has_direct:
            continue
        target = claim.get('text') or ''
        tokens = set(C.content_tokens(target + ' ' + (claim.get('subject') or '') + ' ' + (claim.get('object') or '')))
        if not tokens:
            report.append({'claim_id': claim.get('id'), 'status': 'skipped_no_tokens'})
            continue
        best = None
        for sid, mapping in mappings.items():
            for block in mapping['blocks'].values():
                if pages and C.page_of(block) not in pages:
                    continue
                for start, end in C.sentence_spans(block['text']):
                    sentence = block['text'][start:end].strip()
                    sentence_tokens = set(C.content_tokens(sentence))
                    if not sentence_tokens:
                        continue
                    score = len(tokens & sentence_tokens) / len(tokens)
                    if best is None or score > best[0]:
                        best = (score, sid, block, sentence)
        if best and best[0] >= threshold:
            score, sid, block, sentence = best
            claim['evidence'] = [{'source_id': sid, 'block_id': block['id'], 'quote': sentence,
                                  'page': C.page_of(block), 'section': C.section_of(block),
                                  'role': 'direct'}]
            if not claim.get('section'):
                claim['section'] = C.section_of(block)
            report.append({'claim_id': claim.get('id'), 'status': 'aligned', 'score': round(score, 3),
                           'block_id': block['id'], 'page': C.page_of(block)})
        else:
            report.append({'claim_id': claim.get('id'), 'status': 'no_match',
                           'best_score': round(best[0], 3) if best else 0})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    cand = sub.add_parser('candidates', help='Write verbatim candidate sentences as JSONL.')
    cand.add_argument('--map', action='append', default=[], required=True)
    cand.add_argument('--out', type=Path, required=True)
    cand.add_argument('--max', type=int, default=60)
    cand.add_argument('--pages', help='Optional page filter, e.g. 3-9')
    asm = sub.add_parser('assemble', help='Merge compact reviewed claim lines into the work file.')
    asm.add_argument('--work', type=Path, required=True)
    asm.add_argument('--base', type=Path, help='Blank work.json from init (used when --work does not exist).')
    asm.add_argument('--candidates', type=Path, required=True)
    asm.add_argument('--claims', type=Path, required=True)
    asm.add_argument('--out', type=Path, required=True)
    asm.add_argument('--review-basis', default='',
                     help='One honest batch review basis applied when a claim line omits review.')
    ali = sub.add_parser('align', help='Find the best exact sentence for claims lacking direct evidence.')
    ali.add_argument('--work', type=Path, required=True)
    ali.add_argument('--map', action='append', default=[], required=True)
    ali.add_argument('--out', type=Path)
    ali.add_argument('--threshold', type=float, default=0.5)
    ali.add_argument('--force', action='store_true', help='Re-align claims that already have direct evidence.')
    args = parser.parse_args()
    try:
        if args.command == 'candidates':
            mappings = C.load_maps(args.map)
            pages = None
            if args.pages:
                pages = set()
                for piece in args.pages.split(','):
                    if '-' in piece:
                        a, b = piece.split('-', 1)
                        pages.update(range(int(a), int(b) + 1))
                    else:
                        pages.add(int(piece))
            rows = candidate_rows(mappings, max_rows=args.max, pages=pages)
            summary = write_candidates(rows, args.out)
            print(f"Wrote {summary['candidate_count']} candidate sentence(s) "
                  f"({summary['result_candidates']} result-like) to {args.out}")
            return
        if args.command == 'assemble':
            work_path = args.work
            if not work_path.exists() and args.base:
                work_path = args.base
            work = C.read_json(work_path)
            candidates = load_candidates(args.candidates)
            lines = read_records(args.claims)
            added = assemble(work, candidates, lines, review_basis=args.review_basis)
            C.write_json(args.out, work)
            print(f'Assembled {added} claim(s) from {len(lines)} reviewed line(s) into {args.out}')
            return
        work = C.read_json(args.work)
        mappings = C.load_maps(args.map)
        report = align(work, mappings, threshold=args.threshold, only_missing=not args.force)
        C.write_json(args.out or args.work.with_name('alignment.json'), report)
        aligned = sum(1 for row in report if row['status'] == 'aligned')
        print(f'Aligned {aligned}/{len(report)} claim(s); report written.')
    except (ValueError, OSError, UnicodeError, TypeError, KeyError) as exc:
        sys.exit(f'Preparation failed: {exc}')


if __name__ == '__main__':
    main()