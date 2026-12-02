"""Deterministic evidence integrity checks; not an entailment classifier."""
import json
import re
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path
from source_map import digest

RELATIONS = {"associated_with", "increases", "decreases", "measured_as", "detected_in",
             "no_detectable_difference", "predicts", "used_for", "has_limitation", "other"}
STATUSES = {"supported", "inferred", "uncertain", "unsupported", "contradicted"}
CHECKS = {"atomicity", "subject_direction", "polarity", "quantities_units", "scope", "evidence_sufficiency"}


def nonempty(x):
    return isinstance(x, str) and bool(x.strip())


def numbers(text):
    """Conservative decimal-token guard; not arithmetic, units, OCR or semantic proof."""
    result = set()
    for token in re.findall(r'(?<![\w.])[+\-]?\d+(?:\.\d+)?(?:[eE][+\-]?\d+)?', text):
        try:
            result.add(Decimal(token))
        except InvalidOperation:
            pass
    return result


def scalar_text(value):
    if isinstance(value, dict):
        return ' '.join(scalar_text(v) for v in value.values())
    if isinstance(value, list):
        return ' '.join(scalar_text(v) for v in value)
    return str(value) if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ''


def audit(ledger, maps):
    findings, eligible, resolved = [], {}, {}

    def add(code, detail, claim=None, level="error"):
        findings.append({"code": code, "claim_id": claim, "level": level, "detail": detail})

    if not isinstance(ledger, dict):
        return {"valid": False, "findings": [{"code": "ledger_type", "level": "error", "claim_id": None, "detail": "Ledger must be an object."}], "eligible": {}, "resolved_evidence": {}}
    for key in ("case_id", "extractor", "scope"):
        if not nonempty(ledger.get(key)):
            add("required_field", key)
    if ledger.get("format") != "claim-weaver/ledger/1":
        add("format", "Unsupported ledger format")
    sources = ledger.get("sources")
    if not isinstance(sources, list):
        add("sources_type", "sources must be an array")
        sources = []
    source_by_id, source_bad = {}, set()
    for s in sources:
        if not isinstance(s, dict) or not nonempty(s.get("id")):
            add("source_type", "Each source needs an ID")
            continue
        sid = s["id"]
        if sid in source_by_id:
            add("duplicate_source", sid)
            source_bad.add(sid)
        source_by_id[sid] = s
        m = maps.get(sid)
        if not m:
            add("missing_map", sid)
            source_bad.add(sid)
            continue
        if s.get("map_sha256") != m["map_sha256"] or s.get("file_sha256") != m["data"].get("sha256"):
            add("source_hash", f"Map or source hash mismatch: {sid}")
            source_bad.add(sid)
        try:
            original = Path(m["data"]["path"]).read_bytes()
            if digest(original) != m["data"]["sha256"]:
                raise ValueError("Source changed since mapping")
        except (OSError, KeyError, ValueError) as exc:
            add("source_unavailable_or_changed", f"{sid}: {type(exc).__name__}")
            source_bad.add(sid)
        for field in ("title", "authors", "year", "version"):
            if not s.get(field):
                add("metadata_missing", f"{sid}.{field}: preserve unknown", level="warning")
        if not isinstance(s.get("authors"), list) or any(not nonempty(a) for a in s.get("authors", [])):
            add("authors_type", sid)
            source_bad.add(sid)
        year = s.get("year")
        if year is not None and (type(year) is not int or not 1 <= year <= 9999):
            add("year_type", sid)
            source_bad.add(sid)
        if s.get("doi") is not None and (not isinstance(s['doi'], str) or not re.fullmatch(r"10\.\d{4,9}/\S+", s['doi'], re.I)):
            add("doi_format", sid)
            source_bad.add(sid)
        for key in ("title", "version", "metadata_note"):
            if s.get(key) is not None and not isinstance(s[key], str):
                add("metadata_type", f"{sid}.{key}")
                source_bad.add(sid)
        for warning in m['data'].get('warnings', []):
            add("source_extraction_warning", f"{sid}: {warning}", level="warning")
    claims = ledger.get("claims")
    if not isinstance(claims, list):
        add("claims_type", "claims must be an array")
        claims = []
    ids = [c.get("id") for c in claims if isinstance(c, dict) and nonempty(c.get("id"))]
    duplicate_ids = {i for i, count in Counter(ids).items() if count > 1}
    for cid in duplicate_ids:
        add("duplicate_claim_id", cid, cid)
    signatures = {}
    for index, c in enumerate(claims):
        if not isinstance(c, dict):
            add("claim_type", f"claims[{index}] must be an object")
            continue
        cid = c.get("id") if nonempty(c.get("id")) else f"@index:{index}"
        eligible[cid] = False
        resolved[cid] = []
        for key in ("id", "text", "subject", "object"):
            if not nonempty(c.get(key)):
                add("claim_field", key, cid)
        if not isinstance(c.get("relation"), str) or c['relation'] not in RELATIONS:
            add("relation", "Use the local vocabulary or other + relation_detail", cid)
        if c.get("relation") == "other" and not nonempty(c.get("relation_detail")):
            add("relation_detail", "Explain the actual relation", cid)
        if not isinstance(c.get("status"), str) or c["status"] not in STATUSES:
            add("status", "Unknown claim status", cid)
        if c.get("polarity") not in ("positive", "negative", "uncertain"):
            add("polarity", "Unknown polarity", cid)
        if not isinstance(c.get("qualifiers"), dict):
            add("qualifiers", "Qualifiers must be an object", cid)
        confidence = c.get("confidence", {})
        if not isinstance(confidence, dict) or confidence.get("level") not in ("high", "medium", "low", "unassessed") or not nonempty(confidence.get("basis")):
            add("confidence", "A category and evidence-based explanation are required", cid)
        review = c.get("review", {})
        checked = review.get("checks") if isinstance(review, dict) else None
        if not isinstance(checked, dict) or not all(nonempty(checked.get(k)) for k in CHECKS) or not nonempty(review.get("reviewer")):
            add("review_pending", "Review all six dimensions against the source before support is claimed", cid, "warning")
            reviewed = False
        else:
            reviewed = True
        evidence = c.get("evidence")
        if not isinstance(evidence, list):
            add("evidence_type", "Evidence must be an array", cid)
            evidence = []
        direct, contradiction, quotes = 0, False, []
        for ei, e in enumerate(evidence):
            if not isinstance(e, dict):
                add("evidence_type", f"evidence[{ei}]", cid)
                continue
            sid, bid, quote = e.get("source_id"), e.get("block_id"), e.get("quote")
            if not isinstance(sid, str) or sid not in source_by_id or sid not in maps or sid in source_bad:
                add("evidence_source", f"Unverified source for evidence[{ei}]", cid)
                continue
            block = maps[sid]["blocks"].get(bid) if isinstance(bid, str) else None
            if not block:
                add("evidence_block", f"Unknown block: {bid}", cid)
                continue
            start, end = e.get("start"), e.get("end")
            if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(block["text"]):
                add("evidence_offset", f"Invalid codepoint interval at evidence[{ei}]", cid)
                continue
            if not nonempty(quote) or block["text"][start:end] != quote:
                add("evidence_quote", f"Exact excerpt does not match evidence[{ei}]", cid)
                continue
            role = e.get("role")
            if role not in ("direct", "indirect", "contradicts"):
                add("evidence_role", f"Invalid role at evidence[{ei}]", cid)
            if "locator" in e and e["locator"] != block["locator"]:
                add("evidence_locator", "Do not supply a locator inconsistent with the source map", cid)
            direct += role == "direct"
            contradiction |= role == "contradicts"
            quotes.append(quote)
            resolved[cid].append({**e, "locator": block["locator"],
                                  "source_file_sha256": maps[sid]["data"]["sha256"]})
        if c.get("status") == "supported" and direct == 0:
            add("no_direct_evidence", "Supported records require exact direct evidence", cid)
        if contradiction and c.get("status") == "supported":
            add("contradictory_support", "Keep contradictory records unresolved; do not export as supported", cid)
        if c.get("status") == "contradicted" and not contradiction:
            add("missing_counterevidence", "Contradicted status requires counterevidence", cid)
        # These prompts request semantic checking, never automatically prove/disprove a claim.
        text = c.get("text", "")
        if c.get('status') == 'supported' and isinstance(text, str):
            claim_values = [c.get(k) for k in ('text', 'subject', 'object', 'qualifiers')]
            extra_numbers = numbers(scalar_text(claim_values)) - numbers(' '.join(quotes))
            if extra_numbers:
                add('unbound_numeric_token', 'Claim numbers absent from its exact evidence: ' + ', '.join(map(str, sorted(extra_numbers))) + '. Bind sufficient context or mark an explicitly derived/inferred claim.', cid)
        if isinstance(text, str) and re.search(r"\b(and|whereas|respectively)\b|分别|并且|同时", text, re.I):
            add("atomicity_prompt", "Check for separately judgeable outcomes; retain inseparable estimates and intervals", cid, "warning")
        if isinstance(text, str) and re.search(r"\b(causes?|proves?|equivalent)\b|导致|证明|等效", text, re.I):
            add("strength_prompt", "Check that causal/equivalence strength is supported", cid, "warning")
        if quotes and max(map(len, quotes)) < 15:
            add("short_evidence_prompt", "Verify that subject, outcome and conditions are jointly supported", cid, "warning")
        key = json.dumps([c.get(k) for k in ("subject", "relation", "relation_detail", "object", "polarity", "qualifiers")], sort_keys=True, ensure_ascii=False)
        if key in signatures:
            other = signatures[key]
            add("duplicate_assertion", f"Same structured assertion as {other}; merge evidence or correct the scope", cid)
            add("duplicate_assertion", f"Same structured assertion as {cid}; merge evidence or correct the scope", other)
        else:
            signatures[key] = cid
        eligible[cid] = c.get("status") == "supported" and direct > 0 and not contradiction and reviewed
    for key in ("coverage", "issues", "changes"):
        if not isinstance(ledger.get(key), list):
            add("ledger_field", f"{key} must be an array")
    known_ids = set(ids)
    for row in ledger.get("coverage", []) if isinstance(ledger.get("coverage"), list) else []:
        if not isinstance(row, dict) or not nonempty(row.get("requirement")) or row.get("status") not in ("covered", "partial", "missing", "not_applicable") or not isinstance(row.get("claim_ids"), list) or not nonempty(row.get("basis")):
            add("coverage_row", "Each requirement needs status, claim_ids and a concrete basis")
        elif any(not isinstance(i, str) or i not in known_ids for i in row['claim_ids']):
            add("coverage_claim", "Coverage references an unknown claim")
    for issue in ledger.get('issues', []) if isinstance(ledger.get('issues'), list) else []:
        if not isinstance(issue, dict) or issue.get('kind') not in ('missing_material', 'uncertainty', 'conflict', 'execution_failure') or not nonempty(issue.get('detail')) or not nonempty(issue.get('next_action')):
            add('issue_record', 'Issues need kind, detail and next_action')
    global_errors = any(f["level"] == "error" and f["claim_id"] is None for f in findings)
    for cid in eligible:
        if global_errors or any(f["level"] == "error" and f["claim_id"] == cid for f in findings):
            eligible[cid] = False
    return {"valid": not any(f["level"] == "error" for f in findings), "findings": findings,
            "eligible": eligible, "resolved_evidence": resolved,
            "limitations": ["Checks prove exact excerpt/source integrity, not scientific entailment.",
                            "Semantic reviews are agent/reviewer declarations, not independent verification.",
                            "Missing metadata and extraction warnings require explicit coverage review."]}
