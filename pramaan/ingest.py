"""Document ingestion: registry metadata, checksum, page text, OCR detection."""
from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import re
import shutil
from pathlib import Path

import pymupdf

from .config import load_config
from .router import assign_sections
from .store import Store, now_iso
from .textutil import normalize, page_text

DOC_TYPES = ["RHP", "EXCHANGE_FILING", "ISSUER_AD", "LM_FILING", "ANCHOR_FILING", "RATING_RATIONALE", "POLICY",
             "CME_SUMMARY", "PUBLIC_SNAPSHOT", "PREVIOUS_NOTE", "TEMPLATE"]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _kv_lines(data: dict, prefix: str = "") -> list[str]:
    lines = []
    for k, v in data.items():
        if isinstance(v, dict):
            lines.extend(_kv_lines(v, f"{prefix}{k} - "))
        elif isinstance(v, list):
            lines.append(f"{prefix}{k}: " + "; ".join(str(i) for i in v))
        else:
            lines.append(f"{prefix}{k}: {v}")
    return lines


def _xlsx_pages(path: Path) -> list[dict]:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    pages = []
    for i, ws in enumerate(wb.worksheets, start=1):
        lines = [f"[Sheet: {ws.title}]"]
        for row in ws.iter_rows():
            cells = []
            for c in row:
                v = c.value
                if v is None:
                    continue
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    fmt = c.number_format or ""
                    m = re.search(r"\.(0+)", fmt)
                    if m:
                        dec = len(m.group(1))
                        v = f"{v:,.{dec}f}" if "," in fmt else f"{v:.{dec}f}"
                    else:
                        v = repr(v) if isinstance(v, float) and not float(v).is_integer() else str(int(v))
                elif hasattr(v, "strftime"):
                    v = v.strftime("%d-%b-%Y")
                cells.append(str(v))
            if cells:
                lines.append("  ".join(cells))
        pages.append({"page_no": i, "text": "\n".join(normalize(x) for x in lines), "needs_ocr": False,
                      "text_source": "xlsx"})
    return pages


def parse_document(path: Path, ocr_min_chars: int) -> tuple[list[dict], dict]:
    """Return (pages, extra_meta). Pages: {page_no, text, needs_ocr, text_source}."""
    ext = path.suffix.lower()
    meta: dict = {}
    if ext == ".pdf":
        doc = pymupdf.open(path)
        pages = []
        for i, page in enumerate(doc, start=1):
            text = page_text(page)
            has_images = bool(page.get_images(full=False))
            needs_ocr = len(text.replace("\n", "").strip()) < ocr_min_chars and (has_images or not text.strip())
            pages.append({"page_no": i, "text": text, "needs_ocr": needs_ocr,
                          "text_source": "pending_ocr" if needs_ocr else "text_layer"})
        return pages, meta
    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        for k in ("retrieved_at", "source_url", "source"):
            if k in data:
                meta[k] = data[k]
        body = data.get("fields") or data.get("data") or {k: v for k, v in data.items()
                                                         if k not in ("retrieved_at", "source_url", "source")}
        header = [f"Source: {data.get('source', '')}", f"Retrieved at: {data.get('retrieved_at', '')}"]
        text = "\n".join(normalize(x) for x in header + _kv_lines(body))
        return [{"page_no": 1, "text": text, "needs_ocr": False, "text_source": "json"}], meta
    if ext == ".csv":
        rows = list(csv.reader(io.StringIO(path.read_text(encoding="utf-8-sig"))))
        text = "\n".join(normalize("  ".join(c for c in r if c)) for r in rows if any(r))
        return [{"page_no": 1, "text": text, "needs_ocr": False, "text_source": "csv"}], meta
    if ext in (".xlsx", ".xlsm"):
        return _xlsx_pages(path), meta
    if ext in (".html", ".htm"):
        raw = path.read_text(encoding="utf-8", errors="replace")
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        raw = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li|h\d)>", "\n", raw)
        raw = re.sub(r"(?i)</t[dh]>", "  ", raw)
        text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
        lines = [normalize(x) for x in text.split("\n") if normalize(x)]
        return [{"page_no": 1, "text": "\n".join(lines), "needs_ocr": False, "text_source": "html"}], meta
    if ext in (".png", ".jpg", ".jpeg"):
        return [{"page_no": 1, "text": "", "needs_ocr": True, "text_source": "pending_ocr"}], meta
    text = path.read_text(encoding="utf-8", errors="replace")
    return [{"page_no": 1, "text": "\n".join(normalize(x) for x in text.splitlines()), "needs_ocr": False,
             "text_source": "text"}], meta


def ingest(store: Store, case_id: str, src: Path, *, doc_type: str, user: str, version_date: str = "",
           source_owner: str = "", confidentiality: str = "PUBLIC", retrieved_at: str = "",
           source_url: str = "") -> dict:
    cfg = load_config()
    if doc_type not in DOC_TYPES:
        raise ValueError(f"unknown doc_type {doc_type}; expected one of {DOC_TYPES}")
    if confidentiality not in cfg.settings["confidentiality_levels"]:
        raise ValueError(f"unknown confidentiality {confidentiality}")
    src = Path(src)
    digest = sha256_file(src)
    for d in store.documents(case_id):
        if d["sha256"] == digest:
            raise ValueError(f"duplicate upload: {src.name} matches {d['doc_id']} ({d['file_name']}) by checksum")
    doc_id = store.next_doc_id(case_id)
    dest_dir = cfg.data_dir / "cases" / case_id / "docs"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{doc_id}__{src.name}"
    shutil.copyfile(src, dest)

    pages, meta = parse_document(dest, cfg.settings["extraction"]["ocr_min_chars"])
    if doc_type == "RHP":
        assign_sections(pages)
    retrieved_at = retrieved_at or meta.get("retrieved_at", "")
    source_url = source_url or meta.get("source_url", "")
    rec = {
        "doc_id": doc_id, "case_id": case_id, "file_name": src.name, "doc_type": doc_type,
        "version_date": version_date, "source_owner": source_owner, "confidentiality": confidentiality,
        "sha256": digest, "ingested_at": now_iso(), "ingested_by": user, "retrieved_at": retrieved_at,
        "source_url": source_url, "page_count": len(pages),
        "ocr_pages_json": json.dumps([p["page_no"] for p in pages if p["needs_ocr"]]),
        "path": str(dest), "meta_json": json.dumps(meta, default=str),
    }
    store.add_document(rec)
    store.save_pages(doc_id, pages)
    store.audit(case_id, user, "DOCUMENT_INGESTED", doc_id, source_file=src.name,
                after={k: rec[k] for k in ("file_name", "doc_type", "version_date", "source_owner", "confidentiality",
                                           "sha256", "retrieved_at", "page_count")})
    return store.document(doc_id)
