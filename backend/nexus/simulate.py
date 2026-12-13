"""Day-by-day simulation used by the demo and the API (no real clock involved)."""
from __future__ import annotations

from .echo import last, seen, status
from .model import Case, Event


def auto_verify(cases: list[Case], day: int) -> int:
    """The Verify layer: ask students whether support worked, one day after it was delivered."""
    sent = 0
    for c in cases:
        if status(c, day) != "verifying":
            continue
        ls = last(seen(c, day), "sup")
        already = any(e.t == "vsent" and e.d >= ls.d for e in c.ev)
        if not already and day - ls.d >= 1:
            c.ev.append(Event(day, "vsent", ls.dep, "sys", 'Check-in: "Did you get the help you needed?"'))
            c.ev.append(Event(day + 1, "vno", ls.dep, "s", "No, the problem is still there.") if c.out == "no"
                        else Event(day + 1, "vyes", ls.dep, "s", "Yes, that helped. Thanks."))
            c.ev.sort(key=lambda e: e.d)
            sent += 1
    return sent
