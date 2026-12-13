"""How good is ECHO? Precision, recall, time to detection, fairness, and learned weights.

There is no public dataset of labelled student-support journeys, so this module generates journeys
from 16 scenario types whose true outcome is known (8 failed, 8 fine, including deliberately tricky
"fine" cases such as a legitimate approval round trip). It then scores ECHO like a classifier.

Be clear about what this proves: it measures ECHO against *our* definition of a failed journey. It
catches regressions, shows which detectors are noisy, and demonstrates the tuning loop. Real
labels come from case managers' verdicts on flags (confirmed / false_positive); `learn_weights`
takes exactly that shape of data.

    python -m nexus.evaluate            # prints the report
    python -m nexus.evaluate --md ../docs/EVALUATION.md
"""
from __future__ import annotations

import sys

import argparse
import math
import random
import statistics
from dataclasses import dataclass
from typing import Callable

from .echo import assess
from .model import DEPARTMENTS, DETECTORS, URGENCY_MULT, Case, Event

DEPS = [d for d in DEPARTMENTS if d != "dos"]
MSGS = {
    "fin": "My hostel fees are unpaid and the scholarship has not arrived, I cannot pay before the deadline",
    "cou": "I feel very low and anxious, I cannot sleep and I am falling behind",
    "adv": "I failed two internals and I am worried about losing my year",
    "reg": "My marks card has the wrong name and my hall ticket is blocked",
    "dis": "I need extra time and a reader for my exams because of my visual impairment",
    "hou": "The ceiling in my hostel room leaks and floods when it rains",
    "int": "I need an enrolment letter for my visa extension before the FRRO deadline",
    "car": "I need a university NOC for my internship offer letter",
}
COHORTS = [("none", 0.70), ("international", 0.10), ("disability", 0.10), ("low_access", 0.10)]


@dataclass
class Labelled:
    case: Case
    scenario: str
    failed: bool           # ground truth: does this student need a human to step in?
    failure_day: int | None  # first day the journey was, in truth, failing (None for fine journeys)


class _B:
    """Tiny journey builder."""
    def __init__(self, rng: random.Random, start: int):
        self.r, self.d, self.ev = rng, start, []
        self.dep = rng.choice(DEPS)
        self.msg = MSGS[self.dep]

    def add(self, t, dep=None, by="f", x="", at=None):
        self.ev.append(Event(self.d if at is None else at, t, dep or self.dep, by, x))
        return self

    def wait(self, lo, hi=None):
        self.d += self.r.randint(lo, hi if hi is not None else lo)
        return self

    def new_dep(self, exclude=()):
        return self.r.choice([d for d in DEPS if d not in exclude])


# ---------------- scenario library: (name, failed?, builder) ----------------
# Each builder returns (events, urgency, failure_day). Days are relative to "now" (0).

def _ping_pong(r):
    b = _B(r, -r.randint(8, 16)); u = r.choice([2, 3]); a = b.dep; o = b.new_dep({a})
    b.add("sub", by="s", x=b.msg).wait(1).add("ack").wait(1).add("ref", o).wait(1).add("ack", o)
    b.wait(1).add("smsg", o, "s", b.msg + " please help").wait(1, 2).add("ref", a)
    return b.ev, u, b.d


def _long_chain(r):
    b = _B(r, -r.randint(10, 18)); u = r.choice([1, 2, 3]); seen = {b.dep}
    b.add("sub", by="s", x=b.msg)
    for _ in range(3):
        n = b.new_dep(seen); seen.add(n)
        b.wait(2, 3).add("ref", n).wait(0, 1).add("ack", n)
    return b.ev, u, b.d


def _false_close(r):
    b = _B(r, -r.randint(7, 14)); u = r.choice([2, 3]); o = b.new_dep({b.dep})
    b.add("sub", by="s", x=b.msg).wait(1).add("ack").wait(1).add("ref", o).add("done", by="sys", x="Referral marked complete")
    return b.ev, u, b.d


