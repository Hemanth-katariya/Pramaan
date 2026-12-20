"""End-to-end run: OCR -> extraction -> reconciliation -> calculations -> policy -> IC note -> exceptions -> outputs.

Every run creates a new immutable version. Reviewer decisions are applied as overlays, so regenerating never
overwrites source data; the diff from the parent version is recorded and audited.
"""
from __future__ import annotations

import csv
import json
import time
from decimal import Decimal
from pathlib import Path

from .calc import Calculator
from .config import json_default, load_config
from .extract import extract_document
from .issues import build_exceptions
from .llm import LLM, LLMError, png_of_page
from .narrative import build_note
from .policy import evaluate_policy
from .reconcile import build_ledger
from .render_excel import write_working
from .render_word import write_exception_report, write_ic_note
from .router import assign_sections
from .store import Store, now_iso
from .textutil import normalize


def default_periods(latest_fy: int, n: int = 3, stub: dict | None = None) -> list[dict]:
    out = []
    for y in range(latest_fy - n + 1, latest_fy + 1):
        out.append({"id": f"FY{y}", "months": 12,
                    "aliases": [f"March 31, {y}", f"Fiscal {y}", f"FY{y}", f"FY {y}", f"31-Mar-{y}", f"31.03.{y}"]})
    if stub:
        out.append(stub)
    return out


def _ocr_pending(store: Store, case_id: str, llm: LLM, user: str, log: list[str]) -> None:
    for d in store.documents(case_id):
        pages = store.pages(d["doc_id"])
        todo = [p for p in pages if p["needs_ocr"]]
        if not todo or not llm.available:
            continue
        changed = False
        for p in todo:
            try:
                if d["path"].lower().endswith(".pdf"):
                    png = png_of_page(Path(d["path"]), p["page_no"])
                else:
                    png = Path(d["path"]).read_bytes()
                text = llm.transcribe_page(png, hint=f"{d['file_name']} ({d['doc_type']})")
            except (LLMError, OSError) as e:
                log.append(f"OCR failed for {d['file_name']} p.{p['page_no']}: {e}")
                continue
            text = "\n".join(normalize(x) for x in text.splitlines() if normalize(x))
            store.update_page_text(d["doc_id"], p["page_no"], text, "ocr:claude")
            store.audit(case_id, "system", "PAGE_TRANSCRIBED", d["doc_id"], source_file=d["file_name"],
                        page=p["page_no"], after={"chars": len(text), "method": "Claude vision OCR"})
            changed = True
        if changed and d["doc_type"] == "RHP":
            pages = store.pages(d["doc_id"])
            assign_sections(pages)
            store.save_pages(d["doc_id"], pages)


def _plain(o):
    return json.loads(json.dumps(o, default=json_default))


def _diff(prev: dict | None, cur: dict) -> list[dict]:
    if not prev:
        return []
    out = []
    pl = prev.get("ledger", {})
    for k, e in cur["ledger"].items():
        p = pl.get(k)
        cv = json.loads(json.dumps(e.get("value"), default=json_default))
        if p is None:
            continue
        if p.get("value") != cv or p.get("status") != e["status"]:
            out.append({"kind": "field", "id": k, "label": e["label"], "before": p.get("display"),
                        "after": e["display"], "before_status": p.get("status"), "after_status": e["status"]})
    prules = {r["id"]: r for r in prev.get("policy", {}).get("rules", [])}
    for r in cur["policy"]["rules"]:
        p = prules.get(r["id"])
        if p and p["status"] != r["status"]:
            out.append({"kind": "rule", "id": r["id"], "label": r["title"], "before": p["status"], "after": r["status"]})
    if prev.get("policy", {}).get("conclusion", {}).get("state") != cur["policy"]["conclusion"]["state"]:
        out.append({"kind": "conclusion", "id": "conclusion", "label": "Compliance conclusion",
                    "before": prev.get("policy", {}).get("conclusion", {}).get("state"),
                    "after": cur["policy"]["conclusion"]["state"]})
    return out


