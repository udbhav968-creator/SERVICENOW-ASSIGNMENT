"""Differential fuzzing in CI: random journeys (unicode, empty text, unknown department codes such as
'constructor') through the Python engine and EchoCore.js must give identical results and never crash."""
import pathlib
import random
import shutil
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import fuzz_engines as fz   # noqa: E402


def test_python_never_crashes_on_hostile_journeys():
    r = random.Random(99)
    cases = [fz.random_case(r, i) for i in range(2000)]
    assert not [x for x in fz.python_side(cases) if "error" in x]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("seed", [11, 12])
def test_python_and_echocore_agree(seed):
    r = random.Random(seed)
    cases = [fz.random_case(r, i) for i in range(1500)]
    py, js = fz.python_side(cases), fz.node_side(cases)
    bad = [(c["ev"], p, j) for c, p, j in zip(cases, py, js, strict=True) if p != j]
    assert not bad, bad[:2]