def _ghosted(r):
    u = r.choice([1, 2, 3]); b = _B(r, -r.randint(10, 22))
    b.add("sub", by="s", x=b.msg).wait(1).add("ack")
    f = b.d
    b.wait(4, 6).add("smsg", by="s", x="Any update on my request?")
    return b.ev, u, f + {1: 7, 2: 4, 3: 2}[u]


def _silent_after_handoff(r):
    b = _B(r, -r.randint(5, 10)); u = r.choice([3, 4]); o = b.new_dep({b.dep})
    b.add("sub", by="s", x=b.msg).wait(1).add("ack").add("ref", o).wait(1).add("ack", o, x="Booking link emailed")
    return b.ev, u, b.d + 1


def _fix_failed(r):
    b = _B(r, -r.randint(10, 16)); u = r.choice([1, 2, 3])
    b.add("sub", by="s", x=b.msg).wait(1).add("ack").wait(2, 3).add("sup", x="Marked fixed").wait(1).add("vsent", by="sys")
    b.wait(1, 2).add("vno", by="s", x="No, it is still not sorted")
    return b.ev, u, b.d


def _drifting(r):
    u = r.choice([1, 2]); b = _B(r, -r.randint(24, 32) if u == 1 else -r.randint(17, 24)); seen = {b.dep}
    b.add("sub", by="s", x=b.msg).wait(1).add("ack")
    start = b.ev[0].d
    while b.d < -3:
        n = b.new_dep(seen) if len(seen) < 4 else b.r.choice(sorted(seen - {b.dep}))
        seen.add(n)
        b.wait(3, 4).add("ref", n).wait(0, 1).add("ack", n).wait(1).add("smsg", n, "s", "Okay, I have sent the form")
        b.dep = n
    return b.ev, u, start + 14


def _retell_stuck(r):
    b = _B(r, -r.randint(8, 12)); u = r.choice([2, 3]); o = b.new_dep({b.dep})
    b.add("sub", by="s", x=b.msg).wait(1).add("ref", o).wait(1).add("smsg", o, "s", b.msg + " and I already explained this").wait(1).add("ack", o)
    return b.ev, u, b.d + {2: 4, 3: 2}[u]


def _quick_help(r):
    b = _B(r, -r.randint(4, 20)); u = r.choice([1, 2, 3, 4])
    b.add("sub", by="s", x=b.msg)
    if r.random() < 0.4:
        o = b.new_dep({b.dep}); b.wait(0, 1).add("ref", o); b.dep = o
    b.wait(0, 1).add("ack").wait(1).add("appt").wait(0, 1).add("sup", x="Sorted").wait(1).add("vsent", by="sys").wait(0, 1).add("vyes", by="s", x="Yes thanks")
    return b.ev, u, None


def _in_progress(r):
    u = r.choice([1, 2, 3]); b = _B(r, -r.randint(1, 3))
    b.add("sub", by="s", x=b.msg).wait(0, 1).add("ack")
    if b.d < 0:
        b.wait(1).add("stf", x="Appointment booked for next week")
    return b.ev, u, None


def _legit_handoff(r):
    """Referred once, the new department books an appointment, the student confirms they will come."""
    u = r.choice([1, 2, 3]); b = _B(r, -r.randint(3, 6)); o = b.new_dep({b.dep})
    b.add("sub", by="s", x=b.msg).wait(0, 1).add("ref", o).wait(0, 1).add("ack", o, x="Appointment booked")
    b.wait(1).add("smsg", o, "s", "Okay, I will come for the appointment").wait(1).add("appt", o)
    return b.ev, u, None


def _approval_round_trip(r):
    """A -> B for a signature -> back to A, all within days. Looks like a loop; is not a failure."""
    u = r.choice([1, 2]); b = _B(r, -r.randint(3, 5)); a = b.dep; o = b.new_dep({a})
    b.add("sub", by="s", x=b.msg).wait(1).add("ref", o, x="Needs approval").add("ack", o).wait(1).add("ref", a, x="Approved, sent back").add("ack", a)
    return b.ev, u, None


