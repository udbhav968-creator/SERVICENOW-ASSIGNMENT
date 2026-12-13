"""The brief and the insights must survive anything the journey fuzzer can throw at the engine."""
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tools"))
from fuzz_engines import random_case  # noqa: E402

from nexus import ai  # noqa: E402
from nexus.echo import assess  # noqa: E402
from nexus.model import Case  # noqa: E402
from nexus.orchestrate import next_best_action  # noqa: E402


def test_brief_and_insights_never_crash_and_always_point_at_real_events():
    r = random.Random(20261213)
    for i in range(1500):
        c = Case.from_dict({**random_case(r, i), "need": "adv", "consent": {"words": r.random() < .5, "couns": r.random() < .5}})
        for day in (0, 3):
            a = assess(c, day)
            b = ai.brief(c, a, next_best_action(a, [a], day), day)
            n = len(b["evidence"])
            assert b["story"] and b["draft_message"].startswith("Hi ")
            assert all(0 <= j < n for w in b["why_flagged"] for j in w["evidence"])
            for e in b["evidence"]:                      # nothing the model must not see
                assert "[counselling record" in e["text"] or c.consent_words or e["by"] != "s" or "no consent" in e["text"] or e["type"] in ("vyes", "vno")
            ai.insights([a], day)
