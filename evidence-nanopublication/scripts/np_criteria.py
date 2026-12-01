#!/usr/bin/env python3
"""Operational criteria for claim granularity and evidence sufficiency.

This module exists because "split the paragraph into atomic claims" is not a criterion.
It is an instruction. Two people, or the same person twice, will disagree about whether
`Treatment A increased X and decreased Y` is one claim or two, and a language model will
disagree with itself across runs.

So the two judgements this skill depends on are stated here as deterministic procedures
with named reason codes. They are deliberately conservative: they can prove that a claim
is *probably* compound, and they can refuse to certify that it is atomic. They cannot
prove scientific truth, and nothing here reads for meaning beyond syntax.

Granularity
-----------
A **proposition** is a span with one predicate and its arguments. A claim is *atomic* when
it carries exactly one proposition. If it carries two or more independently
truth-evaluable propositions, it is *compound* (G-codes below). Some structures carry one
proposition but still need a human read, and are reported as *review* rather than
*compound*, so that a hedge or a relative clause does not get mechanically rewritten.

Evidence sufficiency
--------------------
A quote is *sufficient* for a claim when it contains an anchor for the subject, an anchor
for the predicate or object, and every number the claim asserts, and when it is not a
padded copy of a much shorter claim (E-codes below). Sufficiency is about *containment*,
not entailment: a sufficient quote can still fail to support the claim, which is why the
claim also needs a written review basis.
"""
from __future__ import annotations

import re

import np_common as C

# --------------------------------------------------------------------- shared ---
OUTCOME = re.compile(
    r'\b(?:increase[sd]?|decrease[sd]?|reduce[sd]?|raise[sd]?|lower(?:ed)?|'
    r'improve[sd]?|decline[sd]?|enhance[sd]?|suppress(?:ed|es)?|inhibit(?:ed|s)?|'
    r'detect(?:ed|s)?|show(?:ed|s)?|report(?:ed|s)?|remain(?:ed|s)?|'
    r'correlat(?:e|ed|es)|associat(?:e|ed|es)|predict(?:ed|s)?|'
    r'achiev(?:e|ed|es)|reach(?:ed|es)?|attain(?:ed|s)?|gain(?:ed|s)?|'
    r'lose|lost|differ(?:ed|s)?|contain(?:ed|s)?|lead|led|exceed(?:ed|s)?|'
    r'reach(?:ed)?|measure[sd]?|quantif(?:y|ied)|identif(?:y|ied)|confirm(?:ed|s)?|'
    r'find|found|observ(?:e|ed)|established|used|enable[sd]?|require[sd]?|'
    r'eliminat(?:e|ed)|clear(?:ed)?|bind|bound|activat(?:e|ed)|express(?:ed|es)?)\b',
    re.IGNORECASE)

COORDINATORS = re.compile(r'\b(?:and|but|whereas|while|yet)\b', re.IGNORECASE)

RANGE_PATTERNS = (
    re.compile(r'\bbetween\b[^.;]{0,80}?\band\b', re.IGNORECASE),
    re.compile(r'\bfrom\b[^.;]{0,60}?\b(?:to|and)\b', re.IGNORECASE),
    re.compile(r'\d\s*(?:-|\u2013|\u2014|to)\s*\d', re.IGNORECASE),
)

ABSENCE = re.compile(r'\b(?:not\s+(?:stated|reported|shown|given|available|specified|described|'
                     r'provided|measured|tested)|unknown|unclear|no\s+data)\b', re.IGNORECASE)

HEDGES = re.compile(r'\b(?:may|might|could|suggest(?:s|ed)?|appears?|seems?|likely|'
                    r'possible|possibly|presumably|probably)\b', re.IGNORECASE)

COPULA = re.compile(r'\b(?:is|are|was|were|has|have|had|can|could|will|would|remains?|'
                    r'becomes?|seems?|appears?)\b', re.IGNORECASE)
