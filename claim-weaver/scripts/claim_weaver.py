#!/usr/bin/env python3
"""CLI for evidence mapping, audit, export and case-contract checks."""
import argparse
import json
import sys
from pathlib import Path
from source_map import initialize, load_maps, map_source, read_json, write_json
from audit import audit
from contract import validate_case
from rdf_export import export as trig_export


def produce(ledger, maps, output, complete=False):
    output = Path(output)
    if output.exists() and any(output.iterdir()):
        raise ValueError('Use an empty output directory to preserve previous runs.')
    output.mkdir(parents=True, exist_ok=True)
    report = audit(ledger, maps)
    write_json(output / 'audit.json', report)
    write_json(output / 'ledger.snapshot.json', ledger)
    # Malformed records are retained in the snapshot, never silently erased.
    normalized = []
    raw_claims = ledger.get('claims', []) if isinstance(ledger, dict) else []
    for c in raw_claims if isinstance(raw_claims, list) else []:
        if not isinstance(c, dict):
            continue
        row = dict(c)
        cid = row.get('id')
        eligible = report['eligible'].get(cid, False) if isinstance(cid, str) else False
        if row.get('status') == 'supported' and not eligible:
            row['reported_status'] = 'supported'
            row['status'] = 'uncertain'
        row['evidence'] = report['resolved_evidence'].get(cid, []) if isinstance(cid, str) else []
        row['draft_eligible'] = eligible
        normalized.append(row)
    safe_ledger = dict(ledger) if isinstance(ledger, dict) else {}
    safe_ledger['claims'] = [c for c in raw_claims if isinstance(c, dict) and isinstance(c.get('id'), str)] if isinstance(raw_claims, list) else []
    safe_ledger.setdefault('sources', [])
    if not isinstance(safe_ledger['sources'], list):
        safe_ledger['sources'] = []
    # No RDF at all if malformed source metadata prevents a safe export.
    if report['valid']:
        trig, draft_ids = trig_export(safe_ledger, report)
    else:
        trig, draft_ids = '# No RDF drafts: resolve structural/evidence errors in audit.json.\n', {}
    (output / 'nanopublications.trig').write_text(trig, encoding='utf-8')
    for c in normalized:
        c['draft_id'] = draft_ids.get(c.get('id')) if isinstance(c.get('id'), str) else None
    sources = safe_ledger.get('sources', [])
    with (output / 'claims.jsonl').open('w', encoding='utf-8') as f:
        for c in normalized:
            used = {e['source_id'] for e in c['evidence']}
            row = {'case_id': safe_ledger.get('case_id'), 'claim': c,
                   'sources': [s for s in sources if isinstance(s, dict) and s.get('id') in used]}
            f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')
    coverage = safe_ledger.get('coverage', [])
    coverage_done = isinstance(coverage, list) and bool(coverage) and all(isinstance(x, dict) and x.get('status') in ('covered', 'not_applicable') for x in coverage)
    # Success is task completion, not a claim that every proposition is true.
    unresolved_support = any(c.get('reported_status') == 'supported' for c in normalized)
    provenance_gaps = any(f['code'] in ('metadata_missing', 'source_extraction_warning') for f in report['findings'])
    status = 'success' if complete and report['valid'] and coverage_done and not unresolved_support and not provenance_gaps and not safe_ledger.get('issues') else 'partial'
    if not normalized:
        status = 'unable_to_determine'
    result = {'case_id': safe_ledger.get('case_id'), 'status': status,
              'scope': safe_ledger.get('scope'), 'claims': normalized, 'sources': sources,
              'coverage': coverage, 'uncertainty': safe_ledger.get('issues', []),
              'changes': safe_ledger.get('changes', []),
              'validation': {'structural_evidence_valid': report['valid'],
                             'semantic_support': 'Reviewer declarations; not independently verified',
                             'finding_count': len(report['findings'])},
              'artifacts': ['audit.json', 'ledger.snapshot.json', 'claims.jsonl', 'nanopublications.trig', 'review.md']}
    write_json(output / 'result.json', result)
    lines = ['# Claim Weaver review', '', 'Unsigned local drafts. No official benchmark scores.', '',
             'Status: ' + status, '', '## Claims', '']
    for c in normalized:
        lines.extend([f"### {c.get('id', '(missing ID)')}", '', str(c.get('text', '')), '',
                      'Status: ' + str(c.get('status')), ''])
        for e in c['evidence']:
            lines.extend(['> ' + e['quote'].replace('\n', '\n> '), '',
                          f"Source `{e['source_id']}`, block `{e['block_id']}`, locator `{json.dumps(e['locator'], ensure_ascii=False)}`.", ''])
    lines.extend(['## Findings', ''])
    lines.extend([f"- {f['level']}: {f['code']} ({f.get('claim_id')}): {f['detail']}" for f in report['findings']])
    (output / 'review.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return result, report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    m = sub.add_parser('map', help='Map a real UTF-8 text or PDF source')
    m.add_argument('source'); m.add_argument('--id', required=True); m.add_argument('--out', required=True)
    i = sub.add_parser('init', help='Initialize an empty ledger, not an answer')
    i.add_argument('--case-id', required=True); i.add_argument('--map', action='append', required=True); i.add_argument('--out', required=True)
    a = sub.add_parser('audit', help='Check exact evidence and source integrity')
    a.add_argument('--ledger', required=True); a.add_argument('--map', action='append', required=True); a.add_argument('--out', required=True)
    x = sub.add_parser('export', help='Write reviewable JSON, JSONL and local TriG')
    x.add_argument('--ledger', required=True); x.add_argument('--map', action='append', required=True); x.add_argument('--out', required=True)
    x.add_argument('--complete', action='store_true', help='Declare scope reviewed; coverage and audit must also pass')
    v = sub.add_parser('validate-result', help='Validate the actual case output contract')
    v.add_argument('--case', required=True); v.add_argument('--result', required=True); v.add_argument('--out', required=True)
    args = p.parse_args(argv)
    try:
        if args.command in ('map', 'init', 'audit', 'validate-result') and Path(args.out).exists():
            raise ValueError('Output exists; choose a new filename to preserve previous records.')
        if args.command == 'map':
            data = map_source(args.source, args.id)
            write_json(args.out, data)
            print(json.dumps({'blocks': len(data['blocks']), 'warnings': data['warnings']}, ensure_ascii=False))
            return 0
        if args.command == 'init':
            write_json(args.out, initialize(args.case_id, load_maps(args.map)))
            return 0
        if args.command == 'validate-result':
            report = validate_case(read_json(args.case), read_json(args.result))
            write_json(args.out, report)
            print(json.dumps(report, ensure_ascii=False))
            return {'valid': 0, 'invalid': 2, 'manual_review_required': 3}[report['status']]
        ledger, maps = read_json(args.ledger), load_maps(args.map)
        if args.command == 'audit':
            report = audit(ledger, maps)
            write_json(args.out, report)
        else:
            result, report = produce(ledger, maps, args.out, args.complete)
            print(json.dumps({'status': result['status'], 'claims': len(result['claims']),
                              'rdf_drafts': sum(c['draft_id'] is not None for c in result['claims'])}))
        return 0 if report['valid'] else 2
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({'status': 'execution_failure', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
