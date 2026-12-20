"""Section router: maps RHP pages to their standard sections so extraction reads only relevant pages."""
from __future__ import annotations

from .config import FieldDef, load_config
from .textutil import norm_key


def assign_sections(pages: list[dict]) -> None:
    """Set page['section'] using RHP running headers / section titles (first lines of each page)."""
    titles = [t.upper() for t in load_config().rhp_sections]
    current = "COVER"
    for p in pages:
        head = [ln.strip().upper() for ln in (p.get("text") or "").split("\n")[:3] if ln.strip()]
        for ln in head:
            hit = next((t for t in sorted(titles, key=len, reverse=True) if ln == t or ln.startswith(t + " ")
                        or ln.endswith(" " + t)), None)
            if hit:
                current = hit
                break
        p["section"] = current


def candidate_pages(field: FieldDef, pages: list[dict], doc_type: str, limit: int = 14) -> list[dict]:
    """Pages most likely to hold a field: label hits ranked first, then pages in the field's sections."""
    labels = [norm_key(f["text"]) for f in field.find]
    sections = {s.upper() for s in field.sections}
    scored = []
    for p in pages:
        text = norm_key(p.get("text") or "")
        score = 0
        if any(lb and lb in text for lb in labels):
            score += 10
        if doc_type == "RHP" and (p.get("section") or "").upper() in sections:
            score += 3
        if doc_type != "RHP":
            score += 1  # short supporting documents: every page is a candidate
        if score:
            scored.append((score, p["page_no"], p))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [s[2] for s in scored[:limit]]
