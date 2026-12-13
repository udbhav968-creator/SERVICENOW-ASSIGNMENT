"""Edge cases the demo's seed data does not contain (Hinglish, 'possibly sorted', drift, resolved
without support...). Expected outputs come from the Python engine; servicenow/tests/parity.test.js
checks that EchoCore.js produces exactly the same. Run after changing either engine's rules:

    python tools/make_crafted_fixture.py
"""
import json
import pathlib
import sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from nexus.echo import assess          # noqa: E402
from nexus.model import Case           # noqa: E402

E = lambda d, t, dep, by="f", x="": {"d": d, "t": t, "dep": dep, "by": by, "x": x}
CASES = [
    ("drift-medium", 2, [E(-15, "sub", "adv", "s", "x"), E(-12, "ref", "reg"), E(-11, "ack", "reg"), E(-8, "ref", "fin"),
                         E(-7, "ack", "fin"), E(-3, "stf", "fin", x="form sent"), E(-1, "smsg", "fin", "s", "sent it")]),
    ("drift-critical", 4, [E(-4, "sub", "cou", "s", "x"), E(-1, "ack", "cou")]),
    ("quiet-sorted", 2, [E(-8, "sub", "adv", "s", "need a transcript"), E(-6, "smsg", "adv", "s", "Thanks, the registrar link worked"),
                         E(-5, "ref", "reg"), E(-4, "ack", "reg")]),
    ("quiet-hinglish", 3, [E(-8, "sub", "fin", "s", "scholarship issue"), E(-6, "smsg", "fin", "s", "ho gaya, shukriya"),
                           E(-5, "ref", "adv"), E(-4, "ack", "adv")]),
    ("resolved-no-support", 2, [E(-5, "sub", "adv", "s", "x"), E(-1, "vsent", "adv", "sys"), E(0, "vyes", "adv", "s", "all good")]),
    ("hinglish-retell", 3, [E(-6, "sub", "adv", "s", "Meri hostel fees nahi bhari, neend nahi aati, exams paas hai"),
                            E(-5, "ref", "fin"), E(-4, "smsg", "fin", "s", "Hostel fees unpaid and I can't sleep, exams are near")]),
    ("silent-critical", 4, [E(-3, "sub", "adv", "s", "everything feels pointless"), E(-2, "ref", "cou")]),
    ("verifying-unanswered", 2, [E(-9, "sub", "fin", "s", "x"), E(-8, "sup", "fin", x="paid"), E(-6, "vsent", "fin", "sys")]),
    ("vno-then-owner", 2, [E(-8, "sub", "hou", "s", "leak"), E(-6, "sup", "hou", x="repaired"), E(-4, "vsent", "hou", "sys"),
                           E(-2, "vno", "hou", "s", "nobody came"), E(-1, "esc", "dos", x="owner")]),
    ("chain-no-loop", 2, [E(-9, "sub", "adv", "s", "x"), E(-8, "ref", "cou"), E(-7, "ref", "fin"), E(-6, "ref", "reg"), E(-1, "ack", "reg")]),
    ("empty-text", 1, [E(-2, "sub", "car", "s", ""), E(-1, "smsg", "adv", "s", "")]),
]

out = []
for name, u, ev in CASES:
    c = Case.from_dict({"id": name, "name": name, "u": u, "ev": ev})
    a = assess(c, 0)
    out.append({"name": name, "urgency": u, "events": ev, "expected": {
        "status": a.status, "level": a.level, "score": a.score, "kinds": a.kinds(), "details": [f.x for f in a.findings]}})
path = ROOT / "backend" / "tests" / "fixtures" / "crafted_cases.json"
path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
print(f"wrote {len(out)} crafted cases -> {path.relative_to(ROOT)}")
for o in out:
    print(f"  {o['name']:<22} {o['expected']['level']:<9}{o['expected']['score']:>4}  {o['expected']['kinds']}")
