#!/usr/bin/env python3
"""Prepare, check and export evidence-linked research-claim drafts.

The reading agent supplies and reviews claims; these deterministic checks do not
decide whether a paraphrase follows scientifically from its evidence. No network
publication, signing, ontology lookup or language-model inference is performed.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import quote, urlsplit


RELATIONS = {
    'associated_with', 'increases', 'decreases', 'no_detectable_change',
    'detected_in', 'measured_as', 'compared_with', 'used_for',
    'predicts', 'has_limitation', 'other',
}
STATUSES = {'supported', 'inferred', 'uncertain', 'unsupported', 'contradicted'}
POLARITIES = {'positive', 'negative', 'uncertain'}
LEVELS = {'high', 'medium', 'low', 'unassessed'}
ROLES = {'direct', 'indirect', 'contradicts'}
DOI = re.compile(r'^10\.\d{4,9}/\S+$', re.IGNORECASE)
NUMBER = re.compile(r'(?<![A-Za-z0-9_.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])')
CITATION = re.compile(r'\[\s*\d+(?:\s*[,;\-–—]\s*\d+)*\s*\]')
MONTHS = {name: str(i) for i, name in enumerate((
    'january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
    'september', 'october', 'november', 'december'), 1)}
MONTH = re.compile(r'\b(' + '|'.join(MONTHS) + r')\b(?=\s+(?:\d{1,2}(?:st|nd|rd|th)?[,]?\s+)?\d{4}\b)', re.IGNORECASE)
SCHEMA = 'evidence-nanopub-work/v1'
RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
NP = 'http://www.nanopub.org/nschema#'
PROV = 'http://www.w3.org/ns/prov#'
DCT = 'http://purl.org/dc/terms/'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
LOCAL = 'urn:local-nanopub:vocab:'


def normalized(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', value)).strip()


def numbers(value):
    cleaned = CITATION.sub(' ', normalized(value))
    result = {m.group().replace(',', '') for m in NUMBER.finditer(cleaned)}
    result.update(MONTHS[m.group(1).casefold()] for m in MONTH.finditer(cleaned))
    return result


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load_maps(items):
    mappings = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError('Use --map source-id=path for each source map.')
        name, file_name = item.split('=', 1)
        if not name or name in mappings:
            raise ValueError('Source-map IDs must be nonempty and unique.')
        raw = Path(file_name).read_bytes()
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('blocks'), list):
            raise ValueError(f'Source map {name} must have a blocks array.')
        blocks = {}
        for block in data['blocks']:
            if (not isinstance(block, dict) or not isinstance(block.get('id'), str)
                    or block['id'] in blocks or not isinstance(block.get('text'), str)):
                raise ValueError(f'Source map {name} has invalid or duplicate blocks.')
            blocks[block['id']] = block
        mappings[name] = {'map': data, 'sha256': sha(raw), 'blocks': blocks}
    return mappings


def load_visibility(items, mappings):
    reports = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError('Use --visibility source-id=path.')
        sid, filename = item.split('=', 1)
        if sid not in mappings or sid in reports:
            raise ValueError('Each visibility report needs a unique, matching source map.')
        report = json.loads(Path(filename).read_text(encoding='utf-8'))
        if not isinstance(report, dict) or report.get('source_map_sha256') != mappings[sid]['sha256']:
            raise ValueError('Visibility report does not match its source map.')
        source_hash = mappings[sid]['map'].get('source_sha256')
        if source_hash and report.get('source_sha256') != source_hash:
            raise ValueError('Visibility report does not match its source file.')
        if not isinstance(report.get('blocks'), list):
            raise ValueError('Visibility report needs a blocks array.')
        statuses = {}
        for item in report['blocks']:
            if not isinstance(item, dict) or not is_string(item.get('block_id')) or item['block_id'] in statuses:
                raise ValueError('Visibility report has invalid or duplicate block IDs.')
            statuses[item['block_id']] = item.get('status')
        reports[sid] = statuses
    return reports


def init_work(mappings):
    if not mappings:
        raise ValueError('Provide at least one --map source-id=path.')
    sources = []
    for sid, item in mappings.items():
        source = item['map']
        sources.append({'id': sid, 'source_name': source.get('source_name'),
                        'source_sha256': source.get('source_sha256'), 'map_sha256': item['sha256'],
                        'title': None, 'authors': [], 'year': None, 'version': None,
                        'doi': None, 'url': None, 'metadata_note': 'Fill only from inspected metadata.'})
    return {'schema_version': SCHEMA,
            'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'extraction_agent': None, 'sources': sources, 'claims': [],
            'scope': 'Not yet reviewed.', 'unresolved': []}


def is_string(value):
    return isinstance(value, str) and bool(value.strip())


def audit(work, mappings, visibility=None):
    if not isinstance(work, dict) or work.get('schema_version') != SCHEMA:
        raise ValueError(f'Work file must use {SCHEMA}.')
    if not isinstance(work.get('sources'), list) or not isinstance(work.get('claims'), list):
        raise ValueError('Sources and claims must be arrays.')
    issues = []
    visibility = visibility or {}

    def issue(code, severity='warning', claim_id=None, **details):
        record = {'code': code, 'severity': severity}
        if claim_id is not None:
            record['claim_id'] = claim_id
        record.update(details)
        issues.append(record)

    sources = {}
    usable_maps = {}
    for source in work['sources']:
        if not isinstance(source, dict) or not is_string(source.get('id')):
            raise ValueError('Every source requires a nonempty ID.')
        sid = source['id']
        if sid in sources:
            raise ValueError(f'Duplicate source ID: {sid}')
        sources[sid] = source
        authors, year = source.get('authors'), source.get('year')
        if (not is_string(source.get('title')) or not isinstance(authors, list) or not authors
                or not all(is_string(a) for a in authors) or isinstance(year, bool)
                or not isinstance(year, int) or not 1000 <= year <= 9999):
            issue('source_metadata_incomplete', source_id=sid)
        if not source.get('version'):
            issue('source_version_unrecorded', source_id=sid)
        if source.get('doi') and (not isinstance(source['doi'], str) or not DOI.fullmatch(source['doi'].strip())):
            issue('invalid_doi_syntax', 'error', source_id=sid)
        mapping = mappings.get(sid)
        if not mapping:
            issue('source_map_unavailable', 'error', source_id=sid)
        elif source.get('map_sha256') != mapping['sha256']:
            issue('source_map_changed', 'error', source_id=sid)
        elif (source.get('source_sha256') and mapping['map'].get('source_sha256')
              and source['source_sha256'] != mapping['map']['source_sha256']):
            issue('source_file_hash_changed', 'error', source_id=sid)
        else:
            usable_maps[sid] = mapping
    if not sources:
        issue('no_sources', 'error')
    if not work['claims']:
        issue('no_claims_recorded')

    claim_ids, eligibility, keys, opposites = set(), {}, defaultdict(list), defaultdict(list)
    for claim in work['claims']:
        if not isinstance(claim, dict) or not is_string(claim.get('id')):
            raise ValueError('Each claim needs a nonempty ID.')
        cid = claim['id']
        if cid in claim_ids:
            raise ValueError(f'Duplicate claim ID: {cid}')
        claim_ids.add(cid)
        first_issue = len(issues)
        for key in ('text', 'subject', 'object'):
            if not is_string(claim.get(key)):
                issue('missing_claim_field', 'error', cid, field=key)
        relation = claim.get('relation')
        if not isinstance(relation, str) or relation not in RELATIONS:
            issue('invalid_relation', 'error', cid)
        elif relation == 'other' and not is_string(claim.get('relation_detail')):
            issue('other_relation_needs_detail', 'error', cid)
        if claim.get('polarity') not in POLARITIES:
            issue('invalid_polarity', 'error', cid)
        if claim.get('status') not in STATUSES:
            issue('invalid_claim_status', 'error', cid)
        qualifiers = claim.get('qualifiers')
        if not isinstance(qualifiers, dict):
            issue('invalid_qualifiers', 'error', cid)
            qualifiers = {}
        confidence = claim.get('confidence')
        if not isinstance(confidence, dict) or confidence.get('level') not in LEVELS or not is_string(confidence.get('basis')):
            issue('confidence_needs_basis', 'error', cid)
        review = claim.get('semantic_review')
        if not isinstance(review, dict) or review.get('status') != 'reviewed' or not is_string(review.get('basis')):
            issue('semantic_review_pending', 'error', cid)
        evidence = claim.get('evidence')
        if not isinstance(evidence, list):
            raise ValueError(f'Claim {cid} evidence must be an array.')
        if not evidence:
            issue('missing_evidence', 'error', cid)
        matched_direct, quoted = 0, []
        for index, ev in enumerate(evidence):
            if not isinstance(ev, dict):
                raise ValueError(f'Claim {cid} evidence entries must be objects.')
            sid, role = ev.get('source_id'), ev.get('role')
            if not isinstance(sid, str) or sid not in sources:
                issue('unknown_evidence_source', 'error', cid, evidence_index=index)
                continue
            if role not in ROLES:
                issue('invalid_evidence_role', 'error', cid, evidence_index=index)
                continue
            if sid not in usable_maps:
                issue('evidence_source_not_verified', 'error', cid, source_id=sid)
                continue
            block = usable_maps[sid]['blocks'].get(ev.get('block_id'))
            if not block:
                issue('unknown_evidence_block', 'error', cid, evidence_index=index)
                continue
            excerpt = ev.get('quote')
            if not is_string(excerpt) or normalized(excerpt) not in normalized(block['text']):
                issue('quote_not_in_source_block', 'error', cid, evidence_index=index)
                continue
            actual_page = block.get('locator', {}).get('page')
            if ev.get('page') is not None and ev['page'] != actual_page:
                issue('evidence_page_mismatch', 'error', cid, evidence_index=index)
                continue
            if len(normalized(excerpt)) < 8:
                issue('very_short_evidence', claim_id=cid, evidence_index=index)
            if 'small_glyph_requires_visual_review' in block.get('flags', []):
                issue('small_glyph_visual_review', claim_id=cid, evidence_index=index)
            secondary_status = visibility.get(sid, {}).get(ev['block_id'])
            if secondary_status in ('not_seen', 'outside_page', 'partial', 'uncheckable', 'error'):
                issue('text_crosscheck_needs_review', claim_id=cid, evidence_index=index,
                      secondary_status=secondary_status)
            quoted.append(excerpt)
            if role == 'direct':
                matched_direct += 1
            elif role == 'contradicts':
                issue('contradictory_evidence', claim_id=cid, evidence_index=index)
        if claim.get('status') == 'supported' and not matched_direct:
            issue('supported_without_direct_matched_evidence', 'error', cid)
        if claim.get('status') != 'supported':
            issue('claim_not_exported_as_supported', claim_id=cid, status=claim.get('status'))
        if quoted and is_string(claim.get('text')):
            claim_numbers = claim['text'] + ' ' + json.dumps(qualifiers, ensure_ascii=False, sort_keys=True)
            missing_numbers = sorted(numbers(claim_numbers) - numbers(' '.join(quoted)))
            if missing_numbers:
                issue('numbers_not_in_evidence', claim_id=cid, numbers=missing_numbers)
        if is_string(claim.get('text')) and re.search(r'[;；]|\brespectively\b', claim['text'], re.IGNORECASE):
            issue('possible_compound_claim', claim_id=cid)
        if all(is_string(claim.get(k)) for k in ('subject', 'relation', 'object')):
            base = (normalized(claim['subject']).casefold(), normalized(claim['relation']).casefold(),
                    normalized(claim['object']).casefold(), json.dumps(qualifiers, sort_keys=True, ensure_ascii=False))
            keys[base + (claim.get('polarity'),)].append(cid)
            opposites[base].append((cid, claim.get('polarity')))
        new_issues = issues[first_issue:]
        resolutions = claim.get('resolved_warnings')
        resolutions = resolutions if isinstance(resolutions, dict) else {}
        review_codes = {'numbers_not_in_evidence', 'possible_compound_claim', 'small_glyph_visual_review',
                        'text_crosscheck_needs_review', 'contradictory_evidence'}
        unresolved = sorted({i['code'] for i in new_issues if i['code'] in review_codes
                             and not is_string(resolutions.get(i['code']))})
        if unresolved:
            issue('review_findings_unresolved', claim_id=cid, codes=unresolved)
        eligibility[cid] = (claim.get('status') == 'supported' and matched_direct > 0
                            and not unresolved and not any(i['severity'] == 'error' for i in new_issues))
    for ids in keys.values():
        if len(ids) > 1:
            issue('possible_duplicate_claims', claim_ids=ids)
    for group in opposites.values():
        if {'positive', 'negative'} <= {polarity for _, polarity in group}:
            issue('possible_opposed_claims', claim_ids=[cid for cid, _ in group])
    return {'status': 'needs_review' if issues else 'no_automated_findings',
            'claim_count': len(work['claims']), 'eligible_draft_count': sum(eligibility.values()),
            'eligible': eligibility, 'issues': issues,
            'limitations': ['Exact quotation and schema checks do not establish semantic support or truth.',
                            'Unseen figures, tables, OCR omissions, qualifiers and source metadata need human/agent review.',
                            'Generated local RDF drafts are not signed, published or Trusty URI nanopublications.']}


def iri(value):
    if not isinstance(value, str) or not value or re.search(r'[\x00-\x20<>"{}|^`\\]', value):
        raise ValueError('Invalid IRI for N-Quads serialization.')
    if not re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', value):
        raise ValueError('N-Quads IRI must be absolute.')
    return '<' + value + '>'


def lit(value):
    return json.dumps(str(value), ensure_ascii=False)


def source_iri(source):
    doi = source.get('doi')
    if isinstance(doi, str) and DOI.fullmatch(doi.strip()):
        return 'https://doi.org/' + quote(doi.strip(), safe='/():;._-%')
    url = source.get('url')
    if isinstance(url, str):
        parts = urlsplit(url)
        if parts.scheme in ('http', 'https') and parts.netloc and not re.search(r'[\x00-\x20<>"{}|^`\\]', url):
            return url
    digest = source.get('source_sha256')
    if isinstance(digest, str) and re.fullmatch(r'[a-fA-F0-9]{64}', digest):
        return 'urn:sha256:' + digest.lower()
    return 'urn:local-source:' + sha(json.dumps(source, sort_keys=True, ensure_ascii=False).encode('utf-8'))


def claim_quads(work, claim, sources, mappings):
    used_ids = sorted({e['source_id'] for e in claim['evidence']})
    identity_input = {'claim': claim, 'sources': [sources[sid] for sid in used_ids],
                      'created_at': work.get('created_at'), 'extraction_agent': work.get('extraction_agent')}
    identity = sha(json.dumps(identity_input, sort_keys=True, ensure_ascii=False).encode('utf-8'))
    base = 'urn:local-nanopub:' + identity
    head, assertion, provenance, pubinfo = (base + ':' + name for name in ('head', 'assertion', 'provenance', 'pubinfo'))
    statement, subject = base + ':statement', base + ':subject'
    predicate = LOCAL + 'relation:' + claim['relation']
    if claim['relation'] == 'other':
        # Distinct locally described relations must not share one global IRI.
        predicate += ':' + sha(normalized(claim['relation_detail']).casefold().encode('utf-8'))[:24]
    lines = []

    def add(s, p, o, graph, literal=False):
        lines.append(f'{iri(s)} {iri(p)} {lit(o) if literal else iri(o)} {iri(graph)} .')

    add(base, RDF + 'type', NP + 'Nanopublication', head)
    for prop, graph in (('hasAssertion', assertion), ('hasProvenance', provenance), ('hasPublicationInfo', pubinfo)):
        add(base, NP + prop, graph, head)
    add(statement, RDF + 'type', RDF + 'Statement', assertion)
    add(statement, RDF + 'subject', subject, assertion)
    add(statement, RDF + 'predicate', predicate, assertion)
    add(statement, RDF + 'object', claim['object'], assertion, True)
    add(statement, RDFS + 'label', claim['text'], assertion, True)
    add(subject, RDFS + 'label', claim['subject'], assertion, True)
    add(predicate, RDFS + 'label', claim.get('relation_detail') or claim['relation'], assertion, True)
    add(statement, LOCAL + 'polarity', claim['polarity'], assertion, True)
    for key, value in sorted(claim['qualifiers'].items()):
        if value is not None and value != '':
            add(statement, LOCAL + 'qualifier:' + quote(str(key), safe=''),
                json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value), assertion, True)
    for index, ev in enumerate(claim['evidence'], 1):
        source = sources[ev['source_id']]
        source_uri = source_iri(source)
        ev_uri = base + ':evidence:' + str(index)
        add(assertion, PROV + 'wasDerivedFrom', source_uri, provenance)
        add(assertion, LOCAL + 'hasEvidence', ev_uri, provenance)
        add(ev_uri, PROV + 'wasDerivedFrom', source_uri, provenance)
        add(ev_uri, RDF + 'value', ev['quote'], provenance, True)
        add(ev_uri, LOCAL + 'sourceBlock', ev['block_id'], provenance, True)
        add(ev_uri, LOCAL + 'evidenceRole', ev['role'], provenance, True)
        block = mappings[ev['source_id']]['blocks'][ev['block_id']]
        locator = block.get('locator', {})
        if locator.get('page') is not None:
            add(ev_uri, LOCAL + 'pdfPage', locator['page'], provenance, True)
        if locator.get('char_start') is not None:
            add(ev_uri, LOCAL + 'charStart', locator['char_start'], provenance, True)
            add(ev_uri, LOCAL + 'charEnd', locator.get('char_end', ''), provenance, True)
        if source.get('title'):
            add(source_uri, DCT + 'title', source['title'], provenance, True)
        authors = source.get('authors') if isinstance(source.get('authors'), list) else []
        for author in authors:
            add(source_uri, DCT + 'creator', author, provenance, True)
        if source.get('year'):
            add(source_uri, DCT + 'date', source['year'], provenance, True)
        if source.get('version'):
            add(source_uri, LOCAL + 'sourceVersion', source['version'], provenance, True)
    add(base, LOCAL + 'publicationStatus', 'local-unpublished-draft', pubinfo, True)
    if work.get('created_at'):
        add(base, DCT + 'created', work['created_at'], pubinfo, True)
    if work.get('extraction_agent'):
        add(base, DCT + 'creator', work['extraction_agent'], pubinfo, True)
    add(base, LOCAL + 'confidenceLevel', claim['confidence']['level'], pubinfo, True)
    add(base, LOCAL + 'confidenceBasis', claim['confidence']['basis'], pubinfo, True)
    add(base, LOCAL + 'semanticReviewBasis', claim['semantic_review']['basis'], pubinfo, True)
    resolutions = claim.get('resolved_warnings')
    if isinstance(resolutions, dict):
        for code, explanation in sorted(resolutions.items()):
            if is_string(explanation):
                add(base, LOCAL + 'reviewResolution',
                    json.dumps({'code': code, 'explanation': explanation}, ensure_ascii=False, sort_keys=True), pubinfo, True)
    return base, lines


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    start = sub.add_parser('init', help='Create a blank work file from actual source maps.')
    start.add_argument('--map', action='append', default=[], help='source-id=path; repeat for multiple sources')
    start.add_argument('--out', type=Path, required=True)
    check = sub.add_parser('check-export', help='Check filled claims and write JSON, JSONL and local N-Quads drafts.')
    check.add_argument('work', type=Path)
    check.add_argument('--map', action='append', default=[], help='source-id=path; repeat for multiple sources')
    check.add_argument('--visibility', action='append', default=[], help='Optional source-id=secondary-text-report path')
    check.add_argument('--out-dir', type=Path, required=True)
    args = parser.parse_args()
    try:
        mappings = load_maps(args.map)
        input_paths = {Path(item.split('=', 1)[1]).resolve() for item in args.map if '=' in item}
        if args.command == 'init':
            if args.out.resolve() in input_paths or args.out.exists():
                raise ValueError('Output already exists or would overwrite a source map.')
            work = init_work(mappings)
            write_json(args.out, work)
            print(f'Initialized {len(work["sources"])} source(s): {args.out}')
            return
        input_paths.add(args.work.resolve())
        for entry in args.visibility:
            if '=' in entry:
                input_paths.add(Path(entry.split('=', 1)[1]).resolve())
        targets = [args.out_dir / name for name in ('audit.json', 'claims.json', 'claims.jsonl', 'nanopubs.nq')]
        if any(target.resolve() in input_paths for target in targets):
            raise ValueError('Output would overwrite an input.')
        work = json.loads(args.work.read_text(encoding='utf-8'))
        visibility = load_visibility(args.visibility, mappings)
        result = audit(work, mappings, visibility)
        sources = {item['id']: item for item in work['sources']}
        args.out_dir.mkdir(parents=True, exist_ok=True)
        draft_lines, draft_ids, resolved_locations = [], {}, {}
        for claim in work['claims']:
            locations = []
            for evidence in claim['evidence']:
                sid, bid = evidence.get('source_id'), evidence.get('block_id')
                source_blocks = mappings.get(sid, {}).get('blocks', {}) if isinstance(sid, str) else {}
                block = source_blocks.get(bid, {}) if isinstance(bid, str) else {}
                locations.append({'source_id': sid, 'block_id': bid, 'locator': block.get('locator')})
            resolved_locations[claim['id']] = locations
            if result['eligible'].get(claim['id']):
                nano_id, lines = claim_quads(work, claim, sources, mappings)
                draft_ids[claim['id']] = nano_id
                draft_lines.extend(lines)
        output = {'schema_version': 'evidence-nanopub-result/v1', 'source_work': args.work.name,
                  'sources': work['sources'], 'claims': work['claims'], 'scope': work.get('scope'),
                  'unresolved': work.get('unresolved'), 'draft_ids': draft_ids,
                  'resolved_locations': resolved_locations, 'audit_status': result['status']}
        write_json(targets[0], result)
        write_json(targets[1], output)
        with targets[2].open('w', encoding='utf-8') as stream:
            for claim in work['claims']:
                claim_sources = sorted({ev.get('source_id') for ev in claim['evidence']
                                        if isinstance(ev.get('source_id'), str) and ev['source_id'] in sources})
                entry = {'claim': claim, 'draft_id': draft_ids.get(claim['id']),
                         'sources': [sources[sid] for sid in claim_sources],
                         'resolved_locations': resolved_locations[claim['id']]}
                stream.write(json.dumps(entry, ensure_ascii=False) + '\n')
        targets[3].write_text('\n'.join(draft_lines) + ('\n' if draft_lines else ''), encoding='utf-8')
        print(f'Checked {len(work["claims"])} claims; {len(draft_ids)} local RDF draft(s); '
              f'{len(result["issues"])} review finding(s): {args.out_dir}')
    except (ValueError, OSError, UnicodeError, TypeError) as exc:
        sys.exit(f'Nanopublication workflow failed: {exc}')


if __name__ == '__main__':
    main()
