#!/usr/bin/env python3
"""Check, query, export and incrementally update an evidence-linked literature graph.

The reading agent constructs and reviews the scientific graph. Checks here verify
structural consistency and source anchors, not scientific entailment or truth.
"""
import argparse
from collections import defaultdict, deque
import copy
import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET


SCHEMA = 'evidence-literature-graph/v1'
ID = re.compile(r'^[A-Za-z_][A-Za-z0-9_.-]*$')
NODE_TYPES = {'researcher', 'material', 'method', 'task', 'metric', 'finding', 'molecule',
              'organism', 'disease', 'cell_type', 'sample', 'dataset', 'study', 'experiment', 'other'}
INSTANCE_TYPES = {'sample', 'dataset', 'study', 'experiment'}
SCOPES = {'concept', 'source_instance', 'unresolved'}
RELATIONS = {'uses', 'measures', 'detects', 'evaluates', 'targets', 'associated_with',
             'increases', 'decreases', 'inhibits', 'activates', 'compared_with', 'supports',
             'contradicts', 'reports', 'has_result', 'has_limitation', 'part_of', 'other'}
STATUSES = {'supported', 'inferred', 'uncertain', 'unsupported', 'contradicted'}
POLARITIES = {'positive', 'negative', 'uncertain'}
ROLES = {'direct', 'indirect', 'contradicts'}
NUMBER = re.compile(r'(?<![A-Za-z0-9_.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])')
CITATION = re.compile(r'\[\s*\d+(?:\s*[,;\-–—]\s*\d+)*\s*\]')


def text(value):
    return isinstance(value, str) and bool(value.strip())


def norm(value):
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', value)).strip()


