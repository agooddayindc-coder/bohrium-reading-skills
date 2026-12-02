"""Check an actual case contract. Unknown contracts fail closed for review."""
import importlib


def schema_for(contract):
    if not isinstance(contract, dict) or not contract:
        raise ValueError('Missing/unknown output contract: inspect the actual task and validate it manually.')
    if isinstance(contract.get('json_schema'), dict):
        return contract['json_schema']
    if isinstance(contract.get('schema'), dict):
        return contract['schema']
    if any(k in contract for k in ('$schema', '$ref', 'type', 'properties', 'allOf', 'oneOf', 'anyOf')):
        return contract
    types = {'string', 'number', 'integer', 'object', 'array', 'boolean', 'null'}
    if all(isinstance(v, str) and v in types for v in contract.values()):
        return {'type': 'object', 'required': list(contract),
                'properties': {k: {'type': v} for k, v in contract.items()}}
    raise ValueError('Contract is prose or an unsupported field dictionary; do not guess field names/types.')


def validate_case(case, result):
    errors = []
    if not isinstance(case, dict) or not isinstance(result, dict):
        return {'status': 'invalid', 'errors': ['case and result must be objects']}
    if 'case_id' not in case or result.get('case_id') != case['case_id']:
        errors.append('Original case_id missing or changed')
    try:
        schema = schema_for(case.get('output_contract'))
        # Ref resolution must never initiate network access or read arbitrary files.
        def check_refs(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k in ('$ref', '$dynamicRef', '$recursiveRef') and (not isinstance(v, str) or not v.startswith('#')):
                        raise ValueError('External schema references require an explicitly supplied local schema bundle.')
                    check_refs(v)
            elif isinstance(node, list):
                for v in node:
                    check_refs(v)
        check_refs(schema)
        try:
            jsonschema = importlib.import_module('jsonschema')
        except ImportError as exc:
            raise ValueError('jsonschema is unavailable; inspect the contract manually and report this limitation.') from exc
        dialect = schema.get('$schema')
        known = ('https://json-schema.org/draft/2020-12/schema', 'https://json-schema.org/draft/2019-09/schema',
                 'http://json-schema.org/draft-07/schema#', 'http://json-schema.org/draft-06/schema#',
                 'http://json-schema.org/draft-04/schema#')
        if dialect and dialect not in known:
            raise ValueError('Unsupported schema dialect: ' + str(dialect))
        cls = jsonschema.validators.validator_for(schema)
        cls.check_schema(schema)
        validator = cls(schema, format_checker=cls.FORMAT_CHECKER)
        for e in validator.iter_errors(result):
            errors.append('/' + '/'.join(map(str, e.absolute_path)) + ': ' + e.message)
    except Exception as exc:
        return {'status': 'manual_review_required', 'errors': errors + [str(exc)]}
    return {'status': 'invalid' if errors else 'valid', 'errors': errors,
            'limitation': 'Schema validity does not establish evidence support or task completion.'}
