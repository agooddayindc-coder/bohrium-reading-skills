"""Map actual UTF-8/PDF sources; offsets are exact, not OCR confidence estimates."""
import hashlib
import json
from pathlib import Path


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def map_source(path, source_id):
    path = Path(path).resolve()
    raw = path.read_bytes()
    blocks, warnings = [], []
    if path.suffix.lower() == ".pdf":
        try:
            import pymupdf as fitz
        except ImportError as exc:
            raise ValueError("PDF extraction needs PyMuPDF; use an available reader/OCR and document its limitations.") from exc
        with fitz.open(path) as doc:
            if doc.needs_pass:
                raise ValueError("Encrypted PDF: readable material or its password is needed.")
            pages = len(doc)
            for page_number, page in enumerate(doc, 1):
                page_blocks = []
                for b in page.get_text("blocks", sort=True):
                    if len(b) > 6 and b[6] != 0:
                        continue
                    if not b[4].strip():
                        continue
                    page_blocks.append({"id": f"p{page_number:04d}-b{len(page_blocks)+1:04d}",
                                        "text": b[4], "locator": {"pdf_page": page_number,
                                        "printed_page": None, "bbox_pt": list(b[:4])}})
                blocks.extend(page_blocks)
                if not page_blocks:
                    warnings.append({"kind": "no_text_layer", "pdf_page": page_number,
                                     "action": "Inspect/render this page; use available OCR if needed."})
        extraction = {"method": "PyMuPDF.get_text.blocks", "version": fitz.VersionBind,
                      "pages": pages, "visual_verified": False}
    else:
        text = raw.decode("utf-8-sig")
        offset = 0
        for line_number, line in enumerate(text.splitlines(keepends=True), 1):
            content = line.rstrip("\r\n")
            if content.strip():
                blocks.append({"id": f"l{line_number:06d}", "text": content,
                               "locator": {"line": line_number, "char_start": offset,
                                           "char_end": offset + len(content)}})
            offset += len(line)
        extraction = {"method": "utf8-lines", "offset_unit": "Unicode code points after BOM removal"}
    if not blocks:
        warnings.append({"kind": "empty_source", "action": "Do not infer claims from filename or title."})
    return {"format": "claim-weaver/source-map/1", "source_id": source_id,
            "path": str(path), "filename": path.name, "sha256": digest(raw),
            "extraction": extraction, "warnings": warnings, "blocks": blocks}


def load_maps(specs):
    result = {}
    for spec in specs:
        sid, path = spec.split("=", 1)
        if not sid or sid in result:
            raise ValueError("Source IDs must be nonempty and unique.")
        raw = Path(path).read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        if data.get("source_id") != sid or data.get("format") != "claim-weaver/source-map/1":
            raise ValueError(f"Source-map identity mismatch: {sid}")
        blocks = data.get("blocks")
        if not isinstance(blocks, list) or any(not isinstance(b, dict) or not isinstance(b.get("text"), str) or not isinstance(b.get("id"), str) for b in blocks):
            raise ValueError(f"Malformed source blocks: {sid}")
        if len({b['id'] for b in blocks}) != len(blocks):
            raise ValueError(f"Duplicate source blocks: {sid}")
        result[sid] = {"data": data, "map_sha256": digest(raw),
                       "blocks": {b["id"]: b for b in blocks}}
    return result


def initialize(case_id, maps):
    return {"format": "claim-weaver/ledger/1", "case_id": case_id,
            "extractor": "claim-weaver agent", "scope": "Not reviewed yet",
            "sources": [{"id": sid, "file_sha256": m["data"]["sha256"],
                         "map_sha256": m["map_sha256"], "title": None, "authors": [],
                         "year": None, "version": None, "doi": None,
                         "metadata_note": "Metadata not yet checked against the source."}
                        for sid, m in maps.items()],
            "claims": [], "coverage": [], "issues": [], "changes": []}
