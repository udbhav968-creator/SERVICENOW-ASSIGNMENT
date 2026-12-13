"""ECHO: detect failing support journeys.

Pure functions over a list of events. No I/O, no clock: the caller passes the
simulation day, which is what makes the engine deterministic and testable.
The same rules are implemented in servicenow/script_includes/EchoCore.js and
both are tested against the browser demo (see tests/test_parity.py).
"""
from __future__ import annotations

import math
import re

from .model import (AGE_DAYS, MEANINGFUL, STALL_DAYS, URGENCY_LABEL, URGENCY_MULT,
                    Assessment, Case, Event, Finding, dept_name, dept_short)

_STOP = set("i my me the and a an to of for in on is it am be but so that this was have has not can at "
            "with we are i'm i've don't can't still need from because before about been "
            # romanised Hindi function words, common in Indian student messages
            "mera mere meri mujhe main hai hain nahi nahin aur bhi raha rahi rahe tha thi kya kar karna par toh yeh woh hum".split())
# Romanised Hindi -> English, so "fees nahi bhari, neend nahi aati" matches "fees unpaid, can't sleep".
_NORMALISE = {"paise": "money", "paisa": "money", "neend": "sleep", "pareshan": "stress", "tension": "stress",
              "pariksha": "exam", "imtihan": "exam", "kiraya": "rent", "padhai": "study", "naukri": "job",
              "akela": "lonely", "udaas": "sad", "bimar": "ill", "chutti": "leave", "bhari": "paid"}
_RESOLVED_RE = re.compile(r"thank|sorted|resolved|solved|fixed now|ho gaya|all good|no longer need")


def tokens(s: str) -> set[str]:
    words = re.sub(r"[^a-z' ]", " ", s.lower()).split()
    return {re.sub(r"s$", "", _NORMALISE.get(w, w)) for w in words if len(w) > 2 and w not in _STOP}


def similarity(a: str, b: str) -> float:
    """Cosine similarity of the two messages' keyword sets."""
    A, B = tokens(a), tokens(b)
    if not A or not B:
        return 0.0
    return len(A & B) / math.sqrt(len(A) * len(B))


def _ago(n: int) -> str:
    return "today" if n <= 0 else "yesterday" if n == 1 else f"{n} days ago"


def seen(case: Case, day: int) -> list[Event]:
    return [e for e in case.ev if e.d <= day]


def last(events: list[Event], t: str) -> Event | None:
    m = [e for e in events if e.t == t]
    return m[-1] if m else None


def journey_path(case: Case, day: int) -> list[str]:
    """Departments in the order the student reached them (consecutive repeats collapsed)."""
    p: list[str] = []
    for e in seen(case, day):
        if e.t in ("sub", "ref", "esc") and (not p or p[-1] != e.dep):
            p.append(e.dep)
    return p


def current_department(case: Case, day: int) -> str:
    p = journey_path(case, day)
    return p[-1] if p else case.need       # no request or referral recorded yet: the department the case was opened for


def status(case: Case, day: int) -> str:
    ev = seen(case, day)
    idx = [i for i, e in enumerate(ev) if e.t == "sup"]
    if not idx:   # no support recorded: resolved only if the student told us they are fine
        verdicts = [e for e in ev if e.t in ("vyes", "vno")]
        return "resolved" if verdicts and verdicts[-1].t == "vyes" else "open"
    after = ev[idx[-1] + 1:]
    if any(e.t == "vyes" for e in after):
        return "resolved"
    if any(e.t == "vno" for e in after):
        return "open"
    return "verifying"


