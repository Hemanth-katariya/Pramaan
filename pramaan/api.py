"""FastAPI backend for the reviewer workbench."""
from __future__ import annotations

import copy
import csv
import io
import json
import tempfile
import threading
import uuid
from decimal import Decimal
from pathlib import Path

import pymupdf
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .calc import Calculator
from .config import ROOT, json_default, load_config
from .evaluate import load_key, review_activity, scorecard
from .ingest import DOC_TYPES, ingest
from .llm import LLM
from .pipeline import default_periods, load_result, run_case
from .store import Store
from .textutil import locate

app = FastAPI(title="Pramaan", version="0.1.0")
store = Store()
JOBS: dict[str, dict] = {}
_run_lock = threading.Lock()


def J(o) -> JSONResponse:
    return JSONResponse(json.loads(json.dumps(o, default=json_default, ensure_ascii=False)))


# ---------------------------------------------------------------- users & access control
def current_user(x_user: str | None = Header(None), user: str | None = Query(None)) -> dict:
    cfg = load_config()
    uid = x_user or user or "analyst_1"
    u = cfg.settings["users"].get(uid)
    if not u:
        raise HTTPException(401, f"unknown user {uid}")
    return {"id": uid, **u}


def need(u: dict, *roles: str):
    if u["role"] not in roles:
        raise HTTPException(403, f"{u['name']} ({u['role']}) cannot perform this action; requires {', '.join(roles)}")


def _level(name: str) -> int:
    return load_config().settings["confidentiality_levels"].index(name or "PUBLIC")


def _visible(u: dict, conf: str) -> bool:
    return _level(conf) <= _level(u["clearance"])


MASK = "•••• restricted"


def mask_result(res: dict, u: dict) -> dict:
    """Remove values the user's clearance does not allow (e.g. CME exposures for a viewer)."""
    restricted_docs = {d["doc_id"] for d in res["documents"] if not _visible(u, d.get("confidentiality"))}
    if not restricted_docs:
        return res
    res = copy.deepcopy(res)
    hidden = set()
    for k, e in res["ledger"].items():
        src = e.get("source") or {}
        if src.get("doc_id") in restricted_docs or any(c.get("doc_id") in restricted_docs for c in e.get("candidates", [])) \
                or e.get("base_id") == "proposed_application_amount":
            hidden.add(e["base_id"])
            e.update({"value": None, "display": MASK, "candidates": [], "groups": []})
            if e.get("source"):
                e["source"] = {**e["source"], "quote": MASK, "value_as_written": MASK}
    cfg = load_config()
    calc = Calculator(cfg, {}, res["periods"], cfg.policy.get("scenarios", {}))
    hidden_metrics = {mid for mid in res["metrics"] if calc.field_deps(mid) & hidden}
    for mid in hidden_metrics:
        for r in res["metrics"][mid]["results"]:
            r.update({"value": None, "display": MASK, "inputs": []})
            r.pop("check", None)
    for r in res["policy"]["rules"]:
        if (r.get("clause_ref") or {}).get("doc_id") in restricted_docs:
            r["clause_ref"] = None
        if r.get("metric") in hidden_metrics or r.get("limit_field") in hidden:
            r["threshold_display"] = MASK if r.get("limit_field") else r["threshold_display"]
            for s in r["scenarios"]:
                s.update({"actual": None, "actual_display": MASK, "headroom_display": MASK})
    if res["policy"]["headroom"].get("available"):
        res["policy"]["headroom"] = {"available": False, "reason": "restricted for your clearance"}
    for sec in res["note"]["sections"]:
        nar = sec.get("narrative")
        if nar:
            for seg in nar["segments"]:
                base = (seg.get("id") or "").split("@")[0].split("[")[0]
                if base in hidden or base in hidden_metrics:
                    seg["t"] = MASK
            nar["text"] = "".join(s["t"] for s in nar["segments"])
        for f in sec.get("facts", []):
            if f["id"] in hidden:
                f["display"] = MASK
        for m in sec.get("metrics", []):
            if m["id"] in hidden_metrics:
                for v in m["values"]:
                    v["display"] = MASK
        if sec.get("compliance") and sec["compliance"]["headroom"].get("available"):
            sec["compliance"]["headroom"] = res["policy"]["headroom"]
    for x in res["exceptions"]:
        subj = (x.get("subject") or "").split("@")[0].split("[")[0]
        if subj in hidden or subj in hidden_metrics or x.get("subject") in restricted_docs:
            x["message"] = MASK
            x.pop("options", None)
    res["masked_for"] = u["id"]
    return res