def _sorted_quiet(r):
    u = r.choice([1, 2]); b = _B(r, -r.randint(5, 9)); o = b.new_dep({b.dep})
    b.add("sub", by="s", x=b.msg).wait(1).add("ack").wait(1).add("smsg", by="s", x="Thanks, that sorted it")
    b.wait(1).add("ref", o, x="Copy for records").add("ack", o)
    return b.ev, u, None


def _low_slow(r):
    b = _B(r, -r.randint(3, 6)); b.add("sub", by="s", x=b.msg).wait(1).add("ack", x="We will reply within the week")
    return b.ev, 1, None


def _verifying_recent(r):
    b = _B(r, -r.randint(3, 8)); u = r.choice([1, 2, 3])
    b.add("sub", by="s", x=b.msg).wait(1).add("ack")
    b.add("sup", x="Done", at=-1)
    return b.ev, u, None


def _owned_recovery(r):
    """Was failing, a case manager took ownership yesterday: fine now."""
    b = _B(r, -r.randint(9, 14)); u = r.choice([2, 3]); a = b.dep; o = b.new_dep({a})
    b.add("sub", by="s", x=b.msg).wait(1).add("ref", o).wait(2).add("ref", a)
    b.add("esc", "dos", x="Case manager assigned", at=-1).add("appt", "dos", x="Joint meeting", at=0)
    return b.ev, u, None


SCENARIOS: list[tuple[str, bool, Callable]] = [
    ("ping_pong", True, _ping_pong), ("long_chain", True, _long_chain), ("false_close", True, _false_close),
    ("ghosted_by_department", True, _ghosted), ("silent_after_handoff", True, _silent_after_handoff),
    ("fix_failed", True, _fix_failed), ("drifting", True, _drifting), ("retell_and_stuck", True, _retell_stuck),
    ("quick_help", False, _quick_help), ("in_progress", False, _in_progress), ("legit_handoff", False, _legit_handoff),
    ("approval_round_trip", False, _approval_round_trip), ("sorted_and_quiet", False, _sorted_quiet),
    ("low_urgency_slow", False, _low_slow), ("verifying_recent", False, _verifying_recent),
    ("owned_recovery", False, _owned_recovery),
]


def _cohort(r: random.Random) -> str:
    x, acc = r.random(), 0.0
    for name, p in COHORTS:
        acc += p
        if x < acc:
            return name
    return "none"


def generate(n_per_scenario: int = 60, seed: int = 7) -> list[Labelled]:
    """Labelled journeys. Students in the `low_access` cohort (limited phone/internet) reply 2-4 days
    later than others, in every scenario: the behaviour difference a fairness check should surface."""
    r = random.Random(seed)
    out: list[Labelled] = []
    i = 0
    for name, failed, build in SCENARIOS:
        for _ in range(n_per_scenario):
            ev, u, fday = build(r)
            cohort = _cohort(r)
            if cohort == "low_access":
                # a reply delayed past "now" has simply not arrived yet
                ev = [Event(e.d + r.randint(2, 4) if (e.by == "s" and e.t == "smsg") else e.d, e.t, e.dep, e.by, e.x)
                      for e in ev]
            ev.sort(key=lambda e: e.d)
            i += 1
            c = Case(f"E-{i:05d}", f"Student {i}", "", name, ev[0].dep, u, True, False, "yes", ev, [cohort])
            out.append(Labelled(c, name, failed, fday))
    return out


# ---------------- metrics ----------------

def _prf(tp, fp, fn):
    p = tp / (tp + fp) if tp + fp else 0.0
    rc = tp / (tp + fn) if tp + fn else 0.0
    return p, rc, (2 * p * rc / (p + rc) if p + rc else 0.0)