def detect(case: Case, day: int, suppressed: frozenset[str] = frozenset()) -> list[Finding]:
    """Return findings, strongest first. `suppressed` holds detector keys a human
    marked as false positives for this case; they are never re-raised."""
    ev = seen(case, day)
    st = status(case, day)
    out: list[Finding] = []
    if st == "resolved" or not ev:     # a case with no events yet has no journey to judge
        return out

    refs = [e for e in ev if e.t == "ref"]
    escs = [e for e in ev if e.t == "esc"]
    lr = refs[-1] if refs else None
    le = escs[-1] if escs else None
    owned = bool(le) and (lr is None or le.d >= lr.d)
    path = journey_path(case, day)
    has_support = any(e.t == "sup" for e in ev)
    u = case.u

    if not owned:
        seen_deps: set[str] = set()
        loop = None
        for d in path:
            if d in seen_deps and loop is None:
                loop = d
            seen_deps.add(d)
        if loop:
            out.append(Finding("loop", 35, "Circular referral",
                               f"Sent back to {dept_name(loop)}: " + " → ".join(dept_short(d) for d in path)))
        elif len(refs) >= 3 and not has_support:
            out.append(Finding("chain", 25, "Long referral chain", f"{len(refs)} handoffs and no support delivered"))
        dn = last(ev, "done")
        if dn and not any(e.t == "sup" and e.d >= dn.d for e in ev):
            out.append(Finding("close", 25, "Marked complete, nobody helped",
                               f"The referral system closed this {_ago(day - dn.d)}, but no support was ever recorded"))

    ls = last(ev, "sup")
    vn = last(ev, "vno")
    if vn and (ls is None or vn.d >= ls.d) and not (le and le.d >= vn.d):
        # Explanations never quote the student: they are copied into work notes and flags that more staff can read
        # than the student's consent covers. The student's own words stay in the event trail, behind the consent rules.
        out.append(Finding("vno", 45, "Student says the help didn't work", "The student answered “no” when asked if they got the help they needed."))

    if st != "verifying":
        acts = [e for e in ev if e.t in MEANINGFUL or e.t in ("ref", "sub")]
        gap = day - acts[-1].d if acts else 0      # no action recorded at all: nothing to measure a stall from
        if acts and gap > STALL_DAYS[u]:
            out.append(Finding("stall", 15 + min(20, gap * 2), f"No progress for {gap} days",
                               f"Last real action was {_ago(gap)}. The limit for {URGENCY_LABEL[u]} urgency is {STALL_DAYS[u]} day(s)."))
    else:
        vs = [e for e in ev if e.t == "vsent" and e.d >= ls.d]
        vs = vs[-1] if vs else None
        if vs is None and day - ls.d >= 2:
            out.append(Finding("unver", 12, "Help recorded, never checked",
                               f"{dept_name(ls.dep)} recorded support {_ago(day - ls.d)}. Nobody has asked the student if it worked."))
        if vs is not None and day - vs.d >= 4:
            out.append(Finding("unver", 10, "No answer to the check-in", f"Check-in sent {day - vs.d} days ago with no reply"))

    student = [e for e in ev if e.by == "s"]
    stu = student[-1] if student else None
    handoffs = sorted(refs + escs, key=lambda e: e.d)
    ho = handoffs[-1] if handoffs else None
    sf = last(ev, "stf")
    if ho and stu and stu.d < ho.d and st != "verifying":
        gap = day - max(ho.d, sf.d if sf else -10**9)
        if gap >= (2 if u >= 4 else 3):
            if _RESOLVED_RE.search(stu.x.lower()):
                out.append(Finding("quiet", 8, "Quiet, possibly sorted", "Their last message sounded resolved, so check in before chasing."))
            else:
                out.append(Finding("silent", 30 if u >= 3 else 20, "Student went quiet after handoff",
                                   f"No reply since being sent to {dept_name(ho.dep)} {day - ho.d} days ago"))

    msgs = [e for e in ev if e.by == "s" and e.t in ("sub", "smsg")]
    k, lre, deps = 0, None, []
    for i, m in enumerate(msgs):
        if any(o.dep != m.dep and similarity(o.x, m.x) >= 0.3 for o in msgs[:i]):
            k += 1
            lre = m
            for dep in [m.dep] + [o.dep for o in msgs[:i]]:
                if dep not in deps:
                    deps.append(dep)
    cx = last(ev, "ctx")
    if k and not (cx and cx.d >= lre.d) and not (le and le.d >= lre.d):
        out.append(Finding("retell", 10 + 5 * k, f"Told the same story {k + 1} times",
                           "Near-identical messages to " + ", ".join(dept_name(d) for d in deps)))

    age = day - ev[0].d
    if st == "open" and not has_support and not owned and age > AGE_DAYS[u]:
        out.append(Finding("drift", 20 + min(15, age - AGE_DAYS[u]), f"No help after {age} days",
                           f"Asked for help {age} days ago and has been through {len(set(path))} department(s), but nobody "
                           f"has delivered support yet. The limit for {URGENCY_LABEL[u]} urgency is {AGE_DAYS[u]} days."))

    out = [f for f in out if f.k not in suppressed]
    out.sort(key=lambda f: -f.w)
    return out


def assess(case: Case, day: int, suppressed: frozenset[str] = frozenset()) -> Assessment:
    st = status(case, day)
    findings = detect(case, day, suppressed)
    score = min(100, math.floor(sum(f.w for f in findings) * URGENCY_MULT[case.u] + 0.5))
    # The student's own "no, I still need help" always reaches a case manager, whatever the score.
    said_no = any(f.k == "vno" for f in findings)
    level = ("resolved" if st == "resolved" else "failing" if score >= 60 or said_no
             else "risk" if score >= 25 else "ok")
    return Assessment(case, st, findings, score, level)


def assess_all(cases: list[Case], day: int) -> list[Assessment]:
    return [assess(c, day) for c in cases]