# ---------------------------------------------------------------- meta & cases
@app.get("/api/meta")
def meta(u: dict = Depends(current_user)):
    cfg = load_config()
    pol = cfg.policy["policy"]
    appr = store.approval("POLICY", pol["version"])
    return J({"user": u, "users": cfg.settings["users"], "doc_types": DOC_TYPES,
              "confidentiality_levels": cfg.settings["confidentiality_levels"], "llm": LLM().describe(),
              "policy": {**pol, "status": (appr or {}).get("status", pol.get("initial_status", "DRAFT")),
                         "approved_by": (appr or {}).get("user"), "approved_at": (appr or {}).get("ts")},
              "groups": sorted({f.group for f in cfg.fields})})


@app.get("/api/cases")
def cases(u: dict = Depends(current_user)):
    out = []
    for c in store.list_cases():
        vs = store.versions(c["case_id"])
        out.append({"case_id": c["case_id"], "name": c["name"], "issue_type": c["issue_type"],
                    "created_at": c["created_at"], "versions": len(vs),
                    "latest": vs[-1]["version"] if vs else None, "latest_status": vs[-1]["status"] if vs else None})
    return J(out)


@app.post("/api/cases")
def create_case(body: dict, u: dict = Depends(current_user)):
    need(u, "maker")
    cid = (body.get("case_id") or "").strip().upper()
    if not cid or store.get_case(cid):
        raise HTTPException(400, "case_id missing or already exists")
    stub = None
    if body.get("stub_id"):
        stub = {"id": body["stub_id"], "months": int(body.get("stub_months") or 3),
                "aliases": [a.strip() for a in (body.get("stub_aliases") or "").split(";") if a.strip()]}
    cfgc = {"periods": default_periods(int(body.get("latest_fy") or 2026), int(body.get("years") or 3), stub),
            "as_of": body.get("as_of") or "", "proposed_application_amount": body.get("proposed_application_amount") or "",
            "baseline_manual_minutes": body.get("baseline_manual_minutes")}
    store.create_case(cid, body.get("name") or cid, body.get("issue_type") or "MAINBOARD", u["id"], cfgc)
    return J(store.get_case(cid))


@app.get("/api/cases/{cid}")
def case_detail(cid: str, u: dict = Depends(current_user)):
    c = store.get_case(cid)
    if not c:
        raise HTTPException(404, "case not found")
    docs = store.documents(cid)
    for d in docs:
        d.pop("path", None)
        d["visible"] = _visible(u, d["confidentiality"])
    cfgc = dict(c["config"])
    if not _visible(u, "CONFIDENTIAL"):
        cfgc["proposed_application_amount"] = MASK
    return J({**c, "config": cfgc, "versions": store.versions(cid), "documents": docs})


@app.patch("/api/cases/{cid}/inputs")
def update_inputs(cid: str, body: dict, u: dict = Depends(current_user)):
    need(u, "maker", "checker")
    c = store.get_case(cid)
    if not c:
        raise HTTPException(404, "case not found")
    reason = (body.pop("rationale", "") or "").strip()
    if not reason:
        raise HTTPException(400, "a rationale is required")
    allowed = {"proposed_application_amount", "proposed_application_amount_note", "baseline_manual_minutes", "as_of"}
    before = {k: c["config"].get(k) for k in body if k in allowed}
    cfgc = dict(c["config"])
    cfgc.update({k: v for k, v in body.items() if k in allowed})
    store.update_case_config(cid, cfgc)
    store.audit(cid, u["id"], "CASE_INPUT_CHANGED", ",".join(before), before=before,
                after={k: cfgc.get(k) for k in before}, reason=reason)
    return J({"ok": True})


