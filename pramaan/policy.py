"""Investment Policy engine (UC2 Task 4).

Each rule returns PASS / FAIL / CONDITIONAL / MANUAL_REVIEW with its clause reference.
* Price- and allotment-dependent checks are evaluated in every scenario; mixed outcomes are CONDITIONAL.
* Uncertain inputs (unresolved conflicts, low confidence) force MANUAL_REVIEW.
* An automated conclusion is withheld while the policy rule-set version is not approved.
The headroom solver reports the largest application (whole lots) that satisfies every application-
dependent limit at 100% allotment across the price band: a policy boundary, not a recommendation.
"""
from __future__ import annotations

import copy
from decimal import Decimal

from .calc import Calculator
from .config import Config
from .numparse import fmt_value, rating_rank
from .reconcile import PROVISIONAL
from .textutil import norm_key

STATUSES = ("PASS", "FAIL", "CONDITIONAL", "MANUAL_REVIEW")


def _scenario_label(sc: dict) -> str:
    parts = []
    if "price" in sc:
        parts.append(f"{sc['price']} price")
    if "allotment" in sc:
        parts.append(f"{Decimal(sc['allotment']) * 100:.0f}% allotment")
    return ", ".join(parts) or "base"


def _threshold_display(rule: dict) -> str:
    if rule["kind"] == "rating_min":
        return f"≥ {rule['threshold']} ({' / '.join(rule.get('allowed_outlooks', []))})"
    if rule["kind"] == "profitable_years":
        return f"profit > 0 in each of {rule['years']} years"
    if rule["kind"] == "stop_loss":
        return f"{Decimal(str(rule['pct'])) * 100:.0f}% below acquisition price"
    t = Decimal(str(rule.get("threshold"))) if rule.get("threshold") is not None else None
    if t is None:
        return ""
    op = {"min": "≥", "max": "≤", "max_exclusive": "<"}.get(rule["kind"], "")
    return f"{op} {fmt_value(t, rule.get('unit', 'none'))}"


def _clause_page(rule: dict, policy_pages: list[tuple[dict, dict]]) -> dict | None:
    q = norm_key(rule.get("clause_quote") or "")
    if not q:
        return None
    for doc, page in policy_pages:
        if q in norm_key(page.get("text") or ""):
            return {"doc_id": doc["doc_id"], "file_name": doc["file_name"], "page": page["page_no"],
                    "quote": rule["clause_quote"]}
    return None


def _compare(kind: str, actual: Decimal, threshold: Decimal) -> bool:
    if kind == "min":
        return actual >= threshold
    if kind == "max":
        return actual <= threshold
    if kind == "max_exclusive":
        return actual < threshold
    raise ValueError(kind)


