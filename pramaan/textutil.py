"""Text normalisation, table-row reconstruction from PDF words, and quote location for highlights."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

import pymupdf

# soft hyphen (U+00AD) is common in PDF text layers where a plain hyphen was printed
_DASHES = dict.fromkeys(map(ord, "­‐‑‒–—―−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}
_DEVANAGARI_DIGITS = {0x0966 + i: str(i) for i in range(10)}  # Hindi-language ads (e.g. Jansatta)


def normalize(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "")
    s = s.translate(_DASHES).translate(_QUOTES).translate(_DEVANAGARI_DIGITS).replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip()


def norm_key(s: str) -> str:
    """Case-insensitive comparison key."""
    return normalize(s).lower()


def page_rows(page: pymupdf.Page, y_tol: float = 3.0) -> list[dict]:
    """Group words into visual rows so that each table row becomes one line of text."""
    words = page.get_text("words")
    words.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    rows: list[dict] = []
    for w in words:
        yc = (w[1] + w[3]) / 2
        if rows and abs(rows[-1]["yc"] - yc) <= y_tol:
            rows[-1]["words"].append(w)
        else:
            rows.append({"yc": yc, "words": [w]})
    out = []
    for r in rows:
        ws = sorted(r["words"], key=lambda w: w[0])
        out.append({
            "text": " ".join(w[4] for w in ws),
            "bbox": (min(w[0] for w in ws), min(w[1] for w in ws), max(w[2] for w in ws), max(w[3] for w in ws)),
            "words": [(w[0], w[1], w[2], w[3], w[4]) for w in ws],
        })
    return out


def page_text(page: pymupdf.Page) -> str:
    return "\n".join(normalize(r["text"]) for r in page_rows(page))


def quote_in_text(quote: str, text: str) -> tuple[bool, float]:
    """Exact (normalised) containment, else best fuzzy window ratio."""
    q, t = norm_key(quote), norm_key(text)
    if not q:
        return False, 0.0
    if q in t:
        return True, 1.0
    # fuzzy: slide a window of the quote's length over the text
    best = 0.0
    step = max(1, len(q) // 4)
    for i in range(0, max(1, len(t) - len(q) + 1), step):
        r = SequenceMatcher(None, q, t[i:i + len(q)]).ratio()
        if r > best:
            best = r
            if best > 0.97:
                break
    return False, best


def locate(page: pymupdf.Page, quote: str, token: str | None = None) -> list[tuple]:
    """Rectangles to highlight for a quote (and, within it, the value token)."""
    rows = page_rows(page)
    qk = norm_key(quote)
    hit_rows = []
    if qk:
        # rows whose text is part of the quote, or that contain the quote
        for r in rows:
            rk = norm_key(r["text"])
            if rk and (qk in rk or (len(rk) > 8 and rk in qk)):
                hit_rows.append(r)
    if not hit_rows and qk:
        scored = sorted(((SequenceMatcher(None, qk[:120], norm_key(r["text"])[:120]).ratio(), i)
                         for i, r in enumerate(rows)), reverse=True)
        if scored and scored[0][0] >= 0.6:  # never highlight an unrelated line
            hit_rows = [rows[scored[0][1]]]
    rects = [r["bbox"] for r in hit_rows]
    if token:
        tk = norm_key(token)
        for r in hit_rows:
            for w in r["words"]:
                wk = norm_key(w[4])
                if wk and (wk == tk or (len(tk) > 2 and tk in wk) or (len(wk) > 2 and wk in tk)):
                    rects.append(("token", w[0], w[1], w[2], w[3]))
    return rects