# ---------------------------------------------------------------- documents
@app.post("/api/cases/{cid}/documents")
async def upload(cid: str, file: UploadFile = File(...), doc_type: str = Form(...), confidentiality: str = Form("PUBLIC"),
                 version_date: str = Form(""), source_owner: str = Form(""), retrieved_at: str = Form(""),
                 source_url: str = Form(""), u: dict = Depends(current_user)):
    need(u, "maker")
    if not store.get_case(cid):
        raise HTTPException(404, "case not found")
    tmpdir = Path(tempfile.mkdtemp())
    tmp = tmpdir / Path(file.filename).name
    tmp.write_bytes(await file.read())
    try:
        d = ingest(store, cid, tmp, doc_type=doc_type, user=u["id"], version_date=version_date,
                   source_owner=source_owner, confidentiality=confidentiality, retrieved_at=retrieved_at,
                   source_url=source_url)
    except ValueError as e:
        raise HTTPException(400, str(e))
    d.pop("path", None)
    return J(d)


def _doc_for(u: dict, doc_id: str) -> dict:
    d = store.document(doc_id)
    if not d:
        raise HTTPException(404, "document not found")
    if not _visible(u, d["confidentiality"]):
        raise HTTPException(403, f"{d['confidentiality']} document: not visible at your clearance")
    return d


@app.get("/api/documents/{doc_id}/pages/{page_no}.png")
def page_png(doc_id: str, page_no: int, quote: str = "", token: str = "", u: dict = Depends(current_user)):
    d = _doc_for(u, doc_id)
    path = Path(d["path"])
    if path.suffix.lower() == ".pdf":
        doc = pymupdf.open(path)
        if not 1 <= page_no <= len(doc):
            raise HTTPException(404, "page out of range")
        page = doc[page_no - 1]
    else:
        pages = {p["page_no"]: p for p in store.pages(doc_id)}
        if page_no not in pages:
            raise HTTPException(404, "page out of range")
        doc = pymupdf.open()
        lines = (pages[page_no]["text"] or "").split("\n")
        page = doc.new_page(width=595, height=max(842, 40 + 14 * len(lines)))
        page.insert_text((36, 30), f"{d['file_name']}  ({d['doc_type']}, retrieved {d.get('retrieved_at') or 'n/a'})",
                         fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))
        for i, ln in enumerate(lines):
            page.insert_text((36, 52 + 14 * i), ln.replace("₹", "Rs "), fontsize=9.5, fontname="cour")
        quote = quote.replace("₹", "Rs ")
        token = token.replace("₹", "Rs ")
    if quote:
        for r in locate(page, quote, token or None):
            if r and r[0] == "token":
                a = page.add_rect_annot(pymupdf.Rect(r[1] - 2, r[2] - 2, r[3] + 2, r[4] + 2))
                a.set_colors(stroke=(0.85, 0.1, 0.1))
                a.set_border(width=1.6)
                a.update()
            else:
                a = page.add_highlight_annot(pymupdf.Rect(*r))
                a.set_colors(stroke=(1, 0.85, 0.2))
                a.update()
    pix = page.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), annots=True)
    return Response(pix.tobytes("png"), media_type="image/png")


@app.get("/api/documents/{doc_id}/pages/{page_no}/text")
def page_text_api(doc_id: str, page_no: int, u: dict = Depends(current_user)):
    _doc_for(u, doc_id)
    p = next((x for x in store.pages(doc_id) if x["page_no"] == page_no), None)
    if not p:
        raise HTTPException(404, "page not found")
    return J(p)


@app.get("/api/documents/{doc_id}/file")
def doc_file(doc_id: str, u: dict = Depends(current_user)):
    d = _doc_for(u, doc_id)
    return FileResponse(d["path"], filename=d["file_name"])


# ---------------------------------------------------------------- runs & versions
@app.post("/api/cases/{cid}/run")
def run(cid: str, body: dict | None = None, u: dict = Depends(current_user)):
    need(u, "maker", "checker")
    if not store.get_case(cid):
        raise HTTPException(404, "case not found")
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "case_id": cid, "status": "running", "stage": "queued", "version": None, "error": None}
    trigger = (body or {}).get("trigger") or "regenerate"

    def work():
        with _run_lock:
            try:
                res = run_case(store, cid, u["id"], trigger=trigger,
                               progress=lambda s: JOBS[jid].update(stage=s))
                JOBS[jid].update(status="done", version=res["version"], stage="done")
            except Exception as e:  # noqa: BLE001
                JOBS[jid].update(status="error", error=f"{type(e).__name__}: {e}")

    threading.Thread(target=work, daemon=True).start()
    return J(JOBS[jid])


