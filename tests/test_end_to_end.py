"""End-to-end on the synthetic case: extraction, calculation, policy, Excel parity, number lock, reviewer flow."""
import time
from decimal import Decimal
from pathlib import Path

import pytest

from pramaan.config import load_config
from pramaan.evaluate import load_key, scorecard
from pramaan.narrative import SlotResolver, number_lock_check
from pramaan.pipeline import decimalize


def _score(store, res):
    case = store.get_case(res["case"]["case_id"])
    return {c["area"]: c for c in scorecard(res, load_key(Path(case["config"]["answer_key"])), None)["criteria"]}


def test_first_draft_meets_uc2_targets(demo_env):
    store, res = demo_env
    sc = _score(store, res)
    assert sc["Extraction accuracy"]["score"] >= 95
    assert sc["Numerical accuracy"]["score"] == 100
    assert sc["Source traceability"]["score"] == 100
    assert sc["Output completeness"]["score"] >= 90
    assert res["stats"]["missing_critical"] == 0


def test_conflict_is_flagged_not_silently_picked(demo_env):
    _, res = demo_env
    e = res["ledger"]["anchor_shares_allotted"]
    assert e["status"] == "CONFLICT" and len(e["groups"]) == 2
    assert any(x["type"] == "CONFLICT" and x["status"] == "OPEN" for x in res["exceptions"])


def test_stale_snapshot_and_ocr_flagged(demo_env):
    _, res = demo_env
    types = {x["type"] for x in res["exceptions"]}
    assert {"STALE_DATA", "OCR_REQUIRED", "POLICY_UNAPPROVED"} <= types


def test_policy_band_sweep_and_headroom(demo_env):
    _, res = demo_env
    rules = {r["id"]: r for r in res["policy"]["rules"]}
    assert rules["R1_RATING"]["status"] == "PASS"
    r2 = {s["key"]: s["result"] for s in rules["R2_MCAP"]["scenarios"]}
    assert r2 == {"price=low": "FAIL", "price=high": "PASS"} and rules["R2_MCAP"]["status"] == "CONDITIONAL"
    assert rules["R6_INDUSTRY_GROUP"]["status"] == "CONDITIONAL"
    assert res["policy"]["conclusion"]["state"] == "BLOCKED"  # rule-set still DRAFT
    h = res["policy"]["headroom"]
    assert h["available"] and h["max_lots"] == 5977
    assert [b["rule_id"] for b in h["binding"]] == ["R6_INDUSTRY_GROUP"]


def test_non_comparable_stub_growth_is_not_computed(demo_env):
    _, res = demo_env
    q1 = [r for r in res["metrics"]["revenue_growth"]["results"] if r["period"] == "Q1FY2027"][0]
    assert q1["value"] is None and q1["error_code"] == "NON_COMPARABLE_PERIOD"


def test_excel_live_formulas_recalculate_to_engine_values(demo_env):
    formulas = pytest.importorskip("formulas")
    _, res = demo_env
    path = Path(res["_dir"]) / res["files"]["working"]
    sol = formulas.ExcelModel().loads(str(path)).finish().calculate()
    checks = [v.value[0, 0] for k, v in sol.items() if "CALCULATIONS" in k.upper() and str(v.value[0, 0]) in ("✓", "✗")]
    assert len(checks) > 20 and all(c == "✓" for c in checks)


def test_productivity_uses_task_model_until_timed_baseline(demo_env):
    from pramaan.evaluate import productivity
    _, res = demo_env
    est = productivity(res, None, None)
    assert est["estimated"] and est["baseline_minutes"] == est["model_minutes"] > 0
    timed = productivity(res, 600, None)
    assert not timed["estimated"] and timed["baseline_minutes"] == 600.0
    assert timed["reduction_pct"] == round(100 * (1 - timed["assisted_minutes"] / 600), 1)


def test_number_lock(demo_env):
    _, res = demo_env
    cfg = load_config()
    ledger = {k: {**v, "value": decimalize(v["value"])} for k, v in res["ledger"].items()}
    r = SlotResolver(cfg, ledger, res["metrics"], res["periods"])
    assert number_lock_check("Revenue grew to {{fact:revenue_from_operations@latest}} in {{period:latest}}.", r) is None
    assert "outside a slot" in number_lock_check("Revenue grew 38% to {{fact:revenue_from_operations@latest}}.", r)
    assert "outside a slot" in number_lock_check("राजस्व ३८ प्रतिशत बढ़ा।", r)  # Devanagari digits are digits too
    assert "unknown" in number_lock_check("{{fact:not_a_field}}", r)


def test_reviewer_flow_resolves_to_complete(demo_env):
    """Resolve the conflict, approve the policy, regenerate, approve; maker-checker enforced throughout."""
    from fastapi.testclient import TestClient
    from pramaan.api import app
    store, res = demo_env
    c = TestClient(app)
    A, R, P, V = ({"X-User": u} for u in ("analyst_1", "reviewer_1", "policy_admin", "viewer_1"))
    cid = res["case"]["case_id"]

    assert c.post(f"/api/cases/{cid}/decisions", headers=V,
                  json={"kind": "MARK_NA", "target": "x", "rationale": "not allowed"}).status_code == 403
    assert c.post(f"/api/cases/{cid}/decisions", headers=A, json={
        "kind": "CONFLICT_RESOLUTION", "target": "anchor_shares_allotted", "payload": {"doc_id": f"{cid}-D002"},
        "rationale": "Allocation letter is the primary filing; NSE figure fails the amount cross-check."}).status_code == 200
    assert c.post("/api/policy/approve", headers=A, json={"note": "x"}).status_code == 403
    assert c.post("/api/policy/approve", headers=P, json={"status": "APPROVED", "note": "rules checked"}).status_code == 200

    job = c.post(f"/api/cases/{cid}/run", headers=A, json={"trigger": "test"}).json()
    for _ in range(300):
        s = c.get(f"/api/jobs/{job['id']}", headers=A).json()
        if s["status"] != "running":
            break
        time.sleep(0.2)
    assert s["status"] == "done", s
    v = s["version"]
    new = c.get(f"/api/cases/{cid}/versions/{v}", headers=A).json()
    assert new["ledger"]["anchor_shares_allotted"]["status"] == "RESOLVED"
    assert new["policy"]["conclusion"]["state"] == "COMPLETE"
    sc = c.get(f"/api/cases/{cid}/scorecard", headers=A).json()
    assert {x["area"]: x["score"] for x in sc["criteria"]}["Extraction accuracy"] == 100.0

    assert c.post(f"/api/cases/{cid}/versions/{v}/status", headers=A,
                  json={"status": "APPROVED", "note": "self"}).status_code == 403
    assert c.post(f"/api/cases/{cid}/versions/{v}/status", headers=R,
                  json={"status": "APPROVED", "note": "reviewed"}).status_code == 200

    masked = c.get(f"/api/cases/{cid}/versions/{v}", headers=V).json()
    assert masked["masked_for"] == "viewer_1"
    assert masked["policy"]["headroom"]["available"] is False
    assert c.get(f"/api/cases/{cid}/versions/{v}/files/{new['files']['working']}", headers=V).status_code == 403
    assert c.get(f"/api/cases/{cid}/audit", headers=A).json()["verify"]["ok"]

    sc = {x["area"]: x for x in c.get(f"/api/cases/{cid}/scorecard", headers=A).json()["criteria"]}
    assert sc["Usability and auditability"]["score"] == 100.0
    assert sc["Productivity"]["met"] and "measured" in sc["Productivity"]["detail"]