def number_set(value):
    return {m.group().replace(',', '') for m in NUMBER.finditer(CITATION.sub(' ', norm(value)))}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_maps(items):
    maps = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError('Use --map source-id=path; repeat for each source.')
        sid, filename = item.split('=', 1)
        if not sid or sid in maps:
            raise ValueError('Map source IDs must be nonempty and unique.')
        raw = Path(filename).read_bytes()
        data = json.loads(raw.decode('utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('blocks'), list):
            raise ValueError('A source map must contain a blocks array.')
        if data.get('source_id') and data['source_id'] != sid:
            raise ValueError(f'Source ID does not match the map: {sid}')
        blocks = {}
        for block in data['blocks']:
            if (not isinstance(block, dict) or not text(block.get('id')) or block['id'] in blocks
                    or not isinstance(block.get('text'), str)):
                raise ValueError(f'Map {sid} contains invalid or duplicate source blocks.')
            blocks[block['id']] = block
        maps[sid] = {'map': data, 'sha256': digest(raw), 'blocks': blocks}
    return maps


def init_graph(maps):
    if not maps:
        raise ValueError('Supply at least one source map.')
    return {'schema_version': SCHEMA, 'created_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
            'scope': 'Not yet reviewed.',
            'sources': [{'id': sid, 'title': None, 'authors': [], 'year': None, 'doi': None, 'version': None,
                         'source_name': item['map'].get('source_name'),
                         'source_sha256': item['map'].get('source_sha256'), 'map_sha256': item['sha256']}
                        for sid, item in maps.items()],
            'nodes': [], 'edges': [], 'alignments': [], 'unresolved': [], 'change_log': []}


def audit(graph, maps):
    if not isinstance(graph, dict) or graph.get('schema_version') != SCHEMA:
        raise ValueError(f'Graph must use schema {SCHEMA}.')
    for key in ('sources', 'nodes', 'edges', 'alignments'):
        if not isinstance(graph.get(key), list):
            raise ValueError(f'{key} must be an array.')
    issues = []

    def add(code, severity='warning', **data):
        issues.append({'code': code, 'severity': severity, **data})

    sources, usable = {}, {}
    for source in graph['sources']:
        if not isinstance(source, dict) or not text(source.get('id')) or source['id'] in sources:
            raise ValueError('Each source needs a unique nonempty ID.')
        sid = source['id']
        sources[sid] = source
        if not text(source.get('title')) or not source.get('authors') or not source.get('year'):
            add('source_metadata_incomplete', source_id=sid)
        entry = maps.get(sid)
        if not entry:
            add('source_map_unavailable', 'error', source_id=sid)
        elif source.get('map_sha256') != entry['sha256']:
            add('source_map_changed', 'error', source_id=sid)
        elif (source.get('source_sha256') and entry['map'].get('source_sha256')
              and source['source_sha256'] != entry['map']['source_sha256']):
            add('source_file_hash_changed', 'error', source_id=sid)
        else:
            usable[sid] = entry
    if not sources:
        add('no_sources', 'error')
    if not graph['nodes']:
        add('no_nodes')

    def validate_evidence(ev, owner_kind, owner_id, index, require_surface=False):
        tag = {owner_kind + '_id': owner_id, 'evidence_index': index}
        if not isinstance(ev, dict):
            raise ValueError('Evidence entries must be objects.')
        sid = ev.get('source_id')
        if not isinstance(sid, str) or sid not in sources:
            add('unknown_evidence_source', 'error', **tag)
            return None
        entry = usable.get(sid)
        if not entry:
            add('evidence_source_unavailable', 'error', **tag)
            return None
        source_type = entry['map'].get('source_type', '')
        para_id, bid = ev.get('paragraph_id'), ev.get('block_id')
        if str(source_type).startswith('jats-') and not text(para_id):
            add('missing_jats_paragraph_id', 'error', **tag)
            return None
        block_key = para_id or bid
        block = entry['blocks'].get(block_key) if isinstance(block_key, str) else None
        if not block:
            add('unknown_source_block', 'error', **tag)
            return None
        if para_id and block.get('locator', {}).get('paragraph_id') != para_id:
            add('paragraph_id_mismatch', 'error', **tag)
            return None
        quote = ev.get('quote')
        if not text(quote) or norm(quote) not in norm(block['text']):
            add('quote_not_in_source', 'error', **tag)
            return None
        page = ev.get('page')
        actual_page = block.get('locator', {}).get('page')
        if page is not None and (not isinstance(page, int) or page != actual_page):
            add('page_mismatch_or_invented', 'error', **tag)
            return None
        if require_surface and (not text(ev.get('surface')) or norm(ev['surface']) not in norm(quote)):
            add('node_surface_missing_from_quote', 'error', **tag)
            return None
        if len(norm(quote)) < 8:
            add('short_evidence', **tag)
        if any(flag in block.get('flags', []) for flag in ('small_glyph_requires_visual_review', 'inline_math_requires_review')):
            add('source_glyph_or_math_review', **tag)
        return {'source_id': sid, 'block': block, 'quote': quote}

    nodes, node_ok, node_names = {}, {}, defaultdict(set)
    for node in graph['nodes']:
        if not isinstance(node, dict) or not text(node.get('id')) or node['id'] in nodes:
            raise ValueError('Every node needs a unique nonempty ID.')
        nid = node['id']
        nodes[nid] = node
        start = len(issues)
        if not ID.fullmatch(nid):
            add('invalid_node_id', 'error', node_id=nid)
        if not text(node.get('label')):
            add('missing_node_label', 'error', node_id=nid)
        if node.get('type') not in NODE_TYPES:
            add('invalid_node_type', 'error', node_id=nid)
        if node.get('scope') not in SCOPES:
            add('invalid_node_scope', 'error', node_id=nid)
        if node.get('type') in INSTANCE_TYPES and node.get('scope') != 'source_instance':
            add('instance_type_requires_source_scope', 'error', node_id=nid)
        instance_source = node.get('instance_source_id')
        if node.get('scope') == 'source_instance' and instance_source not in sources:
            add('instance_source_missing', 'error', node_id=nid)
        if node.get('scope') == 'unresolved':
            add('node_identity_unresolved', 'error', node_id=nid)
        aliases = node.get('aliases', [])
        if not isinstance(aliases, list) or not all(text(x) for x in aliases):
            raise ValueError(f'Node {nid} aliases must be an array of nonempty strings.')
        mentions = node.get('mentions')
        if not isinstance(mentions, list):
            raise ValueError(f'Node {nid} mentions must be an array.')
        if not mentions:
            add('node_without_mentions', 'error', node_id=nid)
        matched = []
        for index, mention in enumerate(mentions):
            match = validate_evidence(mention, 'node', nid, index, require_surface=True)
            if match:
                matched.append(match)
                if node.get('scope') == 'source_instance' and match['source_id'] != instance_source:
                    add('instance_mentions_other_source', 'error', node_id=nid, evidence_index=index)
        review = node.get('semantic_review')
        if not isinstance(review, dict) or review.get('status') != 'reviewed' or not text(review.get('basis')):
            add('node_semantic_review_pending', 'error', node_id=nid)
        mentioned = {norm(m.get('surface', '')).casefold() for m in mentions if isinstance(m, dict) and text(m.get('surface'))}
        for alias in aliases:
            if norm(alias).casefold() not in mentioned:
                add('alias_without_mention', 'error', node_id=nid, alias=alias)
        source_ids = {m['source_id'] for m in matched}
        if node.get('scope') == 'concept' and len(source_ids) > 1:
            accepted = [a for a in graph['alignments'] if isinstance(a, dict) and a.get('node_id') == nid
                        and a.get('decision') == 'merge' and text(a.get('reason'))
                        and isinstance(a.get('source_ids'), list)
                        and all(isinstance(s, str) and s in sources for s in a['source_ids'])
                        and source_ids <= set(a['source_ids'])]
            if not accepted:
                add('cross_source_alignment_needs_basis', 'error', node_id=nid, sources=sorted(source_ids))
        if text(node.get('label')):
            node_names[norm(node['label']).casefold()].add(nid)
        for alias in aliases:
            node_names[norm(alias).casefold()].add(nid)
        node_ok[nid] = bool(matched) and not any(i['severity'] == 'error' for i in issues[start:])
    for name, ids in node_names.items():
        if len(ids) > 1:
            add('ambiguous_or_duplicate_alias', alias=name, node_ids=sorted(ids))
    for index, alignment in enumerate(graph['alignments']):
        if (not isinstance(alignment, dict) or alignment.get('decision') not in ('merge', 'do_not_merge', 'uncertain')
                or not text(alignment.get('reason'))):
            add('invalid_alignment_record', 'error', alignment_index=index)
            continue
        if alignment['decision'] == 'merge':
            if not isinstance(alignment.get('node_id'), str) or alignment['node_id'] not in nodes:
                add('alignment_unknown_node', 'error', alignment_index=index)
        else:
            references = alignment.get('node_ids')
            if (not isinstance(references, list) or len(references) < 2
                    or any(not isinstance(nid, str) or nid not in nodes for nid in references)):
                add('alignment_unknown_nodes', 'error', alignment_index=index)
        source_ids = alignment.get('source_ids')
        if source_ids is not None and (not isinstance(source_ids, list)
                or any(not isinstance(sid, str) or sid not in sources for sid in source_ids)):
            add('alignment_unknown_sources', 'error', alignment_index=index)

    edges, edge_ok, opposites = {}, {}, defaultdict(list)
    for edge in graph['edges']:
        if not isinstance(edge, dict) or not text(edge.get('id')) or edge['id'] in edges:
            raise ValueError('Every edge needs a unique nonempty ID.')
        eid = edge['id']
        edges[eid] = edge
        start = len(issues)
        if not ID.fullmatch(eid):
            add('invalid_edge_id', 'error', edge_id=eid)
        subject, obj = edge.get('subject'), edge.get('object')
        for name, value in (('subject', subject), ('object', obj)):
            if not isinstance(value, str) or value not in nodes:
                add('unknown_edge_endpoint', 'error', edge_id=eid, endpoint=name)
            elif not node_ok[value]:
                add('edge_endpoint_needs_review', 'error', edge_id=eid, endpoint=name)
        if edge.get('relation') not in RELATIONS:
            add('invalid_edge_relation', 'error', edge_id=eid)
        if edge.get('relation') == 'other' and not text(edge.get('relation_detail')):
            add('other_relation_needs_detail', 'error', edge_id=eid)
        if edge.get('polarity') not in POLARITIES:
            add('invalid_edge_polarity', 'error', edge_id=eid)
        if edge.get('status') not in STATUSES:
            add('invalid_edge_status', 'error', edge_id=eid)
        conditions = edge.get('conditions')
        if not isinstance(conditions, dict):
            add('invalid_edge_conditions', 'error', edge_id=eid)
            conditions = {}
        review = edge.get('semantic_review')
        if not isinstance(review, dict) or review.get('status') != 'reviewed' or not text(review.get('basis')):
            add('edge_semantic_review_pending', 'error', edge_id=eid)
        confidence = edge.get('confidence')
        if not isinstance(confidence, dict) or confidence.get('level') not in ('high', 'medium', 'low', 'unassessed') or not text(confidence.get('basis')):
            add('edge_confidence_needs_basis', 'error', edge_id=eid)
        evidence = edge.get('evidence')
        if not isinstance(evidence, list):
            raise ValueError(f'Edge {eid} evidence must be an array.')
        if not evidence:
            add('edge_without_evidence', 'error', edge_id=eid)
        matched, direct, contradiction = [], 0, False
        for index, ev in enumerate(evidence):
            match = validate_evidence(ev, 'edge', eid, index)
            if ev.get('role') not in ROLES:
                add('invalid_evidence_role', 'error', edge_id=eid, evidence_index=index)
            if match:
                matched.append(match)
                if ev.get('role') == 'direct':
                    direct += 1
                if ev.get('role') == 'contradicts':
                    contradiction = True
        if edge.get('status') == 'supported' and not direct:
            add('supported_edge_without_direct_evidence', 'error', edge_id=eid)
        if edge.get('status') != 'supported':
            add('edge_not_supported', edge_id=eid, status=edge.get('status'))
        if contradiction:
            add('edge_has_contradictory_evidence', edge_id=eid)
        if matched:
            claim_values = number_set(json.dumps(conditions, ensure_ascii=False, sort_keys=True))
            missing = sorted(claim_values - number_set(' '.join(m['quote'] for m in matched)))
            if missing:
                add('edge_condition_numbers_not_in_evidence', edge_id=eid, numbers=missing)
        if subject in nodes and obj in nodes:
            s, o = nodes[subject], nodes[obj]
            if (s.get('scope') == o.get('scope') == 'source_instance'
                    and s.get('instance_source_id') != o.get('instance_source_id')):
                add('cross_source_instance_edge_needs_review', edge_id=eid)
        new = issues[start:]
        resolved = edge.get('resolved_warnings') if isinstance(edge.get('resolved_warnings'), dict) else {}
        review_codes = {'edge_has_contradictory_evidence', 'edge_condition_numbers_not_in_evidence',
                        'cross_source_instance_edge_needs_review', 'source_glyph_or_math_review'}
        pending = sorted({i['code'] for i in new if i['code'] in review_codes and not text(resolved.get(i['code']))})
        if pending:
            add('edge_warnings_unresolved', edge_id=eid, codes=pending)
        edge_ok[eid] = (edge.get('status') == 'supported' and direct > 0 and not pending
                        and not any(i['severity'] == 'error' for i in new))
        if isinstance(subject, str) and isinstance(obj, str):
            key = (subject, edge.get('relation'), obj, json.dumps(conditions, sort_keys=True, ensure_ascii=False))
            opposites[key].append((eid, edge.get('polarity')))
    for key, entries in opposites.items():
        if {'positive', 'negative'} <= {polarity for _, polarity in entries}:
            add('possible_opposite_edges', edge_ids=[eid for eid, _ in entries],
                detail='Same recorded endpoints/relation/conditions; compare actual contexts before calling a contradiction.')
    return {'status': 'needs_review' if issues else 'no_automated_findings',
            'node_count': len(nodes), 'edge_count': len(edges), 'node_eligible': node_ok, 'edge_eligible': edge_ok,
            'issues': issues, 'limitations': [
                'An exact source quote does not prove the node identity, relationship, direction, or conditions.',
                'No matching edge or path does not prove a relationship is absent from the literature.',
                'Duplicate names and opposite edges are review candidates, not automatic merges or confirmed contradictions.',
            ]}


def export_graphml(graph, result, out):
    ns = 'http://graphml.graphdrawing.org/xmlns'
    ET.register_namespace('', ns)
    root = ET.Element(f'{{{ns}}}graphml')
    for key, domain in (('graph_json', 'graph'), ('node_json', 'node'), ('edge_json', 'edge'), ('eligible', 'all')):
        ET.SubElement(root, f'{{{ns}}}key', {'id': key, 'for': domain, 'attr.name': key, 'attr.type': 'string'})
    g = ET.SubElement(root, f'{{{ns}}}graph', {'id': 'G', 'edgedefault': 'directed'})
    metadata = {'sources': graph['sources'], 'scope': graph.get('scope'),
                'alignments': graph.get('alignments'), 'unresolved': graph.get('unresolved'),
                'audit_status': result.get('status')}
    ET.SubElement(g, f'{{{ns}}}data', {'key': 'graph_json'}).text = json.dumps(metadata, ensure_ascii=False)
    node_ids = {n['id'] for n in graph['nodes'] if ID.fullmatch(n['id'])}
    omitted = []
    for node in graph['nodes']:
        if node['id'] not in node_ids:
            omitted.append('node:' + node['id'])
            continue
        element = ET.SubElement(g, f'{{{ns}}}node', {'id': node['id']})
        ET.SubElement(element, f'{{{ns}}}data', {'key': 'node_json'}).text = json.dumps(node, ensure_ascii=False)
        ET.SubElement(element, f'{{{ns}}}data', {'key': 'eligible'}).text = str(result['node_eligible'][node['id']]).lower()
    for edge in graph['edges']:
        if not ID.fullmatch(edge['id']) or edge.get('subject') not in node_ids or edge.get('object') not in node_ids:
            omitted.append('edge:' + edge['id'])
            continue
        element = ET.SubElement(g, f'{{{ns}}}edge', {'id': edge['id'], 'source': edge['subject'], 'target': edge['object']})
        ET.SubElement(element, f'{{{ns}}}data', {'key': 'edge_json'}).text = json.dumps(edge, ensure_ascii=False)
        ET.SubElement(element, f'{{{ns}}}data', {'key': 'eligible'}).text = str(result['edge_eligible'][edge['id']]).lower()
    ET.ElementTree(root).write(out, encoding='utf-8', xml_declaration=True)
    return omitted


def choose_node(graph, query):
    exact = [n for n in graph['nodes'] if n['id'] == query]
    if exact:
        return exact
    target = norm(query).casefold()
    return [n for n in graph['nodes'] if any(norm(name).casefold() == target
            for name in [n.get('label', ''), *n.get('aliases', [])] if text(name))]


def run_query(graph, result, kind, node=None, target=None, direction='both', max_hops=3):
    nodes = {n['id']: n for n in graph['nodes']}
    available = [e for e in graph['edges'] if result['edge_eligible'].get(e['id'])]
    base = {'kind': kind, 'result_status': None, 'nodes': [], 'edges': [],
            'excluded_unverified_edges': len(graph['edges']) - len(available),
            'note': 'Only supported, structurally checked edges are traversed; absence of a result is not evidence of absence.'}
    if kind == 'find':
        if not text(node):
            raise ValueError('find needs --node label or ID.')
        matches = choose_node(graph, node)
        base['nodes'] = matches
        base['result_status'] = 'found' if len(matches) == 1 else 'ambiguous' if len(matches) > 1 else 'not_found'
        return base
    starts = choose_node(graph, node) if text(node) else []
    if len(starts) != 1:
        base['nodes'] = starts
        base['result_status'] = 'ambiguous' if len(starts) > 1 else 'not_found'
        return base
    start = starts[0]['id']
    if not result['node_eligible'].get(start):
        base['nodes'] = starts
        base['result_status'] = 'node_needs_review'
        return base
    if kind == 'neighbors':
        chosen = [e for e in available if ((direction in ('out', 'both') and e['subject'] == start)
                                           or (direction in ('in', 'both') and e['object'] == start))]
        ids = {start} | {e['subject'] for e in chosen} | {e['object'] for e in chosen}
        base.update(result_status='found' if chosen else 'no_supported_edge',
                    nodes=[n for n in graph['nodes'] if n['id'] in ids], edges=chosen)
        return base
    if kind == 'path':
        ends = choose_node(graph, target) if text(target) else []
        if len(ends) != 1:
            base.update(result_status='ambiguous_target' if len(ends) > 1 else 'target_not_found', nodes=ends)
            return base
        end = ends[0]['id']
        if not result['node_eligible'].get(end):
            base.update(result_status='target_needs_review', nodes=ends)
            return base
        if start == end:
            base.update(result_status='same_node', nodes=starts, note='Start and target are identical; no relationship inferred.')
            return base
        adjacency = defaultdict(list)
        for edge in available:
            adjacency[edge['subject']].append(edge)
        queue = deque([(start, [], {start})])
        found = None
        expanded = 0
        while queue:
            if expanded >= 10000:
                base.update(result_status='search_limit_reached', nodes=[nodes[start], nodes[end]],
                            note='Search budget reached; no conclusion about path absence is possible.')
                return base
            current, path, visited = queue.popleft()
            expanded += 1
            if len(path) >= max_hops:
                continue
            for edge in adjacency[current]:
                nxt = edge['object']
                if nxt in visited:
                    continue
                new_path = path + [edge]
                if nxt == end:
                    found = new_path
                    break
                queue.append((nxt, new_path, visited | {nxt}))
            if found:
                break
        if found:
            ids = {start, end} | {e['subject'] for e in found} | {e['object'] for e in found}
            base.update(result_status='found', nodes=[n for n in graph['nodes'] if n['id'] in ids], edges=found)
        else:
            base.update(result_status='no_supported_path', nodes=[nodes[start], nodes[end]])
        return base
    raise ValueError('Unsupported query kind.')


def update_graph(base, patch):
    """Append only: existing IDs/records are not overwritten or renumbered."""
    if not isinstance(patch, dict):
        raise ValueError('Update patch must be an object.')
    result = copy.deepcopy(base)
    changes = []
    for key, patch_key in (('sources', 'add_sources'), ('nodes', 'add_nodes'), ('edges', 'add_edges')):
        incoming = patch.get(patch_key, [])
        if not isinstance(incoming, list):
            raise ValueError(f'{patch_key} must be an array.')
        seen = {x['id'] for x in result[key]}
        for item in incoming:
            if not isinstance(item, dict) or not text(item.get('id')) or item['id'] in seen:
                raise ValueError(f'{patch_key} contains a missing or already existing ID.')
            result[key].append(copy.deepcopy(item))
            seen.add(item['id'])
            changes.append({'action': patch_key, 'id': item['id']})
    nodes = {n['id']: n for n in result['nodes']}
    additions = patch.get('attach_mentions', [])
    if not isinstance(additions, list):
        raise ValueError('attach_mentions must be an array.')
    for item in additions:
        if not isinstance(item, dict) or item.get('node_id') not in nodes:
            raise ValueError('A mention attachment references an unknown node.')
        node = nodes[item['node_id']]
        mention = item.get('mention')
        if not isinstance(mention, dict) or not text(item.get('reason')):
            raise ValueError('A mention attachment needs a mention and alignment reason.')
        if node.get('scope') == 'source_instance' and mention.get('source_id') != node.get('instance_source_id'):
            raise ValueError('A source-specific instance cannot be merged across sources.')
        changed = False
        if mention not in node['mentions']:
            node['mentions'].append(copy.deepcopy(mention))
            changed = True
        alias = item.get('alias')
        if alias and alias not in node['aliases']:
            node['aliases'].append(alias)
            changed = True
        if not changed:
            continue
        source_ids = sorted({m.get('source_id') for m in node['mentions'] if text(m.get('source_id'))})
        alignment = {'node_id': node['id'], 'decision': 'merge', 'source_ids': source_ids,
                     'reason': item['reason'], 'mention': copy.deepcopy(mention)}
        result['alignments'].append(alignment)
        changes.append({'action': 'attach_mention', 'node_id': node['id'], 'source_id': mention.get('source_id')})
    for item in patch.get('alignments', []):
        if not isinstance(item, dict) or item.get('decision') not in ('merge', 'do_not_merge', 'uncertain') or not text(item.get('reason')):
            raise ValueError('Alignment log entries need a decision and reason.')
        result['alignments'].append(copy.deepcopy(item))
        changes.append({'action': 'record_alignment', 'decision': item['decision'],
                        'reason': item['reason'], 'node_ids': item.get('node_ids') or [item.get('node_id')]})
    scope_update = patch.get('scope_update')
    if scope_update is not None:
        if not isinstance(scope_update, dict) or not text(scope_update.get('value')) or not text(scope_update.get('reason')):
            raise ValueError('scope_update needs a new value and reason.')
        changes.append({'action': 'scope_update', 'previous': result.get('scope'),
                        'value': scope_update['value'], 'reason': scope_update['reason']})
        result['scope'] = scope_update['value']
    if not isinstance(result.get('unresolved'), list):
        raise ValueError('Graph unresolved must be an array.')
    resolutions = patch.get('resolve_unresolved', [])
    if not isinstance(resolutions, list):
        raise ValueError('resolve_unresolved must be an array.')
    for item in resolutions:
        if not isinstance(item, dict) or not text(item.get('item')) or not text(item.get('reason')):
            raise ValueError('A resolved item needs its original text and a reason.')
        if item['item'] not in result['unresolved']:
            raise ValueError('A resolved item was not present in the previous graph.')
        result['unresolved'].remove(item['item'])
        changes.append({'action': 'resolve_unresolved', 'item': item['item'], 'reason': item['reason']})
    new_unresolved = patch.get('add_unresolved', [])
    if not isinstance(new_unresolved, list) or not all(text(item) for item in new_unresolved):
        raise ValueError('add_unresolved must be an array of nonempty strings.')
    for item in new_unresolved:
        if item not in result['unresolved']:
            result['unresolved'].append(item)
            changes.append({'action': 'add_unresolved', 'item': item})
    result['change_log'].extend(changes)
    return result, changes


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    init = sub.add_parser('init')
    init.add_argument('--map', action='append', default=[])
    init.add_argument('--out', type=Path, required=True)
    check = sub.add_parser('check-export')
    check.add_argument('graph', type=Path)
    check.add_argument('--map', action='append', default=[])
    check.add_argument('--out-dir', type=Path, required=True)
    query = sub.add_parser('query')
    query.add_argument('graph', type=Path)
    query.add_argument('--map', action='append', default=[])
    query.add_argument('--kind', choices=('find', 'neighbors', 'path'), required=True)
    query.add_argument('--node', required=True)
    query.add_argument('--target')
    query.add_argument('--direction', choices=('in', 'out', 'both'), default='both')
    query.add_argument('--max-hops', type=int, default=3)
    query.add_argument('--out', type=Path, required=True)
    update = sub.add_parser('update')
    update.add_argument('graph', type=Path)
    update.add_argument('patch', type=Path)
    update.add_argument('--map', action='append', default=[])
    update.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        maps = read_maps(args.map)
        inputs = {Path(item.split('=', 1)[1]).resolve() for item in args.map if '=' in item}
        if args.command == 'init':
            if args.out.exists() or args.out.resolve() in inputs:
                raise ValueError('Output exists or would overwrite a source map.')
            write_json(args.out, init_graph(maps))
            print(f'Initialized graph with {len(maps)} source(s): {args.out}')
            return
        inputs.add(args.graph.resolve())
        graph = json.loads(args.graph.read_text(encoding='utf-8'))
        if args.command == 'update':
            inputs.add(args.patch.resolve())
            if args.out.exists() or args.out.resolve() in inputs:
                raise ValueError('Output exists or would overwrite an input.')
            patch = json.loads(args.patch.read_text(encoding='utf-8'))
            updated, changes = update_graph(graph, patch)
            report = audit(updated, maps)
            if any(i['severity'] == 'error' for i in report['issues']):
                raise ValueError('Update has structural errors; audit the candidate and preserve the original graph.')
            write_json(args.out, updated)
            print(f'Updated graph with {len(changes)} append-only change(s): {args.out}')
            return
        result = audit(graph, maps)
        if args.command == 'query':
            if not 1 <= args.max_hops <= 4:
                raise ValueError('max-hops must be between 1 and 4.')
            if args.out.resolve() in inputs:
                raise ValueError('Output would overwrite an input.')
            answer = run_query(graph, result, args.kind, args.node, args.target, args.direction, args.max_hops)
            write_json(args.out, answer)
            print(f'Query {answer["result_status"]}: {len(answer["edges"])} edge(s); {args.out}')
            return
        targets = [args.out_dir / name for name in ('graph.json', 'audit.json', 'nodes.csv', 'edges.csv', 'graph.graphml')]
        if any(p.resolve() in inputs for p in targets):
            raise ValueError('Output would overwrite an input.')
        args.out_dir.mkdir(parents=True, exist_ok=True)
        write_json(targets[0], graph)
        omitted = export_graphml(graph, result, targets[4])
        result['graphml_omitted_invalid_records'] = omitted
        write_json(targets[1], result)
        for path, records, columns in (
            (targets[2], graph['nodes'], ('id', 'label', 'type', 'scope', 'instance_source_id', 'aliases', 'mentions')),
            (targets[3], graph['edges'], ('id', 'subject', 'relation', 'object', 'polarity', 'conditions', 'status', 'evidence'))):
            with path.open('w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=columns, extrasaction='ignore')
                writer.writeheader()
                for record in records:
                    writer.writerow({key: json.dumps(record.get(key), ensure_ascii=False) if isinstance(record.get(key), (list, dict))
                                     else record.get(key, '') for key in columns})
        print(f'Checked {result["node_count"]} nodes and {result["edge_count"]} edges; {len(result["issues"])} findings: {args.out_dir}')
    except (ValueError, OSError, UnicodeError, TypeError, KeyError) as exc:
        sys.exit(f'Literature graph workflow failed: {exc}')


if __name__ == '__main__':
    main()
