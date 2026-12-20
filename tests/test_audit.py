import sqlite3
import tempfile
from pathlib import Path

from pramaan.store import Store


def test_hash_chain_verifies_and_detects_tampering():
    path = Path(tempfile.mkdtemp()) / "a.db"
    s = Store(path)
    s.audit("C1", "analyst_1", "FIELD_EXTRACTED", "revenue", after="100")
    s.audit("C1", "reviewer_1", "FIELD_CORRECTION", "revenue", before="100", after="101", reason="typo in RHP table")
    s.audit("C1", "reviewer_1", "VERSION_APPROVED", "v1")
    v = s.verify_audit()
    assert v["ok"] and v["events"] == 3

    con = sqlite3.connect(path)
    con.execute("UPDATE audit SET after_json='\"999\"' WHERE seq=2")
    con.commit()
    con.close()
    v = Store(path).verify_audit()
    assert not v["ok"] and v["broken_at_seq"] == 2


def test_decisions_supersede_but_keep_history():
    s = Store(Path(tempfile.mkdtemp()) / "d.db")
    s.add_decision("C1", "FIELD_CORRECTION", "x", {"value": "1"}, "first", "analyst_1")
    s.add_decision("C1", "FIELD_CORRECTION", "x", {"value": "2"}, "second", "analyst_1")
    active = s.decisions("C1")
    assert len(active) == 1 and active[0]["payload"]["value"] == "2"
    assert len(s.decisions("C1", active_only=False)) == 2
