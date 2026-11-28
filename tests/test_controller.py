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
        target=16.0,
        mode=Mode.SCHEDULED,
        next_change=None,
        next_target=None,
        window_open_since=None,
        falling_fast=False,
        was_demanding=False,
        typical_input=1.0,
    )
    base.update(kw)
    return RoomInputs(**base)


def warm(**kw):
    return inputs(target=20.0, mode=Mode.COMFORT, **kw)


def test_follows_current_target():
    d = decide_room(warm(), MODEL)
    assert d.mode is Mode.COMFORT and d.target == 20.0 and d.demand


def test_stays_low_when_next_warm_step_is_far_off():
    d = decide_room(inputs(next_change=NOW + timedelta(hours=8), next_target=20.0), MODEL)
    assert d.mode is Mode.SCHEDULED and d.target == 16.0 and not d.demand


def test_preheats_for_a_warmer_step_using_learned_time():
    d = decide_room(inputs(next_target=20.0), MODEL)
    minutes = d.preheat_minutes
    assert minutes and minutes > 0
    soon = decide_room(
        inputs(next_change=NOW + timedelta(minutes=minutes), next_target=20.0), MODEL
    )
    assert soon.mode is Mode.PREHEAT and soon.target == 20.0 and soon.demand
    later = decide_room(
        inputs(next_change=NOW + timedelta(minutes=minutes * 2 + 30), next_target=20.0), MODEL
    )
    assert later.mode is Mode.SCHEDULED


def test_no_preheat_before_a_cooler_step():
    d = decide_room(
        warm(next_change=NOW + timedelta(minutes=5), next_target=16.0, temperature=19.0), MODEL
    )
    assert d.mode is Mode.COMFORT and d.target == 20.0


def test_window_open_after_delay():
    just_opened = decide_room(warm(window_open_since=NOW), MODEL)
    assert just_opened.mode is Mode.COMFORT
    opened = decide_room(warm(window_open_since=NOW - timedelta(minutes=3)), MODEL)
    assert opened.mode is Mode.WINDOW_OPEN and opened.target == FROST_TEMP
    assert not opened.demand


def test_hysteresis():
    on = warm(temperature=19.9)
    assert not decide_room(on, MODEL).demand  # within 0.2 below: not yet
    on.was_demanding = True
    assert decide_room(on, MODEL).demand  # keep going until 20.1


def test_disabled_room_only_frost_protects():
    assert not decide_room(warm(enabled=False), MODEL).demand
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


def test_away_sets_back_only_as_far_as_it_can_recover():
    room = warm(temperature=20.0)
    near = decide_room(warm(temperature=20.0, away_hours=0.0, away_floor=16.0), MODEL)
    assert near.mode is Mode.COMFORT and near.target == 20.0  # no time: no setback
    half = decide_room(warm(temperature=20.0, away_hours=0.5, away_floor=16.0), MODEL)
    assert half.mode is Mode.AWAY and 16.0 < half.target < 20.0
    # From the away target the model can get back to 20 within the time allowed.
    assert MODEL.hours_to_reach(half.target, 20.0, room.outdoor, 1.0) <= 0.5
    far = decide_room(warm(temperature=20.0, away_hours=5.0, away_floor=16.0), MODEL)
    assert far.mode is Mode.AWAY and far.target == 16.0  # never below eco


def test_away_never_raises_target_or_beats_open_window():
    low = decide_room(inputs(away_hours=1.0, away_floor=17.0), MODEL)
    assert low.target == 16.0 and low.mode is Mode.SCHEDULED
    opened = decide_room(
        warm(away_hours=1.0, away_floor=16.0, window_open_since=NOW - timedelta(minutes=5)),
        MODEL,
    )
    assert opened.mode is Mode.WINDOW_OPEN