@app.get("/api/jobs/{jid}")
def job(jid: str, u: dict = Depends(current_user)):
    if jid not in JOBS:
        raise HTTPException(404, "job not found")
    return J(JOBS[jid])


@app.get("/api/cases/{cid}/versions/{v}")
def version(cid: str, v: int, u: dict = Depends(current_user)):
    res = load_result(store, cid, v)
    if not res:
        raise HTTPException(404, "version not found")
    return J(mask_result(res, u))


@app.get("/api/cases/{cid}/versions/{v}/files/{name}")
def version_file(cid: str, v: int, name: str, u: dict = Depends(current_user)):
    if not _visible(u, "CONFIDENTIAL"):
        raise HTTPException(403, "outputs include confidential exposure data; not available at your clearance")
    vdir = load_config().data_dir / "cases" / cid / f"v{v}"
    p = (vdir / name).resolve()
    if vdir.resolve() not in p.parents or not p.exists():
        raise HTTPException(404, "file not found")
    return FileResponse(p, filename=p.name)


@app.post("/api/cases/{cid}/versions/{v}/status")
def version_status(cid: str, v: int, body: dict, u: dict = Depends(current_user)):
    need(u, "checker")
    status = body.get("status")
    if status not in ("IN_REVIEW", "APPROVED", "CHANGES_REQUESTED"):
        raise HTTPException(400, "status must be IN_REVIEW, APPROVED or CHANGES_REQUESTED")
    note = (body.get("note") or "").strip()
    if not note:
        raise HTTPException(400, "a note is required")
    ver = next((x for x in store.versions(cid) if x["version"] == v), None)
    if not ver:
        raise HTTPException(404, "version not found")
    if status == "APPROVED" and ver["created_by"] == u["id"]:
        raise HTTPException(403, "maker-checker: the user who generated a version cannot approve it")
    before = ver["status"]
    store.set_version_status(cid, v, status, u["id"], note)
    store.audit(cid, u["id"], f"VERSION_{status}", f"v{v}", before=before, after=status, reason=note, version=v)
    return J({"ok": True})


# ---------------------------------------------------------------- reviewer decisions
DECISION_ROLES = {"FIELD_CORRECTION": ("maker", "checker"), "MARK_NA": ("maker", "checker"),
                  "CONFLICT_RESOLUTION": ("maker", "checker"), "EXCEPTION_ACK": ("checker",),
                  "SECTION_STATUS": ("checker",), "RULE_NOTE": ("checker", "policy")}


@app.post("/api/cases/{cid}/decisions")
def decide(cid: str, body: dict, u: dict = Depends(current_user)):
    kind = body.get("kind")
    if kind not in DECISION_ROLES:
        raise HTTPException(400, f"kind must be one of {list(DECISION_ROLES)}")
    need(u, *DECISION_ROLES[kind])
    rationale = (body.get("rationale") or "").strip()
    if len(rationale) < 5:
        raise HTTPException(400, "a rationale of at least 5 characters is required")
    target = body.get("target")
    if not target:
        raise HTTPException(400, "target is required")
    payload = body.get("payload") or {}
    res = load_result(store, cid)
    before, src_file, page, ver = None, "", "", None
    if res:
        ver = res["version"]
        e = res["ledger"].get(target)
        if e:
            before = {"value": e.get("display"), "status": e.get("status")}
            s = e.get("source") or {}
            src_file, page = s.get("file_name") or "", s.get("page") or ""
        if kind == "CONFLICT_RESOLUTION" and e and payload.get("doc_id"):
            ch = next((c for c in e.get("candidates", []) if c["doc_id"] == payload["doc_id"]), None)
            if not ch:
                raise HTTPException(400, "chosen source is not one of the candidates")
            payload.update({"file_name": ch["file_name"], "page": ch["page"], "value": ch["value"],
                            "quote": ch["quote"]})
            src_file, page = ch["file_name"], ch["page"]
    did = store.add_decision(cid, kind, target, payload, rationale, u["id"])
    store.audit(cid, u["id"], kind, target, before=before, after=payload, reason=rationale, version=ver,
                source_file=src_file, page=page)
    return J({"ok": True, "decision_id": did, "note": "Recorded. Regenerate to produce a new version."})


