"""Command-line report: `python -m nexus.cli` prints what ECHO sees in the seeded demo data."""
from __future__ import annotations

import sys

from .echo import assess, current_department
from .model import dept_name
from .orchestrate import next_best_action
from .store import Store


def _utf8_stdout() -> None:
    """Windows consoles and redirected output may use cp1252, which cannot print the arrows in this report."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _utf8_stdout()
    days = int((argv or sys.argv[1:] or ["0"])[0])
    with Store.seeded() as st:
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
            print(f"[{a.level.upper():7}{a.score:>4}] {a.case.id} {a.case.name} · {a.case.cat} · now with {dept_name(current_department(a.case, st.day))}")
            for f in a.findings:
                print(f"            - {f.h}: {f.x}")
            print(f"            -> {n['headline']}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
