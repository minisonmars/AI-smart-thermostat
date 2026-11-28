"""Nest-style programmes typed into a room."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.ai_thermostat.timetable import (
    Programmes,
    TimetableError,
    parse_program,
    programme_state,
)

LONDON = ZoneInfo("Europe/London")
WORK = parse_program("06:00 22.5, 08:00 16, 17:00 22.5, 21:30 20.5")
HOME = parse_program("06:30 22.5, 22:00 18")
# Mon, Tue, Thu work days; Wed and Sat home days; Fri and Sun blank (copy the day before).
PROGS = Programmes([WORK, WORK, HOME, WORK, [], HOME, []])


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=LONDON)


def test_parse():
    assert WORK == [(360, 22.5), (480, 16.0), (1020, 22.5), (1290, 20.5)]
    assert parse_program("6.30=21.5; 22:00 -> 18°C\n") == [(390, 21.5), (1320, 18.0)]
    assert parse_program("") == [] and parse_program(None) == []


@pytest.mark.parametrize(
    "text", ["6 till 8", "25:00 20", "06:00 40", "06:00 20, 06:00 21", "06:00"]
)
def test_parse_rejects(text):
    with pytest.raises(TimetableError):
        parse_program(text)


def test_work_day_midday():
    s = programme_state(at("2026-12-01T12:00"), PROGS)  # Tuesday
    assert s.target == 16.0
    assert s.next_change == at("2026-12-01T17:00") and s.next_target == 22.5


def test_overnight_carries_previous_day_on():
    s = programme_state(at("2026-12-01T03:00"), PROGS)  # Tue early, Mon ended 20.5
    assert s.target == 20.5 and s.next_change == at("2026-12-01T06:00")


def test_home_day_uses_home_programme():
    s = programme_state(at("2026-12-02T12:00"), PROGS)  # Wednesday
    assert s.target == 22.5 and s.next_change == at("2026-12-02T22:00")
    # Early Thursday morning still carries Wednesday's last step.
    s = programme_state(at("2026-12-03T05:00"), PROGS)
    assert s.target == 18.0 and s.next_change == at("2026-12-03T06:00")


def test_blank_day_copies_the_day_before():
    assert PROGS.for_date(date(2026, 12, 4)) == WORK  # Friday copies Thursday
    assert PROGS.for_date(date(2026, 12, 6)) == HOME  # Sunday copies Saturday
    only_monday = Programmes([WORK, [], [], [], [], [], []])
    assert only_monday.for_date(date(2026, 12, 6)) == WORK  # wraps round to Monday


def test_empty():
    assert programme_state(at("2026-12-01T12:00"), Programmes([[]] * 7)) is None


def test_clock_change_day():
    # 29 March 2026 (a Sunday) is when UK clocks go forward.
    s = programme_state(at("2026-03-29T03:30"), PROGS)
    assert s.next_change == at("2026-03-29T06:30")  # Sunday copies Saturday
