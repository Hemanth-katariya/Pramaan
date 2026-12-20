"""Evaluation harness: scores a version against the UC2 acceptance indicators.

Answer key CSV columns: kind (field|metric), id (field instance id, or metric id), key (metric result key such as
'price=low' or 'FY2026'; blank for fields), expected (canonical units: rupees, shares, fractions), unit.
For Tonbo, build the key from the organisers' sample IPO Working (format reference only)."""
from __future__ import annotations

import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .textutil import norm_key

HUMAN_ACTIONS_EXCLUDED = {"FIELD_EXTRACTED", "PAGE_TRANSCRIBED"}


def _ts(s: str):
    from datetime import datetime
    try:
        return datetime.fromisoformat(s)
    except (TypeError, ValueError):
        return None


def review_activity(store, case_id: str) -> dict:
    """Evidence of reviewer work for a case, read from the hash-chained audit log."""
    from .config import _load
    pcfg = _load("productivity.yaml")
    cap = float(pcfg.get("idle_cap_minutes", 15))
    log = store.audit_log(case_id)
    versions = store.versions(case_id)
    decisions = store.decisions(case_id, active_only=False)
    kinds = {d["kind"] for d in decisions}
    gen = [a for a in log if a["action"] == "VERSION_GENERATED"]
    appr = [a for a in log if a["action"] == "VERSION_APPROVED"]
    active, measured = 0.0, False
    if gen and appr:
        t0, t1 = _ts(gen[0]["ts"]), _ts(appr[0]["ts"])
        human = [_ts(a["ts"]) for a in log if a["user"] != "system" and a["action"] not in HUMAN_ACTIONS_EXCLUDED
                 and t0 and t1 and t0 <= _ts(a["ts"]) <= t1]
        pts = sorted({t0, *[h for h in human if h], t1})
        active = sum(min((b - a).total_seconds() / 60, cap) for a, b in zip(pts, pts[1:]))
        measured = True
    return {"versions": len(versions), "decision_kinds": sorted(kinds),
            "corrected": bool(kinds & {"FIELD_CORRECTION", "CONFLICT_RESOLUTION", "MARK_NA"}),
            "approved": bool(appr), "regenerated": len(versions) > 1,
            "commented": any(a["action"] == "COMMENT" for a in log),
            "audit": store.verify_audit(), "reviewer_minutes": round(active, 1), "reviewer_measured": measured}


def productivity(result: dict, baseline_minutes: float | None, activity: dict | None) -> dict:
    from .config import _load
    pcfg = _load("productivity.yaml")
    ledger = result["ledger"]
    units = {
        "field_instances": sum(1 for e in ledger.values() if e["status"] not in ("NOT_APPLICABLE",)),
        "multi_source_fields": sum(1 for e in ledger.values()
                                   if len({s for g in e.get("groups", []) for s in g.get("sources", [])}) > 1),
        "metric_results": result["stats"].get("metric_results", 0),
        "policy_rules": len(result["policy"]["rules"]),
        "note_sections": len(result["note"]["sections"]),
        "fixed": 1,
    }
    tasks = [{**t, "units": units.get(t["per"], 0), "minutes": round(units.get(t["per"], 0) * t["minutes_per_unit"], 1)}
             for t in pcfg["manual_task_model"]]
    model_minutes = round(sum(t["minutes"] for t in tasks), 1)
    machine_min = (result.get("timings", {}).get("total_seconds") or 0) / 60
    ae = pcfg["assisted_estimate"]
    est = round(result["stats"].get("exceptions_open", 0) * ae["minutes_per_open_exception"]
                + ae["note_read_through_minutes"], 1)
    if activity and activity.get("reviewer_measured"):
        # Conservative: a fast scripted demo must not inflate the score, so take the larger figure.
        meas = activity["reviewer_minutes"]
        reviewer = max(meas, est)
        rbasis = (f"larger of measured {meas} min (audit log, v1 to approval) and estimated {est} min")
    else:
        reviewer, rbasis = est, "estimate: open exceptions + note read-through; no approval yet"
    baseline, bbasis = (float(baseline_minutes), "timed manual baseline") if baseline_minutes else \
        (model_minutes, "task-model ESTIMATE (config/productivity.yaml) - replace with a timed baseline")
    assisted = round(machine_min + reviewer, 1)
    red = round(100 * (1 - assisted / baseline), 1) if baseline else None
    return {"baseline_minutes": baseline, "baseline_basis": bbasis, "model_minutes": model_minutes, "tasks": tasks,
            "machine_minutes": round(machine_min, 2), "reviewer_minutes": reviewer, "reviewer_basis": rbasis,
            "assisted_minutes": assisted, "reduction_pct": red, "estimated": not baseline_minutes}


