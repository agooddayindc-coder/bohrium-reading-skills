"""Behavioral integrity tests on fictional sources; no official scoring claims."""
import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_map import map_source, load_maps, initialize, read_json, write_json
from audit import audit, CHECKS
from claim_weaver import produce
from contract import validate_case
from rdf_export import export


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'source.txt'
        self.text = 'At 25 °C, material L had a conductivity of 7 S/m under nitrogen.'
        self.source.write_text(self.text + '\n', encoding='utf-8')
        self.mp = self.root / 'source.json'
        write_json(self.mp, map_source(self.source, 'p1'))
        self.maps = load_maps(['p1=' + str(self.mp)])
        self.work = initialize('fictional-case', self.maps)
        self.work['sources'][0].update(title='Fictional source', authors=['Fixture Author'], year=2026,
                                      version='synthetic', metadata_note='Fictional, not a real paper')
        self.work['scope'] = 'Extract one conductivity finding'
        self.claim = {'id': 'C1', 'text': self.text, 'subject': 'material L conductivity', 'relation': 'measured_as',
                      'object': '7 S/m', 'polarity': 'positive', 'qualifiers': {'temperature': '25 °C', 'environment': 'nitrogen'},
                      'status': 'supported', 'evidence': [{'source_id': 'p1', 'block_id': 'l000001', 'start': 0,
                                                         'end': len(self.text), 'quote': self.text, 'role': 'direct'}],
                      'confidence': {'level': 'medium', 'basis': 'Fictional sentence states the measured value and conditions.'},
                      'review': {'reviewer': 'Synthetic test fixture', 'checks': {
                          'atomicity': 'One conductivity measurement.',
                          'subject_direction': 'Material L is the measured subject.',
                          'polarity': 'The statement reports a positive measurement, not a negated observation.',
                          'quantities_units': '7 S/m and 25 °C match the exact source sentence.',
                          'scope': 'Nitrogen and temperature are retained.',
                          'evidence_sufficiency': 'The sentence supplies subject, value, units and conditions.'}}}
        self.work['claims'] = [self.claim]
        self.work['coverage'] = [{'requirement': 'conductivity finding', 'status': 'covered', 'claim_ids': ['C1'], 'basis': 'C1 binds the required finding.'}]

    def report(self):
        return audit(self.work, self.maps)

    def codes(self):
        return {f['code'] for f in self.report()['findings']}

    def test_exact_source_is_eligible_and_audit_is_nonmutating(self):
        before = copy.deepcopy(self.work)
        report = self.report()
        self.assertTrue(report['valid'])
        self.assertTrue(report['eligible']['C1'])
        self.assertEqual(before, self.work)

    def test_changed_quote_is_blocked(self):
        self.claim['evidence'][0]['quote'] = self.text.replace('7 S/m', '70 S/m')
        self.assertIn('evidence_quote', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_changed_claim_number_cannot_pass_by_reusing_a_true_quote(self):
        self.claim['text'] = self.text.replace('7 S/m', '70 S/m')
        self.assertIn('unbound_numeric_token', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_equivalent_decimal_notation_is_not_rejected(self):
        self.claim['text'] = self.text.replace('7 S/m', '7.0 S/m')
        self.assertNotIn('unbound_numeric_token', self.codes())

    def test_changed_structured_object_number_is_blocked(self):
        self.claim['object'] = '70 S/m'
        self.assertIn('unbound_numeric_token', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_changed_qualifier_number_is_blocked(self):
        self.claim['qualifiers']['temperature'] = '250 °C'
        self.assertIn('unbound_numeric_token', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_inferred_calculation_is_retained_without_supported_export(self):
        self.claim['text'] = 'The derived conductivity was 70 S/m.'
        self.claim['status'] = 'inferred'
        self.assertNotIn('unbound_numeric_token', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_wrong_offsets_are_blocked_even_with_same_quote(self):
        self.claim['evidence'][0]['start'] = 1
        self.assertIn('evidence_quote', self.codes())

    def test_boolean_is_not_a_character_offset(self):
        self.claim['evidence'][0]['start'] = False
        self.assertIn('evidence_offset', self.codes())

    def test_out_of_range_interval_is_blocked(self):
        self.claim['evidence'][0]['end'] += 100
        self.assertIn('evidence_offset', self.codes())

    def test_unknown_source_is_blocked(self):
        self.claim['evidence'][0]['source_id'] = 'absent'
        self.assertIn('evidence_source', self.codes())

    def test_unknown_block_is_blocked(self):
        self.claim['evidence'][0]['block_id'] = 'absent'
        self.assertIn('evidence_block', self.codes())

    def test_wrong_locator_is_blocked(self):
        self.claim['evidence'][0]['locator'] = {'pdf_page': 999}
        self.assertIn('evidence_locator', self.codes())

    def test_original_file_drift_is_detected(self):
        self.source.write_text(self.text.replace('7 S/m', '9 S/m'), encoding='utf-8')
        self.assertIn('source_unavailable_or_changed', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_missing_original_is_explicit(self):
        self.source.unlink()
        self.assertIn('source_unavailable_or_changed', self.codes())

    def test_map_hash_drift_is_detected(self):
        self.work['sources'][0]['map_sha256'] = '0' * 64
        self.assertIn('source_hash', self.codes())

    def test_duplicate_claim_ids_are_blocked(self):
        self.work['claims'].append(copy.deepcopy(self.claim))
        self.assertIn('duplicate_claim_id', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_duplicate_assertions_are_both_blocked(self):
        second = copy.deepcopy(self.claim)
        second['id'] = 'C2'
        self.work['claims'].append(second)
        self.assertIn('duplicate_assertion', self.codes())
        self.assertFalse(any(self.report()['eligible'].values()))

    def test_scope_distinction_is_preserved(self):
        second = copy.deepcopy(self.claim)
        second['id'] = 'C2'
        second['qualifiers']['version'] = 'separate excerpt scope'
        self.work['claims'].append(second)
        self.assertNotIn('duplicate_assertion', self.codes())
        # This only checks deduplication, not the truth of the added qualifier.

    def test_no_review_means_no_draft(self):
        self.claim.pop('review')
        self.assertIn('review_pending', self.codes())
        self.assertFalse(self.report()['eligible']['C1'])

    def test_missing_review_dimension_means_no_draft(self):
        self.claim['review']['checks'].pop('scope')
        self.assertFalse(self.report()['eligible']['C1'])

    def test_note_cannot_bypass_quote_failure(self):
        self.claim['evidence'][0]['quote'] = 'not in the source'
        self.claim['resolved_warnings'] = {'evidence_quote': 'Everything was checked and is okay.'}
        self.assertFalse(self.report()['eligible']['C1'])

    def test_indirect_evidence_is_not_direct_support(self):
        self.claim['evidence'][0]['role'] = 'indirect'
        self.assertIn('no_direct_evidence', self.codes())

    def test_supported_with_counterevidence_is_blocked(self):
        opposing = copy.deepcopy(self.claim['evidence'][0])
        opposing['role'] = 'contradicts'
        self.claim['evidence'].append(opposing)
        self.assertIn('contradictory_support', self.codes())

    def test_contradicted_needs_actual_counterevidence(self):
        self.claim['status'] = 'contradicted'
        self.assertIn('missing_counterevidence', self.codes())

    def test_valid_unsupported_record_remains_in_json(self):
        self.claim['status'] = 'unsupported'
        self.claim['evidence'] = []
        result, report = produce(self.work, self.maps, self.root / 'out')
        self.assertTrue(report['valid'])
        self.assertEqual(result['claims'][0]['status'], 'unsupported')
        self.assertIsNone(result['claims'][0]['draft_id'])

    def test_inferred_record_not_exported_as_fact(self):
        self.claim['status'] = 'inferred'
        self.assertFalse(self.report()['eligible']['C1'])

    def test_other_relation_needs_explanation(self):
        self.claim['relation'] = 'other'
        self.assertIn('relation_detail', self.codes())

    def test_unknown_relation_is_rejected(self):
        self.claim['relation'] = 'invented_ontology_identifier'
        self.assertIn('relation', self.codes())

    def test_missing_metadata_remains_unknown_and_partial(self):
        self.work['sources'][0]['year'] = None
        result, _ = produce(self.work, self.maps, self.root / 'out', complete=True)
        self.assertIsNone(result['sources'][0]['year'])
        self.assertEqual(result['status'], 'partial')

    def test_bad_doi_never_serialized_as_identifier(self):
        self.work['sources'][0]['doi'] = 'invented DOI'
        self.assertIn('doi_format', self.codes())

    def test_wrong_claim_type_does_not_crash_export(self):
        self.work['claims'].append('bad record')
        result, report = produce(self.work, self.maps, self.root / 'out')
        self.assertFalse(report['valid'])
        self.assertEqual(result['status'], 'partial')
        self.assertEqual(read_json(self.root / 'out/ledger.snapshot.json')['claims'][1], 'bad record')

    def test_supported_is_downgraded_in_both_final_formats(self):
        self.claim.pop('review')
        result, _ = produce(self.work, self.maps, self.root / 'out')
        self.assertEqual(result['claims'][0]['status'], 'uncertain')
        self.assertEqual(result['claims'][0]['reported_status'], 'supported')
        row = json.loads((self.root / 'out/claims.jsonl').read_text(encoding='utf-8'))
        self.assertEqual(row['claim']['status'], 'uncertain')
        self.assertEqual(row['sources'][0]['id'], 'p1')

    def test_complete_flag_alone_does_not_complete_missing_coverage(self):
        self.work['coverage'][0]['status'] = 'missing'
        result, _ = produce(self.work, self.maps, self.root / 'out', complete=True)
        self.assertEqual(result['status'], 'partial')

    def test_completed_coverage_allows_success(self):
        result, _ = produce(self.work, self.maps, self.root / 'out', complete=True)
        self.assertEqual(result['status'], 'success')

    def test_unknown_coverage_claim_rejected(self):
        self.work['coverage'][0]['claim_ids'] = ['C404']
        self.assertIn('coverage_claim', self.codes())

    def test_empty_claims_cannot_be_success(self):
        self.work['claims'] = []
        self.work['coverage'] = []
        result, _ = produce(self.work, self.maps, self.root / 'out', complete=True)
        self.assertEqual(result['status'], 'unable_to_determine')

    def test_export_refuses_overwrite(self):
        produce(self.work, self.maps, self.root / 'out')
        with self.assertRaises(ValueError):
            produce(self.work, self.maps, self.root / 'out')

    def test_unicode_offsets_are_codepoints(self):
        text = '温度 25 °C；样品 🧪 的值为 7 S/m。'
        self.source.write_text(text, encoding='utf-8')
        mapped = map_source(self.source, 'p1')
        self.assertEqual(mapped['blocks'][0]['locator']['char_end'], len(text))
        self.assertNotEqual(len(text), len(text.encode('utf-8')))

    def test_rdf_determinism_and_identity_changes(self):
        first = export(self.work, self.report())
        self.assertEqual(first, export(self.work, self.report()))
        self.claim['qualifiers']['time'] = 'scoped edit'
        self.assertNotEqual(first[1], export(self.work, self.report())[1])

    @unittest.skipUnless(importlib.util.find_spec('rdflib'), 'optional rdflib unavailable')
    def test_rdf_four_graphs_scoped_statement_and_provenance(self):
        from rdflib import Dataset, Namespace, RDF, URIRef
        trig, ids = export(self.work, self.report())
        d = Dataset()
        d.parse(data=trig, format='trig')
        base = ids['C1']
        nonempty_graphs = {str(g.identifier) for g in d.graphs() if len(g)}
        self.assertEqual(nonempty_graphs, {base + suffix for suffix in ('#head', '#assertion', '#provenance', '#pubinfo')})
        np = Namespace('http://www.nanopub.org/nschema#')
        prov = Namespace('http://www.w3.org/ns/prov#')
        cw = Namespace('urn:claim-weaver:vocab:')
        head = d.graph(URIRef(base + '#head'))
        self.assertIn((URIRef(base), RDF.type, np.Nanopublication), head)
        self.assertEqual(len(list(head.objects(URIRef(base), np.hasAssertion))), 1)
        assertion = d.graph(URIRef(base + '#assertion'))
        self.assertTrue(list(assertion.triples((None, cw.qualifiers, None))))
        self.assertTrue(list(assertion.triples((None, cw.polarity, None))))
        self.assertFalse(list(assertion.triples((None, URIRef('urn:claim-weaver:relation:measured_as'), None))))
        provenance = d.graph(URIRef(base + '#provenance'))
        self.assertTrue(list(provenance.triples((URIRef(base + '#assertion'), prov.wasDerivedFrom, None))))
        pubinfo = d.graph(URIRef(base + '#pubinfo'))
        self.assertTrue(list(pubinfo.triples((URIRef(base), None, None))))
        query = (ROOT / 'examples/query.sparql').read_text(encoding='utf-8')
        self.assertEqual(len(list(d.query(query))), 1)

    def test_rdf_escapes_quotes_newlines_and_backslashes(self):
        from rdf_export import literal
        value = 'Quoted "x"\nUnicode 温度 and \\ slash'
        self.assertEqual(json.loads(literal(value)), value)

    def test_actual_contract_extra_fields_rejected(self):
        case = {'case_id': 'x', 'output_contract': {'type': 'object', 'properties': {'case_id': {'type': 'string'}}, 'additionalProperties': False}}
        self.assertEqual(validate_case(case, {'case_id': 'x', 'extra': 1})['status'], 'invalid')

    def test_original_case_id_preserved_even_without_schema_rule(self):
        case = {'case_id': 'x', 'output_contract': {'type': 'object'}}
        self.assertEqual(validate_case(case, {'case_id': 'y'})['status'], 'invalid')

    def test_local_schema_refs_are_validated(self):
        case = {'case_id': 'x', 'output_contract': {'type': 'object', '$defs': {'n': {'type': 'integer'}}, 'properties': {'value': {'$ref': '#/$defs/n'}}}}
        self.assertEqual(validate_case(case, {'case_id': 'x', 'value': 3})['status'], 'valid')
        self.assertEqual(validate_case(case, {'case_id': 'x', 'value': '3'})['status'], 'invalid')

    def test_external_schema_ref_requires_review(self):
        case = {'case_id': 'x', 'output_contract': {'$ref': 'https://example.invalid/schema'}}
        self.assertEqual(validate_case(case, {'case_id': 'x'})['status'], 'manual_review_required')

    def test_unknown_contract_not_a_pass(self):
        case = {'case_id': 'x', 'output_contract': {'claims': 'return detailed assertions'}}
        self.assertEqual(validate_case(case, {'case_id': 'x'})['status'], 'manual_review_required')

    def test_required_field_missing_is_rejected(self):
        case = {'case_id': 'x', 'output_contract': {'case_id': 'string', 'assertions': 'array'}}
        self.assertEqual(validate_case(case, {'case_id': 'x'})['status'], 'invalid')

    def test_cli_missing_input_returns_error(self):
        p = subprocess.run([sys.executable, str(ROOT / 'scripts/claim_weaver.py'), 'map', str(self.root / 'missing.txt'), '--id', 'x', '--out', str(self.root / 'none.json')], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(p.returncode, 2)
        self.assertIn('execution_failure', p.stderr)

    @unittest.skipUnless(importlib.util.find_spec('pymupdf'), 'optional PyMuPDF unavailable')
    def test_pdf_empty_page_warning_and_coordinates(self):
        import pymupdf as fitz
        p = self.root / 'synthetic.pdf'
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 50), 'Fictional conductivity 7 S/m.')
            doc.new_page()
            doc.save(p)
        mapped = map_source(p, 'pdf')
        self.assertEqual(mapped['blocks'][0]['locator']['pdf_page'], 1)
        self.assertEqual(len(mapped['blocks'][0]['locator']['bbox_pt']), 4)
        self.assertIn({'kind': 'no_text_layer', 'pdf_page': 2, 'action': 'Inspect/render this page; use available OCR if needed.'}, mapped['warnings'])


if __name__ == '__main__':
    unittest.main()