PREPOSITION_START = re.compile(r'^\s*(in|at|for|with|from|on|under|during|among)\b', re.IGNORECASE)
PROTOCOL_CUE = re.compile(r'\b(?:allocated|assigned|divided into|grouped|dosed|administered|'
                          r'inoculated|incubated|treated with|per group|animals per group|'
                          r'collected|stored|prepared|diluted)\b|\bn\s*=', re.IGNORECASE)

PRESCRIPTIVE = re.compile(r'\b(?:should|must|ought|cannot be excluded|it is recommended|we recommend|'
                          r'needs? to be|remains? to be (?:confirmed|determined|established))\b',
                          re.IGNORECASE)

NONRESTRICTIVE = re.compile(r',\s*(?:which|who|where|whose)\b', re.IGNORECASE)

CJK_CLAUSE = re.compile(r'[\u3400-\u9fff]')

SEVERITY_ORDER = {'atomic': 0, 'review': 1, 'compound': 2}


def _segments(text):
    """Split on coordination and semicolons, protecting range constructs.

    Returns the text of each segment, trimmed, so callers can quote the exact span they
    are complaining about.
    """
    protected = list(text)
    for pattern in RANGE_PATTERNS:
        for match in pattern.finditer(text):
            for index in range(match.start(), match.end()):
                if protected[index] in ' \t\n':
                    protected[index] = '\x00'
    masked = ''.join(protected)
    cuts = [(match.start(), match.end()) for match in re.finditer(r'[;]', masked)]
    cuts += [(match.start(), match.end()) for match in COORDINATORS.finditer(masked)]
    if not cuts:
        return [text.strip()] if text.strip() else []
    pieces, last = [], 0
    for start, end in sorted(cuts):
        if start > last:
            pieces.append(text[last:start].strip())
        last = max(last, end)
    if last < len(text):
        pieces.append(text[last:].strip())
    return [piece for piece in pieces if piece]


def _is_proposition(span):
    """True when a span asserts something testable: a predicate, or a value + unit."""
    if len(span.strip()) < 3:
        return False
    if OUTCOME.search(span):
        return True
    # A bare noun phrase has no finite verb and is not a proposition.
    if C.NUMBER.search(span) and re.search(r'%|\bmg\b|\bml\b|\bkg\b|\bcopies\b|\byears?\b|'
                                           r'\bdays?\b|\bhours?\b|\bfold\b|\bnt\b', span, re.IGNORECASE):
        return True
    return False


def _split_candidates(segments):
    cleaned = []
    for span in segments:
        piece = span.strip(' ,;.')
        if len(piece) >= 8:
            cleaned.append(piece)
    return cleaned


