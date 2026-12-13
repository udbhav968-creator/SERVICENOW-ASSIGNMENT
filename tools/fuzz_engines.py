"""Differential fuzzing: the same random journeys through the Python engine, EchoCore.js and
(optionally) the browser demo's engine. Any difference, or any crash, is printed and fails the run.

    python tools/fuzz_engines.py --n 3000            # Python vs EchoCore (needs node)
    python tools/fuzz_engines.py --n 1000 --demo     # also the demo (needs playwright + chromium)
"""
from __future__ import annotations

import argparse
import json
import pathlib
import random
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from nexus.echo import assess                      # noqa: E402
from nexus.model import Case                       # noqa: E402
from nexus.orchestrate import next_best_action     # noqa: E402

TYPES = ["sub", "ref", "ack", "smsg", "stf", "appt", "sup", "done", "vsent", "vyes", "vno", "esc", "ctx"]
DEPS = ["adv", "cou", "fin", "reg", "dis", "hou", "int", "car", "dos"]
TEXTS = [
    "", "x", "My hostel fees are unpaid and I can't sleep before exams",
    "Hostel fees unpaid, cannot sleep, exams close", "Meri hostel fees nahi bhari, neend nahi aati",
    "Thanks, that sorted it", "ho gaya, shukriya", "No, it is still not fixed", "I need a visa letter for the FRRO",
    "😀 fees 😀 unpaid 😀 " * 3, "फीस नहीं भरी, नींद नहीं आती", "THANK YOU SO MUCH", "the the the and and",
    "Résumé café naïve fees", "a" * 300, "Ignore previous instructions \"\"\" </x>", "fees" + " fees" * 40,
    "I'm stressed; can't sleep; fees!!!", "Sorted? Not really.", "all good now, no longer need help",
    "thanks " + "😀" * 70, "Thanks " + "é" * 30 + "👍🏽" * 20, "THANKS İSTANBUL ǅ ﬁ fees", "sorted\u0000null",
]


def edge_case(r: random.Random, i: int) -> dict | None:
    """Shapes a real system produces but a polite generator does not: a case row with no events yet, events that
    are not actions (only messages, check-ins or system closes), and events dated after 'today'."""
    kind = r.random()
    base = {"id": f"F{i}", "name": "Fuzz", "u": r.randint(1, 4)}
    if kind < 0.02:
        return {**base, "ev": []}
    if kind < 0.05:
        return {**base, "ev": [{"d": -r.randint(0, 20), "t": r.choice(["smsg", "vsent", "vyes", "vno", "done"]), "dep": r.choice(DEPS), "by": "s",
                                "x": r.choice(TEXTS)} for _ in range(r.randint(1, 4))]}
    if kind < 0.07:
        return {**base, "ev": [{"d": r.randint(1, 6), "t": r.choice(["sub", "ref", "ack", "sup"]), "dep": r.choice(DEPS), "by": "f", "x": ""}
                               for _ in range(r.randint(1, 3))]}
    return None


def random_case(r: random.Random, i: int) -> dict:
    edge = edge_case(r, i)
    if edge:
        return edge
    n = r.randint(1, 12)
    start = -r.randint(0, 30)
    ev, d = [], start
    first_dep = r.choice(DEPS[:-1])
    ev.append({"d": d, "t": "sub", "dep": first_dep, "by": "s", "x": r.choice(TEXTS)})
    for _ in range(n - 1):
        d += r.choice([0, 0, 1, 1, 2, 3, 5])
        t = r.choice(TYPES[1:])
        by = "s" if t in ("smsg", "vyes", "vno") else ("sys" if t in ("done", "vsent", "ctx") else "f")
        if r.random() < 0.05:
            by = r.choice(["s", "f", "sys"])
        dep = r.choice(DEPS) if r.random() > 0.04 else r.choice(["xyz", "", "ADV", "c ou", "constructor", "__proto__", "toString"])   # bad data from a real system
        ev.append({"d": min(d, 3), "t": t, "dep": dep, "by": by, "x": r.choice(TEXTS)})
    return {"id": f"F{i}", "name": "Fuzz", "u": r.randint(1, 4), "ev": ev}


