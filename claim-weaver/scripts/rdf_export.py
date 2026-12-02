"""Serialize scoped statements as unsigned local four-graph TriG drafts."""
import hashlib
import json
from urllib.parse import quote

PREFIXES = '''@prefix np: <http://www.nanopub.org/nschema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix cw: <urn:claim-weaver:vocab:> .
'''


def literal(value):
    return json.dumps(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True), ensure_ascii=False)


def export(ledger, report):
    lines, ids = [PREFIXES], {}
    sources = {s['id']: s for s in ledger['sources']}
    for c in ledger['claims']:
        cid = c['id']
        if not report['eligible'].get(cid):
            continue
        evidence = report['resolved_evidence'][cid]
        metadata = [sources[s] for s in sorted({e['source_id'] for e in evidence})]
        payload = {'claim': c, 'evidence': evidence, 'sources': metadata,
                   'extractor': ledger['extractor'], 'case_id': ledger['case_id'], 'format': 'claim-weaver/trig/1'}
        h = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')).hexdigest()
        uri = 'urn:claim-weaver:sha256:' + h
        ids[cid] = uri

        def u(suffix=''):
            return '<' + uri + suffix + '>'

        lines.extend([f"{u('#head')} {{", f"  {u()} a np:Nanopublication ; np:hasAssertion {u('#assertion')} ;",
                      f"    np:hasProvenance {u('#provenance')} ; np:hasPublicationInfo {u('#pubinfo')} .", "}",
                      f"{u('#assertion')} {{", f"  {u('#statement')} a rdf:Statement ;",
                      f"    rdf:subject {u('#subject')} ; rdf:predicate <urn:claim-weaver:relation:{quote(c['relation'], safe='')}> ;",
                      f"    rdf:object {u('#object')} ; cw:text {literal(c['text'])} ;",
                      f"    cw:polarity {literal(c['polarity'])} ; cw:qualifiers {literal(c['qualifiers'])} .",
                      f"  {u('#subject')} cw:label {literal(c['subject'])} .",
                      f"  {u('#object')} cw:label {literal(c['object'])} ."])
        if c.get('relation_detail'):
            lines.append(f"  {u('#statement')} cw:relationDetail {literal(c['relation_detail'])} .")
        lines.extend(['}', f"{u('#provenance')} {{"])
        for idx, e in enumerate(evidence):
            s = sources[e['source_id']]
            source_uri = '<urn:sha256:' + s['file_sha256'] + '>'
            eu = u(f'#evidence-{idx}')
            lines.extend([f"  {u('#assertion')} prov:wasDerivedFrom {eu} .",
                          f"  {eu} prov:wasDerivedFrom {source_uri} ; cw:quote {literal(e['quote'])} ;",
                          f"    cw:locator {literal(e['locator'])} ; cw:blockId {literal(e['block_id'])} ;",
                          f"    cw:offsets {literal([e['start'],e['end']])} ; cw:role {literal(e['role'])} .",
                          f"  {source_uri} cw:metadata {literal(s)} ."])
            if s.get('doi'):
                lines.append(f"  {source_uri} dct:identifier {literal('https://doi.org/' + s['doi'])} .")
        lines.extend(['}', f"{u('#pubinfo')} {{",
                      f"  {u()} dct:creator {literal(ledger['extractor'])} ; cw:state \"unsigned-unpublished-draft\" ;",
                      f"    cw:identifierScheme \"Local payload SHA-256; not a Trusty URI\" ;",
                      f"    cw:confidence {literal(c['confidence'])} ; cw:review {literal(c['review'])} .", '}'])
    return '\n'.join(lines) + '\n', ids