def confusion(data: list[Labelled], flagged: Callable[[Labelled], bool]) -> dict:
    tp = sum(1 for x in data if x.failed and flagged(x))
    fp = sum(1 for x in data if not x.failed and flagged(x))
    fn = sum(1 for x in data if x.failed and not flagged(x))
    tn = len(data) - tp - fp - fn
    p, rc, f1 = _prf(tp, fp, fn)
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": p, "recall": rc, "f1": f1,
            "false_positive_rate": fp / (fp + tn) if fp + tn else 0.0}


def time_to_detection(x: Labelled, horizon: int = 30) -> int | None:
    """Days from the true failure point until ECHO first rates the journey 'failing' (no new events)."""
    if x.failure_day is None:
        return None
    for day in range(x.failure_day, x.failure_day + horizon):
        if assess(x.case, day).level == "failing":
            return day - x.failure_day
    return None


def report(n_per_scenario: int = 60, seed: int = 7) -> dict:
    data = generate(n_per_scenario, seed)
    A = {x.case.id: assess(x.case, 0) for x in data}
    alert = confusion(data, lambda x: A[x.case.id].level == "failing")
    watch = confusion(data, lambda x: A[x.case.id].level in ("failing", "risk"))

    per_detector = []
    for k, label, _ in DETECTORS:
        fired = [x for x in data if k in A[x.case.id].kinds()]
        per_detector.append({"detector": k, "label": label, "fired": len(fired),
                             "precision": (sum(x.failed for x in fired) / len(fired)) if fired else None})

    per_scenario = []
    for name, failed, _ in SCENARIOS:
        xs = [x for x in data if x.scenario == name]
        lv = [A[x.case.id].level for x in xs]
        ttd = [t for t in (time_to_detection(x) for x in xs) if t is not None] if failed else []
        per_scenario.append({"scenario": name, "truly_failed": failed, "n": len(xs),
                             "alert_rate": lv.count("failing") / len(xs),
                             "watch_rate": sum(x in ("failing", "risk") for x in lv) / len(xs),
                             "median_days_to_alert": statistics.median(ttd) if ttd else None})

    fairness = []
    for cohort, _ in COHORTS:
        xs = [x for x in data if cohort in x.case.tags]
        c = confusion(xs, lambda x: A[x.case.id].level == "failing")
        cw = confusion(xs, lambda x: A[x.case.id].level in ("failing", "risk"))
        fairness.append({"cohort": cohort, "n": len(xs), "recall": c["recall"], "false_positive_rate": c["false_positive_rate"],
                         "watch_false_positive_rate": cw["false_positive_rate"],
                         "silent_flags_on_fine_journeys": sum(1 for x in xs if not x.failed and "silent" in A[x.case.id].kinds())})
    base = next(f for f in fairness if f["cohort"] == "none")
    for f in fairness:
        f["fpr_gap_vs_none"] = f["false_positive_rate"] - base["false_positive_rate"]
        f["watch_fpr_gap_vs_none"] = f["watch_false_positive_rate"] - base["watch_false_positive_rate"]

    learned = learn_weights([(A[x.case.id].kinds(), x.case.u, x.failed, A[x.case.id].level == "failing") for x in data], seed=seed)
    return {"n": len(data), "alert": alert, "watch": watch, "per_detector": per_detector,
            "per_scenario": per_scenario, "fairness": fairness, "learned": learned}


# ---------------- learning weights from verdicts ----------------