def load_result(store: Store, case_id: str, version: int | None = None) -> dict | None:
    vs = store.versions(case_id)
    if not vs:
        return None
    v = next((x for x in vs if x["version"] == version), None) if version else vs[-1]
    if not v:
        return None
    res = json.loads(Path(v["result_path"]).read_text(encoding="utf-8"))
    res["version_status"] = v["status"]
    res["approval"] = v["approval"]
    return res


def run_case(store: Store, case_id: str, user: str, trigger: str = "run", llm: LLM | None = None,
             progress=None) -> dict:
    cfg = load_config()
    llm = llm or LLM()
    t0 = time.time()
    timings: dict[str, float] = {}
    log: list[str] = []

    def stage(name: str):
        timings[name] = round(time.time() - t0, 2)
        if progress:
            progress(name)

    case = store.get_case(case_id)
    if not case:
        raise KeyError(f"case {case_id} not found")
    periods = case["config"]["periods"]
    _ocr_pending(store, case_id, llm, user, log)
    stage("ocr")

    docs = store.documents(case_id)
    candidates, errors = [], list(log)
    non_ev = set(cfg.settings["non_evidence_types"])
    for d in docs:
        pages = store.pages(d["doc_id"])
        d["ocr_pending"] = [p["page_no"] for p in pages if p["needs_ocr"]]
        if d["doc_type"] in non_ev:
            continue
        c, errs = extract_document(d, pages, cfg, periods, llm)
        candidates.extend(c)
        errors.extend(errs)
    stage("extraction")

    decisions = store.decisions(case_id)
    ledger, stale = build_ledger(cfg, case, docs, candidates, decisions)
    stage("reconciliation")

    scenarios = cfg.policy.get("scenarios", {})
    calc = Calculator(cfg, ledger, periods, scenarios)
    metrics = calc.run_all()
    stage("calculation")

    pol = evaluate_policy(cfg, store, calc, metrics, ledger, periods, docs, decisions)
    stage("policy")

    note = build_note(cfg, ledger, metrics, pol, periods, llm, case.get("issue_type") or "MAINBOARD", decisions)
    stage("narrative")

    exceptions = build_exceptions(cfg, ledger, metrics, pol, docs, stale, note, errors, decisions)

    prev = load_result(store, case_id)
    version = store.next_version(case_id)
    vdir = cfg.data_dir / "cases" / case_id / f"v{version}"
    vdir.mkdir(parents=True, exist_ok=True)
    documents = []
    for d in docs:
        documents.append({k: d.get(k) for k in ("doc_id", "file_name", "doc_type", "version_date", "source_owner",
                                                "confidentiality", "sha256", "ingested_at", "ingested_by",
                                                "retrieved_at", "source_url", "page_count", "ocr_pages",
                                                "ocr_pending")}
                         | {"rank": cfg.hierarchy_rank(d["doc_type"]), "stale": stale.get(d["doc_id"], "")})
    values = [e for e in ledger.values() if e["status"] != "MISSING"]
    traced = [e for e in values if (e.get("source") or {}).get("page") or (e.get("source") or {}).get("doc_type")
              in ("REVIEWER_INPUT", "REVIEWER")]
    result = {
        "case": {"case_id": case_id, "name": case["name"], "issue_type": case.get("issue_type"),
                 "as_of": case["config"].get("as_of")},
        "version": version, "parent": prev["version"] if prev else None, "generated_at": now_iso(),
        "generated_by": user, "trigger": trigger, "llm": llm.describe(), "periods": periods, "documents": documents,
        "ledger": ledger, "metrics": metrics, "policy": pol, "note": note, "exceptions": exceptions,
        "stats": {
            "field_instances": len(ledger), "with_value": len(values),
            "verified": sum(1 for e in ledger.values() if e["status"] in ("VERIFIED", "RESOLVED", "CORRECTED", "INPUT")),
            "missing_critical": sum(1 for e in ledger.values() if e["status"] == "MISSING" and e["criticality"] == "critical"),
            "conflicts_open": sum(1 for e in ledger.values() if e["status"] == "CONFLICT"),
            "traced_pct": round(100 * len(traced) / len(values), 1) if values else 0.0,
            "metric_results": sum(len(m["results"]) for m in metrics.values()),
            "exceptions_open": sum(1 for x in exceptions if x["status"] == "OPEN"),
        },
    }
    result["diff_from_parent"] = _diff(prev, result)
    stage("assembly")

    files = {"working": f"IPO_Working_v{version}.xlsx", "note": f"IC_Note_v{version}.docx",
             "exceptions_docx": f"Exception_Report_v{version}.docx", "exceptions_csv": f"Exceptions_v{version}.csv",
             "audit_csv": f"Audit_Trail_v{version}.csv", "result_json": "result.json"}
    result["files"] = files
    audit_rows = store.audit_log(case_id)
    xl = write_working(vdir / files["working"], result, docs, audit_rows)
    write_ic_note(vdir / files["note"], result)
    write_exception_report(vdir / files["exceptions_docx"], result)
    with open(vdir / files["exceptions_csv"], "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "severity", "subject", "message", "status", "resolved_by", "rationale", "ts"])
        for x in exceptions:
            r = x.get("resolution") or {}
            w.writerow([x["id"], x["type"], x["severity"], x["subject"], x["message"], x["status"], r.get("user"),
                        r.get("rationale"), r.get("ts")])
    result["stats"]["excel_formula_cells"] = xl["formula_cells"]
    stage("rendering")
    timings["total_seconds"] = round(time.time() - t0, 2)
    result["timings"] = timings

    rpath = vdir / files["result_json"]
    rpath.write_text(json.dumps(result, default=json_default, ensure_ascii=False), encoding="utf-8")
    store.add_version(case_id, version, user, trigger, result["parent"], pol["policy"]["version"], str(rpath))
    for ch in result["diff_from_parent"] if prev else []:
        if ch["kind"] == "field":
            e = ledger[ch["id"]]
            s = e.get("source") or {}
            dec = e.get("decision") or {}
            store.audit(case_id, user, "FIELD_VALUE_CHANGED", ch["id"], before=ch["before"], after=ch["after"],
                        reason=dec.get("rationale", ""), version=version, source_file=s.get("file_name") or "",
                        page=s.get("page") or "")
    if not prev:
        for e in ledger.values():
            if e["status"] == "MISSING":
                continue
            s = e.get("source") or {}
            store.audit(case_id, "system", "FIELD_EXTRACTED", e["id"], after=e["display"], version=version,
                        source_file=s.get("file_name") or "", page=s.get("page") or "",
                        reason=f"{s.get('method')} locator; status {e['status']}")
    store.audit(case_id, user, "VERSION_GENERATED", f"v{version}", version=version,
                after={"trigger": trigger, "stats": result["stats"], "conclusion": pol["conclusion"]["state"],
                       "seconds": timings["total_seconds"]})
    # audit export for this version (after the version event so it is included)
    with open(vdir / files["audit_csv"], "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["seq", "timestamp", "user", "action", "target", "source_file", "page_or_section",
                    "original_value", "revised_value", "rationale", "version", "prev_hash", "hash"])
        for a in store.audit_log(case_id):
            w.writerow([a["seq"], a["ts"], a["user"], a["action"], a["target"], a["source_file"], a["page"],
                        a["before_json"], a["after_json"], a["reason"], a["version"], a["prev_hash"], a["hash"]])
    return _plain(result) | {"_dir": str(vdir)}


def decimalize(v):
    try:
        return Decimal(str(v))
    except Exception:  # noqa: BLE001
        return v
