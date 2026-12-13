"""In-memory state for the API: cases, the simulated day, and human feedback on flags."""
from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field

from .model import Case

SEED = pathlib.Path(__file__).parent / "data" / "seed_state.json"


@dataclass
class Store:
    day: int = 0
    cases: list[Case] = field(default_factory=list)
    next_id: int = 1101
    # case id -> detector keys a human marked as false positives
    suppressed: dict[str, set[str]] = field(default_factory=dict)

    @classmethod
    def seeded(cls) -> "Store":
        raw = json.loads(SEED.read_text())
        return cls(day=raw["day"], cases=[Case.from_dict(c) for c in raw["cases"]])

    def get(self, case_id: str) -> Case | None:
        return next((c for c in self.cases if c.id == case_id), None)

    def suppressed_for(self, case_id: str) -> frozenset[str]:
        return frozenset(self.suppressed.get(case_id, ()))
