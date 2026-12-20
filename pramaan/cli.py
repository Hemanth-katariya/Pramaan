"""Command line: python -m pramaan.cli <command>

  demo                      generate + ingest + run the synthetic case (PDI-SYN)
  create CASE_ID NAME [--issue-type MAINBOARD|SME] [--latest-fy 2026] [--stub-id Q1FY2027 --stub-months 3 --stub-alias "June 30, 2026"]
  ingest CASE_ID FILE --type RHP [--confidentiality PUBLIC] [--version-date ...] [--owner ...] [--retrieved-at ISO]
  run CASE_ID               create a new version
  approve-policy            approve the configured policy rule-set version
  score CASE_ID [--key answer_key.csv]
  verify-audit
  serve [--port 8000]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from .config import ROOT, load_config
from .evaluate import load_key, review_activity, scorecard
from .ingest import ingest
from .pipeline import default_periods, load_result, run_case
from .store import Store


def demo(store: Store, user: str = "analyst_1") -> dict:
    out = ROOT / "samples" / "synthetic"
    subprocess.run([sys.executable, str(ROOT / "samples" / "generate_synthetic.py"), str(out)], check=True)
    case = json.loads((out / "case.json").read_text(encoding="utf-8"))
    if store.get_case(case["case_id"]):
        print(f"case {case['case_id']} already exists; running a new version")
    else:
        cfg = dict(case["config"])
        cfg["answer_key"] = str(out / "answer_key.csv")
        store.create_case(case["case_id"], case["name"], case["issue_type"], user, cfg)
        for m in json.loads((out / "manifest.json").read_text(encoding="utf-8")):
            d = ingest(store, case["case_id"], out / m["file"], doc_type=m["doc_type"], user=user,
                       version_date=m["version_date"], source_owner=m["source_owner"],
                       confidentiality=m["confidentiality"])
            print(f"ingested {d['doc_id']} {d['file_name']} ({d['page_count']} pages, OCR pages {d['ocr_pages']})")
    res = run_case(store, case["case_id"], user, trigger="demo")
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pramaan")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("demo")
    c = sub.add_parser("create")
    c.add_argument("case_id")
    c.add_argument("name")
    c.add_argument("--issue-type", default="MAINBOARD")
    c.add_argument("--latest-fy", type=int, default=2026)
    c.add_argument("--years", type=int, default=3)
    c.add_argument("--stub-id")
    c.add_argument("--stub-months", type=int, default=3)
    c.add_argument("--stub-alias", action="append", default=[])
    c.add_argument("--as-of", default="")
    c.add_argument("--application-amount", default="")
    i = sub.add_parser("ingest")
    i.add_argument("case_id")
    i.add_argument("file")
    i.add_argument("--type", required=True)
    i.add_argument("--confidentiality", default="PUBLIC")
    i.add_argument("--version-date", default="")
    i.add_argument("--owner", default="")
    i.add_argument("--retrieved-at", default="")
    r = sub.add_parser("run")
    r.add_argument("case_id")
    s = sub.add_parser("score")
    s.add_argument("case_id")
    s.add_argument("--key")
    sub.add_parser("approve-policy")
    sub.add_parser("verify-audit")
    sv = sub.add_parser("serve")
    sv.add_argument("--port", type=int, default=8000)
    sv.add_argument("--host", default="127.0.0.1")
    for p in sub.choices.values():
        p.add_argument("--user", default="analyst_1")
    a = ap.parse_args(argv)
    store = Store()

    if a.cmd == "demo":
        res = demo(store, a.user)
        _print_summary(res)
    elif a.cmd == "create":
        stub = {"id": a.stub_id, "months": a.stub_months, "aliases": a.stub_alias} if a.stub_id else None
        store.create_case(a.case_id, a.name, a.issue_type, a.user,
                          {"periods": default_periods(a.latest_fy, a.years, stub), "as_of": a.as_of,
                           "proposed_application_amount": a.application_amount})
        print(f"created {a.case_id}")
    elif a.cmd == "ingest":
        d = ingest(store, a.case_id, Path(a.file), doc_type=a.type, user=a.user, version_date=a.version_date,
                   source_owner=a.owner, confidentiality=a.confidentiality, retrieved_at=a.retrieved_at)
        print(json.dumps({k: d[k] for k in ("doc_id", "file_name", "doc_type", "sha256", "page_count", "ocr_pages")}))
    elif a.cmd == "run":
        _print_summary(run_case(store, a.case_id, a.user))
    elif a.cmd == "score":
        res = load_result(store, a.case_id)
        case = store.get_case(a.case_id)
        key = a.key or case["config"].get("answer_key")
        sc = scorecard(res, load_key(Path(key)) if key else None, case["config"].get("baseline_manual_minutes"),
                       review_activity(store, a.case_id))
        for c_ in sc["criteria"]:
            print(f"{c_['area']:<28} {str(c_['score']):>6}  {'MET' if c_['met'] else ('-' if c_['met'] is None else 'NOT MET')}  {c_['detail']}")
            for m in (c_.get("misses") or [])[:10]:
                print(f"    miss: {m}")
    elif a.cmd == "approve-policy":
        cfg = load_config()
        v = cfg.policy["policy"]["version"]
        store.set_approval("POLICY", v, "APPROVED", a.user, "approved via CLI")
        store.audit("*", a.user, "POLICY_APPROVED", v, after={"status": "APPROVED"})
        print(f"policy {v} approved by {a.user}")
    elif a.cmd == "verify-audit":
        print(store.verify_audit())
    elif a.cmd == "serve":
        import uvicorn
        uvicorn.run("pramaan.api:app", host=a.host, port=a.port, reload=False)


def _print_summary(res: dict):
    print(f"\nVersion v{res['version']} in {res['timings']['total_seconds']}s -> {res['_dir']}")
    print("stats:", json.dumps(res["stats"]))
    print("conclusion:", res["policy"]["conclusion"]["text"])
    for r in res["policy"]["rules"]:
        print(f"  {r['id']:<20} {r['status']:<14} {r['summary'][:110]}")
    hr = res["policy"]["headroom"]
    if hr.get("available"):
        print(f"  headroom: {hr['max_lots']} lots = {hr['max_amount_display']}; binding "
              + ", ".join(b["rule_id"] for b in hr["binding"]))
    print("open exceptions:")
    for x in [x for x in res["exceptions"] if x["status"] == "OPEN"][:25]:
        print(f"  [{x['severity']:<8}] {x['type']:<22} {x['message'][:120]}")


if __name__ == "__main__":
    main()
