#!/usr/bin/env python3
"""Self-test for the evidence-nanopublication skill.

Runs offline on synthetic text and, when PyMuPDF is available, an image-only PDF.
It checks the promises the documentation makes: exact quotation, page/section
location, contract mismatch reporting, rejection of compound/duplicate/opposed
records, dehyphenation tolerance, OCR intake, and no-text-layer handling.
A pass means the tooling behaves; it does not mean any scientific claim is true.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import np_common as C
import np_prepare as P
import np_result as R
import nanopub_workflow as W
import build_ocr_map as O

PASS, FAIL, SKIP = [], [], []


def check(name, condition, detail=''):
    (PASS if condition else FAIL).append(name)
    print(('PASS ' if condition else 'FAIL ') + name + (f' :: {detail}' if detail and not condition else ''))


def _quads(directory):
    """Read the quad graph written by export_drafts (a JSON array)."""
    return json.loads((Path(directory) / 'nanopubs.quads.json').read_text(encoding='utf-8'))


def skip(name, why):
    SKIP.append(name)
    print(f'SKIP {name} :: {why}')


SOURCE = """Abstract
We tested a quadruped assay on 42 pigs. Body weight increased by 12% in the treated group
compared with control (p = 0.03), and the assay detected viral RNA in 9 of 42 samples.

Results
The treated group gained more weight than the control group at day 14.
The assay detected PEDV in 9 of 42 fecal samples from the outbreak farm.
No detectable change in temperature was observed between groups.

