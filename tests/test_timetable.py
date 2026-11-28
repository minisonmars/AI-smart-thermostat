"""Comfort times typed into a room's settings."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from custom_components.ai_thermostat.timetable import (
    TimetableError,
    comfort_state,
    parse_periods,
)

LONDON = ZoneInfo("Europe/London")
WEEKDAY = parse_periods("06:30-08:00, 17:00-22:00")
WEEKEND = parse_periods("08:00-22:00")


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=LONDON)


def test_parse():
    assert WEEKDAY == [(390, 480), (1020, 1320)]
    assert parse_periods("22:00-24:00; 6.30-7.00") == [(390, 420), (1320, 1440)]
    assert parse_periods("") == [] and parse_periods(None) == []


@pytest.mark.parametrize(
    "text", ["6-8", "08:00-06:00", "25:00-26:00", "06:70-07:00", "06:00-09:00, 08:00-10:00"]
)
def test_parse_rejects(text):
    with pytest.raises(TimetableError):
        parse_periods(text)


def test_in_comfort():
    assert comfort_state(at("2026-12-01T07:00"), WEEKDAY, WEEKEND) == (True, None)  # Tue


def test_next_start_same_day():
    on, nxt = comfort_state(at("2026-12-01T12:00"), WEEKDAY, WEEKEND)
    assert not on and nxt == at("2026-12-01T17:00")


def test_next_start_after_last_period_goes_to_weekend():
    on, nxt = comfort_state(at("2026-12-04T22:30"), WEEKDAY, WEEKEND)  # Friday night
    assert not on and nxt == at("2026-12-05T08:00")


def test_weekend_only():
    on, nxt = comfort_state(at("2026-12-01T12:00"), [], WEEKEND)
    assert not on and nxt == at("2026-12-05T08:00")


def test_end_is_exclusive():
    assert comfort_state(at("2026-12-01T08:00"), WEEKDAY, WEEKEND)[0] is False
