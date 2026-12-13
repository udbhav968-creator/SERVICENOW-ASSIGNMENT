"""Domain model and constants shared by every layer."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Departments: name, short label, weekly capacity, average first-reply days,
# baseline caseload, the kind of help they give.
DEPARTMENTS: dict[str, dict[str, Any]] = {
    "adv": {"name": "Academic Advising", "short": "Advising", "cap": 40, "resp": 2, "base": 24, "need": "Academic plan"},
    "cou": {"name": "Counselling", "short": "Counselling", "cap": 22, "resp": 3, "base": 17, "need": "Wellbeing support"},
    "fin": {"name": "Financial Aid", "short": "Fin. Aid", "cap": 30, "resp": 4, "base": 25, "need": "Fee or funding help"},
    "reg": {"name": "Registrar", "short": "Registrar", "cap": 35, "resp": 3, "base": 20, "need": "Records fix"},
    "dis": {"name": "Disability Services", "short": "Disability", "cap": 14, "resp": 5, "base": 12, "need": "Exam accommodation"},
    "hou": {"name": "Housing", "short": "Housing", "cap": 20, "resp": 2, "base": 11, "need": "Hostel repair or move"},
    "int": {"name": "International Office", "short": "Intl Office", "cap": 14, "resp": 3, "base": 9, "need": "Visa documents"},
    "car": {"name": "Career Services", "short": "Careers", "cap": 25, "resp": 2, "base": 10, "need": "Career guidance"},
    "dos": {"name": "Dean of Students", "short": "Case mgr", "cap": 12, "resp": 1, "base": 6, "need": "Case ownership"},
}



def dept_name(code: str) -> str:
    """Display name for a department code. Real systems contain codes we do not know: never crash on them."""
    return DEPARTMENTS[code]["name"] if code in DEPARTMENTS else (code or "Unknown department")


def dept_short(code: str) -> str:
    return DEPARTMENTS[code]["short"] if code in DEPARTMENTS else (code or "Unknown")


URGENCY_LABEL = {1: "low", 2: "medium", 3: "high", 4: "critical"}
# Days without a meaningful staff action before a case counts as stalled.
STALL_DAYS = {1: 7, 2: 4, 3: 2, 4: 1}
# Days from the first request with no support at all before the journey itself counts as drifting.
AGE_DAYS = {1: 21, 2: 14, 3: 7, 4: 3}
# Risk multiplier by urgency.
URGENCY_MULT = {1: 0.8, 2: 1.0, 3: 1.2, 4: 1.4}

# Event types
# sub=student asked, ref=referred, ack=acknowledged, smsg=student message,
# stf=staff outreach, appt=appointment, sup=support delivered,
# done=referral system marked complete, vsent=check-in sent,
# vyes/vno=student confirmed / denied help, esc=owner assigned, ctx=context shared
MEANINGFUL = frozenset({"ack", "stf", "appt", "sup", "esc", "ctx"})

DETECTORS = [
    ("loop", "Circular referral", "A department appears twice in the journey and no single owner has been assigned."),
    ("chain", "Long referral chain", "Three or more handoffs and no support delivered."),
    ("close", "False completion", "The referral system marked the case complete but no support was recorded."),
    ("stall", "Stalled case", "No meaningful staff action for longer than the urgency allows."),
    ("silent", "Student went quiet", "No student message since the last handoff for 3 days (2 if critical)."),
    ("quiet", "Quiet, possibly sorted", "The student went quiet, but their last message sounded resolved: check in rather than chase."),
    ("retell", "Repeated explanation", "Near-identical messages to different departments and no context was shared."),
    ("vno", "Help didn't work", 'The student answered the verification check-in with "no".'),
    ("unver", "Unverified help", "Support was recorded but nobody confirmed it with the student."),
    ("drift", "Journey drifting", "No support delivered since the first request, for longer than the urgency allows (3/7/14/21 days)."),
]


@dataclass
class Event:
    d: int          # day offset from "today" of the simulation (negative = past)
    t: str          # event type, see above
    dep: str        # department code
    by: str         # 's' student, 'f' staff, 'sys' system
    x: str = ""     # free text

    @classmethod
    def from_dict(cls, o: dict) -> "Event":
        return cls(int(o["d"]), o["t"], o.get("dep", ""), o.get("by", "sys"), o.get("x", ""))

    def to_dict(self) -> dict:
        return {"d": self.d, "t": self.t, "dep": self.dep, "by": self.by, "x": self.x}


@dataclass
class Case:
    id: str
    name: str
    prog: str
    cat: str
    need: str
    u: int                              # urgency 1..4
    consent_words: bool
    consent_couns: bool
    out: str = "yes"                    # simulation only: would the student say help worked?
    ev: list[Event] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)   # cohort tags used only for fairness reporting, never by detectors

    @classmethod
    def from_dict(cls, o: dict) -> "Case":
        c = o.get("consent", {})
        case = cls(o["id"], o["name"], o.get("prog", ""), o.get("cat", ""), o.get("need", "adv"),
                   int(o.get("u", 2)), bool(c.get("words", False)), bool(c.get("couns", False)),
                   o.get("out", "yes"), [Event.from_dict(e) for e in o.get("ev", [])], list(o.get("tags", [])))
        case.ev.sort(key=lambda e: e.d)
        return case

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "prog": self.prog, "cat": self.cat, "need": self.need,
                "u": self.u, "consent": {"words": self.consent_words, "couns": self.consent_couns},
                "out": self.out, "ev": [e.to_dict() for e in self.ev], "tags": list(self.tags)}


@dataclass
class Finding:
    k: str      # detector key
    w: int      # weight
    h: str      # headline
    x: str      # explanation

    def to_dict(self) -> dict:
        return {"kind": self.k, "weight": self.w, "headline": self.h, "detail": self.x}


@dataclass
class Assessment:
    case: Case
    status: str            # open | verifying | resolved
    findings: list[Finding]
    score: int             # 0..100
    level: str             # failing | risk | ok | resolved

    def kinds(self) -> list[str]:
        return [f.k for f in self.findings]