def evaluate_rule(rule: dict, calc: Calculator, metrics: dict, ledger: dict, cfg: Config) -> dict:
    out = {"id": rule["id"], "title": rule["title"], "clause": rule["clause"], "kind": rule["kind"],
           "threshold": rule.get("threshold"), "threshold_display": _threshold_display(rule),
           "interpretation": rule.get("interpretation", ""), "ambiguity": rule.get("ambiguity", ""),
           "scenarios": [], "status": "MANUAL_REVIEW", "summary": "", "uncertain_inputs": [], "notes": [],
           "metric": rule.get("metric"), "limit_field": rule.get("limit_field")}
    kind = rule["kind"]

    if kind in ("min", "max", "max_exclusive", "limit"):
        m = metrics.get(rule["metric"])
        if not m:
            out["summary"] = f"metric {rule['metric']} not defined"
            return out
        limit_entry = ledger.get(rule["limit_field"]) if kind == "limit" else None
        if kind == "limit":
            if not limit_entry or not isinstance(limit_entry.get("value"), Decimal):
                out["summary"] = f"Limit {rule['limit_field']} is not available."
                out["uncertain_inputs"].append(rule["limit_field"])
                return out
            threshold = limit_entry["value"]
            out["threshold_display"] = f"≤ {limit_entry['display']}"
            if limit_entry["status"] in PROVISIONAL:
                out["uncertain_inputs"].append(limit_entry["id"])
        else:
            threshold = Decimal(str(rule["threshold"]))
        cmp_kind = "max" if kind == "limit" else kind
        errors, uncertain = [], set(out["uncertain_inputs"])
        for r in m["results"]:
            sc = {"key": r["key"], "label": _scenario_label(r["scenario"]), "scenario": r["scenario"],
                  "actual": r["value"], "actual_display": r["display"], "result": None}
            if r["status"] in ("ERROR", "NOT_APPLICABLE"):
                sc["result"] = "ERROR"
                errors.append(r["error"])
            else:
                sc["result"] = "PASS" if _compare(cmp_kind, r["value"], threshold) else "FAIL"
                if kind == "limit":
                    sc["utilisation"] = (r["value"] / threshold) if threshold else None
                    sc["headroom"] = threshold - r["value"]
                    sc["headroom_display"] = fmt_value(threshold - r["value"], "inr")
            uncertain |= set(r["uncertain_inputs"])
            out["scenarios"].append(sc)
        out["uncertain_inputs"] = sorted(uncertain)
        res = [s["result"] for s in out["scenarios"]]
        fails = [s for s in out["scenarios"] if s["result"] == "FAIL"]
        if errors or not res:
            out["status"] = "MANUAL_REVIEW"
            out["summary"] = "Cannot be evaluated: " + "; ".join(sorted(set(errors)))[:300]
        elif uncertain:
            out["status"] = "MANUAL_REVIEW"
            indicative = "PASS" if not fails else ("FAIL" if len(fails) == len(res) else "CONDITIONAL")
            out["summary"] = (f"Indicative result {indicative}, but inputs are uncertain: "
                              f"{', '.join(sorted(uncertain))}.")
        elif not fails:
            out["status"] = "PASS"
            out["summary"] = "Passes in every price and allotment scenario."
        elif len(fails) == len(res):
            out["status"] = "FAIL"
            out["summary"] = "Fails in every scenario."
        else:
            out["status"] = "CONDITIONAL"
            out["summary"] = "Fails at: " + "; ".join(s["label"] for s in fails) + ". Passes otherwise."
        return out

    if kind == "rating_min":
        e = ledger.get(rule["field"])
        if not e or not e.get("value"):
            out["summary"] = "Issuer rating not available."
            out["uncertain_inputs"] = [rule["field"]]
            return out
        from .numparse import find_rating
        parsed = find_rating(str(e["value"]))
        grade, outlook = (parsed[0], parsed[1]) if parsed else (None, None)
        out["scenarios"] = [{"key": "value", "label": "issuer rating", "actual": e["value"], "actual_display": e["display"],
                             "result": None}]
        if not grade:
            out["summary"] = f"Rating '{e['value']}' could not be parsed."
            return out
        ok_grade = rating_rank(grade) <= rating_rank(rule["threshold"])
        allowed = [o.lower() for o in rule.get("allowed_outlooks", [])]
        if e["status"] in PROVISIONAL:
            out["uncertain_inputs"] = [e["id"]]
            out["summary"] = f"Rating {e['display']} is not verified."
            return out
        if not ok_grade:
            out["status"], out["summary"] = "FAIL", f"{grade} is below {rule['threshold']}."
        elif outlook is None:
            out["status"], out["summary"] = "MANUAL_REVIEW", f"{grade} meets the grade but the outlook is not stated."
        elif outlook.lower() in allowed:
            out["status"], out["summary"] = "PASS", f"{grade} ({outlook}) meets {rule['threshold']} (Stable or better)."
        elif outlook.lower() == "negative":
            out["status"], out["summary"] = "FAIL", f"Outlook {outlook} does not meet the Stable requirement."
        else:
            out["status"], out["summary"] = "MANUAL_REVIEW", f"Outlook '{outlook}' needs review against the policy."
        out["scenarios"][0]["result"] = "PASS" if out["status"] == "PASS" else out["status"]
        return out

    if kind == "profitable_years":
        n = int(rule["years"])
        fy = [p["id"] for p in calc.fy][-n:]
        if len(fy) < n:
            out["summary"] = f"Only {len(fy)} full years available; {n} needed."
            return out
        basis_results = {}
        uncertain = []
        for basis in rule["bases"]:
            vals = []
            for pid in fy:
                e = ledger.get(f"{basis}@{pid}")
                if not e or not isinstance(e.get("value"), Decimal):
                    vals.append(None)
                    continue
                if e["status"] in PROVISIONAL:
                    uncertain.append(e["id"])
                vals.append(e["value"])
                out["scenarios"].append({"key": f"{basis}@{pid}", "label": f"{basis.upper()} {pid}",
                                         "actual": e["value"], "actual_display": e["display"],
                                         "result": "PASS" if e["value"] > 0 else "FAIL"})
            if all(v is not None for v in vals):
                basis_results[basis] = all(v > 0 for v in vals)
        out["uncertain_inputs"] = sorted(set(uncertain))
        if not basis_results:
            out["summary"] = "Profit figures not available."
        elif uncertain:
            out["summary"] = "Profit inputs are uncertain: " + ", ".join(out["uncertain_inputs"])
        elif all(basis_results.values()):
            out["status"] = "PASS"
            out["summary"] = (f"Profitable in each of {', '.join(fy)} on every measure tested "
                              f"({', '.join(b.upper() for b in basis_results)}).")
        elif not any(basis_results.values()):
            out["status"] = "FAIL"
            out["summary"] = "Loss-making in at least one of the preceding years on every measure."
        else:
            out["status"] = "MANUAL_REVIEW"
            out["summary"] = ("Outcome depends on the undefined profit measure: "
                              + ", ".join(f"{b.upper()} {'pass' if v else 'fail'}" for b, v in basis_results.items()))
        if rule.get("ambiguity"):
            out["notes"].append(rule["ambiguity"])
        return out

    if kind == "stop_loss":
        pct = Decimal(str(rule["pct"]))
        for label in calc.price_labels:
            e = ledger.get(f"price_band_{label}")
            if e and isinstance(e.get("value"), Decimal):
                trig = e["value"] * (1 - pct)
                out["scenarios"].append({"key": f"price={label}", "label": f"acquired at {label} price",
                                         "actual": trig, "actual_display": f"trigger ₹ {trig:.2f}",
                                         "result": "MONITOR", "formula": f"{e['display']} × (1 − {pct})"})
        out["status"] = "CONDITIONAL"
        out["summary"] = (f"Post-acquisition obligation: review/exit if the price falls {pct * 100:.0f}% below the "
                          "acquisition price. It cannot be passed at appraisal; trigger prices are computed for monitoring.")
        return out

    out["summary"] = f"unknown rule kind {kind}"
    return out