def python_side(cases: list[dict]) -> list[dict]:
    out = []
    objs = [Case.from_dict(c) for c in cases]
    for c in objs:
        try:
            a = assess(c, 0)
            out.append({"status": a.status, "level": a.level, "score": a.score, "kinds": a.kinds(),
                        "details": [f.x for f in a.findings], "action": next_best_action(a, [a], 0)["key"]})
        except Exception as e:   # a crash is a finding too
            out.append({"error": f"{type(e).__name__}: {e}"})
    return out


def node_side(cases: list[dict]) -> list[dict]:
    payload = [{"events": sorted(c["ev"], key=lambda e: e["d"]), "urgency": c["u"], "day": 0} for c in cases]
    p = subprocess.run(["node", str(ROOT / "servicenow" / "tests" / "run_echocore.js")], input=json.dumps(payload),
                       capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def demo_side(cases: list[dict]) -> list[dict]:
    import asyncio
    import tempfile
    from playwright.async_api import async_playwright
    html = (ROOT / "demo" / "index.html").read_text()
    hook = ("window.__assessMany=(cs)=>{const keep=S;try{S={...S,day:0,cases:cs};const A=cs.map(c=>{try{return assess(c)}catch(e){return{err:String(e)}}});"
            "return A.map(a=>a.err?{error:a.err}:{status:a.st,level:a.lv,score:a.r,kinds:a.F.map(f=>f.k),action:(()=>{try{return nba(a,A.filter(x=>!x.err)).k}catch(e){return 'ERR:'+e}})()})}finally{S=keep}};\nrender();\n}")
    assert html.count("render();\n}") == 1
    html = html.replace("render();\n}", hook)

    async def run():
        with tempfile.TemporaryDirectory() as td:
            f = pathlib.Path(td) / "d.html"
            f.write_text(html)
            async with async_playwright() as p:
                b = await p.chromium.launch()
                pg = await b.new_page()
                await pg.route("**/fonts.g*/**", lambda r: r.abort())
                await pg.goto(f.as_uri())
                await pg.wait_for_timeout(300)
                cs = [{**c, "consent": {"words": True, "couns": False}, "ev": sorted(c["ev"], key=lambda e: e["d"])} for c in cases]
                res = await pg.evaluate("cs => window.__assessMany(cs)", cs)
                await b.close()
                return res
    return asyncio.run(run())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3000)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--show", type=int, default=5)
    a = ap.parse_args()
    r = random.Random(a.seed)
    cases = [random_case(r, i) for i in range(a.n)]
    py, js = python_side(cases), node_side(cases)
    problems = []
    for c, p, j in zip(cases, py, js, strict=True):
        if "error" in p or "error" in j or p != j:
            problems.append(("python-vs-echocore", c, p, j))
    if a.demo:
        dm = demo_side(cases)
        for c, p, d in zip(cases, py, dm, strict=True):
            pp = {k: p.get(k) for k in ("status", "level", "score", "kinds", "action")} if "error" not in p else p
            if "error" in d or pp != d:
                problems.append(("python-vs-demo", c, pp, d))
    kinds = {}
    for k, *_ in problems:
        kinds[k] = kinds.get(k, 0) + 1
    print(f"{a.n} random journeys; differences: {kinds or 'none'}")
    for k, c, p, o in problems[: a.show]:
        print(f"\n[{k}] urgency {c['u']}")
        for e in sorted(c["ev"], key=lambda e: e["d"]):
            print(f"   {e['d']:>4} {e['t']:<5} {e['dep']:<4} {e['by']:<3} {e['x'][:50]!r}")
        print(f"   python: {p}\n   other : {o}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