def learn_weights(rows: list[tuple], seed: int = 7, epochs: int = 400, lr: float = 0.3, l2: float = 0.01) -> dict:
    """Logistic regression from (detectors fired, urgency, truly failed?[, current alert?]) -> suggested ECHO weights.

    `rows` is exactly what case managers' verdicts produce in production: for every closed case, which
    detectors fired, its urgency, and whether it really needed intervention. Trained on 70%, scored
    on the other 30% against the current hand-set weights. Pure standard library.
    """
    keys = [k for k, _, _ in DETECTORS]
    r = random.Random(seed)
    rows = [tuple(x) + ((None,) if len(x) == 3 else ()) for x in rows]   # 4th field: ECHO's live verdict, if known
    r.shuffle(rows)
    cut = int(len(rows) * 0.7)
    train, test = rows[:cut], rows[cut:]

    def feats(kinds, u):  # detector indicators scaled by the urgency multiplier, like the live score
        m = URGENCY_MULT[u]
        return [m if k in kinds else 0.0 for k in keys]

    w, b = [0.0] * len(keys), 0.0
    for _ in range(epochs):
        gw, gb = [0.0] * len(keys), 0.0
        for kinds, u, y, _ in train:
            x = feats(kinds, u)
            z = b + sum(wi * xi for wi, xi in zip(w, x, strict=True))
            p = 1 / (1 + math.exp(-max(-30, min(30, z))))
            g = p - (1.0 if y else 0.0)
            gb += g
            for i, xi in enumerate(x):
                gw[i] += g * xi
        n = len(train)
        b -= lr * gb / n
        w = [wi - lr * (gwi / n + l2 * wi) for wi, gwi in zip(w, gw, strict=True)]

    def predict_learned(kinds, u, current):
        return b + sum(wi * xi for wi, xi in zip(w, feats(kinds, u), strict=True)) >= 0

    def predict_current(kinds, u, current):   # ECHO's real verdict with today's hand-set weights
        return bool(current)

    def score(pred):
        tp = sum(1 for k, u, y, c in test if y and pred(k, u, c)); fp = sum(1 for k, u, y, c in test if not y and pred(k, u, c))
        fn = sum(1 for k, u, y, c in test if y and not pred(k, u, c))
        p, rc, f1 = _prf(tp, fp, fn)
        return {"precision": p, "recall": rc, "f1": f1}

    # Map the logistic model onto ECHO's 0-100 scale: the decision boundary (z = 0) lands on 60.
    scale = 60 / -b if b < 0 else None
    suggested = {k: (round(max(0.0, wi) * scale) if scale else None) for k, wi in zip(keys, w, strict=True)}
    return {"train": len(train), "test": len(test), "intercept": b, "coefficients": dict(zip(keys, w, strict=True)),
            "suggested_weights": suggested,
            "current_rule_on_test": score(predict_current) if all(x[3] is not None for x in test) else None,
            "learned_rule_on_test": score(predict_learned)}


# ---------------- output ----------------

def _pct(x):
    return "n/a" if x is None else f"{x * 100:.0f}%"