def _depends_on_application(calc: Calculator, rule: dict) -> bool:
    mid = rule.get("metric")
    return bool(mid) and "proposed_application_amount" in calc.field_deps(mid)


def headroom(cfg: Config, ledger: dict, periods: list[dict], scenarios: dict, rules: list[dict]) -> dict:
    """Largest whole-lot application satisfying every application-dependent rule at 100% allotment."""
    probe = Calculator(cfg, ledger, periods, scenarios)
    dep_rules = [r for r in rules if _depends_on_application(probe, r)]
    lot = ledger.get("min_bid_lot", {}).get("value")
    cap = ledger.get("price_band_high", {}).get("value")
    if not dep_rules or not isinstance(lot, Decimal) or not isinstance(cap, Decimal) or lot <= 0:
        return {"available": False, "reason": "lot size, cap price or application-dependent rules unavailable"}
    worst = {**scenarios, "allotment": [1.0]}

    def passes(lots: int, only: list[dict]) -> tuple[bool, list[str]]:
        led = copy.copy(ledger)
        e = dict(led.get("proposed_application_amount") or {})
        e.update({"value": Decimal(lots) * lot * cap, "status": "INPUT"})
        led["proposed_application_amount"] = e
        c = Calculator(cfg, led, periods, worst)
        mets = {}
        failing = []
        for r in only:
            mets.setdefault(r["metric"], {"results": [c.result(r["metric"], ctx) for ctx in c.contexts(r["metric"])]})
            res = evaluate_rule(r, c, mets, led, cfg)
            if any(s["result"] in ("FAIL", "ERROR") for s in res["scenarios"]) or not res["scenarios"]:
                failing.append(r["id"])
        return not failing, failing

    def max_lots(only: list[dict]) -> int:
        ok, _ = passes(0, only)
        if not ok:
            return 0
        lo, hi = 0, 1
        while hi < 10 ** 9 and passes(hi, only)[0]:
            lo, hi = hi, hi * 2
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if passes(mid, only)[0]:
                lo = mid
            else:
                hi = mid
        return lo

    per_rule = []
    for r in dep_rules:
        n = max_lots([r])
        per_rule.append({"rule_id": r["id"], "title": r["title"], "clause": r["clause"], "max_lots": n,
                         "max_shares": Decimal(n) * lot, "max_amount_at_cap": Decimal(n) * lot * cap,
                         "max_amount_display": fmt_value(Decimal(n) * lot * cap, "inr")})
    n_all = min(p["max_lots"] for p in per_rule)
    _, failing_next = passes(n_all + 1, dep_rules)
    binding = [p for p in per_rule if p["max_lots"] == n_all]
    return {
        "available": True, "max_lots": n_all, "max_shares": Decimal(n_all) * lot,
        "max_amount_at_cap": Decimal(n_all) * lot * cap,
        "max_amount_display": fmt_value(Decimal(n_all) * lot * cap, "inr"),
        "binding": [{"rule_id": b["rule_id"], "title": b["title"], "clause": b["clause"]} for b in binding],
        "failing_at_next_lot": failing_next, "per_rule": per_rule,
        "basis": "100% allotment, every price in the band, whole lots at the cap price",
        "disclaimer": "Policy boundary for the Committee's information. Not a recommendation of an application size.",
    }


