"""Orchestrate: pick the next best action for a journey, and carry it out."""
from __future__ import annotations

from .echo import current_department, journey_path, seen
from .model import DEPARTMENTS as D, URGENCY_LABEL, Assessment, Case, Event, dept_name

SUPPORT_TEXT = {
    "fin": "Fee deferral approved and bursary application fast-tracked.",
    "adv": "Recovery study plan agreed with the advisor.",
    "cou": "Counselling sessions started.",
    "reg": "Records corrected.",
    "dis": "Extra time and a reader confirmed for all exams.",
    "hou": "Repair verified in person and temporary room provided.",
    "int": "Enrolment and bonafide letters issued for the FRRO.",
    "car": "CV reviewed and placement prep booked.",
}


def department_load(dep: str, all_assessments: list[Assessment], day: int) -> int:
    return D.get(dep, {}).get("base", 0) + sum(1 for a in all_assessments
                                if a.status != "resolved" and current_department(a.case, day) == dep)


def next_best_action(a: Assessment, all_a: list[Assessment], day: int) -> dict:
    """Return {key, headline, why}. `key` is the action id accepted by apply_action (or None)."""
    c, kinds = a.case, set(a.kinds())
    cur = current_department(c, day)
    seen_deps = [d for d in dict.fromkeys(journey_path(c, day)) if d != "dos"]
    names = ", ".join(dept_name(d) for d in seen_deps)
    if "vno" in kinds:
        return {"key": "own", "headline": "Reopen and assign one case manager",
                "why": "The student told us the fix didn't work. One named owner from the Dean of Students office follows it through instead of another ticket."}
    if kinds & {"loop", "chain", "close"}:
        return {"key": "own", "headline": "Stop the loop: one owner and a joint meeting",
                "why": f"{len(seen_deps)} departments have each handed this on. A case manager owns it and books one meeting with {names}."}
    if "silent" in kinds:
        if c.u >= 3:
            return {"key": "reach", "headline": "Welfare check: call or SMS the student today",
                    "why": f"{URGENCY_LABEL[c.u].capitalize()} urgency and no reply since the handoff. Email alone isn't reaching them."}
        return {"key": "reach", "headline": "Send a friendly nudge with one clear next step",
                "why": "The student stopped replying after being referred. A short message with a booked slot usually restarts it."}
    if "quiet" in kinds:
        return {"key": "ver", "headline": "Check in: they may already be sorted",
                "why": "The student stopped replying, but their last message sounded resolved. Ask before chasing."}
    if kinds & {"stall", "drift"}:
        head = f"Escalate to the {dept_name(cur)} lead, 24-hour deadline"
        if cur not in D:
            return {"key": "esc", "headline": head, "why": "This case has waited longer than its urgency allows."}
        pct = round(department_load(cur, all_a, day) / D[cur]["cap"] * 100)
        return {"key": "esc", "headline": head,
                "why": f"{dept_name(cur)} is at {pct}% of capacity and usually replies in {D[cur]['resp']} days, but this case has waited longer than its urgency allows."}
    if "retell" in kinds:
        return {"key": "ctx", "headline": f"Share the context passport with {dept_name(cur)}",
                "why": "The student has explained the same problem more than once. Sharing the consented summary means they won't have to again."}
    if a.status == "verifying":
        return {"key": "ver", "headline": "Ask the student if it worked",
                "why": "Support is recorded, but only the student can confirm it helped."}
    if a.status == "resolved":
        return {"key": None, "headline": "Closed and verified", "why": "The student confirmed they got the help they needed."}
    return {"key": None, "headline": "Keep watching",
            "why": "The journey is moving within its time limits. ECHO checks it again every day."}


ACTIONS = ("own", "reach", "esc", "ctx", "ver")


