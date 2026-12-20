"""Run every test against a throwaway data directory so the demo database is never touched."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["PRAMAAN_DATA_DIR"] = tempfile.mkdtemp(prefix="pramaan_test_")
os.environ["PRAMAAN_LLM_PROVIDER"] = "none"  # tests never call Bedrock

import pytest  # noqa: E402


@pytest.fixture(scope="session")
def demo_env():
    """Synthetic case ingested and run once (v1); shared by the end-to-end tests."""
    from pramaan.cli import demo
    from pramaan.store import Store
    store = Store()
    res = demo(store)
    return store, res
