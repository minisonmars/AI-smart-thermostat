"""Decision logic: what each room should aim for, and what to ask the boiler.

Pure Python, no Home Assistant imports, so it is easy to test.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .model import RoomModel

FROST_TEMP = 7.0
WINDOW_OPEN_DELAY = timedelta(minutes=2)
# Falling faster than this while not heating suggests an open window.
OPEN_WINDOW_DROP_RATE = -3.0  # degC/h
DEMAND_ON_BELOW = 0.2  # start calling for heat this far under target
DEMAND_OFF_ABOVE = 0.1  # stop calling once this far over target
PREHEAT_SAFETY = 1.15  # learned time x this...
PREHEAT_MARGIN = timedelta(minutes=10)  # ...plus this
MAX_PREHEAT = timedelta(hours=3)


class Mode(StrEnum):
    COMFORT = "comfort"
    ECO = "eco"
    SCHEDULED = "scheduled"
    PREHEAT = "preheat"
    AWAY = "away"
    WINDOW_OPEN = "window_open"
    OFF = "off"


@dataclass
class RoomInputs:
    now: datetime
    temperature: float | None
    outdoor: float
    target: float  # what the schedule asks for right now
    mode: Mode  # how to label that (comfort, eco or scheduled)
    next_change: datetime | None  # when the schedule next changes
    next_target: float | None  # ...and to what
    window_open_since: datetime | None
    falling_fast: bool
    was_demanding: bool
    typical_input: float  # usual heating input u when heating, 0..1
    enabled: bool = True
    away_hours: float | None = None  # everyone out: hours of heating allowed to recover
    away_floor: float | None = None  # never set back below this (the eco temperature)


@dataclass
class RoomDecision:
    mode: Mode
    target: float
    demand: bool
    preheat_minutes: float | None  # learned time needed to reach the next warmer target


def decide_room(inputs: RoomInputs, model: RoomModel) -> RoomDecision:
    """Pick a target temperature and whether this room needs heat."""
    temp = inputs.temperature

    if not inputs.enabled:
        return RoomDecision(Mode.OFF, FROST_TEMP, _frost_demand(temp), None)

    window_open = inputs.falling_fast or (
        inputs.window_open_since is not None
        and inputs.now - inputs.window_open_since >= WINDOW_OPEN_DELAY
    )
    if window_open:
        return RoomDecision(Mode.WINDOW_OPEN, FROST_TEMP, _frost_demand(temp), None)

    rising = inputs.next_target is not None and inputs.next_target > inputs.target
    goal = inputs.next_target if rising else inputs.target

    preheat_minutes = None
    if temp is not None:
        hours = model.hours_to_reach(temp, goal, inputs.outdoor, max(0.1, inputs.typical_input))
        if math.isfinite(hours):
            preheat_minutes = round(hours * 60, 1)

    if rising and _should_preheat(inputs, preheat_minutes):
        mode, target = Mode.PREHEAT, goal
    else:
        mode, target = inputs.mode, inputs.target

    if inputs.away_hours is not None and inputs.away_floor is not None:
        away = _away_target(inputs, model, target)
        if away < target:
            mode, target = Mode.AWAY, away

    if temp is None:
        # No reading: hold the target on the TRV but do not call the boiler.
        return RoomDecision(mode, target, False, preheat_minutes)

    if inputs.was_demanding:
        demand = temp < target + DEMAND_OFF_ABOVE
    else:
        demand = temp < target - DEMAND_ON_BELOW
    return RoomDecision(mode, target, demand, preheat_minutes)


def _should_preheat(inputs: RoomInputs, preheat_minutes: float | None) -> bool:
    start = inputs.next_change
    if start is None or start <= inputs.now:
        return False
    if preheat_minutes is None:
        # Cannot reach the target at this input: start as early as allowed.
        lead = MAX_PREHEAT
    else:
        lead = timedelta(minutes=preheat_minutes) * PREHEAT_SAFETY + PREHEAT_MARGIN
        lead = min(lead, MAX_PREHEAT)
    return inputs.now >= start - lead


def _away_target(inputs: RoomInputs, model: RoomModel, target: float) -> float:
    """Let the room cool, but only as far as it can recover from in time."""
    hours = inputs.away_hours / PREHEAT_SAFETY  # same safety factor as pre-heat
    low = model.lowest_start(target, inputs.outdoor, max(0.1, inputs.typical_input), hours)
    low = math.ceil(low * 10) / 10
    return min(target, max(inputs.away_floor, low))


def _frost_demand(temp: float | None) -> bool:
    return temp is not None and temp < FROST_TEMP


def is_falling_fast(
    previous: float | None, current: float | None, minutes: float, heating: bool
) -> bool:
    """Spot an open window from the temperature alone."""
    if heating or previous is None or current is None or minutes <= 0:
        return False
    return (current - previous) / (minutes / 60) <= OPEN_WINDOW_DROP_RATE


@dataclass
class BoilerInputs:
    nest_room_target: float | None  # target of the room the Nest is in, if managed
    nest_room_demand: bool
    other_rooms_demand: bool
    nest_measured: float | None
    idle_setpoint: float  # Nest setpoint when nothing needs heat
    call_offset: float  # how far above its own reading to set the Nest to call
    max_setpoint: float


def decide_nest_setpoint(inputs: BoilerInputs) -> float:
    """Setpoint to send to the Nest.

    The Nest is the only thing that can fire the boiler in v1. It fires when
    its setpoint is above the temperature it measures, and over OpenTherm it
    raises the flow temperature the further below setpoint it is. So:

    * a small call offset keeps the flow temperature low (better condensing);
    * when only the Nest's own room needs heat, it is simply given that
      room's target.
    """
    own = inputs.nest_room_target
    base = own if own is not None else inputs.idle_setpoint

    if inputs.other_rooms_demand and inputs.nest_measured is not None:
        calling = inputs.nest_measured + inputs.call_offset
        setpoint = max(base, calling)
    elif inputs.nest_room_demand or own is not None:
        setpoint = base
    else:
        setpoint = inputs.idle_setpoint

    return round_half(min(setpoint, inputs.max_setpoint))


def round_half(value: float) -> float:
    """Nest setpoints move in 0.5 degC steps."""
    return math.floor(value * 2 + 0.5) / 2