@app.get("/api/cases/{cid}/decisions")
def decisions(cid: str, u: dict = Depends(current_user)):
    return J(store.decisions(cid, active_only=False))


@app.post("/api/cases/{cid}/comments")
def comment(cid: str, body: dict, u: dict = Depends(current_user)):
    need(u, "maker", "checker", "policy")
    text = (body.get("text") or "").strip()
    if not text:
        raise HTTPException(400, "empty comment")
    cid_ = store.add_comment(cid, int(body.get("version") or 0), body.get("target") or "", text, u["id"])
    store.audit(cid, u["id"], "COMMENT", body.get("target") or "", after=text, version=body.get("version"))
    return J({"ok": True, "comment_id": cid_})


@app.get("/api/cases/{cid}/comments")
def comments(cid: str, u: dict = Depends(current_user)):
    return J(store.comments(cid))


# ---------------------------------------------------------------- policy approval
@app.post("/api/policy/approve")
def approve_policy(body: dict, u: dict = Depends(current_user)):
    need(u, "policy", "checker")
    pol = load_config().policy["policy"]
    status = body.get("status") or "APPROVED"
    if status not in ("APPROVED", "DRAFT"):
        raise HTTPException(400, "status must be APPROVED or DRAFT")
    note = (body.get("note") or "").strip()
    if not note:
        raise HTTPException(400, "a note is required")
    before = (store.approval("POLICY", pol["version"]) or {}).get("status", pol.get("initial_status"))
    store.set_approval("POLICY", pol["version"], status, u["id"], note)
    store.audit("*", u["id"], f"POLICY_{status}", pol["version"], before=before, after=status, reason=note)
    return J({"ok": True})


# ---------------------------------------------------------------- audit & evaluation
@app.get("/api/cases/{cid}/audit")
def audit(cid: str, u: dict = Depends(current_user)):
    rows = [a for a in store.audit_log() if a["case_id"] in (cid, "*")]
    return J({"events": rows, "verify": store.verify_audit()})


@app.get("/api/cases/{cid}/audit.csv")
def audit_csv(cid: str, u: dict = Depends(current_user)):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["seq", "timestamp", "user", "action", "target", "source_file", "page_or_section", "original_value",
                "revised_value", "rationale", "version", "prev_hash", "hash"])
    for a in store.audit_log():
        if a["case_id"] in (cid, "*"):
            w.writerow([a["seq"], a["ts"], a["user"], a["action"], a["target"], a["source_file"], a["page"],
                        a["before_json"], a["after_json"], a["reason"], a["version"], a["prev_hash"], a["hash"]])
    return StreamingResponse(iter(["﻿" + buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f"attachment; filename=Audit_Trail_{cid}.csv"})


@app.get("/api/cases/{cid}/scorecard")
def score(cid: str, v: int | None = None, u: dict = Depends(current_user)):
    res = load_result(store, cid, v)
    if not res:
        raise HTTPException(404, "no versions yet")
    case = store.get_case(cid)
    key = case["config"].get("answer_key")
    return J(scorecard(res, load_key(Path(key)) if key and Path(key).exists() else None,
                       case["config"].get("baseline_manual_minutes"), review_activity(store, cid)))


@app.get("/api/cases/{cid}/diff")
def diff(cid: str, a: int, b: int, u: dict = Depends(current_user)):
    ra, rb = load_result(store, cid, a), load_result(store, cid, b)
    if not ra or not rb:
        raise HTTPException(404, "version not found")
    out = []
    for k, e in rb["ledger"].items():
        p = ra["ledger"].get(k)
        if p and (p.get("value") != e.get("value") or p.get("status") != e.get("status")):
            out.append({"kind": "field", "id": k, "label": e["label"], "before": p.get("display"), "after": e["display"],
                        "before_status": p.get("status"), "after_status": e["status"]})
    pr = {r["id"]: r for r in ra["policy"]["rules"]}
    for r in rb["policy"]["rules"]:
        if pr.get(r["id"]) and pr[r["id"]]["status"] != r["status"]:
            out.append({"kind": "rule", "id": r["id"], "label": r["title"], "before": pr[r["id"]]["status"],
                        "after": r["status"]})
    return J({"a": a, "b": b, "changes": out})


WEB = ROOT / "web"
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