def granularity_verdict(text):
    """Return a graded granularity verdict with named reasons.

    ``verdict`` is ``atomic`` (no structural evidence of more than one proposition),
    ``review`` (one proposition, but a structure a reviewer should look at) or
    ``compound`` (two or more independently truth-evaluable propositions).

    The result is a *structural* verdict. ``atomic`` means "no reason was found to
    object", not "proven atomic".
    """
    text = C.normalized(text) if isinstance(text, str) else ''
    reasons, severity = [], 'atomic'
    if not text:
        return {'verdict': 'compound', 'reasons': [{'code': 'G0_empty', 'detail': 'empty claim text'}],
                'split_candidates': [], 'segment_count': 0}

    if CJK_CLAUSE.search(text):
        # Punctuation-level splitting is unreliable for unsegmented Chinese text; report
        # the structural signals only and leave the judgement to the reviewer.
        codes = []
        if text.count('\uff0c') >= 2 and re.search(r'[;\uff1b]', text):
            codes.append({'code': 'G9_cjk_multiclause',
                          'detail': 'several clauses joined by full-width punctuation'})
        hedged = HEDGES.search(text)
        if hedged:
            codes.append({'code': 'G7_hedged', 'detail': f'hedge {hedged.group(0)!r} narrows the assertion'})
        return {'verdict': 'review' if codes else 'atomic', 'reasons': codes,
                'split_candidates': [], 'segment_count': text.count('\uff0c') + 1}

    segments = _segments(text)
    propositions = [span for span in segments if _is_proposition(span)]
    if len(segments) > 1 and len(propositions) >= 2:
        verbs = [OUTCOME.search(span).group(0).casefold() if OUTCOME.search(span) else None
                 for span in propositions]
        if len(set(v for v in verbs if v)) >= 2:
            reasons.append({'code': 'G1_coordinated_predicates',
                            'detail': f'{len(propositions)} propositions with different predicates: '
                                      + ', '.join(sorted({v for v in verbs if v}))})
            severity = 'compound'
        elif all(v for v in verbs) and len(set(verbs)) == 1 and len(propositions) >= 2:
            reasons.append({'code': 'G2_coordinated_objects',
                            'detail': f'one predicate {verbs[0]!r} applied to {len(propositions)} '
                                      'distinct argument sets; each needs its own claim'})
            severity = 'compound'
        elif any(OUTCOME.search(span) for span in propositions):
            reasons.append({'code': 'G3_coordinated_propositions',
                            'detail': f'{len(propositions)} independently testable clauses'})
            severity = 'compound'
        elif PROTOCOL_CUE.search(text):
            # No clause reports an outcome and the sentence reads as a procedure: dose,
            # group size, duration. One regimen may be one proposition, so it is a
            # review note rather than a split order.
            reasons.append({'code': 'G15_protocol_enumeration',
                            'detail': f'{len(propositions)} protocol details in one sentence '
                                      '(dose, group size, duration); keep them together or split deliberately'})
            severity = 'review'
        else:
            reasons.append({'code': 'G3_coordinated_propositions',
                            'detail': f'{len(propositions)} independently testable clauses'})
            severity = 'compound'

    if re.search(r'\brespectively\b', text, re.IGNORECASE):
        reasons.append({'code': 'G4_respectively',
                        'detail': 'explicit parallel mapping between two lists'})
        severity = 'compound'
    if re.search(r'[;]', text) and len(_split_candidates(segments)) >= 2:
        if not any(reason['code'].startswith(('G1', 'G2', 'G3')) for reason in reasons):
            absence_side = [span for span in segments if ABSENCE.search(span)]
            if absence_side and len(segments) == 2:
                # "X does A; the value is not reported" is one claim about what the source
                # reports, not two results. Downgrade to a review note.
                reasons.append({'code': 'G10_meta_absence_split',
                                'detail': 'semicolon joins an assertion with a statement about what '
                                          'the source does not report'})
                severity = 'review' if severity == 'atomic' else severity
            else:
                reasons.append({'code': 'G5_semicolon', 'detail': 'semicolon joins separate assertions'})
                severity = 'compound'
    if len(segments) >= 3 and all(COPULA.search(span) or _is_proposition(span) for span in segments):
        if not any(reason['code'].startswith(('G1', 'G2', 'G3')) for reason in reasons):
            reasons.append({'code': 'G11_serial_coordination',
                            'detail': f'{len(segments)} coordinated clauses, each with its own predicate'})
            severity = 'compound'
    if len(segments) == 2 and all(COPULA.search(span) and C.NUMBER.search(span) for span in segments):
        reasons.append({'code': 'G14_serial_measurements',
                        'detail': 'two quantitative predicates in one sentence; whether they form one '
                                  'proposition or two depends on whether they describe the same object'})
        if severity == 'atomic':
            severity = 'review'
    if len(segments) == 2 and PREPOSITION_START.match(segments[1]) and not PREPOSITION_START.match(segments[0]):
        reasons.append({'code': 'G12_coordinated_adjunct',
                        'detail': 'one predicate applied to two coordinated locations/conditions; '
                                  'check that the claim does not over-generalise'})
        if severity == 'atomic':
            severity = 'review'
    prescriptive = PRESCRIPTIVE.search(text)
    if prescriptive:
        reasons.append({'code': 'G13_prescriptive',
                        'detail': f'{prescriptive.group(0)!r} is an interpretation, not a measurement'})
        if severity == 'atomic':
            severity = 'review'
    if len(re.findall(r'\band\b', text, re.IGNORECASE)) >= 2 and len(C.NUMBER.findall(text)) >= 3:
        reasons.append({'code': 'G6_many_coordinated_values',
                        'detail': 'several values coordinated in one sentence'})
        if severity == 'atomic':
            severity = 'review'

    if NONRESTRICTIVE.search(text) and OUTCOME.search(NONRESTRICTIVE.split(text, 1)[-1]):
        reasons.append({'code': 'G8_nonrestrictive_result',
                        'detail': 'relative clause carries a second result'})
        if severity == 'atomic':
            severity = 'review'
    hedged = HEDGES.search(text)
    if hedged:
        reasons.append({'code': 'G7_hedged',
                        'detail': f'hedge {hedged.group(0)!r} must be preserved, not strengthened'})
        if severity == 'atomic':
            severity = 'review'

    return {'verdict': severity, 'reasons': reasons,
            'split_candidates': _split_candidates(segments) if severity == 'compound' else [],
            'segment_count': len(segments)}


