"""Nest-style heating programmes typed into a room's settings.

A programme is a list of "from this time, aim for this temperature" steps,
for example ``06:00 22.5, 08:00 21, 17:00 22.5, 21:30 20.5``. The last step
of a day carries on overnight until the first step of the next day.

Each room has one programme per weekday. A blank day copies the nearest
earlier day that is filled in, so filling in only Monday and Saturday gives
Monday's programme Tuesday to Friday and Saturday's on Sunday. Pure Python,
no Home Assistant imports.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

Step = tuple[int, float]  # minutes since midnight, target degC

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MIN_TEMP, MAX_TEMP = 5.0, 30.0

_STEP = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*(?:=|->|→|\s)\s*(\d{1,2}(?:\.\d+)?)\s*°?C?\s*$")


class TimetableError(ValueError):
    """The text could not be understood."""


def parse_program(text: str | None) -> list[Step]:
    """Parse ``"06:00 22.5, 08:00 21"`` into sorted (minute, temperature) steps."""
    if not text or not text.strip():
        return []
    steps: dict[int, float] = {}
    for part in re.split(r"[,;\n]", text):
        if not part.strip():
            continue
        match = _STEP.match(part)
        if not match:
            raise TimetableError(f"Cannot read '{part.strip()}'. Use HH:MM temperature.")
        hours, minutes = int(match.group(1)), int(match.group(2))
        temp = float(match.group(3))
        if hours > 23 or minutes > 59:
            raise TimetableError(f"'{part.strip()}' is not a valid time of day.")
        if not MIN_TEMP <= temp <= MAX_TEMP:
            raise TimetableError(f"{temp} °C is outside {MIN_TEMP:g}-{MAX_TEMP:g} °C.")
        minute = hours * 60 + minutes
        if minute in steps:
            raise TimetableError(f"{hours:02d}:{minutes:02d} appears twice.")
        steps[minute] = temp
    return sorted(steps.items())


@dataclass
class Programmes:
    """A room's programme for each weekday (index 0 = Monday)."""

    days: list[list[Step]]

    @property
    def empty(self) -> bool:
        return not any(self.days)

    def for_date(self, day: date) -> list[Step]:
        weekday = day.weekday()
        for back in range(7):
            steps = self.days[(weekday - back) % 7]
            if steps:
                return steps
        return []


@dataclass
class ProgrammeState:
    target: float
    next_change: datetime | None
    next_target: float | None


def programme_state(now: datetime, programmes: Programmes) -> ProgrammeState | None:
    """Current target and the next step, for ``now`` in local time."""
    if programmes.empty:
        return None
    minute = now.hour * 60 + now.minute

    target: float | None = None
    for day_offset in range(8):
        day = now.date() - timedelta(days=day_offset)
        steps = programmes.for_date(day)
        earlier = [t for m, t in steps if day_offset > 0 or m <= minute]
        if earlier:
            target = earlier[-1]
            break
    if target is None:  # unreachable while a programme has steps
        return None

    for day_offset in range(8):
        day = now.date() + timedelta(days=day_offset)
        for step_minute, temp in programmes.for_date(day):
            if day_offset == 0 and step_minute <= minute:
                continue
            midnight = datetime.combine(day, time(0), tzinfo=now.tzinfo)
            return ProgrammeState(target, midnight + timedelta(minutes=step_minute), temp)
    return ProgrammeState(target, None, None)
