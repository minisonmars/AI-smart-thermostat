"""Room and boiler decisions."""

from datetime import UTC, datetime, timedelta

from custom_components.ai_thermostat.controller import (
    FROST_TEMP,
    BoilerInputs,
    Mode,
    RoomInputs,
    decide_nest_setpoint,
    decide_room,
    is_falling_fast,
    round_half,
)
from custom_components.ai_thermostat.model import RoomModel

NOW = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
MODEL = RoomModel(k_heat=4.0, k_loss=0.1)


def inputs(**kw):
    base = dict(
        now=NOW,
        temperature=17.0,
        outdoor=5.0,
        comfort_temp=20.0,
        eco_temp=16.0,
        schedule_on=False,
        next_comfort_start=None,
        window_open_since=None,
        falling_fast=False,
        was_demanding=False,
        typical_input=1.0,
    )
    base.update(kw)
    return RoomInputs(**base)


def test_comfort_when_schedule_on():
    d = decide_room(inputs(schedule_on=True), MODEL)
    assert d.mode is Mode.COMFORT and d.target == 20.0 and d.demand


def test_eco_when_schedule_off_and_far_from_next_start():
    d = decide_room(inputs(next_comfort_start=NOW + timedelta(hours=8)), MODEL)
    assert d.mode is Mode.ECO and d.target == 16.0 and not d.demand


def test_preheats_using_learned_time():
    d = decide_room(inputs(), MODEL)
    minutes = d.preheat_minutes
    assert minutes and minutes > 0
    soon = decide_room(inputs(next_comfort_start=NOW + timedelta(minutes=minutes)), MODEL)
    assert soon.mode is Mode.PREHEAT and soon.demand
    later = decide_room(inputs(next_comfort_start=NOW + timedelta(minutes=minutes * 2 + 30)), MODEL)
    assert later.mode is Mode.ECO


def test_window_open_after_delay():
    just_opened = decide_room(inputs(schedule_on=True, window_open_since=NOW), MODEL)
    assert just_opened.mode is Mode.COMFORT
    opened = decide_room(
        inputs(schedule_on=True, window_open_since=NOW - timedelta(minutes=3)), MODEL
    )
    assert opened.mode is Mode.WINDOW_OPEN and opened.target == FROST_TEMP
    assert not opened.demand


def test_hysteresis():
    on = inputs(schedule_on=True, temperature=19.9)
    assert not decide_room(on, MODEL).demand  # within 0.2 below: not yet
    on.was_demanding = True
    assert decide_room(on, MODEL).demand  # keep going until 20.1


def test_disabled_room_only_frost_protects():
    assert not decide_room(inputs(enabled=False, schedule_on=True), MODEL).demand
    assert decide_room(inputs(enabled=False, temperature=6.0), MODEL).demand


def test_falling_fast():
    assert is_falling_fast(20.0, 19.5, 5, heating=False)  # -6 degC/h
    assert not is_falling_fast(20.0, 19.9, 5, heating=False)
    assert not is_falling_fast(20.0, 19.5, 5, heating=True)


def boiler(**kw):
    base = dict(
        nest_room_target=None,
        nest_room_demand=False,
        other_rooms_demand=False,
        nest_measured=21.0,
        idle_setpoint=15.0,
        call_offset=1.0,
        max_setpoint=24.0,
    )
    base.update(kw)
    return BoilerInputs(**base)


def test_nest_idle_when_no_demand_and_room_unmanaged():
    assert decide_nest_setpoint(boiler()) == 15.0


def test_nest_follows_its_room_target():
    assert decide_nest_setpoint(boiler(nest_room_target=20.0)) == 20.0


def test_nest_called_for_other_rooms():
    assert decide_nest_setpoint(boiler(nest_room_target=18.0, other_rooms_demand=True)) == 22.0


def test_nest_capped():
    assert decide_nest_setpoint(boiler(nest_measured=23.8, other_rooms_demand=True)) == 24.0


def test_round_half():
    assert round_half(20.24) == 20.0
    assert round_half(20.26) == 20.5
