#!/usr/bin/env python3
"""Build a source-located index from one article's JSON paragraphs or JATS XML.

Only real paragraph IDs in the input are used; the importer does not invent JATS
IDs or PDF pages. Inspect warnings and verify content and metadata against source.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


PARAGRAPH_KEYS = ('paragraph_id', 'paragraphId', 'paragraph-id', 'jats_id', 'pid')
TEXT_KEYS = ('text', 'paragraph_text', 'paragraphText', 'content')


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pointer(parts):
    return '/' + '/'.join(str(p).replace('~', '~0').replace('/', '~1') for p in parts)


def parse_json(data, source_id, single_source=False):
    blocks = []
    skipped = {'other_source': 0, 'unknown_source': 0}

    def walk(value, path, section=None, inherited_source=None):
        if isinstance(value, dict):
            local_section = next((value[k] for k in ('section_title', 'sectionTitle', 'section')
                                  if isinstance(value.get(k), str) and value[k].strip()), section)
            paragraph_id = next((value[k] for k in PARAGRAPH_KEYS
                                 if isinstance(value.get(k), (str, int)) and str(value[k]).strip()), None)
            paragraph_path = any('paragraph' in str(p).casefold() for p in path)
            if paragraph_id is None and (paragraph_path or str(value.get('type', '')).casefold() == 'paragraph'):
                paragraph_id = value.get('id')
            if not isinstance(paragraph_id, (str, int)) or isinstance(paragraph_id, bool):
                paragraph_id = None
            own_source = next((str(value[k]) for k in ('source_id', 'sourceId', 'paper_id', 'paperId', 'document_id')
                               if isinstance(value.get(k), (str, int)) and str(value[k]).strip()), inherited_source)
            field = next((k for k in TEXT_KEYS if isinstance(value.get(k), str) and value[k].strip()), None)
            if paragraph_id is not None and field:
                if own_source and own_source != source_id:
                    skipped['other_source'] += 1
                elif not own_source and not single_source:
                    skipped['unknown_source'] += 1
                else:
                    blocks.append({'id': str(paragraph_id), 'type': 'paragraph', 'text': value[field],
                                   'locator': {'paragraph_id': str(paragraph_id), 'json_pointer': pointer(path + [field]),
                                               'section': local_section}, 'flags': [], 'verification': 'unverified'})
            for key, child in value.items():
                if isinstance(child, (dict, list)):
                    walk(child, path + [key], local_section, own_source)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                walk(child, path + [index], section, inherited_source)

    walk(data, [])
    return blocks, skipped


def parse_xml(raw):
    root = ET.fromstring(raw)
    if sum(1 for el in root.iter() if el.tag.rsplit('}', 1)[-1] == 'article') > 1:
        raise ValueError('XML contains multiple articles; index each article separately.')
    blocks, missing_ids = [], 0
    for element in root.iter():
        if element.tag.rsplit('}', 1)[-1] != 'p':
            continue
        text = ''.join(element.itertext()).strip()
        if not text:
            continue
        paragraph_id = element.get('id') or element.get('{http://www.w3.org/XML/1998/namespace}id')
        if not paragraph_id:
            missing_ids += 1
            continue
        has_markup = any(child.tag.rsplit('}', 1)[-1] in ('sub', 'sup', 'inline-formula', 'disp-formula', 'math')
                         for child in element.iter())
        blocks.append({'id': paragraph_id, 'type': 'paragraph', 'text': text,
                       'locator': {'paragraph_id': paragraph_id, 'xml_id': paragraph_id},
                       'flags': ['inline_math_requires_review'] if has_markup else [], 'verification': 'unverified'})
    return blocks, missing_ids


def build(source_id, source_name, raw, input_type, single_source=False):
    warnings = ['Text and metadata must be checked against the actual source.',
                'Source IDs and paragraph IDs are not PDF page numbers.']
    if input_type == 'json':
        data = json.loads(raw.decode('utf-8-sig'))
        if (single_source and isinstance(data, dict) and any(isinstance(data.get(k), list) and len(data[k]) > 1
                for k in ('articles', 'papers', 'documents', 'sources'))):
            raise ValueError('This JSON may contain multiple papers; use embedded source IDs and omit --single-source.')
        blocks, skipped = parse_json(data, source_id, single_source)
        missing = None
        warnings.append('JSON text may linearize formulae and superscripts; inspect the supplied publisher XML when relevant.')
        if any(skipped.values()):
            warnings.append(f'Paragraphs skipped for source attribution: {skipped}.')
    else:
        blocks, missing = parse_xml(raw)
        if missing:
            warnings.append(f'{missing} nonempty XML paragraphs have no original ID and were not indexed.')
        warnings.append('Inline formulae, subscripts, superscripts, and entity expansion need source inspection.')
    if not blocks:
        raise ValueError('No paragraphs with original IDs, text and matching source found; inspect the input schema. Use --single-source only for a verified single-paper file.')
    seen = set()
    for block in blocks:
        if block['id'] in seen:
            raise ValueError(f'Duplicate paragraph ID in this source: {block["id"]}')
        seen.add(block['id'])
    return {'schema_version': 'evidence-source-map/v1', 'source_type': 'jats-' + input_type,
            'source_id': source_id, 'source_name': source_name, 'source_sha256': digest(raw),
            'blocks': blocks, 'coverage': {'mapped_paragraphs': len(blocks), 'unmapped_xml_paragraphs': missing},
            'warnings': warnings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('--source-id', required=True, help='Actual source ID from the supplied corpus manifest.')
    parser.add_argument('--type', choices=('json', 'xml'), required=True)
    parser.add_argument('--single-source', action='store_true', help='Only if the inspected JSON file contains exactly this one paper.')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        if not args.source_id.strip():
            raise ValueError('Source ID cannot be blank.')
        if args.input.resolve() == args.out.resolve():
            raise ValueError('Output must not overwrite the input.')
        result = build(args.source_id, args.input.name, args.input.read_bytes(), args.type, args.single_source)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (ValueError, OSError, UnicodeError, ET.ParseError) as exc:
        sys.exit(f'JATS source indexing failed: {exc}')
    print(f'Indexed {len(result["blocks"])} original paragraphs for {args.source_id}: {args.out}')


if __name__ == '__main__':
    main()