def _dec(v):
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def _match(actual, expected: str) -> bool:
    a, e = _dec(actual), _dec(expected)
    if a is not None and e is not None:
        return abs(a - e) <= max(abs(e) * Decimal("1e-9"), Decimal("1e-9"))
    return norm_key(str(actual)) == norm_key(str(expected))


def load_key(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def scorecard(result: dict, key_rows: list[dict] | None, baseline_minutes: float | None = None,
              activity: dict | None = None) -> dict:
    ledger, metrics = result["ledger"], result["metrics"]
    out: dict = {"version": result["version"], "criteria": []}

    # 1. extraction accuracy (20%)
    if key_rows:
        frows = [r for r in key_rows if r["kind"] == "field"]
        misses = []
        for r in frows:
            e = ledger.get(r["id"])
            if not e or not _match(e.get("value"), r["expected"]):
                misses.append({"id": r["id"], "expected": r["expected"], "actual": (e or {}).get("value"),
                               "status": (e or {}).get("status")})
        acc = 100 * (len(frows) - len(misses)) / len(frows) if frows else None
        out["criteria"].append({"area": "Extraction accuracy", "weight": 20, "target": "≥ 95% of mandatory fields",
                                "score": round(acc, 1) if acc is not None else None, "met": acc is not None and acc >= 95,
                                "detail": f"{len(frows) - len(misses)}/{len(frows)} fields match the answer key",
                                "misses": misses})
        # 2. numerical accuracy (20%)
        mrows = [r for r in key_rows if r["kind"] == "metric"]
        mm = []
        for r in mrows:
            m = metrics.get(r["id"])
            res = next((x for x in (m or {}).get("results", []) if x["key"] == (r.get("key") or "value")), None)
            if not res or not _match(res.get("value"), r["expected"]):
                mm.append({"id": f"{r['id']}[{r.get('key')}]", "expected": r["expected"],
                           "actual": (res or {}).get("value"), "status": (res or {}).get("status")})
        nacc = 100 * (len(mrows) - len(mm)) / len(mrows) if mrows else None
        out["criteria"].append({"area": "Numerical accuracy", "weight": 20, "target": "100% of formula calculations",
                                "score": round(nacc, 1) if nacc is not None else None, "met": nacc == 100,
                                "detail": f"{len(mrows) - len(mm)}/{len(mrows)} metric results match "
                                          f"(Excel: {result['stats'].get('excel_formula_cells', 0)} live formula cells "
                                          "with ✓ checks)", "misses": mm})
    else:
        out["criteria"].append({"area": "Extraction accuracy", "weight": 20, "target": "≥ 95%", "score": None,
                                "met": None, "detail": "No answer key loaded for this case."})
        out["criteria"].append({"area": "Numerical accuracy", "weight": 20, "target": "100%", "score": None,
                                "met": None, "detail": "No answer key loaded for this case."})

    # 3. traceability (15%)
    vals = [e for e in ledger.values() if e["status"] not in ("MISSING", "NOT_APPLICABLE")]
    traced = [e for e in vals if (e.get("source") or {}).get("page") or
              (e.get("source") or {}).get("doc_type") in ("REVIEWER_INPUT", "REVIEWER")]
    tr = 100 * len(traced) / len(vals) if vals else 0
    out["criteria"].append({"area": "Source traceability", "weight": 15, "target": "100% of material facts",
                            "score": round(tr, 1), "met": tr == 100,
                            "detail": f"{len(traced)}/{len(vals)} values carry file + page + verbatim quote "
                                      "(reviewer inputs trace to the audit log)"})

    # 4. policy compliance (15%)
    rules = result["policy"]["rules"]
    evaluated = [r for r in rules if r["status"] in ("PASS", "FAIL", "CONDITIONAL", "MANUAL_REVIEW")]
    flagged = [r for r in rules if r["status"] != "PASS"]
    out["criteria"].append({"area": "Policy compliance", "weight": 15, "target": "All limits tested; breaches and "
                            "uncertainty flagged", "score": round(100 * len(evaluated) / len(rules), 1) if rules else 0,
                            "met": len(evaluated) == len(rules),
                            "detail": f"{len(evaluated)}/{len(rules)} rules evaluated with clause references; "
                                      f"{len(flagged)} flagged (fail / conditional / manual review); conclusion: "
                                      f"{result['policy']['conclusion']['state']}"})

    # 5. output completeness (10%)
    secs = result["note"]["sections"]
    pop = [s for s in secs if s.get("populated")]
    comp = 100 * len(pop) / len(secs) if secs else 0
    out["criteria"].append({"area": "Output completeness", "weight": 10, "target": "≥ 90% of standard note sections",
                            "score": round(comp, 1), "met": comp >= 90,
                            "detail": f"{len(pop)}/{len(secs)} IC-note sections populated; IPO Working, IC note, "
                                      "exception report and audit trail generated"})

    # 6. productivity (10%)
    pr = productivity(result, baseline_minutes, activity)
    out["productivity"] = pr
    out["criteria"].append({"area": "Productivity", "weight": 10, "target": "≥ 60% less first-draft time",
                            "score": pr["reduction_pct"], "met": pr["reduction_pct"] is not None and pr["reduction_pct"] >= 60,
                            "estimated": pr["estimated"],
                            "detail": f"Assisted {pr['assisted_minutes']} min (machine {pr['machine_minutes']} min + reviewer "
                                      f"{pr['reviewer_minutes']} min, {pr['reviewer_basis']}) vs manual "
                                      f"{pr['baseline_minutes']} min ({pr['baseline_basis']})"})

    # 7. usability & auditability (10%)
    if activity:
        checks = [("correct with reason", activity["corrected"]), ("approve (maker-checker)", activity["approved"]),
                  ("regenerate", activity["regenerated"]), ("version history + diff", activity["versions"] > 1),
                  ("audit chain verifies", activity["audit"].get("ok", False))]
        done = [n for n, ok in checks if ok]
        sc = round(100 * len(done) / len(checks), 1)
        out["criteria"].append({"area": "Usability and auditability", "weight": 10,
                                "target": "Correct, approve, regenerate, inspect history",
                                "score": sc, "met": sc == 100,
                                "detail": f"Exercised on this case: {', '.join(done) or 'none yet'}"
                                          + (f"; not yet: {', '.join(n for n, ok in checks if not ok)}" if len(done) < len(checks) else "")
                                          + f". {activity['versions']} versions, audit chain "
                                          f"{'verified' if activity['audit'].get('ok') else 'BROKEN'} "
                                          f"({activity['audit'].get('events')} events)."})
    else:
        out["criteria"].append({"area": "Usability and auditability", "weight": 10,
                                "target": "Correct, approve, regenerate, inspect history",
                                "score": None, "met": None,
                                "detail": "Reviewer workbench supports correction with reason, conflict resolution, "
                                          "approval, regeneration and version diff; hash-chained audit log export."})
    return out