# ------------------------------------------------------- evidence sufficiency ---
ANCHOR_RATIO = 0.5
PAD_FACTOR = 3
PAD_SLACK = 80


def _anchor_hit(tokens, quote_tokens):
    if not tokens:
        return None
    return len(set(tokens) & quote_tokens) / len(set(tokens))


def evidence_sufficiency(claim, quotes):
    """Return a graded sufficiency verdict for one claim against its quotes.

    Checks containment only. The entity test is deliberately generous: a quote is
    anchored when it shares at least one content word with the subject *or* the object,
    because a faithful claim usually paraphrases one of them. It is reported as thin when
    the quote shares nothing with either, when an asserted number is absent, or when the
    quote is padded far beyond the claim.
    """
    quotes = [q for q in quotes if isinstance(q, str) and q.strip()]
    joined = ' '.join(quotes)
    if not quotes:
        return {'verdict': 'thin', 'missing': ['no_quote'], 'notes': [],
                'quote_chars': 0, 'claim_chars': 0}
    claim = claim if isinstance(claim, dict) else {}
    quote_tokens = set(C.content_tokens(joined))
    subject, obj = str(claim.get('subject') or ''), str(claim.get('object') or '')
    text = str(claim.get('text') or '')
    cjk = C.has_cjk(joined) and (C.has_cjk(subject) or C.has_cjk(obj))

    missing, notes, ratios = [], [], {}
    if not cjk:
        for name, value in (('subject', subject), ('object', obj)):
            ratio = _anchor_hit(C.content_tokens(value), quote_tokens)
            if ratio is None:
                continue
            ratios[name] = round(ratio, 2)
            if ratio > 0:
                continue
            notes.append(f'no {name} term occurs in the quote')
        if ratios and not any(value > 0 for value in ratios.values()):
            missing.append('entity_anchor')

    asserted = C.numbers(text + ' ' + subject + ' ' + obj)
    absent = sorted(asserted - C.numbers(joined))
    if absent:
        missing.append('numbers')
        notes.append('numbers absent from the quote: ' + ', '.join(absent))

    quote_chars, claim_chars = len(joined), len(text)
    padded = quote_chars > PAD_FACTOR * claim_chars + PAD_SLACK
    if padded:
        notes.append(f'quote is {quote_chars} characters for a {claim_chars}-character claim')
    verdict = 'padded' if padded and not missing else ('thin' if missing else 'sufficient')
    return {'verdict': verdict, 'missing': missing, 'notes': notes,
            'anchor_overlap': ratios, 'quote_chars': quote_chars, 'claim_chars': claim_chars}


def worst(*verdicts):
    """Return the most severe granularity verdict of the arguments."""
    return max(verdicts, key=lambda v: SEVERITY_ORDER.get(v, 0))
