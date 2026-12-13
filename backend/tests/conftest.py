import json
import os
import pathlib
import sys
os.environ.setdefault("NEXUS_DB", ":memory:")   # never write a database file during tests
os.environ.setdefault("NEXUS_OPEN_DEMO", "1")    # most API tests use the open demo; security tests override it
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
FIX = pathlib.Path(__file__).parent / "fixtures"

def load_state(day):
    return json.loads((FIX / f"state_day{day}.json").read_text())

def load_expected(day):
    return {e["id"]: e for e in json.loads((FIX / f"expected_day{day}.json").read_text())}
