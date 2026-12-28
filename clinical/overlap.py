"""Stop several harmless-looking questions from revealing one person together.

If 68 patients match one question and 66 match a slightly different one, the gap describes 2 people,
even though both counts pass the minimum. So every group whose size has been shown is remembered,
and a new group is refused when it differs from any of them by 1 to 9 patients.

Known limit: this compares groups in pairs. It does not catch three or more counts that only reveal
someone when added and subtracted together. That needs noise and a query budget (see WRITEUP.md).
"""
from __future__ import annotations

from typing import FrozenSet

from .config import MIN_COUNT


class OverlapGuard:
    """Lives in memory only: the groups hold made-up IDs and are gone when the server stops."""

    def __init__(self):
        self._answered = set()

    def allows(self, group: FrozenSet[str]) -> bool:
        return not any(0 < len(group ^ earlier) < MIN_COUNT for earlier in self._answered)

    def remember(self, group: FrozenSet[str]) -> None:
        self._answered.add(group)