References
1. Example reference. Journal 2020; 12: 1-10.
"""


def tiny_case(path, strict=True):
    case = {
        'case_id': 'selftest-case',
        'paper': {'title': 'Selftest synthetic study', 'authors': ['Test Author'], 'year': 2026,
                  'doi': '10.0000/selftest.2026'},
        'output_contract': {
            'type': 'object',
            'required': ['case_id', 'status', 'claims'],
            'properties': {
                'case_id': {'type': 'string'},
                'status': {'type': 'string', 'enum': ['success', 'partial', 'failed']},
                'claims': {'type': 'array', 'minItems': 1,
                           'items': {'type': 'object', 'required': ['claim_id', 'text', 'evidence']}},
            },
        },
    }
    if not strict:
        case['output_contract']['properties']['summary'] = {'type': 'string'}
        case['output_contract']['required'].append('summary')
    path.write_text(json.dumps(case), encoding='utf-8')
    return case


def claim(cid, text, subject, relation, obj, quote, block, page=None, status='supported'):
    return {'id': cid, 'text': text, 'subject': subject, 'relation': relation, 'object': obj,
            'polarity': 'positive', 'qualifiers': {}, 'status': status,
            'evidence': [{'source_id': 'paper1', 'block_id': block, 'quote': quote,
                          'page': page, 'role': 'direct'}],
            'confidence': {'level': 'medium', 'basis': 'Direct quotation compared with the claim.'},
            'semantic_review': {'status': 'reviewed', 'basis': 'Subject, direction and numbers compared with the block.'}}


def main():
    base = Path(os.environ.get('NANOPUB_SELFTEST_DIR') or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    temp = base / ('nanopub-selftest-' + os.urandom(4).hex())
    temp.mkdir()
    try:
        src = temp / 'paper.txt'
        src.write_text(SOURCE, encoding='utf-8')
        import build_source_map as B
        mapping = B.from_text(SOURCE, src.name)
        C.write_json(temp / 'map.json', mapping)
        blocks = {b['id']: b for b in mapping['blocks']}
        map_sha = C.sha_file(temp / 'map.json')
        check('text map has blocks', len(blocks) >= 4, str(len(blocks)))
        check('text map records char offsets', all('char_start' in b['locator'] for b in blocks.values()))
        check('text map records sections', any(b['locator'].get('section') for b in blocks.values()))

        work = W.init_work({'paper1': {'map': mapping, 'sha256': map_sha,
                                       'blocks': blocks, 'path': str(temp / 'map.json')}})
        work['case_id'] = 'selftest-case'
        work['sources'][0].update({'title': 'Selftest synthetic study', 'authors': ['Test Author'],
                                   'year': 2026, 'version': 'synthetic', 'doi': '10.0000/selftest.2026'})
        rows = P.candidate_rows({'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}}, max_rows=20)
        check('candidates produced', len(rows) >= 3, str(len(rows)))
        check('candidates carry verbatim quotes', all(r['quote'] in blocks[r['block_id']]['text'] for r in rows))
        cand_path = temp / 'candidates.jsonl'
        P.write_candidates(rows, cand_path)

        # Claims: one good, one compound, one duplicate, one opposite direction, one number mismatch.
        treat = next(r for r in rows if 'gained more weight' in r['quote'].lower())
        detect = next(r for r in rows if 'detected PEDV' in r['quote'])
        good = {'candidate_ids': [treat['candidate_id']],
                'text': 'The treated group gained more weight than the control group at day 14.',
                'subject': 'treated group', 'relation': 'increases', 'object': 'weight gain at day 14',
                'qualifiers': {'time': 'day 14'}, 'status': 'supported',
                'confidence_basis': 'Direct group comparison in the quoted sentence.',
                'review': 'Compared group direction and timepoint with the quote.'}
        compound = dict(good, text='The treated group gained more weight at day 14 and the assay detected PEDV.',
                        subject='treated group', relation='increases', object='weight gain')
        number = dict(good, text='The treated group gained 19% more weight at day 14.',
                      qualifiers={'change': '19%'})
        dup = dict(good)
        work['claims'] = []
        P.assemble(work, {r['candidate_id']: r for r in rows}, [good, compound, number, dup])
        check('assemble adds claims with exact quotes',
              len(work['claims']) == 4 and all(c['evidence'][0]['quote'] in blocks[c['evidence'][0]['block_id']]['text']
                                                for c in work['claims']))

        result = W.audit(work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}})
        codes = [i['code'] for i in result['issues']]
        check('compound claim flagged', 'possible_compound_claim' in codes)
        check('number mismatch flagged', 'numbers_not_in_evidence' in codes)
        check('duplicate claims flagged', 'possible_duplicate_claims' in codes)
        check('audit keeps errors at zero for valid structure', result['error_count'] == 0, str(result['error_count']))

        # Opposed direction
        opp = dict(work['claims'][0], id='C05',
                   text='The treated group lost weight compared with the control group.',
                   relation='decreases', object='weight gain at day 14')
        work['claims'].append(opp)
        result2 = W.audit(work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}})
        check('opposed direction flagged', 'possible_opposed_claims' in [i['code'] for i in result2['issues']])

        # Dehyphenated quotation tolerance
        block = next(b for b in blocks.values() if len(b['text']) > 60)
        target = block['text']
        cut = next(i for i in range(20, min(60, len(target) - 5))
                   if target[i - 1].isalpha() and target[i].islower())
        hyphenated = target[:cut] + '\u00ad\n' + target[cut:cut + 40]
        probe_quote = target[:cut] + target[cut:cut + 40]
        check('dehyphenated match accepted',
              C.quote_match(probe_quote, hyphenated) == 'dehyphenated')

        # Contract pass and mismatch
        case = tiny_case(temp / 'case.json', strict=True)
        good_work = {'schema_version': C.SCHEMA_WORK, 'case_id': 'selftest-case', 'sources': work['sources'],
                     'claims': [work['claims'][0]], 'unresolved': [], 'result_fields': {}, 'claim_fields': {},
                     'run': {}, 'created_at': '2026-01-01T00:00:00+00:00'}
        built = R.build(good_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}},
                        temp / 'out', case=case)
        check('result.json written', (temp / 'out' / 'result.json').exists())
        check('result has case_id and claims', built['case_id'] == 'selftest-case' and len(built['claims']) == 1)
        check('contract check passes', not (built.get('contract_check') or {}).get('failures'),
              str((built.get('contract_check') or {}).get('failures')))
        case_bad = tiny_case(temp / 'case_bad.json', strict=False)
        bad_report = R.contract_report(case_bad, built)
        check('contract mismatch reported', any(f['kind'] == 'required' for f in bad_report['failures']))

        # Nested contract shapes and allOf / local $ref
        nested = {'allOf': [{'type': 'object', 'required': ['summary']}],
                  'definitions': {'summary': {'type': 'object', 'required': ['text']}},
                  'properties': {'summary': {'$ref': '#/definitions/summary'}}}
        nested_failures = R.validate({'case_id': 'x', 'summary': {}}, nested, root=nested)
        check('nested contract/allOf/$ref reported',
              any(f['path'].endswith('summary') for f in nested_failures), str(nested_failures))
        file_manifest = R.contract_report({'output_contract': ['result.json', 'audit.json']}, {})
        check('file manifest is not mistaken for required fields', not file_manifest['failures'])

        # Relation aliases must not silently invalidate documented values.
        relation, _ = C.normalize_relation('detects')
        check('documented relation accepted', relation == 'detects', relation)

        # A malformed claim must degrade to an issue, never crash the audit.
        malformed = json.loads(json.dumps(good_work))
        malformed['claims'][0]['subject'] = ''
        malformed_audit = W.audit(malformed, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}})
        check('empty subject reported, not raised',
              'missing_claim_field' in [i['code'] for i in malformed_audit['issues']]
              and malformed_audit['error_count'] >= 1)

        # Duplicate claims stay in the audit but only the first is exported.
        dup_work = json.loads(json.dumps(good_work))
        dup_work['claims'].append(json.loads(json.dumps(good_work['claims'][0])))
        dup_work['claims'][1]['id'] = 'C02'
        dup_audit, dup_ids = W.export_drafts(dup_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}},
                                             temp / 'dup-out')
        check('duplicate claim not exported twice',
              len(dup_ids) == 1 and 'duplicate_claim_not_exported' in [i['code'] for i in dup_audit['issues']],
              str(dup_ids))
        dup_built = R.build(dup_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}},
                            temp / 'dup-result', audit=dup_audit, drafts={'draft_ids': dup_ids})
        check('duplicate suppressed from result with an explicit note',
              len(dup_built['claims']) == 1 and dup_built['suppressed_duplicates'] == ['C02']
              and any('duplicate claim' in line for line in dup_built['limitations']))

        # Direct subject-relation-object triple in the assertion graph.
        dup_quads = _quads(temp / 'dup-out')
        check('assertion graph has a direct relation triple',
              any(str(q['predicate']).endswith('relation:increases')
                  and str(q['subject']).endswith(':subject')
                  and str(q['object']).endswith(':object') for q in dup_quads),
              str(dup_quads[:2]))

        # Advisory glyph/cross-check notes must not block an otherwise exact draft.
        advisory_work = json.loads(json.dumps(good_work))
        advisory_work['claims'][0]['evidence'][0]['page'] = None
        advisory_audit, advisory_ids = W.export_drafts(
            advisory_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}}, temp / 'advisory-out')
        check('advisory finding does not block exact draft',
              len(advisory_ids) == 1 and not advisory_audit['error_count'], str(advisory_ids))

        # Scanned PDF (image only)
        try:
            import pymupdf as fitz
            import extract_pymupdf_map as E
            pdf = temp / 'scanned.pdf'
            doc = fitz.open()
            page = doc.new_page()
            pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), 0)
            pix.clear_with(200)
            page.insert_image(page.rect, pixmap=pix)
            doc.save(pdf)
            doc.close()
            scanned = E.extract(pdf, temp / 'scanned.json')
            check('image-only PDF reported as no_text_layer', scanned['extraction_status'] == 'no_text_layer',
                  scanned['extraction_status'])
        except (ImportError, AttributeError, TypeError, ValueError) as exc:
            skip('image-only PDF check', f'PyMuPDF unavailable or API mismatch: {exc}')

        # OCR intake
        ocr = temp / 'ocr.txt'
        ocr.write_text('--- PAGE 1 ---\nResults\nWeight rose by 12% (p = 0.03).\n', encoding='utf-8')
        pages = O.split_pages(ocr.read_text(encoding='utf-8'))
        ocr_map = O.build(pages, 'ocr-demo')
        check('OCR map keeps page numbers', ocr_map['blocks'][0]['locator']['page'] == 1)
        check('OCR map is marked as OCR', ocr_map['extraction_status'] == 'ocr_text')

        # BOM tolerance
        bom = temp / 'bom.json'
        bom.write_bytes(b'\xef\xbb\xbf' + b'{"case_id": "bom"}')
        check('BOM JSON read', C.read_json(bom)['case_id'] == 'bom')

        # Quad graph shape (JSON Lines by default; raw N-Quads only on request)
        drafts, ids = W.export_drafts(good_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}},
                                      temp / 'drafts')
        quads = _quads(temp / 'drafts')
        joined = json.dumps(quads, ensure_ascii=False)
        check('quad graph has head/assertion/provenance/publication graphs',
              all(part in joined for part in ('hasAssertion', 'hasProvenance', 'hasPublicationInfo')))
        check('quad graph is local and unsigned',
              'local-unpublished-draft' in joined and 'Trusty' not in joined)
        check('default draft output has no .nq or .jsonl file',
              not (temp / 'drafts' / 'nanopubs.nq').exists()
              and not (temp / 'drafts' / 'nanopubs.quads.jsonl').exists()
              and (temp / 'drafts' / 'nanopubs.quads.json').exists())
        delivered = {p.suffix.lower() for p in (temp / 'drafts').iterdir() if p.is_file()}
        check('every delivered artefact uses an allowed extension',
              delivered <= {'.json', '.md', '.py', '.txt'}, str(delivered))
        W.export_drafts(good_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}},
                        temp / 'drafts-nq', emit_nq=True)
        nq_text = (temp / 'drafts-nq' / 'nanopubs.nq').read_text(encoding='utf-8')
        check('--nq still renders valid N-Quads lines',
              nq_text.strip().endswith('.') and 'hasAssertion' in nq_text)

        # Criteria: guards that must not fire, and cases that must.
        import np_criteria as CR
        verdict = lambda text: CR.granularity_verdict(text)['verdict']
        check('compound coordination is caught',
              verdict('Treatment A increased X and decreased Y.') == 'compound')
        check('range construct is not split',
              verdict('Samples were stored between 3 and 5 days at 4 C.') == 'atomic')
        check('coordinated noun list is not split',
              verdict('PEDV, TGEV and PDCoV were detected in the panel.') == 'atomic')
        check('hedge is a review note, not a rewrite',
              verdict('The method may improve detection in field samples.') == 'review')
        check('meta-absence split is not compound',
              verdict('The authors propose X; the mechanism is unknown.') == 'review')
        check('protocol enumeration stays review',
              verdict('Mice were dosed at 20 mg/kg and housed ten per group for 21 days.') == 'review')

        # Criteria: sufficiency grades
        sufficient = CR.evidence_sufficiency(
            {'text': 'Viral load fell by 2.1 log10 copies/mL.',
             'subject': 'viral load', 'object': '2.1 log10 copies/mL'},
            ['Viral load fell by 2.1 log10 copies/mL at day 7.'])
        check('sufficiency accepts an anchored quote', sufficient['verdict'] == 'sufficient',
              str(sufficient))
        thin = CR.evidence_sufficiency(
            {'text': 'Viral load fell by 2.9 log10 copies/mL.', 'subject': 'viral load',
             'object': '2.9 log10 copies/mL'},
            ['Viral load fell by 2.1 log10 copies/mL at day 7.'])
        check('sufficiency flags an absent number', 'numbers' in thin['missing'], str(thin))
        padded = CR.evidence_sufficiency(
            {'text': 'Viral load fell.', 'subject': 'viral load', 'object': 'fall'},
            ['A long preamble ' * 20 + 'viral load fell by 2.1 log10 copies/mL at day 7.'])
        check('sufficiency flags a padded quote', padded['verdict'] == 'padded', str(padded))

        # Sentence spans must not shift when the text contains decimals or abbreviations.
        decimals = 'Values were 1.21 and 3.4 in total. Body weight did not differ (p = 0.62).'
        spans = C.sentence_spans(decimals)
        check('sentence spans stay aligned around decimals',
              [decimals[a:b] for a, b in spans][1].startswith('Body weight'),
              str([decimals[a:b] for a, b in spans]))

        # A contract-less run still reports a check, and does not claim one it did not do.
        no_case = R.build(good_work, {'paper1': {'map': mapping, 'sha256': map_sha, 'blocks': blocks}},
                          temp / 'no-case-out')
        check('contract_check is present without case.json',
              isinstance(no_case.get('contract_check'), dict)
              and no_case['contract_check'].get('found') is False)
        check('verification block counts locators and drafts',
              isinstance(no_case.get('verification'), dict)
              and no_case['verification']['locators']['claims_total'] >= 1)

        # Deterministic timestamps
        import os as _os
        previous = _os.environ.get('NANOPUB_DETERMINISTIC')
        _os.environ['NANOPUB_DETERMINISTIC'] = '1'
        try:
            first = R.build(good_work, {'paper1': {'map': mapping, 'sha256': map_sha,
                                                   'blocks': blocks}}, temp / 'det-a')
            second = R.build(good_work, {'paper1': {'map': mapping, 'sha256': map_sha,
                                                    'blocks': blocks}}, temp / 'det-b')
            check('deterministic flag pins timestamps',
                  first['generated_at'] == second['generated_at'] == '1970-01-01T00:00:00+00:00')
            check('deterministic runs are byte-identical',
                  (temp / 'det-a' / 'result.json').read_bytes()
                  == (temp / 'det-b' / 'result.json').read_bytes())
        finally:
            if previous is None:
                _os.environ.pop('NANOPUB_DETERMINISTIC', None)
            else:
                _os.environ['NANOPUB_DETERMINISTIC'] = previous

        # Preflight must reject the extension that already cost one attempt.
        import preflight as PF
        risky = temp / 'risky'
        risky.mkdir(exist_ok=True)
        (risky / 'nanopubs.nq').write_text('<a> <b> <c> <d> .\n', encoding='utf-8')
        (risky / 'claims.jsonl').write_text('{}\n', encoding='utf-8')
        summary, problems, _, _ = PF.scan(risky, PF.DEFAULT_ALLOWED)
        blocked = {p['path'] for p in problems if p['code'] == 'risky_extension'}
        check('preflight blocks .nq and .jsonl resources',
              blocked == {'nanopubs.nq', 'claims.jsonl'}, str(blocked))

        # Quad JSONL -> N-Quads round trip
        import quads_to_nq as Q
        quads = _quads(temp / 'drafts')
        rendered = Q.render(quads[:2])
        check('quads_to_nq renders one N-Quads line per quad',
              len(rendered.strip().splitlines()) == 2
              and all(line.endswith(' .') and line.startswith('<') for line in rendered.strip().splitlines()),
              rendered[:120])

        # Text maps must carry a page number, or an integer-page contract fails.
        import build_source_map as B
        text_map = B.from_text('--- PAGE 1 ---\nTitle here.\n\nResults\nMean weight rose by 12% in the cohort.\n', 't.txt')
        check('text map carries page and paragraph',
              all('page' in b['locator'] for b in text_map['blocks'])
              and any(b['locator'].get('paragraph') for b in text_map['blocks']))

        # Documented examples agree with the structural checker
        import check_examples
        problems, count = check_examples.validate()
        check('atomicity examples match checker expectations', not problems, '; '.join(problems[:3]))
        check('atomicity example set covers 24 cases', count == 24, str(count))

        # init refuses to overwrite
        try:
            W.C.write_json(temp / 'exists.json', {'x': 1})
            sys.argv = ['nanopub_workflow.py', 'init', '--map', f'paper1={temp / "map.json"}',
                        '--out', str(temp / 'exists.json')]
            raised = False
            try:
                W.main()
            except SystemExit as exc:
                raised = exc.code != 0
            check('init refuses to overwrite', raised)
        except Exception:
            check('init refuses to overwrite', False)
    finally:
        shutil.rmtree(temp, ignore_errors=True)
    print(f'\n{len(PASS)} passed, {len(FAIL)} failed, {len(SKIP)} skipped')
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(main())