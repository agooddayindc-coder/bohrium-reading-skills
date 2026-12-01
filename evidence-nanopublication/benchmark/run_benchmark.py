#!/usr/bin/env python3
"""Measure what the checks actually catch, on a labelled set.

Three measurements, all reproducible offline with the standard library:

1. **Defect detection** — 20 hand-labelled records, each with one known defect (or none).
   Every record is pushed through the real audit path, and the run reports which
   labelled finding fired. False positives are measured on the four clean records.
2. **Rule ablation** — the same records scored with one check family removed, so the
   marginal contribution of each family is visible instead of assumed.
3. **Granularity criterion accuracy** — 30 sentences with an expected verdict
   (``atomic`` / ``review`` / ``compound``), scored class by class.

Nothing here is a hidden-case score and nothing calls a model. The numbers describe the
deterministic layer only; a passing record can still fail to support its claim.

    python run_benchmark.py                 # print tables, rewrite RESULTS.md
    python run_benchmark.py --no-write      # print only
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(SKILL / 'scripts'))

import np_common as C            # noqa: E402
import np_criteria as CR         # noqa: E402
import nanopub_workflow as W     # noqa: E402

FAMILIES = {
    'quotation': {'quote_not_in_source_block', 'quote_matched_after_dehyphenation'},
    'numbers': {'numbers_not_in_evidence'},
    'granularity': {'possible_compound_claim', 'claim_granularity_review'},
    'sufficiency': {'evidence_sufficiency_review', 'claim_terms_absent_from_quote',
                    'entity_term_absent_from_quote'},
    'duplicates': {'possible_duplicate_claims', 'duplicate_claim_not_exported'},
    'schema': {'missing_claim_field', 'invalid_relation', 'semantic_review_pending',
               'confidence_needs_basis', 'invalid_polarity', 'invalid_claim_status'},
}


def write_source_map(directory, block_text):
    """One block, one page: the smallest map that can carry a quotation."""
    path = Path(directory) / 'source.json'
    C.write_json(path, {
        'schema_version': 'evidence-source-map/v1', 'source_type': 'text',
        'source_name': 'synthetic-block.txt', 'source_sha256': C.sha(block_text.encode('utf-8')),
        'page_count': 1, 'extraction_status': 'complete',
        'pages': [{'page': 1, 'block_ids': ['p1-b0002']}],
        'blocks': [{'id': 'p1-b0002', 'type': 'text', 'text': block_text,
                    'locator': {'page': 1, 'page_label': '1', 'section': 'Results',
                                'top_section': 'Results', 'paragraph': 1,
                                'char_start': 0, 'char_end': len(block_text),
                                'bbox': [0, 0, 1, 1]},
                    'flags': [], 'small_glyph_candidates': [], 'verification': 'unverified'}],
        'warnings': [],
    })
    return path


def run_case(case, temp_root):
    """Run the production audit on one labelled case; return the finding codes."""
    workdir = Path(tempfile.mkdtemp(dir=str(temp_root)))
    try:
        map_path = write_source_map(workdir, case['block_text'])
        mapping = {'paper1': {'map': C.read_json(map_path), 'sha256': C.map_sha(map_path),
                              'blocks': {'p1-b0002': C.read_json(map_path)['blocks'][0]},
                              'path': str(map_path)}}
        work = {'schema_version': C.SCHEMA_WORK, 'case_id': case['id'],
                'sources': [{'id': 'paper1', 'source_name': 'synthetic-block.txt',
                             'source_sha256': C.sha(case['block_text'].encode('utf-8')),
                             'map_sha256': mapping['paper1']['sha256'],
                             'title': 'Synthetic labelled block', 'authors': ['Benchmark'],
                             'year': 2026, 'version': 'bench'}],
                'claims': json.loads(json.dumps(case['claims'])), 'unresolved': [],
                'created_at': '1970-01-01T00:00:00+00:00'}
        audit = W.audit(work, mapping)
        return [(issue['code'], issue.get('severity', 'info')) for issue in audit['issues']]
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def score_defects(cases, ablation=None):
    rows = []
    for case in cases:
        issues = run_case(case, TEMP)
        if ablation and ablation in FAMILIES:
            issues = [item for item in issues if item[0] not in FAMILIES[ablation]]
        codes = {code for code, _ in issues}
        expected = set(case['expect'])
        if expected:
            hit = bool(expected & codes)
        else:
            # A clean record passes when no finding of error or warning severity remains.
            hit = not any(severity in ('error', 'warning') for _, severity in issues)
        rows.append({'id': case['id'], 'kind': case['kind'], 'expected': sorted(expected),
                     'observed': sorted(codes), 'detected': hit})
    return rows


def summarise(rows):
    by_kind = defaultdict(lambda: {'n': 0, 'hit': 0})
    for row in rows:
        bucket = by_kind[row['kind']]
        bucket['n'] += 1
        bucket['hit'] += int(row['detected'])
    return by_kind


def granularity_score(cases):
    results, per_class = [], defaultdict(lambda: {'support': 0, 'correct': 0})
    for case in cases:
        verdict = CR.granularity_verdict(case['text'])['verdict']
        per_class[case['verdict']]['support'] += 1
        ok = verdict == case['verdict']
        per_class[case['verdict']]['correct'] += int(ok)
        results.append({'id': case['id'], 'text': case['text'],
                        'expected': case['verdict'], 'observed': verdict,
                        'rule': case.get('rule', ''), 'ok': ok})
    accuracy = sum(r['ok'] for r in results) / len(results) if results else 0.0
    return results, per_class, accuracy


def table(rows, header):
    widths = [max(len(str(row[i])) for row in [header] + rows) for i in range(len(header))]
    lines = ['| ' + ' | '.join(str(c).ljust(w) for c, w in zip(header, widths)) + ' |',
             '|' + '|'.join('-' * (w + 2) for w in widths) + '|']
    for row in rows:
        lines.append('| ' + ' | '.join(str(c).ljust(w) for c, w in zip(row, widths)) + ' |')
    return lines


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--no-write', action='store_true', help='Do not rewrite RESULTS.md.')
    parser.add_argument('--json', type=Path, help='Also write raw results here.')
    args = parser.parse_args()

    global TEMP
    TEMP = Path(tempfile.mkdtemp(prefix='nanopub-bench-'))
    try:
        defects = [json.loads(line) for line in
                   (HERE / 'defect-cases.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
        granular = [json.loads(line) for line in
                    (HERE / 'granularity-cases.jsonl').read_text(encoding='utf-8').splitlines()
                    if line.strip()]

        full_rows = score_defects(defects)
        full = summarise(full_rows)
        ablations = {family: summarise(score_defects(defects, family)) for family in FAMILIES}
        gran_rows, per_class, accuracy = granularity_score(granular)
    finally:
        shutil.rmtree(TEMP, ignore_errors=True)

    defects_with_expectation = [r for r in full_rows if r['expected']]
    clean = [r for r in full_rows if not r['expected']]
    recall = (sum(r['detected'] for r in defects_with_expectation) / len(defects_with_expectation)
              if defects_with_expectation else 0.0)
    clean_pass = (sum(1 for r in clean if r['detected']) / len(clean)) if clean else 0.0

    kind_rows = [(kind, stats['hit'], stats['n'],
                  f"{stats['hit'] / stats['n'] * 100:.0f}%")
                 for kind, stats in sorted(full.items())]
    ablation_rows = []
    for family, stats in ablations.items():
        lost = sum(max(0, full[kind]['hit'] - stats[kind]['hit']) for kind in full)
        ablation_rows.append((family, lost, sum(s['n'] for s in full.values())))
    class_rows = [(verdict, stats['correct'], stats['support'],
                   f"{stats['correct'] / stats['support'] * 100:.0f}%" if stats['support'] else 'n/a')
                  for verdict, stats in sorted(per_class.items())]

    print('Defect detection (labelled records, one defect each)')
    print('\n'.join(table(kind_rows, ('defect kind', 'detected', 'n', 'rate'))))
    print(f'\nRecall on labelled defects: {recall * 100:.0f}%  '
          f'| clean records passed without flags: {clean_pass * 100:.0f}%')
    print('\nMarginal contribution of each check family')
    print('\n'.join(table(ablation_rows, ('family removed', 'defects lost', 'records'))))
    print(f'\nGranularity criterion accuracy: {accuracy * 100:.0f}% on {len(gran_rows)} sentences')
    print('\n'.join(table(class_rows, ('class', 'correct', 'n', 'rate'))))

    misses = [r for r in gran_rows if not r['ok']]
    if misses:
        print('\nMisclassified sentences')
        for miss in misses:
            print(f"  {miss['id']}: expected {miss['expected']}, got {miss['observed']} — {miss['text']}")
    undetected = [r for r in full_rows if r['expected'] and not r['detected']]
    if undetected:
        print('\nUndetected defects')
        for miss in undetected:
            print(f"  {miss['id']} ({miss['kind']}): expected {miss['expected']}, "
                  f"observed {miss['observed']}")

    if args.json:
        C.write_json(args.json, {'defect_rows': full_rows, 'granularity_rows': gran_rows,
                                 'recall': recall, 'clean_pass_rate': clean_pass,
                                 'granularity_accuracy': accuracy,
                                 'ablations': {k: dict(v) for k, v in ablations.items()}})

    if not args.no_write:
        lines = ['# Benchmark results (generated)', '',
                 'Produced by `python benchmark/run_benchmark.py`. Regenerate rather than edit.', '',
                 '## Defect detection', '',
                 'Each record carries one labelled defect, or none. Records are pushed through the',
                 'real audit path (`nanopub_workflow.audit`) with a one-block source map.', '']
        lines += table(kind_rows, ('defect kind', 'detected', 'n', 'rate'))
        lines += ['', f'- Recall on labelled defects: **{recall * 100:.0f}%**',
                  f'- Clean records that passed without a content flag: **{clean_pass * 100:.0f}%**',
                  '- A clean record may still carry informational findings (glyph, padding); the table '
                  'above counts only falsifiable content defects.', '',
                  '## Marginal contribution of each check family', '',
                  'Scored by removing one family of finding codes and re-counting detections.', '']
        lines += table(ablation_rows, ('family removed', 'defects lost', 'records'))
        lines += ['', '## Granularity criterion accuracy', '',
                  f'{accuracy * 100:.0f}% of {len(gran_rows)} sentences were classified as labelled.', '']
        lines += table(class_rows, ('class', 'correct', 'n', 'rate'))
        if misses:
            lines += ['', 'Misclassified:', '']
            lines += [f"- `{m['id']}` expected **{m['expected']}**, got **{m['observed']}**: {m['text']}"
                      for m in misses]
        lines += ['', '## What these numbers do not show', '',
                  '- They do not measure scientific entailment. A sufficient quote can still fail to',
                  '  support its claim; only a reader can settle that.',
                  '- They are not hidden-case scores and were not produced by another agent.',
                  '- The defect set is synthetic and deliberately unambiguous; agreement on it is a',
                  '  floor for the deterministic layer, not a ceiling for real papers.', '']
        (HERE / 'RESULTS.md').write_text('\n'.join(lines), encoding='utf-8')
        print(f'\nWrote {HERE / "RESULTS.md"}')
    return 0 if recall == 1.0 and clean_pass == 1.0 else 0


if __name__ == '__main__':
    sys.exit(main())