def evaluate_policy(cfg: Config, store, calc: Calculator, metrics: dict, ledger: dict, periods: list[dict],
                    docs: list[dict], decisions: list[dict]) -> dict:
    pol = cfg.policy["policy"]
    scenarios = cfg.policy.get("scenarios", {})
    appr = store.approval("POLICY", pol["version"]) if store else None
    approval = {"version": pol["version"], "status": (appr or {}).get("status", pol.get("initial_status", "DRAFT")),
                "user": (appr or {}).get("user"), "ts": (appr or {}).get("ts"), "note": (appr or {}).get("note")}
    policy_pages = []
    if store:
        for d in docs:
            if d["doc_type"] == "POLICY":
                policy_pages.extend((d, p) for p in store.pages(d["doc_id"]))
    notes = {d["target"]: d for d in decisions if d["kind"] == "RULE_NOTE"}
    results = []
    for rule in cfg.policy["rules"]:
        r = evaluate_rule(rule, calc, metrics, ledger, cfg)
        r["clause_ref"] = _clause_page(rule, policy_pages)
        n = notes.get(rule["id"])
        r["reviewer_note"] = {"text": n["payload"].get("text"), "user": n["user"], "ts": n["ts"]} if n else None
        results.append(r)
    hr = headroom(cfg, ledger, periods, scenarios, cfg.policy["rules"])
    counts = {s: sum(1 for r in results if r["status"] == s) for s in STATUSES}
    if approval["status"] != "APPROVED":
        conclusion = {"state": "BLOCKED", "text": f"Automated conclusion withheld: policy rule-set {pol['version']} is "
                                                  f"{approval['status']}, not approved."}
    elif counts["MANUAL_REVIEW"]:
        conclusion = {"state": "BLOCKED", "text": f"Automated conclusion withheld: {counts['MANUAL_REVIEW']} check(s) "
                                                  "need manual review because inputs are missing or uncertain."}
    else:
        conclusion = {"state": "COMPLETE", "text": (
            f"All {len(results)} policy tests evaluated: {counts['PASS']} pass, {counts['FAIL']} fail, "
            f"{counts['CONDITIONAL']} conditional. This is a compliance status for the Committee, not an "
            "investment recommendation.")}
    return {"policy": {**pol, "approval": approval}, "scenarios": scenarios, "rules": results, "counts": counts,
            "headroom": hr, "conclusion": conclusion}
