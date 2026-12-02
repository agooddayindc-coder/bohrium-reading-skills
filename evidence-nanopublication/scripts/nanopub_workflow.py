#!/usr/bin/env python3
"""Prepare, audit and export evidence-linked research-claim records.

The reading agent writes and reviews the claims; these deterministic checks only
test record structure, quotation, page/block consistency and simple red flags.
A matching quote, valid RDF or zero findings cannot establish scientific entailment.
No network publication, signing, ontology lookup or language-model inference is done.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import np_common as C
import np_criteria as CR


RELATIONS = C.RELATIONS
STATUSES = C.STATUSES
POLARITIES = C.POLARITIES
LEVELS = C.LEVELS
ROLES = C.ROLES
SCHEMA = C.SCHEMA_WORK
DOI = C.DOI

RDF = 'http://www.w3.org/1999/02/22-rdf-syntax-ns#'
NP = 'http://www.nanopub.org/nschema#'
PROV = 'http://www.w3.org/ns/prov#'
DCT = 'http://purl.org/dc/terms/'
RDFS = 'http://www.w3.org/2000/01/rdf-schema#'
LOCAL = 'urn:local-nanopub:vocab:'

REVIEW_CODES = {
    'numbers_not_in_evidence', 'possible_compound_claim',
    'contradictory_evidence', 'possible_duplicate_claims',
    'semantic_review_basis_too_generic',
}
ADVISORY_CODES = {
    'small_glyph_visual_review', 'text_crosscheck_needs_review',
    'evidence_sufficiency_review',
}
INFO_CODES = {
    'quote_matched_after_dehyphenation', 'evidence_longer_than_needed',
    'confidence_basis_too_generic', 'claim_not_exported_as_supported',
    'claim_granularity_review', 'section_unrecorded', 'entity_term_absent_from_quote',
}
UP_DIRECTION = {'increases': 'up', 'decreases': 'down'}


def load_visibility(items, mappings):
    reports = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError('Use --visibility source-id=path.')
        sid, filename = item.split('=', 1)
        if sid not in mappings or sid in reports:
            raise ValueError('Each visibility report needs a unique, matching source map.')
        report = C.read_json(filename)
        if not isinstance(report, dict) or report.get('source_map_sha256') != mappings[sid]['sha256']:
            raise ValueError('Visibility report does not match its source map.')
        source_hash = mappings[sid]['map'].get('source_sha256')
        if source_hash and report.get('source_sha256') != source_hash:
            raise ValueError('Visibility report does not match its source file.')
        if not isinstance(report.get('blocks'), list):
            raise ValueError('Visibility report needs a blocks array.')
        statuses = {}
        for row in report['blocks']:
            if not isinstance(row, dict) or not C.is_string(row.get('block_id')) or row['block_id'] in statuses:
                raise ValueError('Visibility report has invalid or duplicate block IDs.')
            statuses[row['block_id']] = row.get('status')
        reports[sid] = statuses
    return reports


def init_work(mappings, case=None):
    if not mappings:
        raise ValueError('Provide at least one --map source-id=path.')
    sources = []
    for sid, item in mappings.items():
        source = item['map']
        sources.append({'id': sid, 'source_name': source.get('source_name'),
                        'source_map_name': Path(str(item.get('path'))).name,
                        'source_sha256': source.get('source_sha256'),
                        'map_sha256': item['sha256'], 'language': None,
                        'title': None, 'authors': [], 'year': None, 'version': None,
                        'doi': None, 'url': None,
                        'metadata_note': 'Fill only from metadata actually inspected in the supplied file.'})
    work = {'schema_version': SCHEMA,
            'skill_version': C.SKILL_VERSION,
            'case_id': None,
            'created_at': C.now_iso(),
            'extraction_agent': None, 'sources': sources, 'claims': [],
            'scope': 'Not yet reviewed.', 'unresolved': [],
            'result_fields': {}, 'claim_fields': {}, 'run': {'commands': [], 'notes': ''}}
    if isinstance(case, dict):
        work['case_id'] = C.case_id_of(case)
        meta = case.get('paper') or case.get('source') or case.get('document') or {}
        if isinstance(meta, dict):
            for src in work['sources']:
                if src.get('title') is None:
                    src['title'] = meta.get('title')
                if not src.get('authors') and isinstance(meta.get('authors'), list):
                    src['authors'] = meta['authors']
                if src.get('year') is None:
                    src['year'] = meta.get('year')
                if src.get('doi') is None:
                    src['doi'] = meta.get('doi')
                if src.get('version') is None:
                    src['version'] = meta.get('version')
    return work


def audit(work, mappings, visibility=None):
    if not isinstance(work, dict) or work.get('schema_version') not in (SCHEMA, C.SCHEMA_WORK_V1):
        raise ValueError(f'Work file must use {SCHEMA} (v1 files are still readable).')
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

    sources, usable_maps = {}, {}
    for source in work['sources']:
        if not isinstance(source, dict) or not C.is_string(source.get('id')):
            raise ValueError('Every source requires a nonempty ID.')
        sid = source['id']
        if sid in sources:
            raise ValueError(f'Duplicate source ID: {sid}')
        sources[sid] = source
        authors, year = source.get('authors'), source.get('year')
        if (not C.is_string(source.get('title')) or not isinstance(authors, list) or not authors
                or not all(C.is_string(a) for a in authors) or isinstance(year, bool)
                or not isinstance(year, int) or not 1000 <= year <= 9999):
            issue('source_metadata_incomplete', 'warning', source_id=sid)
        if not source.get('version'):
            issue('source_version_unrecorded', 'info', source_id=sid)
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
        issue('no_claims_recorded', 'error')

    claim_ids, eligibility, keys, opposites = set(), {}, defaultdict(list), defaultdict(list)
    for index, claim in enumerate(work['claims'], 1):
        if not isinstance(claim, dict):
            raise ValueError(f'Claim {index} must be an object.')
        cid = claim.get('id') if C.is_string(claim.get('id')) else f'C{index:02d}'
        if cid in claim_ids:
            cid = f'{cid}-{index:02d}'
            issue('duplicate_claim_id_renamed', 'warning', cid, original=claim.get('id'))
        claim['id'] = cid
        claim_ids.add(cid)
        first_issue = len(issues)
        for key in ('text', 'subject', 'object'):
            if not C.is_string(claim.get(key)):
                issue('missing_claim_field', 'error', cid, field=key)
        relation_raw = claim.get('relation')
        relation, relation_text = C.normalize_relation(relation_raw)
        if relation != relation_raw:
            claim['relation'] = relation
            if relation == 'other' and not C.is_string(claim.get('relation_detail')):
                claim['relation_detail'] = relation_text or None
        if not isinstance(relation_raw, str) or not relation_raw.strip():
            issue('invalid_relation', 'error', cid, relation=relation_raw)
        if relation == 'other' and not C.is_string(claim.get('relation_detail')):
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
        if not isinstance(confidence, dict) or confidence.get('level') not in LEVELS or not C.is_string(confidence.get('basis')):
            issue('confidence_needs_basis', 'error', cid)
        elif len(C.normalized(confidence['basis'])) < 20:
            issue('confidence_basis_too_generic', 'info', cid)
        review = claim.get('semantic_review')
        if not isinstance(review, dict) or review.get('status') != 'reviewed' or not C.is_string(review.get('basis')):
            issue('semantic_review_pending', 'error', cid)
        elif len(C.normalized(review['basis'])) < 20:
            issue('semantic_review_basis_too_generic', 'warning', cid)
        evidence = claim.get('evidence')
        if not isinstance(evidence, list):
            issue('invalid_evidence', 'error', cid)
            evidence = []
            claim['evidence'] = []
        if not evidence:
            issue('missing_evidence', 'error', cid)
        matched_direct, quoted, exact_quotes, normalized_quotes = 0, [], 0, 0
        for index, ev in enumerate(evidence):
            if not isinstance(ev, dict):
                issue('invalid_evidence_entry', 'error', cid, evidence_index=index)
                continue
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
            match = C.quote_match(excerpt, block['text'])
            if match is None:
                issue('quote_not_in_source_block', 'error', cid, evidence_index=index)
                continue
            if match == 'dehyphenated':
                issue('quote_matched_after_dehyphenation', 'info', cid, evidence_index=index)
                normalized_quotes += 1
            else:
                exact_quotes += 1
            actual_page = C.page_of(block)
            if ev.get('page') is not None and actual_page is not None and ev['page'] != actual_page:
                issue('evidence_page_mismatch', 'error', cid, evidence_index=index)
                continue
            if len(C.normalized(excerpt)) < 8:
                issue('very_short_evidence', 'warning', cid, evidence_index=index)
            if 'small_glyph_requires_visual_review' in (block.get('flags') or []):
                issue('small_glyph_visual_review', 'warning', cid, evidence_index=index)
            secondary_status = visibility.get(sid, {}).get(ev['block_id'])
            if secondary_status in ('not_seen', 'outside_page', 'partial', 'uncheckable', 'error'):
                issue('text_crosscheck_needs_review', 'warning', cid, evidence_index=index,
                      secondary_status=secondary_status)
            quoted.append(excerpt)
            if role == 'direct':
                matched_direct += 1
            elif role == 'contradicts':
                issue('contradictory_evidence', 'warning', cid, evidence_index=index)
        if not claim.get('section'):
            for ev in evidence:
                block = (usable_maps.get(ev.get('source_id'), {}).get('blocks', {})
                         .get(ev.get('block_id')) if isinstance(ev, dict) else None)
                if block and C.section_of(block):
                    claim['section'] = C.section_of(block)
                    break
        if not claim.get('section'):
            issue('section_unrecorded', 'info', cid)
        if quoted and not (C.has_cjk(joined_quotes := ' '.join(quoted)) and
                           (C.has_cjk(str(claim.get('subject') or '')) or
                            C.has_cjk(str(claim.get('object') or '')))):
            quote_tokens = set(C.content_tokens(joined_quotes))
            for field in ('subject', 'object'):
                value = claim.get(field)
                if not C.is_string(value):
                    continue
                absent = sorted({word for word in C.content_tokens(value)
                                 if word.isalpha() and word not in quote_tokens})
                if absent:
                    issue('entity_term_absent_from_quote', 'info', cid, field=field,
                          terms=absent[:6])
        sufficiency = CR.evidence_sufficiency(claim, quoted)
        claim['evidence_sufficiency'] = sufficiency
        if sufficiency['verdict'] != 'sufficient':
            issue('evidence_sufficiency_review',
                  'warning' if 'no_quote' in sufficiency['missing'] else 'info', cid,
                  verdict=sufficiency['verdict'], missing=sufficiency['missing'],
                  notes=sufficiency['notes'])
        if claim.get('status') == 'supported' and not matched_direct:
            issue('supported_without_direct_matched_evidence', 'error', cid)
        if claim.get('status') != 'supported':
            issue('claim_not_exported_as_supported', 'info', cid, status=claim.get('status'))
        if quoted and C.is_string(claim.get('text')):
            claim_numbers = claim['text'] + ' ' + json.dumps(qualifiers, ensure_ascii=False, sort_keys=True)
            missing_numbers = sorted(C.numbers(claim_numbers) - C.numbers(' '.join(quoted)))
            if missing_numbers:
                issue('numbers_not_in_evidence', 'warning', cid, numbers=missing_numbers)
            claim_text = str(claim.get('text') or '') + ' ' + (claim.get('subject') or '') + ' ' + (claim.get('object') or '')
            if not (C.has_cjk(claim_text) and not any(C.has_cjk(q) for q in quoted)):
                claim_tokens = set(C.content_tokens(claim_text))
                quote_tokens = set(C.content_tokens(' '.join(quoted)))
                if len(claim_tokens) >= 4:
                    coverage = len(claim_tokens & quote_tokens) / len(claim_tokens)
                    if coverage < 0.4:
                        issue('claim_terms_absent_from_quote', 'info', cid,
                              overlap=round(coverage, 2))
            if len(' '.join(quoted)) > 3 * len(str(claim.get('text') or '')) + 80:
                issue('evidence_longer_than_needed', 'info', cid)
        claim_text = claim.get('text') or ''
        hints = C.atomicity_hints(claim_text)
        granularity = CR.granularity_verdict(claim_text)
        claim['granularity'] = granularity
        if granularity['verdict'] == 'compound':
            issue('possible_compound_claim', 'warning', cid, hints=hints,
                  reasons=[reason['code'] for reason in granularity['reasons']],
                  split_candidates=granularity['split_candidates'])
        elif granularity['verdict'] == 'review':
            issue('claim_granularity_review', 'info', cid,
                  reasons=[reason['code'] for reason in granularity['reasons']])
        if all(C.is_string(claim.get(k)) for k in ('subject', 'relation', 'object')):
            base = (C.normalized(claim['subject']).casefold(), C.normalized(claim['relation']).casefold(),
                    C.normalized(claim['object']).casefold(), json.dumps(qualifiers, sort_keys=True, ensure_ascii=False))
            keys[base + (claim.get('polarity'),)].append(cid)
            opposites[(C.normalized(claim['subject']).casefold(),
                       C.normalized(claim['object']).casefold())].append(
                (cid, claim.get('relation'), claim.get('polarity')))
        new_issues = issues[first_issue:]
        resolutions = claim.get('resolved_warnings')
        resolutions = resolutions if isinstance(resolutions, dict) else {}
        unresolved = sorted({i['code'] for i in new_issues if i['code'] in REVIEW_CODES
                             and not (C.is_string(resolutions.get(i['code']))
                                      and len(C.normalized(resolutions[i['code']])) >= 20)})
        if unresolved:
            issue('review_findings_unresolved', 'warning', cid, codes=unresolved)
        blocking_errors = [i for i in new_issues if i['severity'] == 'error'
                           and i['code'] != 'semantic_review_pending']
        eligibility[cid] = (claim.get('status') == 'supported' and matched_direct > 0
                            and (exact_quotes + normalized_quotes) > 0 and not unresolved
                            and not blocking_errors)
    for ids in keys.values():
        if len(ids) > 1:
            issue('possible_duplicate_claims', 'warning', claim_ids=ids)
            for duplicate in ids[1:]:
                eligibility[duplicate] = False
                issue('duplicate_claim_not_exported', 'warning', duplicate, kept=ids[0])
    for group in opposites.values():
        if len(group) >= 2:
            directions = {UP_DIRECTION[r] for _, r, _ in group if r in UP_DIRECTION}
            polarities = {p for _, _, p in group}
            if len(directions) > 1 or {'positive', 'negative'} <= polarities:
                issue('possible_opposed_claims', 'warning', claim_ids=[cid for cid, _, _ in group])
    advisories = [i for i in issues if i['severity'] in ('info', 'warning')
                  and i['code'] in ADVISORY_CODES]
    errors = [i for i in issues if i['severity'] == 'error']
    return {'status': 'needs_review' if errors else ('review_findings' if issues else 'no_automated_findings'),
            'claim_count': len(work['claims']), 'eligible_draft_count': sum(eligibility.values()),
            'eligible': eligibility, 'issues': issues, 'advisory_findings': advisories,
            'error_count': len(errors),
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
        from urllib.parse import quote
        return 'https://doi.org/' + quote(doi.strip(), safe='/():;._-%')
    url = source.get('url')
    if isinstance(url, str):
        from urllib.parse import urlsplit
        parts = urlsplit(url)
        if parts.scheme in ('http', 'https') and parts.netloc and not re.search(r'[\x00-\x20<>"{}|^`\\]', url):
            return url
    digest = source.get('source_sha256')
    if isinstance(digest, str) and re.fullmatch(r'[a-fA-F0-9]{64}', digest):
        return 'urn:sha256:' + digest.lower()
    return 'urn:local-source:' + C.sha(json.dumps(source, sort_keys=True, ensure_ascii=False).encode('utf-8'))


def claim_quads(work, claim, sources, mappings):
    if not all(C.is_string(claim.get(k)) for k in ('subject', 'relation', 'object')):
        return None, []
    relation, _ = C.normalize_relation(claim['relation'])
    if relation == 'other':
        relation = 'other'
    used_ids = sorted({e['source_id'] for e in (claim.get('evidence') or [])})
    identity_input = {'claim': claim, 'sources': [sources[sid] for sid in used_ids if sid in sources],
                      'created_at': work.get('created_at'), 'extraction_agent': work.get('extraction_agent')}
    identity = C.sha(json.dumps(identity_input, sort_keys=True, ensure_ascii=False).encode('utf-8'))
    base = 'urn:local-nanopub:' + identity
    head, assertion, provenance, pubinfo = (base + ':' + name for name in ('head', 'assertion', 'provenance', 'pubinfo'))
    statement, subject, obj = base + ':statement', base + ':subject', base + ':object'
    predicate = LOCAL + 'relation:' + relation
    if relation == 'other':
        predicate += ':' + C.sha(C.normalized(claim.get('relation_detail')).casefold().encode('utf-8'))[:24]
    quads = []

    def add(s, p, o, graph, literal=False):
        quads.append({'subject': s, 'predicate': p,
                      'object': o if literal else o if str(o).startswith(('urn:', 'http')) else o,
                      'object_is_literal': bool(literal), 'graph': graph,
                      'claim_id': claim.get('id')})

    add(base, RDF + 'type', NP + 'Nanopublication', head)
    for prop, graph in (('hasAssertion', assertion), ('hasProvenance', provenance), ('hasPublicationInfo', pubinfo)):
        add(base, NP + prop, graph, head)
    add(statement, RDF + 'type', RDF + 'Statement', assertion)
    add(statement, RDF + 'subject', subject, assertion)
    add(statement, RDF + 'predicate', predicate, assertion)
    add(statement, RDF + 'object', claim['object'], assertion, True)
    add(statement, RDFS + 'label', claim['text'], assertion, True)
    add(subject, RDFS + 'label', claim['subject'], assertion, True)
    add(obj, RDF + 'type', LOCAL + 'Entity', assertion)
    add(obj, RDFS + 'label', claim['object'], assertion, True)
    # Direct domain-level triple in addition to the RDF reification above.
    add(subject, predicate, obj, assertion)
    add(predicate, RDFS + 'label', claim.get('relation_detail') or claim['relation'], assertion, True)
    add(statement, LOCAL + 'polarity', claim.get('polarity') or 'uncertain', assertion, True)
    for key, value in sorted((claim.get('qualifiers') or {}).items()):
        if value is not None and value != '':
            from urllib.parse import quote
            add(statement, LOCAL + 'qualifier:' + quote(str(key), safe=''),
                json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, (dict, list)) else str(value),
                assertion, True)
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
        if locator.get('section'):
            add(ev_uri, LOCAL + 'section', locator['section'], provenance, True)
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
    confidence = claim.get('confidence') or {}
    review = claim.get('semantic_review') or {}
    add(base, LOCAL + 'publicationStatus', 'local-unpublished-draft', pubinfo, True)
    if work.get('created_at'):
        add(base, DCT + 'created', work['created_at'], pubinfo, True)
    if work.get('extraction_agent'):
        add(base, DCT + 'creator', work['extraction_agent'], pubinfo, True)
    add(base, LOCAL + 'confidenceLevel', confidence.get('level') or 'unassessed', pubinfo, True)
    add(base, LOCAL + 'confidenceBasis', confidence.get('basis') or 'No basis recorded.', pubinfo, True)
    add(base, LOCAL + 'semanticReviewBasis',
        review.get('basis') or 'No explicit semantic review recorded.', pubinfo, True)
    resolutions = claim.get('resolved_warnings')
    if isinstance(resolutions, dict):
        for code, explanation in sorted(resolutions.items()):
            if C.is_string(explanation):
                add(base, LOCAL + 'reviewResolution',
                    json.dumps({'code': code, 'explanation': explanation}, ensure_ascii=False, sort_keys=True),
                    pubinfo, True)
    return base, quads


def quads_to_lines(quads):
    """Render quad records as N-Quads text (one quad per line)."""
    lines = []
    for quad in quads:
        literal = ' ' + lit(quad['object']) if quad.get('object_is_literal') else ' ' + iri(quad['object'])
        lines.append(f"{iri(quad['subject'])} {iri(quad['predicate'])}{literal} {iri(quad['graph'])} .")
    return lines


def export_drafts(work, mappings, out_dir, visibility=None, emit_nq=False):
    """Audit, then write audit/claims/nq drafts. Returns (audit, draft_ids)."""
    result = audit(work, mappings, visibility)
    sources = {item['id']: item for item in work['sources']}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    draft_quads, draft_ids, resolved_locations = [], {}, {}
    for claim in work['claims']:
        locations = []
        for evidence in claim.get('evidence') or []:
            if not isinstance(evidence, dict):
                continue
            sid, bid = evidence.get('source_id'), evidence.get('block_id')
            source_blocks = mappings.get(sid, {}).get('blocks', {}) if isinstance(sid, str) else {}
            block = source_blocks.get(bid, {}) if isinstance(bid, str) else {}
            locator = dict(block.get('locator') or {})
            locations.append({'source_id': sid, 'block_id': bid, 'locator': locator or None,
                              'quote_role': evidence.get('role')})
        resolved_locations[claim['id']] = locations
        if result['eligible'].get(claim['id']):
            nano_id, quads = claim_quads(work, claim, sources, mappings)
            if not nano_id:
                continue
            draft_ids[claim['id']] = nano_id
            draft_quads.extend(quads)
    output = {'schema_version': 'evidence-nanopub-result/v1', 'source_work': Path(str(work.get('_path', 'work.json'))).name,
              'case_id': work.get('case_id'), 'sources': work['sources'], 'claims': work['claims'],
              'scope': work.get('scope'), 'unresolved': work.get('unresolved'), 'draft_ids': draft_ids,
              'resolved_locations': resolved_locations, 'audit_status': result['status']}
    C.write_json(out_dir / 'audit.json', result)
    C.write_json(out_dir / 'claims.json', output)
    # Line-oriented companions are written to the work directory only: two hosts have now
    # rejected a text file for its extension (.nq in attempt 132140, .jsonl in attempt 133608),
    # so everything that is delivered is .json/.md/.py/.txt.
    C.write_json(out_dir / 'claims.rows.json',
                 [{'claim': claim, 'draft_id': draft_ids.get(claim['id']),
                   'sources': [sources[sid] for sid in sorted({ev.get('source_id')
                                                               for ev in (claim.get('evidence') or [])
                                                               if isinstance(ev, dict)
                                                               and isinstance(ev.get('source_id'), str)
                                                               and ev['source_id'] in sources})],
                   'resolved_locations': resolved_locations[claim['id']]}
                  for claim in work['claims']])
    # The quad graph is a JSON array of quad records; scripts/quads_to_nq.py renders N-Quads
    # from it, and --nq writes raw N-Quads for local use.
    C.write_json(out_dir / 'nanopubs.quads.json', draft_quads)
    nq_path = out_dir / 'nanopubs.nq'
    if emit_nq:
        lines = quads_to_lines(draft_quads)
        nq_path.write_text('\n'.join(lines) + ('\n' if lines else ''), encoding='utf-8')
    else:
        for stale in ('nanopubs.nq', 'nanopubs.quads.jsonl', 'claims.jsonl'):
            leftover = out_dir / stale
            if leftover.exists():
                leftover.unlink()
    return result, draft_ids


def _result_section(section, top_section=None):
    if not section:
        return None
    text = str(section or '').casefold()
    parent = str(top_section or '').casefold()
    keys = ('result', 'finding', 'discussion', 'abstract', 'conclusion', 'summary',
            '\u7ed3\u679c', '\u8ba8\u8bba', '\u6458\u8981', '\u7ed3\u8bba', '\u53d1\u73b0')
    return any(key in text or key in parent for key in keys)


def coverage(work, mappings):
    """How much substantive result text is bound to at least one claim."""
    claimed_blocks = defaultdict(set)
    for claim in work.get('claims', []):
        for ev in claim.get('evidence') or []:
            if not isinstance(ev, dict):
                continue
            sid, bid = ev.get('source_id'), ev.get('block_id')
            if isinstance(sid, str) and isinstance(bid, str):
                claimed_blocks[sid].add(bid)
    blocks = [(sid, block) for sid, mapping in mappings.items() for block in mapping['blocks'].values()]
    has_sections = any(C.section_of(block) for _, block in blocks)
    rows = []
    by_section = defaultdict(lambda: {'blocks': 0, 'covered': 0})
    for sid, block in blocks:
        if not C.is_usable_block(block):
            continue
        text = block['text']
        if len(text) < 140:
            continue
        section = C.section_of(block) or 'unrecorded'
        parent = C.top_section_of(block) or section
        if has_sections and not (_result_section(section, parent) or section == 'unrecorded'):
            continue
        if not C.RESULT_HINT.search(text):
            continue
        by_section[section]['blocks'] += 1
        covered = block['id'] in claimed_blocks.get(sid, set())
        if covered:
            by_section[section]['covered'] += 1
        else:
            sentences = C.split_sentences(text)
            rows.append({'source_id': sid, 'block_id': block['id'], 'page': C.page_of(block),
                         'section': section, 'top_section': parent, 'why': 'result_signal',
                         'sentence': (sentences[0] if sentences else text)[:220]})
    eligible = sum(v['blocks'] for v in by_section.values())
    covered = sum(v['covered'] for v in by_section.values())
    return {'eligible_blocks': eligible, 'covered_blocks': covered,
            'covered_ratio': round(covered / eligible, 3) if eligible else None,
            'sections': {k: dict(v) for k, v in sorted(by_section.items())},
            'uncovered_result_candidates': rows[:40],
            'note': 'Heuristic inventory of result-like blocks in result/discussion/abstract sections; a missing '
                    'claim is not proof that a sentence is required. Use it to choose scope or declare what was skipped.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    start = sub.add_parser('init', help='Create a blank work file from actual source maps.')
    start.add_argument('--map', action='append', default=[], help='source-id=path; repeat for multiple sources')
    start.add_argument('--case', type=Path, help='Optional /input/case.json for case_id and source metadata.')
    start.add_argument('--case-id', help='Case identifier when case.json omits it; never invent one silently.')
    start.add_argument('--out', type=Path, required=True)
    check = sub.add_parser('check-export', help='Check filled claims and write JSON, JSONL and local N-Quads drafts.')
    check.add_argument('work', type=Path)
    check.add_argument('--map', action='append', default=[], help='source-id=path; repeat for multiple sources')
    check.add_argument('--visibility', action='append', default=[], help='Optional source-id=secondary-text-report path')
    check.add_argument('--out-dir', type=Path, required=True)
    check.add_argument('--nq', action='store_true',
                       help='Also write raw N-Quads (nanopubs.nq). Off by default so hosts that allowlist '
                            'text extensions do not reject the bundle.')
    cov = sub.add_parser('coverage', help='Report substantive blocks with no bound claim and section coverage.')
    cov.add_argument('work', type=Path)
    cov.add_argument('--map', action='append', default=[])
    cov.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        mappings = C.load_maps(args.map)
        input_paths = {Path(item.split('=', 1)[1]).resolve() for item in args.map if '=' in item}
        if args.command == 'init':
            if args.out.resolve() in input_paths or args.out.exists():
                raise ValueError('Output already exists or would overwrite a source map.')
            case = C.read_json(args.case) if args.case else None
            work = init_work(mappings, case)
            if args.case_id:
                work['case_id'] = args.case_id
            C.write_json(args.out, work)
            print(f'Initialized {len(work["sources"])} source(s): {args.out}')
            return
        work = C.read_json(args.work)
        work['_path'] = str(args.work)
        if args.command == 'coverage':
            report = coverage(work, mappings)
            C.write_json(args.out, report)
            print(f"Coverage: {report['covered_blocks']}/{report['eligible_blocks']} substantive blocks "
                  f"covered ({report['covered_ratio']}); {len(report['uncovered_result_candidates'])} result-like "
                  f"block(s) unbound; {args.out}")
            return
        input_paths.add(args.work.resolve())
        for entry in args.visibility:
            if '=' in entry:
                input_paths.add(Path(entry.split('=', 1)[1]).resolve())
        targets = [args.out_dir / name for name in ('audit.json', 'claims.json', 'claims.rows.json',
                                                    'nanopubs.quads.json', 'nanopubs.nq')]
        if any(target.resolve() in input_paths for target in targets):
            raise ValueError('Output would overwrite an input.')
        visibility = load_visibility(args.visibility, mappings)
        result, draft_ids = export_drafts(work, mappings, args.out_dir, visibility,
                                          emit_nq=getattr(args, 'nq', False))
        print(f'Checked {len(work["claims"])} claims; {len(draft_ids)} local RDF draft(s); '
              f'{len(result["issues"])} finding(s) ({result["error_count"]} error): {args.out_dir}')
    except (ValueError, OSError, UnicodeError, TypeError, KeyError) as exc:
        sys.exit(f'Nanopublication workflow failed: {exc}')


if __name__ == '__main__':
    main()