def apply_action(kind: str, case: Case, day: int) -> str:
    """Carry out an action by appending events to the case. Returns a confirmation message."""
    if kind not in ACTIONS:
        raise ValueError(f"unknown action {kind!r}")
    cur = current_department(case, day)
    seen_deps = [d for d in dict.fromkeys(journey_path(case, day)) if d != "dos"]
    names = ", ".join(dept_name(d) for d in seen_deps)
    add = case.ev.extend
    if kind == "own":
        add([Event(day, "esc", "dos", "f", f"Case manager assigned as single owner. Joint meeting booked with {names}."),
             Event(day + 1, "appt", "dos", "f", f"Joint meeting held with {names} and the student."),
             Event(day + 2, "sup", case.need, "f", SUPPORT_TEXT.get(case.need, "Support delivered."))])
        msg = "Case manager assigned. Joint meeting booked for tomorrow."
    elif kind == "reach":
        add([Event(day, "stf", cur, "f", "Case manager called and sent an SMS with a booked appointment slot."),
             Event(day + 1, "smsg", cur, "s", "Sorry, I wasn't checking email. Yes, I can come tomorrow."),
             Event(day + 2, "appt", cur, "f", f"Appointment with {dept_name(cur)}.")])
        msg = "Welfare call logged. ECHO will watch for a reply."
    elif kind == "esc":
        add([Event(day, "esc", cur, "f", f"Escalated to the {dept_name(cur)} lead with a 24-hour deadline."),
             Event(day + 1, "appt", cur, "f", f"{dept_name(cur)} lead met the student."),
             Event(day + 2, "sup", cur, "f", SUPPORT_TEXT.get(cur) or SUPPORT_TEXT.get(case.need, "Support delivered."))])
        msg = f"Escalated to the {dept_name(cur)} lead."
    elif kind == "ctx":
        add([Event(day, "ctx", cur, "sys", f"Consented case summary shared with {dept_name(cur)}. The student won't need to repeat their story.")])
        msg = f"Context passport shared with {dept_name(cur)}."
    else:  # ver
        add([Event(day, "vsent", cur, "sys", 'Check-in: "Did you get the help you needed?"'),
             Event(day + 1, "vno", cur, "s", "Not really, it's still not sorted.") if case.out == "no"
             else Event(day + 1, "vyes", cur, "s", "Yes, it is sorted now. Thank you.")])
        msg = "Check-in sent to the student."
    case.ev.sort(key=lambda e: e.d)
    return msg


def case_manager_queue(all_a: list[Assessment], day: int, managers: int = 3, capacity: int = 8) -> dict:
    """Who should the case managers take on today, given how many cases they can actually hold?

    Owned journeys (currently with the Dean of Students' case managers) use up capacity. Flagged
    journeys are ranked: failing before at-risk, then score, urgency and age. What fits is `take_now`.
    Failing journeys that do not fit are `overflow`: a capacity problem a human must see, never silently
    dropped. At-risk journeys that do not fit are `deferred` to the department lead until tomorrow.
    """
    from .echo import seen

    owned = [a for a in all_a if a.status != "resolved" and current_department(a.case, day) == "dos"]
    free = max(0, managers * capacity - len(owned))
    flagged = [a for a in all_a if a.level in ("failing", "risk") and current_department(a.case, day) != "dos"]

    def age(a):
        return day - seen(a.case, day)[0].d

    flagged.sort(key=lambda a: (a.level != "failing", -a.score, -a.case.u, -age(a)))
    item = lambda a: {"id": a.case.id, "student": a.case.name, "level": a.level, "score": a.score, "urgency": a.case.u,
                      "days_open": age(a), "top_finding": a.findings[0].h if a.findings else "",
                      "next_best_action": next_best_action(a, all_a, day)["headline"]}
    take, overflow, deferred = [], [], []
    for a in flagged:
        if len(take) < free:
            take.append(item(a))
        elif a.level == "failing":
            overflow.append(item(a))
        else:
            deferred.append(item(a))
    return {"managers": managers, "capacity_per_manager": capacity, "owned_open": len(owned), "free_slots": free,
            "take_now": take, "overflow": overflow, "deferred": deferred,
            "note": (f"{len(overflow)} failing journeys exceed case-manager capacity: add cover or escalate to the Dean today."
                     if overflow else "Every failing journey fits within case-manager capacity.")}
