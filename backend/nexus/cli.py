"""Command-line report: `python -m nexus.cli` prints what ECHO sees in the seeded demo data."""
from __future__ import annotations

import sys

from .echo import assess, current_department
from .model import DEPARTMENTS as D
from .orchestrate import next_best_action
from .store import Store


def main(argv: list[str] | None = None) -> int:
    days = int((argv or sys.argv[1:] or ["0"])[0])
    st = Store.seeded()
    from .simulate import auto_verify
    for _ in range(days):
        st.day += 1
        auto_verify(st.cases, st.day)
    A = [assess(c, st.day) for c in st.cases]
    bad = sorted((a for a in A if a.level in ("failing", "risk")), key=lambda a: -a.score)
    print(f"Day {st.day}: {sum(a.level == 'failing' for a in A)} failing, {sum(a.level == 'risk' for a in A)} at risk, "
          f"{sum(a.level == 'resolved' for a in A)} resolved of {len(A)} journeys\n")
    for a in bad:
        n = next_best_action(a, A, st.day)
        print(f"[{a.level.upper():7}{a.score:>4}] {a.case.id} {a.case.name} · {a.case.cat} · now with {D[current_department(a.case, st.day)]['name']}")
        for f in a.findings:
            print(f"            - {f.h}: {f.x}")
        print(f"            -> {n['headline']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
