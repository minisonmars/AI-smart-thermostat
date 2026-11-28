"""Comfort times typed straight into a room's settings.

A room's comfort periods are written as text, for example
``06:30-08:00, 17:00-22:00``, separately for weekdays and weekends. This
module parses that text and answers "is it comfort now, and when does
comfort next start?". Pure Python, no Home Assistant imports.
"""

from __future__ import annotations

import re
from datetime import datetime, time, timedelta

Period = tuple[int, int]  # minutes since midnight: start, end (end may be 1440)

_PERIOD = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*-\s*(\d{1,2})[:.](\d{2})\s*$")


class TimetableError(ValueError):
    """The text could not be understood."""


def parse_periods(text: str | None) -> list[Period]:
    """Parse ``"06:30-08:00, 17:00-22:00"`` into sorted minute ranges.

    Empty text means no comfort periods. ``24:00`` is allowed as an end time.
    Periods must not run past midnight; split them instead
    (``22:00-24:00, 00:00-01:00``).
    """
    if not text or not text.strip():
        return []
    periods: list[Period] = []
    for part in re.split(r"[,;]", text):
        if not part.strip():
            continue
        match = _PERIOD.match(part)
        if not match:
            raise TimetableError(f"Cannot read '{part.strip()}'. Use HH:MM-HH:MM.")
        h1, m1, h2, m2 = (int(g) for g in match.groups())
        start, end = _minutes(h1, m1), _minutes(h2, m2)
        if start >= 1440 or end > 1440:
            raise TimetableError(f"'{part.strip()}' is not a valid time of day.")
        if end <= start:
            raise TimetableError(
                f"'{part.strip()}' ends before it starts. Split periods that cross midnight."
            )
        periods.append((start, end))
    periods.sort()
    for (_, end), (start, _) in zip(periods, periods[1:], strict=False):
        if start < end:
            raise TimetableError("Comfort periods overlap.")
    return periods


def _minutes(hours: int, minutes: int) -> int:
    if minutes >= 60:
        raise TimetableError(f"{hours:02d}:{minutes:02d} is not a valid time.")
    return hours * 60 + minutes


def comfort_state(
    now: datetime, weekday: list[Period], weekend: list[Period]
) -> tuple[bool, datetime | None]:
    """Return (comfort now?, when comfort next starts).

    ``now`` must be in local time. Saturday and Sunday use ``weekend``.
    The next start is searched up to 8 days ahead.
    """
    today = _for_day(now, weekday, weekend)
    minute = now.hour * 60 + now.minute
    if any(start <= minute < end for start, end in today):
        return True, None

    for day_offset in range(8):
        day = now + timedelta(days=day_offset)
        for start, _ in _for_day(day, weekday, weekend):
            if day_offset == 0 and start <= minute:
                continue
            midnight = datetime.combine(day.date(), time(0), tzinfo=now.tzinfo)
            return False, midnight + timedelta(minutes=start)
    return False, None


def _for_day(day: datetime, weekday: list[Period], weekend: list[Period]) -> list[Period]:
    return weekend if day.weekday() >= 5 else weekday