def to_markdown(rep: dict) -> str:
    a, w, L = rep["alert"], rep["watch"], rep["learned"]
    lines = [
        "# ECHO evaluation", "",
        "Generated from `backend/` with `python -m nexus.evaluate --md ../docs/EVALUATION.md`. Do not edit by hand.", "",
        f"**{rep['n']} synthetic journeys** from {len(SCENARIOS)} scenario types (8 truly failed, 8 fine, including tricky fine cases).",
        "These numbers measure ECHO against our own definition of a failed journey. They catch regressions and show",
        "which detectors are noisy. They are not evidence from real students; case managers' verdicts replace them.", "",
        "## Headline", "",
        "| Cut-off | Precision | Recall | F1 | False-positive rate |", "|---|---|---|---|---|",
        f"| Alert (level = failing) | {_pct(a['precision'])} | {_pct(a['recall'])} | {_pct(a['f1'])} | {_pct(a['false_positive_rate'])} |",
        f"| Watchlist (failing or at risk) | {_pct(w['precision'])} | {_pct(w['recall'])} | {_pct(w['f1'])} | {_pct(w['false_positive_rate'])} |", "",
        "## By scenario", "",
        "| Scenario | Truly failed | Alerted | Alerted or watched | Median days to alert |", "|---|---|---|---|---|"]
    for s in rep["per_scenario"]:
        lines.append(f"| {s['scenario'].replace('_', ' ')} | {'yes' if s['truly_failed'] else 'no'} | {_pct(s['alert_rate'])} | "
                     f"{_pct(s['watch_rate'])} | {'' if s['median_days_to_alert'] is None else s['median_days_to_alert']} |")
    lines += ["", "For fine journeys, the *alerted* column is the false-alarm rate for that scenario.", "",
              "## By detector", "", "| Detector | Fired on | Precision (share that were truly failed) |", "|---|---|---|"]
    for d in rep["per_detector"]:
        lines.append(f"| {d['label']} | {d['fired']} | {_pct(d['precision'])} |")
    lines += ["", "## Fairness by cohort", "",
              "Students in the `low_access` cohort are simulated as replying 2-4 days later (limited phone or internet).",
              "Detectors never see cohort tags; this table shows whether outcomes differ anyway.", "",
              "| Cohort | Journeys | Recall (alert) | False alarms: alert | False alarms: watchlist | Watchlist gap vs. no tag | 'Went quiet' on fine journeys |",
              "|---|---|---|---|---|---|---|"]
    for f in rep["fairness"]:
        lines.append(f"| {f['cohort']} | {f['n']} | {_pct(f['recall'])} | {_pct(f['false_positive_rate'])} | "
                     f"{_pct(f['watch_false_positive_rate'])} | {f['watch_fpr_gap_vs_none'] * 100:+.0f} pts | {f['silent_flags_on_fine_journeys']} |")
    worst = max(rep["fairness"], key=lambda f: f["watch_fpr_gap_vs_none"])
    if worst["watch_fpr_gap_vs_none"] > 0.05:
        lines += ["", f"**Finding:** fine journeys of `{worst['cohort']}` students land on the watchlist "
                  f"{worst['watch_fpr_gap_vs_none'] * 100:.0f} percentage points more often, mostly through 'went quiet'. "
                  "Mitigation before launch: let a student record a preferred contact channel and reply window at intake, "
                  "and make the first response to a 'went quiet' flag a call or SMS, never an escalation."]
    else:
        lines += ["", "No cohort's false-alarm rate is more than 5 points above students with no tag."]
    lines += ["", "## Learning weights from verdicts", "",
              f"Logistic regression on {L['train']} journeys, scored on the other {L['test']}. In production the same function takes case managers' verdicts.", "",
              "| Rule | Precision | Recall | F1 |", "|---|---|---|---|",
              f"| Current hand-set weights (ECHO's real verdicts) | {_pct(L['current_rule_on_test']['precision'])} | {_pct(L['current_rule_on_test']['recall'])} | {_pct(L['current_rule_on_test']['f1'])} |",
              f"| Learned weights | {_pct(L['learned_rule_on_test']['precision'])} | {_pct(L['learned_rule_on_test']['recall'])} | {_pct(L['learned_rule_on_test']['f1'])} |", "",
              "| Detector | Suggested weight on the 0-100 scale |", "|---|---|"]
    for k, v in L["suggested_weights"].items():
        lines.append(f"| {k} | {'n/a' if v is None else v} |")
    lines += ["", "Suggested weights are a starting point for review, not an automatic change: a detector that rarely fires in this",
              "data (or never fires on failed journeys) gets a weight near zero, which says more about the data than the detector."]
    return "\n".join(lines) + "\n"


def _utf8_stdout() -> None:
    """Windows consoles and redirected output may use cp1252, which cannot print the arrows in this report."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main(argv=None) -> int:
    _utf8_stdout()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--n", type=int, default=60, help="journeys per scenario")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--md", help="write the markdown report to this path")
    args = ap.parse_args(argv)
    md = to_markdown(report(args.n, args.seed))
    if args.md:
        with open(args.md, "w", encoding="utf-8") as f:
            f.write(md)
        print(f"wrote {args.md}")
    else:
        print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
