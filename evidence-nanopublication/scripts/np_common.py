#!/usr/bin/env python3
"""Shared text, matching and file helpers for the evidence-nanopublication skill.

Standard library only. These helpers do not interpret science: they make quoting,
sentence segmentation and location bookkeeping deterministic so that the reading
agent can focus on claim content and evidence sufficiency.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path

SCHEMA_WORK = 'evidence-nanopub-work/v2'
SCHEMA_WORK_V1 = 'evidence-nanopub-work/v1'
SCHEMA_RESULT = 'evidence-nanopub-result/v2'
SKILL_NAME = 'evidence-nanopublication'
SKILL_VERSION = '2.2.1'

RELATIONS = {
    'associated_with', 'compared_with', 'correlates_with', 'decreases', 'detected_in',
    'detects', 'differs_from', 'enables', 'expressed_in', 'has_limitation', 'increases',
    'inhibits', 'limited_by', 'measured_as', 'no_detectable_change', 'predicts',
    'prevents', 'requires', 'suggests', 'supports', 'treats', 'used_for',
    'causes', 'binds', 'activates', 'localized_to', 'reports', 'validated_by', 'other',
}
RELATION_ALIASES = {
    'detect': 'detects', 'detected': 'detects', 'detection': 'detects',
    'detecting': 'detects', 'identifies': 'detects', 'identified': 'detects',
    'increase': 'increases', 'increased': 'increases', 'raise': 'increases',
    'decrease': 'decreases', 'decreased': 'decreases', 'reduce': 'decreases',
    'reduced': 'decreases', 'lower': 'decreases', 'lowered': 'decreases',
    'no_change': 'no_detectable_change', 'unchanged': 'no_detectable_change',
    'associate': 'associated_with', 'associated': 'associated_with',
    'correlate': 'correlates_with', 'correlated': 'correlates_with',
    'compare': 'compared_with', 'compared': 'compared_with',
    'measure': 'measured_as', 'measured': 'measured_as', 'quantified': 'measured_as',
    'predict': 'predicts', 'predicted': 'predicts',
    'inhibit': 'inhibits', 'inhibited': 'inhibits', 'suppress': 'inhibits',
    'enable': 'enables', 'enabled': 'enables', 'require': 'requires',
    'required': 'requires', 'limit': 'limited_by', 'limited': 'limited_by',
    'differ': 'differs_from', 'differs': 'differs_from', 'different_from': 'differs_from',
    'suggest': 'suggests', 'suggested': 'suggests', 'support': 'supports',
    'supported': 'supports', 'cause': 'causes', 'caused': 'causes',
    'prevent': 'prevents', 'prevented': 'prevents', 'treat': 'treats',
    'treated': 'treats', 'bind': 'binds', 'bound': 'binds',
    'activate': 'activates', 'activated': 'activates',
    'express': 'expressed_in', 'expressed': 'expressed_in',
    'localize': 'localized_to', 'localized': 'localized_to',
    'use': 'used_for', 'used': 'used_for', 'uses': 'used_for', 'detectedin': 'detected_in',
    'report': 'reports', 'reported': 'reports', 'validate': 'validated_by',
    'validated': 'validated_by', 'validation': 'validated_by',
}


def normalize_relation(value):
    """Return (canonical relation, raw text); unknown relations become ``other``."""
    raw = normalized(value)
    key = re.sub(r'[^a-z0-9]+', '_', raw.casefold()).strip('_')
    if key in RELATIONS:
        return key, raw
    if key in RELATION_ALIASES:
        return RELATION_ALIASES[key], raw
    first = key.split('_')[0] if key else ''
    if first in RELATION_ALIASES and len(key.split('_')) <= 3:
        return RELATION_ALIASES[first], raw
    return 'other', raw
STATUSES = {'supported', 'inferred', 'uncertain', 'unsupported', 'contradicted'}
POLARITIES = {'positive', 'negative', 'uncertain', 'none', 'mixed'}
LEVELS = {'high', 'medium', 'low', 'unassessed'}
ROLES = {'direct', 'indirect', 'contradicts'}
RUN_STATUSES = {'success', 'partial', 'failed'}

STOPWORDS = set('''
a an the of in on for to with and or by from as at is are was were be been being
this that these those we our it its their they them not no than which who whom whose
after before during between among then also such can could may might should would
has have had do does did more most less least very both each other into within
without using used use study studies result results reported report reports show
shows showed shown found find observed observe compared comparison compare
significantly significant increase increased increases decrease decreased decreases
higher lower greater smaller group groups patient patients sample samples
respectively however therefore thus moreover furthermore whereas while but
'''.split())

# Conservative synonym folding for the key-term overlap check only.
SYNONYMS = {
    'reduced': 'decrease', 'reduction': 'decrease', 'reduces': 'decrease', 'lowered': 'decrease',
    'declined': 'decrease', 'downregulated': 'decrease', 'decreased': 'decrease',
    'elevated': 'increase', 'raised': 'increase', 'upregulated': 'increase',
    'augmented': 'increase', 'enhanced': 'increase', 'increased': 'increase',
    'elevates': 'increase', 'raises': 'increase', 'enhances': 'increase',
    'greater': 'increase', 'higher': 'increase', 'lower': 'decrease',
    'detected': 'detect', 'detection': 'detect', 'detects': 'detect',
    'associated': 'associate', 'association': 'associate', 'correlated': 'associate',
    'correlation': 'associate', 'relationship': 'associate',
    'predicted': 'predict', 'predictive': 'predict', 'prediction': 'predict',
    'measured': 'measure', 'measurement': 'measure', 'quantified': 'measure',
    'inhibited': 'inhibit', 'inhibition': 'inhibit', 'suppressed': 'inhibit',
    'promoted': 'promote', 'promotion': 'promote',
    'mortality': 'death', 'died': 'death', 'survival': 'survive',
}

CJK = re.compile(r'[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]')
NUMBER = re.compile(r'(?<![A-Za-z0-9_.])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])')
CITATION = re.compile(r'\[\s*\d+(?:\s*[,;\-\u2013\u2014]\s*\d+)*\s*\]')
DOI = re.compile(r'^10\.\d{4,9}/\S+$', re.IGNORECASE)
SOFT_HYPHEN = '\u00ad'

RESULT_HINT = re.compile(
    r'(\bp\s*[<=>]\s*0?\.\d+|\d+(?:\.\d+)?\s*%|\b(?:fold|times)\b|'
    r'\b(?:increase|increased|decrease|decreased|reduced|higher|lower|greater|'
    r'significant|significantly|correlat|associated|detected|sensitivity|'
    r'specificity|median|mean|hazard ratio|odds ratio|confidence interval)\w*\b)',
    re.IGNORECASE)
OUTCOME_VERB = re.compile(
    r'\b(?:increase[sd]?|decrease[sd]?|reduce[sd]?|raise[sd]?|lower(?:ed)?|'
    r'improve[sd]?|decline[sd]?|enhance[sd]?|suppress(?:ed)?|inhibit(?:ed)?|'
    r'detect(?:ed|s)?|show(?:ed|s)?|report(?:ed|s)?|remain(?:ed|s)?|'
    r'correlat(?:e|ed|es)|associat(?:e|ed|es)|predict(?:ed|s)?|'
    r'achiev(?:e|ed|es)|reach(?:ed|es)?|attain(?:ed|s)?|had|has|have|gain(?:ed|s)?|'
    r'lose|lost|differ(?:ed|s)?|contain(?:ed|s)?|lead|led|'
    r'higher|lower|greater|smaller|superior|inferior)\b',
    re.IGNORECASE)
ABBREVIATIONS = ('e.g.', 'i.e.', 'et al.', 'fig.', 'figs.', 'vs.', 'approx.', 'no.',
                 'ref.', 'refs.', 'suppl.', 'eq.', 'dr.', 'mr.', 'ms.', 'prof.', 'ca.')


def is_string(value):
    return isinstance(value, str) and bool(value.strip())


def normalized(value):
    if not isinstance(value, str):
        return ''
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFC', value)).strip()


def dehyphenated(value):
    """Normalise soft hyphens and PDF line-break hyphenation for comparison only."""
    if not isinstance(value, str):
        return ''
    text = re.sub(r'\u00ad\s*\n\s*', '', value)
    text = text.replace(SOFT_HYPHEN, '')
    text = re.sub(r'([A-Za-z])-\s*\n\s*([a-z])', r'\1\2', text)
    text = re.sub(r'([A-Za-z])-\s+([a-z])', r'\1\2', text)
    return normalized(text)


def has_cjk(value):
    return bool(isinstance(value, str) and CJK.search(value))


def now_iso():
    """Timestamp for run records.

    ``NANOPUB_DETERMINISTIC=1`` pins it to the Unix epoch so that re-running the same
    inputs produces byte-identical JSON. This is what makes "repeat runs agree" a testable
    claim rather than an assurance.
    """
    if os.environ.get('NANOPUB_DETERMINISTIC') == '1':
        return '1970-01-01T00:00:00+00:00'
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def case_id_of(case):
    """Best-effort case identifier from a case.json-shaped mapping."""
    if not isinstance(case, dict):
        return None
    for key in ('case_id', 'caseId', 'id', 'task_id', 'taskId', 'slug'):
        value = case.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def sha_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def _stem(word):
    word = SYNONYMS.get(word, word)
    if len(word) > 4 and word.endswith('ies'):
        return word[:-3] + 'y'
    if len(word) > 4 and word.endswith('s') and not word.endswith(('ss', 'us', 'is')):
        return word[:-1]
    return word


def content_tokens(value):
    if not isinstance(value, str):
        return []
    folded = unicodedata.normalize('NFKC', value).casefold()
    folded = CITATION.sub(' ', folded)
    words = re.findall(r'[a-z0-9]+', folded)
    return [_stem(w) for w in words if len(w) > 2 and w not in STOPWORDS]


def numbers(value):
    if not isinstance(value, str):
        return set()
    # U+2212 minus and en dash appear in typeset numbers; fold them so -3.148 and \u22123.148
    # are the same asserted number.
    value = value.replace('\u2212', '-').replace('\u2013', '-')
    cleaned = CITATION.sub(' ', normalized(value))
    return {m.group().replace(',', '') for m in NUMBER.finditer(cleaned)}


def sentence_spans(text):
    """Return (start, end) spans of sentence-like units in a raw block text.

    Conservative: known abbreviations and decimals are protected, and very short
    fragments are merged into the following sentence. Spans are exact offsets in
    the supplied string, so quotes copied from them stay verbatim.
    """
    if not isinstance(text, str) or not text.strip():
        return []
    # Mask in place, one character for one character. Rewriting the string with
    # replacements of a different length shifts every later offset, which showed up as
    # quotes that began mid-word ("weight did not differ" for "Body weight did not
    # differ") whenever the sentence contained a decimal.
    chars = list(text)
    lowered = text.casefold()
    for abbr in ABBREVIATIONS:
        at = lowered.find(abbr)
        while at >= 0:
            for index in range(at, at + len(abbr)):
                if chars[index] == '.':
                    chars[index] = '\x01'
            at = lowered.find(abbr, at + len(abbr))
    for match in re.finditer(r'(?<=\d)\.(?=\d)', text):
        chars[match.start()] = '\x01'
    protected = ''.join(chars)
    spans = []
    start = 0
    for match in re.finditer(r'(?<=[.!?])\s+(?=[A-Z0-9(\[])', protected):
        end = match.start()
        if end > start:
            spans.append((start, end))
        start = match.end()
    if start < len(protected):
        spans.append((start, len(protected)))
    cleaned = []
    for start, end in spans:
        piece = text[start:end]
        while piece and piece[0].isspace():
            start += 1
            piece = piece[1:]
        while piece and piece[-1].isspace():
            end -= 1
            piece = piece[:-1]
        if not piece:
            continue
        if cleaned and len(piece) < 25:
            cleaned[-1] = (cleaned[-1][0], end)
        else:
            cleaned.append((start, end))
    return cleaned


def split_sentences(text):
    return [text[a:b] for a, b in sentence_spans(text)]


def load_source_map(path):
    data = read_json(path)
    if not isinstance(data, dict) or not isinstance(data.get('blocks'), list):
        raise ValueError(f'{path}: source map must contain a blocks array.')
    blocks = {}
    for block in data['blocks']:
        if (not isinstance(block, dict) or not isinstance(block.get('id'), str)
                or block['id'] in blocks or not isinstance(block.get('text'), str)):
            raise ValueError(f'{path}: invalid or duplicate source block.')
        blocks[block['id']] = block
    return data, blocks


def map_sha(path):
    return sha_file(path)


def load_maps(items):
    mappings = {}
    for item in items or []:
        if '=' not in item:
            raise ValueError('Use --map source-id=path for each source map.')
        name, file_name = item.split('=', 1)
        if not name or name in mappings:
            raise ValueError('Source-map IDs must be nonempty and unique.')
        data, blocks = load_source_map(Path(file_name))
        mappings[name] = {'map': data, 'sha256': map_sha(Path(file_name)), 'blocks': blocks,
                          'path': str(Path(file_name).resolve())}
    return mappings


def quote_match(quote, block_text):
    """Return 'exact', 'dehyphenated' or None for a quote against block text."""
    if not isinstance(quote, str) or not quote.strip():
        return None
    if normalized(quote) in normalized(block_text):
        return 'exact'
    if dehyphenated(quote) in dehyphenated(block_text):
        return 'dehyphenated'
    return None


def find_span(quote, block_text):
    """Raw offsets of an exactly occurring quote in block text, else (None, None)."""
    if not isinstance(quote, str) or not quote or not isinstance(block_text, str):
        return None, None
    start = block_text.find(quote)
    if start < 0:
        return None, None
    return start, start + len(quote)


def block_locator(block, key, default=None):
    locator = block.get('locator') if isinstance(block, dict) else None
    if isinstance(locator, dict) and locator.get(key) is not None:
        return locator[key]
    return default


def section_of(block):
    return block_locator(block, 'section')


def top_section_of(block):
    """Level-1 heading (e.g. '3. Results') so subsections inherit the section role."""
    return block_locator(block, 'top_section') or block_locator(block, 'section')


def page_of(block):
    return block_locator(block, 'page')


def is_usable_block(block):
    if not isinstance(block, dict) or not isinstance(block.get('text'), str):
        return False
    text = block['text'].strip()
    if len(text) < 30:
        return False
    if block.get('type') in ('heading_candidate', 'figure_caption_candidate',
                             'table_caption_candidate', 'table_text_candidate'):
        return False
    flags = block.get('flags') or []
    if 'repeated_margin_candidate' in flags:
        return False
    return True


def atomicity_hints(text):
    """Cheap structural hints, not verdicts. Returns a list of short codes."""
    hints = []
    if not isinstance(text, str):
        return hints
    if re.search(r'[;\uff1b]', text):
        hints.append('semicolon')
    if re.search(r'\brespectively\b', text, re.IGNORECASE):
        hints.append('respectively')
    if re.search(r'\b(?:and|while|whereas|but)\b', text, re.IGNORECASE):
        parts = re.split(r'\b(?:and|while|whereas|but)\b', text, flags=re.IGNORECASE)
        meaningful = [p for p in parts if p.strip()]
        range_join = re.search(r'\b(?:between|from)\b[^.;]{0,80}?\b(?:and|to)\b', text, re.IGNORECASE)
        if len(meaningful) >= 2 and all(OUTCOME_VERB.search(p) for p in meaningful):
            hints.append('paired_outcomes')
        elif not range_join and len(meaningful) >= 2 and sum(bool(NUMBER.search(p)) for p in meaningful) >= 2:
            hints.append('paired_measurements')
        elif not range_join and len(meaningful) >= 2 and (OUTCOME_VERB.search(meaningful[0]) or NUMBER.search(meaningful[0])) \
                and (OUTCOME_VERB.search(meaningful[1]) or NUMBER.search(meaningful[1])):
            hints.append('paired_clauses')
    if len(re.findall(r'\band\b', text, re.IGNORECASE)) >= 2 and len(NUMBER.findall(text)) >= 3:
        hints.append('many_coordinated_values')
    return hints