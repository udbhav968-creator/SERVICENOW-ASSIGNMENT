"""Replay a journey day by day: what ECHO would have said on each day.

Pure and deterministic. It runs the same `assess` the live system runs, once per past day, so the
replay can never disagree with the engine: "ECHO would have flagged this on day -9" means exactly that
`assess(case, -9)` returned risk or failing.
"""
from __future__ import annotations

from typing import Any

from .echo import assess, seen
from .model import Case

FLAGGED = ("failing", "risk")
MAX_FRAMES = 120          # a replay is a story, not an archive: show at most the last 120 days


def replay(case: Case, day: int, suppressed: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Frames from the first event to `day`. Event numbers match the timeline of `seen(case, day)`."""
    ev = seen(case, day)
    if not ev:
        return {"case_id": case.id, "day": day, "frames": [], "first_flag_day": None, "flagged_for_days": None,
                "final_level": "ok", "summary": "No activity has been recorded yet, so there is nothing to replay."}
    start = max(min(e.d for e in ev), day - MAX_FRAMES + 1)
    frames: list[dict[str, Any]] = []
    prev: set[str] = set()
    for d in range(start, day + 1):
        a = assess(case, d, suppressed)
        kinds = set(a.kinds())
        frames.append({"day": d, "days_ago": day - d, "level": a.level, "score": a.score, "status": a.status,
                       "events": [i for i, e in enumerate(ev) if e.d == d],
                       "new_findings": [{"detector": f.k, "headline": f.h} for f in a.findings if f.k not in prev],
                       "findings": sorted(kinds)})
        prev = kinds
    final = frames[-1]["level"]
    first_flag = flagged_since(frames)
    waited = day - first_flag if first_flag is not None else None
    if first_flag is None:
        summary = ("ECHO is not flagging this journey today." if final != "resolved"
                   else "This journey is resolved: the student confirmed they were helped.")
    elif waited == 0:
        summary = "ECHO flags this journey today."
    else:
        summary = (f"ECHO would have flagged this journey on day {first_flag}, {waited} day(s) ago. "
                   "Without it, it stays unseen until the student chases or someone happens to look.")
    return {"case_id": case.id, "day": day, "frames": frames, "first_flag_day": first_flag,
            "flagged_for_days": waited, "final_level": final, "summary": summary}


def flagged_since(frames: list[dict[str, Any]]) -> int | None:
    """Start of the unbroken run of flagged days that ends today; None if today is not flagged."""
    since = None
    for f in reversed(frames):
        if f["level"] not in FLAGGED:
            break
        since = f["day"]
    return since


def days_flagged(case: Case, day: int, suppressed: frozenset[str] = frozenset()) -> int | None:
    """How many days the journey has been flagged without a break (None if it is not flagged today)."""
    since = flagged_since(replay(case, day, suppressed)["frames"])
    return None if since is None else day - since
