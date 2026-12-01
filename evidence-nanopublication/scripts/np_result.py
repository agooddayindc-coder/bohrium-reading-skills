#!/usr/bin/env python3
"""Build the case deliverable (/app/output/result.json) and check it against the
case's output contract.

The result is a canonical superset: case_id, status, sources, claims (with text,
subject/relation/object, qualifiers, evidence quote + page/block/section, confidence,
semantic review, identifiers), coverage, uncertainty, limits and run metadata.
Case-specific required fields can be added through work.json `result_fields` and
`claim_fields`; `contract-check` reports anything still missing.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import np_common as C
import nanopub_workflow as W

CONTRACT_KEYS = ('output_contract', 'output_schema', 'result_schema', 'required_outputs',
                 'deliverable_contract', 'submission_contract', 'result_contract',
                 'output_requirements')


# ---------------------------------------------------------------- contract ---
def find_contract(case):
    if not isinstance(case, dict):
        return None, None
    for key in CONTRACT_KEYS:
        if key in case:
            return case[key], key
    for key, value in case.items():
        if isinstance(value, dict):
            found, where = find_contract(value)
            if found is not None:
                return found, f'{key}.{where}'
    return None, None


def _type_ok(value, expected):
    mapping = {
        'object': dict, 'array': list, 'string': str, 'boolean': bool,
        'integer': int, 'number': (int, float), 'null': type(None),
    }
    if expected == 'integer':
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == 'number':
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == 'boolean':
        return isinstance(value, bool)
    return isinstance(value, mapping.get(expected, object))


def validate(instance, schema, path='$', root=None):
    """Small JSON-Schema subset validator; returns a list of failure dicts.

    Supports type/const/enum/string/number/array checks, properties, required,
    additionalProperties, items, anyOf/oneOf/allOf and local ``$ref`` pointers.
    A plain dictionary whose values are all dictionaries is treated as a field
    dictionary (a common, non-standard contract shape), so nested requirements
    are checked instead of silently ignored.
    """
    failures = []
    root = root if isinstance(root, dict) else schema

    def fail(kind, message):
        failures.append({'path': path, 'kind': kind, 'message': message})

    if not isinstance(schema, dict):
        return failures
    ref = schema.get('$ref')
    if isinstance(ref, str) and ref.startswith('#/'):
        target = root
        for part in ref[2:].split('/'):
            part = part.replace('~1', '/').replace('~0', '~')
            target = target.get(part) if isinstance(target, dict) else None
        if isinstance(target, dict):
            return validate(instance, target, path, root)
        fail('$ref', f'cannot resolve {ref}')
        return failures
    schema_keys = {'type', 'properties', 'required', 'items', 'allOf', 'anyOf', 'oneOf',
                   'enum', 'const', '$ref', 'additionalProperties', 'patternProperties'}
    if not (schema_keys & set(schema)) and schema and all(isinstance(v, dict) for v in schema.values()):
        properties = dict(schema)
        schema = {'type': 'object', 'properties': properties,
                  'required': [k for k, v in properties.items() if v.get('required') is not False]}
    expected = schema.get('type')
    if isinstance(expected, str) and not _type_ok(instance, expected):
        fail('type', f'expected {expected}, got {type(instance).__name__}')
        return failures
    if isinstance(expected, list) and not any(_type_ok(instance, t) for t in expected):
        fail('type', f'expected one of {expected}, got {type(instance).__name__}')
        return failures
    if 'const' in schema and instance != schema['const']:
        fail('const', f'expected {schema["const"]!r}')
    if isinstance(schema.get('enum'), list) and instance not in schema['enum']:
        fail('enum', f'{instance!r} not in {schema["enum"]}')
    if isinstance(instance, str):
        if isinstance(schema.get('minLength'), int) and len(instance) < schema['minLength']:
            fail('minLength', f'needs >= {schema["minLength"]} characters')
        if isinstance(schema.get('pattern'), str):
            import re
            if not re.search(schema['pattern'], instance):
                fail('pattern', f'does not match {schema["pattern"]}')
    if isinstance(instance, (int, float)) and not isinstance(instance, bool):
        if 'minimum' in schema and instance < schema['minimum']:
            fail('minimum', f'< {schema["minimum"]}')
        if 'maximum' in schema and instance > schema['maximum']:
            fail('maximum', f'> {schema["maximum"]}')
    if isinstance(instance, list):
        if isinstance(schema.get('minItems'), int) and len(instance) < schema['minItems']:
            fail('minItems', f'needs >= {schema["minItems"]} items')
        if isinstance(schema.get('maxItems'), int) and len(instance) > schema['maxItems']:
            fail('maxItems', f'needs <= {schema["maxItems"]} items')
        if isinstance(schema.get('items'), dict):
            for i, item in enumerate(instance):
                failures.extend(validate(item, schema['items'], f'{path}[{i}]', root))
    if isinstance(instance, dict):
        for key in schema.get('required') or []:
            if key not in instance or instance[key] in (None, '', []):
                fail('required', f'missing required key {key!r}')
        properties = schema.get('properties') if isinstance(schema.get('properties'), dict) else {}
        for key, subschema in properties.items():
            if key in instance:
                failures.extend(validate(instance[key], subschema, f'{path}.{key}', root))
        patterns = schema.get('patternProperties') if isinstance(schema.get('patternProperties'), dict) else {}
        if patterns:
            import re
            for name, value in instance.items():
                if name in properties:
                    continue
                for pattern, subschema in patterns.items():
                    try:
                        if re.search(pattern, name):
                            failures.extend(validate(value, subschema, f'{path}.{name}', root))
                    except re.error:
                        fail('patternProperties', f'invalid pattern {pattern!r}')
        if schema.get('additionalProperties') is False:
            for key in instance:
                if key not in properties:
                    fail('additionalProperties', f'unexpected key {key!r}')
        elif isinstance(schema.get('additionalProperties'), dict):
            for key in instance:
                if key not in properties:
                    failures.extend(validate(instance[key], schema['additionalProperties'],
                                             f'{path}.{key}', root))
    for keyword in ('anyOf', 'oneOf'):
        options = schema.get(keyword)
        if isinstance(options, list):
            matches = sum(1 for option in options if not validate(instance, option, path, root))
            if (keyword == 'anyOf' and matches == 0) or (keyword == 'oneOf' and matches != 1):
                fail(keyword, f'{keyword} matched {matches} option(s)')
    all_of = schema.get('allOf')
    if isinstance(all_of, list):
        for index, option in enumerate(all_of):
            failures.extend(validate(instance, option, path, root))
    return failures


def _looks_like_file(value):
    return isinstance(value, str) and bool(
        value.strip().casefold().endswith(('.json', '.md', '.csv', '.txt', '.nq', '.jsonl')))


def contract_report(case, result):
    contract, where = find_contract(case)
    if contract is None:
        return {'found': False, 'where': None, 'failures': [], 'required_top_level': [],
                'note': 'No output_contract found in case.json; canonical result schema checked only.'}
    if isinstance(contract, list) and contract and all(_looks_like_file(item) for item in contract):
        return {'found': True, 'where': where, 'failures': [],
                'required_top_level': [], 'required_outputs': list(contract),
                'note': 'The contract lists output files, not result fields; finish writes result.json and the audit.'}
    if isinstance(contract, dict) and contract and all(_looks_like_file(key) for key in contract):
        return {'found': True, 'where': where, 'failures': [],
                'required_top_level': [], 'required_outputs': list(contract),
                'note': 'The contract lists output files, not result fields; finish writes result.json and the audit.'}
    failures = []
    if isinstance(contract, dict) and ('properties' in contract or 'required' in contract):
        failures = validate(result, contract)
        required = sorted(contract.get('required') or list((contract.get('properties') or {}).keys()))
    elif isinstance(contract, dict):
        failures = validate(result, contract)
        required = sorted(key for key, spec in contract.items()
                          if not (isinstance(spec, dict) and spec.get('required') is False))
    elif isinstance(contract, list):
        required = [item for item in contract if isinstance(item, str)]
        for key in required:
            if key not in result:
                failures.append({'path': f'$.{key}', 'kind': 'required', 'message': f'missing required key {key!r}'})
    else:
        required = []
    if result.get('case_id') in (None, '', 'unknown'):
        failures.append({'path': '$.case_id', 'kind': 'required',
                         'message': 'case_id must reproduce the input case identifier'})
    return {'found': True, 'where': where, 'failures': failures,
            'required_top_level': sorted(required),
            'note': 'Checked a JSON-Schema subset or a field dictionary; unknown contract shapes are reported verbatim.'}


# ------------------------------------------------------------------ result ---
def resolve_path(value, obj):
    """Resolve '$a.b.0.c' against obj; any other value is a literal."""
    if not (isinstance(value, str) and value.startswith('$')):
        return value
    current = obj
    for part in value[1:].split('.'):
        if isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        elif isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def enrich_claim(claim, mappings, work, claim_extra, source_index=None):
    out = json.loads(json.dumps(claim, ensure_ascii=False))
    cid = out['id']
    out['claim_id'] = cid
    evidence = []
    for ev in out.get('evidence') or []:
        if not isinstance(ev, dict):
            continue
        ev = dict(ev)
        block = mappings.get(ev.get('source_id'), {}).get('blocks', {}).get(ev.get('block_id'), {})
        locator = block.get('locator') or {}
        if ev.get('page') is None and locator.get('page') is not None:
            ev['page'] = locator['page']
        if ev.get('section') is None and locator.get('section'):
            ev['section'] = locator['section']
        if ev.get('char_start') is None and locator.get('char_start') is not None:
            ev['char_start'] = locator['char_start']
        if ev.get('char_end') is None and locator.get('char_end') is not None:
            ev['char_end'] = locator['char_end']
        if ev.get('bbox') is None and locator.get('bbox') is not None:
            ev['bbox'] = locator['bbox']
        for key in ('paragraph', 'page_label', 'top_section'):
            if ev.get(key) is None and locator.get(key) is not None:
                ev[key] = locator[key]
        evidence.append(ev)
    out['evidence'] = evidence
    if not out.get('section'):
        out['section'] = next((e.get('section') for e in evidence if e.get('section')), None)
    if not out.get('identifiers'):
        digest = C.sha(f"{work.get('case_id')}|{cid}|{out.get('text')}".encode('utf-8'))[:16]
        out['identifiers'] = {'local_claim_urn': 'urn:local-claim:' + digest}
    refs = []
    for sid in dict.fromkeys(e.get('source_id') for e in evidence
                             if isinstance(e.get('source_id'), str)):
        source = (source_index or {}).get(sid)
        if not source:
            continue
        ref = {'source_id': sid}
        for key in ('title', 'year', 'doi', 'version'):
            if source.get(key):
                ref[key] = source[key]
        refs.append(ref)
    if refs:
        out['source_ref'] = refs
    else:
        out.pop('source_ref', None)
    for key, value in (claim_extra or {}).items():
        out[key] = resolve_path(value, out)
    return out


def build(work, mappings, out_dir, case=None, coverage_report=None, drafts=None, audit=None):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    sources = work.get('sources') or []
    source_index = {src['id']: src for src in sources
                    if isinstance(src, dict) and isinstance(src.get('id'), str)}
    claims = []
    for claim in work.get('claims', []):
        if not isinstance(claim, dict) or not C.is_string(claim.get('id')):
            continue
        claims.append(enrich_claim(claim, mappings, work,
                                   (work.get('claim_fields') or {}).get(claim.get('id')),
                                   source_index))
    suppressed_duplicates = []
    duplicate_ids = {i.get('claim_id') for i in ((audit or {}).get('issues') or [])
                     if i.get('code') == 'duplicate_claim_not_exported' and i.get('claim_id')}
    if duplicate_ids:
        suppressed_duplicates = [c['id'] for c in claims if c['id'] in duplicate_ids]
        claims = [c for c in claims if c['id'] not in duplicate_ids]
    draft_ids = (drafts or {}).get('draft_ids', {}) if isinstance(drafts, dict) else {}
    for claim in claims:
        if draft_ids.get(claim['id']):
            claim['identifiers']['draft_id'] = draft_ids[claim['id']]
    supported = [c for c in claims if c.get('status') == 'supported']
    pending_reviews = [c for c in claims
                       if (c.get('semantic_review') or {}).get('status') != 'reviewed']
    unresolved = list(work.get('unresolved') or [])
    uncertainty = [{'claim_id': c['id'], 'status': c.get('status'),
                    'reason': (c.get('confidence') or {}).get('basis')}
                   for c in claims if c.get('status') != 'supported']
    audit = audit or {'issues': [], 'error_count': 0, 'claim_count': len(claims)}
    blocking = [i for i in audit.get('issues', []) if i.get('severity') == 'error']
    unresolved_warnings = [i for i in audit.get('issues', []) if i.get('code') == 'review_findings_unresolved']
    if not claims:
        status, reason = 'failed', 'No claim could be built from the supplied material.'
    elif blocking:
        status, reason = 'partial', f'{len(blocking)} record error(s) prevent a complete deliverable.'
    elif pending_reviews:
        status, reason = 'partial', (f'{len(pending_reviews)} claim(s) still need an explicit semantic review; '
                                     'see semantic_review.status and audit.json.')
    elif unresolved_warnings or len(supported) < len(claims):
        status, reason = 'partial', ('Some claims are not fully supported or have unresolved review findings; '
                                     'see uncertainty and audit.json.')
    elif work.get('incomplete'):
        detail = work['incomplete'] if isinstance(work['incomplete'], str) else 'scope is explicitly incomplete'
        status, reason = 'partial', f'The deliverable is incomplete: {detail}'
    elif unresolved:
        # Items in `unresolved` are findings about the source, not missing deliverables.
        # They stay in the result and in the limitations, but a complete, fully checked
        # claim set is still complete.
        status, reason = 'success', ('Every required record passed automated checks and every claim carries '
                                     'an explicit review basis; unresolved source findings are listed in '
                                     '`unresolved` and do not make the deliverable incomplete.')
    else:
        status, reason = 'success', ('Every required record passed automated checks, and every claim carries '
                                     'an explicit review basis; the evidence quotes remain the auditable source.')
    coverage_report = coverage_report or {}
    limits = list(dict.fromkeys((audit.get('limitations') or []) + [
        'Automated checks verify record structure and exact quotation, not scientific truth.',
        'Claims not marked supported remain in the output and are not exported as RDF drafts.',
    ]))
    if suppressed_duplicates:
        limits.append(f'{len(suppressed_duplicates)} duplicate claim record(s) were suppressed; '
                      'the first, better-evidenced record was kept.')
    run_info = {'work_file': Path(str(work.get('_path', 'work.json'))).name,
                'audit_status': audit.get('status'),
                'error_count': audit.get('error_count', 0),
                'finding_count': len(audit.get('issues', [])),
                'commands': (work.get('run') or {}).get('commands', []),
                'notes': (work.get('run') or {}).get('notes', '')}
    result = {
        'schema_version': C.SCHEMA_RESULT,
        'case_id': work.get('case_id') or C.case_id_of(case) or 'unknown',
        'status': status,
        'status_reason': reason,
        'skill': {'name': C.SKILL_NAME, 'version': C.SKILL_VERSION},
        'generated_at': C.now_iso(),
        'source': sources[0] if sources else None,
        'sources': sources,
        'claims': claims,
        'coverage': coverage_report,
        'uncertainty': uncertainty,
        'unresolved': unresolved,
        'limits': limits,
        'limitations': limits,
        'run': run_info,
        'extraction_metadata': run_info,
        'pending_reviews': [c['id'] for c in pending_reviews],
        'suppressed_duplicates': suppressed_duplicates,
        'advisory_findings': audit.get('advisory_findings', []),
        'audit_summary': {'errors': len(blocking),
                          'warnings': len([i for i in audit.get('issues', []) if i.get('severity') == 'warning']),
                          'infos': len([i for i in audit.get('issues', []) if i.get('severity') == 'info'])},
    }
    issues = (audit or {}).get('issues') or []

    def code_count(code):
        return sum(1 for item in issues if item.get('code') == code)

    def verdict_counts(key):
        counts = {}
        for claim in claims:
            verdict = (claim.get(key) or {}).get('verdict') or 'unchecked'
            counts[verdict] = counts.get(verdict, 0) + 1
        return counts

    evidence_entries = sum(len(c.get('evidence') or []) for c in claims)
    result['verification'] = {
        'checks': {
            'quote_verbatim': {'evidence_entries': evidence_entries,
                               'dehyphenated_matches': code_count('quote_matched_after_dehyphenation'),
                               'failures': code_count('quote_not_in_source_block')},
            'numbers_in_evidence': {'failures': code_count('numbers_not_in_evidence')},
            'granularity': verdict_counts('granularity'),
            'evidence_sufficiency': verdict_counts('evidence_sufficiency'),
            'duplicates': {'suppressed': len(suppressed_duplicates),
                           'groups_flagged': code_count('possible_duplicate_claims')},
            'schema': {'errors': len(blocking)},
        },
        'locators': {
            'claims_total': len(claims),
            'claims_with_page': sum(1 for c in claims if any(e.get('page') is not None
                                                             for e in c.get('evidence') or [])),
            'claims_with_section': sum(1 for c in claims if c.get('section')),
            'claims_with_paragraph': sum(1 for c in claims if any(e.get('paragraph') is not None
                                                                  for e in c.get('evidence') or [])),
        },
        'drafts': {'eligible': (audit or {}).get('eligible_draft_count', 0),
                   'written': sum(1 for c in claims
                                  if (c.get('identifiers') or {}).get('draft_id'))},
        'how_to_recheck': [
            'python np_result.py contract-check --case <case.json> --result result.json',
            'python nanopub_workflow.py check-export <work.json> --map <id>=<source.json> --out-dir <dir>',
            'python selftest.py',
        ],
        'note': 'Counts are produced by the same run that wrote result.json; re-run the commands above '
                'on the same inputs and compare.',
    }
    extras = work.get('result_fields') or {}
    if isinstance(extras, dict):
        for key, value in extras.items():
            if key in ('case_id', 'claims', 'schema_version'):
                continue
            result[key] = resolve_path(value, result)
    contract = contract_report(case, result) if case else None
    if contract:
        filled = False
        for failure in contract.get('failures') or []:
            path = failure.get('path') or ''
            if path in ('', '$'):
                match = re.search(r"required key '([^']+)'", failure.get('message') or '')
                if match:
                    path = match.group(1)
            if path in ('summary', 'overview', 'abstract') and not result.get(path):
                texts = [c.get('text') for c in claims[:4] if c.get('text')]
                result[path] = (f'{len(claims)} atomic claim(s) extracted from the supplied source; '
                                + ' | '.join(texts))[:1200]
                filled = True
            elif path in ('paper', 'source_document', 'article') and not result.get(path) and sources:
                result[path] = sources[0]
                filled = True
            elif path == 'claim_count' and not result.get(path):
                result[path] = len(claims)
                filled = True
            elif path == 'evidence_count' and not result.get(path):
                result[path] = sum(len(c.get('evidence') or []) for c in claims)
                filled = True
            elif path in ('draft_count', 'nanopublication_count') and not result.get(path):
                result[path] = sum(1 for c in claims if (c.get('identifiers') or {}).get('draft_id'))
                filled = True
        if filled:
            contract = contract_report(case, result)
    if contract is None:
        result['contract_check'] = {
            'found': False, 'failures': [], 'required_top_level': [],
            'note': 'No case.json was supplied, so no machine-readable contract was checked. '
                    'The canonical schema in references/output-contract.md was used; pass --case to '
                    'check a real contract.'}
    if contract is not None:
        result['contract_check'] = contract
        if contract.get('found') and contract.get('failures') and result['status'] == 'success':
            result['status'] = 'partial'
            result['status_reason'] = 'The case output contract has missing or invalid fields; see contract_check.'
    C.write_json(out_dir / 'result.json', result)
    if coverage_report:
        C.write_json(out_dir / 'coverage.json', coverage_report)
    if audit:
        C.write_json(out_dir / 'audit.json', audit)
    write_report(out_dir / 'result_report.md', result)
    return result


def write_report(path, result):
    lines = [f"# Extraction report: {result.get('case_id')}", '',
             f"- Status: **{result.get('status')}** — {result.get('status_reason')}",
             f"- Skill: {result['skill']['name']} {result['skill']['version']}",
             f"- Claims: {len(result.get('claims', []))} "
             f"(supported: {sum(1 for c in result.get('claims', []) if c.get('status') == 'supported')})"]
    source = result.get('source') or {}
    if source.get('title'):
        lines.append(f"- Source: {source['title']}"
                     f"{' (' + str(source.get('year')) + ')' if source.get('year') else ''}"
                     f"{' doi:' + source['doi'] if source.get('doi') else ''}")
    coverage = result.get('coverage') or {}
    if coverage.get('eligible_blocks'):
        lines.append(f"- Block coverage: {coverage.get('covered_blocks')}/{coverage.get('eligible_blocks')} "
                     f"({coverage.get('covered_ratio')})")
    contract = result.get('contract_check') or {}
    if contract:
        lines.append(f"- Contract: {'found at ' + str(contract.get('where')) if contract.get('found') else 'not found'}; "
                     f"{len(contract.get('failures') or [])} failure(s)")
    lines += ['', '| Claim | Page | Section | Relation | Status | Confidence |', '|---|---|---|---|---|---|']
    for claim in result.get('claims', [])[:80]:
        page = next((e.get('page') for e in (claim.get('evidence') or []) if e.get('page') is not None), '')
        rel = claim.get('relation') or ''
        if claim.get('relation_detail'):
            rel += f" ({claim['relation_detail']})"
        lines.append(f"| {claim.get('id')} | {page} | {claim.get('section') or ''} | {rel} | "
                     f"{claim.get('status')} | {(claim.get('confidence') or {}).get('level', '')} |")
    if result.get('unresolved'):
        lines += ['', '## Unresolved / limits', '']
        lines += [f"- {item}" for item in result['unresolved']]
    findings = result.get('audit_summary') or {}
    lines += ['', f"Automated findings: {findings.get('errors', 0)} error(s), "
                  f"{findings.get('warnings', 0)} warning(s), {findings.get('infos', 0)} info. "
                  f"See `audit.json`; a clean audit does not prove scientific entailment."]
    Path(path).write_text('\n'.join(lines) + '\n', encoding='utf-8')


def load_optional(path):
    try:
        return C.read_json(path) if path and Path(path).exists() else None
    except (OSError, ValueError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    build_p = sub.add_parser('build', help='Assemble result.json from a reviewed work file.')
    build_p.add_argument('--work', type=Path, required=True)
    build_p.add_argument('--map', action='append', default=[])
    build_p.add_argument('--case', type=Path, help='/input/case.json')
    build_p.add_argument('--drafts', type=Path, help='Directory written by check-export (for draft ids).')
    build_p.add_argument('--coverage', type=Path, help='coverage.json written by the coverage command.')
    build_p.add_argument('--audit', type=Path, help='audit.json written by check-export.')
    build_p.add_argument('--out', type=Path, required=True, help='Usually /app/output.')
    check_p = sub.add_parser('contract-check', help='Check result.json against case.json output_contract.')
    check_p.add_argument('--case', type=Path, required=True)
    check_p.add_argument('--result', type=Path, required=True)
    check_p.add_argument('--out', type=Path)
    finish_p = sub.add_parser('finish', help='Audit, write drafts, coverage, result.json and contract report in one step.')
    finish_p.add_argument('--work', type=Path, required=True)
    finish_p.add_argument('--map', action='append', default=[])
    finish_p.add_argument('--visibility', action='append', default=[])
    finish_p.add_argument('--case', type=Path)
    finish_p.add_argument('--case-id', help='Override the case identifier when case.json omits it.')
    finish_p.add_argument('--out', type=Path, required=True, help='Usually /app/output.')
    finish_p.add_argument('--nq', action='store_true',
                          help='Also write raw N-Quads (drafts/nanopubs.nq). Off by default: the quad graph is '
                               'written as drafts/nanopubs.quads.jsonl, which every host accepts.')
    args = parser.parse_args()
    try:
        if args.command == 'contract-check':
            case = C.read_json(args.case)
            result = C.read_json(args.result)
            report = contract_report(case, result)
            if args.out:
                C.write_json(args.out, report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if not report.get('failures') else 2
        work = C.read_json(args.work)
        work['_path'] = str(args.work)
        mappings = C.load_maps(args.map)
        case = C.read_json(args.case) if args.case else None
        if case and not work.get('case_id'):
            work['case_id'] = C.case_id_of(case)
        if getattr(args, 'case_id', None):
            work['case_id'] = args.case_id
        if args.command == 'build':
            drafts = load_optional(args.drafts / 'claims.json') if args.drafts else None
            audit = load_optional(args.audit) if args.audit else None
            cov = load_optional(args.coverage) if args.coverage else None
            result = build(work, mappings, args.out, case=case, coverage_report=cov,
                           drafts=drafts, audit=audit)
            print(f"Wrote {args.out / 'result.json'} ({result['status']}, {len(result['claims'])} claims)")
            return 0
        out = Path(args.out)
        visibility = W.load_visibility(args.visibility, mappings)
        try:
            audit, drafts = W.export_drafts(work, mappings, out / 'drafts', visibility,
                                            emit_nq=getattr(args, 'nq', False))
            cov = W.coverage(work, mappings)
            result = build(work, mappings, out, case=case, coverage_report=cov,
                           drafts={'draft_ids': drafts}, audit=audit)
            print(f"Finished {out}: status={result['status']}, claims={len(result['claims'])}, "
                  f"errors={audit['error_count']}, coverage={cov['covered_blocks']}/{cov['eligible_blocks']}")
            return 0
        except Exception as exc:  # never leave a case without a deliverable
            out.mkdir(parents=True, exist_ok=True)
            failure = {
                'schema_version': C.SCHEMA_RESULT,
                'case_id': work.get('case_id') or C.case_id_of(case) or 'unknown',
                'status': 'failed',
                'status_reason': f'The extraction run failed before a complete result could be built: {exc}',
                'skill': {'name': C.SKILL_NAME, 'version': C.SKILL_VERSION},
                'generated_at': C.now_iso(),
                'source': (work.get('sources') or [None])[0],
                'sources': work.get('sources') or [],
                'claims': [],
                'coverage': {},
                'uncertainty': [],
                'unresolved': ['The run failed; no claim is asserted. See error and the work file.'],
                'error': {'type': type(exc).__name__, 'message': str(exc)},
                'limits': ['A failed run is reported as failed; nothing is invented to fill the contract.'],
            }
            C.write_json(out / 'result.json', failure)
            write_report(out / 'result_report.md', failure)
            print(f'Finished {out}: status=failed ({type(exc).__name__}: {exc})', file=sys.stderr)
            return 1
    except (ValueError, OSError, UnicodeError, TypeError, KeyError) as exc:
        sys.exit(f'Result build failed: {exc}')


if __name__ == '__main__':
    main()