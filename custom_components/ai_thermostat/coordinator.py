"""The control loop. Runs every few minutes.

Each run it:
1. reads the room, outdoor, Nest and (optional) eBUS boiler values;
2. teaches each room's model what happened since the last run;
3. decides every room's target and whether it needs heat;
4. if control is switched on, sets the TRVs and the Nest.

With control switched off it still learns and shows what it would do
("observe only"), which is how it should be run for the first week or two.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.climate import (
    ATTR_CURRENT_TEMPERATURE,
    ATTR_HVAC_ACTION,
    SERVICE_SET_TEMPERATURE,
    HVACAction,
)
from homeassistant.components.climate import (
    DOMAIN as CLIMATE_DOMAIN,
)
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_OFF,
    STATE_ON,
    UnitOfLength,
)
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import DistanceConverter

from .const import (
    AWAY_DELAY,
    COMBINE_AVERAGE,
    CONF_AREA_M2,
    CONF_CALL_OFFSET,
    CONF_COMFORT,
    CONF_ECO,
    CONF_EXTERNAL_DOORS,
    CONF_FLOW,
    CONF_HUMIDITY_SENSORS,
    CONF_IDLE_SETPOINT,
    CONF_MAX_SETPOINT,
    CONF_MIN_NEST_INTERVAL,
    CONF_NAME,
    CONF_NEST,
    CONF_NEST_ROOM,
    CONF_OCCUPANT_DISTANCES,
    CONF_OPENINGS,
    CONF_OUTDOOR,
    CONF_PROGRAM_PREFIX,
    CONF_RADIATOR_W,
    CONF_RETURN,
    CONF_SCHEDULE,
    CONF_TEMP_COMBINE,
    CONF_TEMP_SENSOR,
    CONF_TRAVEL_MARGIN,
    CONF_TRAVEL_SPEED,
    CONF_TRV_EXTERNAL_TEMP,
    CONF_TRVS,
    CONF_WINDOWS,
    DEFAULT_CALL_OFFSET,
    DEFAULT_IDLE_SETPOINT,
    DEFAULT_MAX_SETPOINT,
    DEFAULT_MIN_NEST_INTERVAL,
    DEFAULT_TRAVEL_MARGIN,
    DEFAULT_TRAVEL_SPEED,
    DOMAIN,
    HOME_RADIUS_KM,
    STORAGE_VERSION,
    SUBENTRY_ROOM,
    UPDATE_INTERVAL,
)
from .controller import (
    BoilerInputs,
    Mode,
    RoomDecision,
    RoomInputs,
    decide_nest_setpoint,
    decide_room,
    is_falling_fast,
)
from .model import RoomModel, SampleWindow, heating_input
from .readings import combine, dew_point, sensor_list
from .timetable import WEEKDAYS, Programmes, Step, TimetableError, parse_program, programme_state

_LOGGER = logging.getLogger(__name__)

TYPICAL_INPUT_SMOOTHING = 0.05
# After a sudden temperature drop, treat the window as open for this long.
SUSPECTED_OPEN_HOLD = timedelta(minutes=15)


@dataclass
class RoomState:
    """What the loop remembers about a room between runs."""

    subentry_id: str
    config: dict[str, Any]
    model: RoomModel
    comfort_temp: float
    eco_temp: float
    enabled: bool = True
    last_temp: float | None = None
    last_input: float = 0.0
    last_time: datetime | None = None
    typical_input: float = 0.6
    window: SampleWindow = field(default_factory=SampleWindow)
    suspected_open_until: datetime | None = None
    decision: RoomDecision | None = None
    temperature: float | None = None
    heating_input: float = 0.0
    sensors_read: frozenset[str] = frozenset()  # temperature sensors read last run
    humidity: float | None = None
    dew_point: float | None = None

    @property
    def name(self) -> str:
        return self.config[CONF_NAME]

    @property
    def radiator_watts(self) -> float | None:
        value = self.config.get(CONF_RADIATOR_W)
        return float(value) if value else None

    @property
    def warmest_target(self) -> float:
        """Highest temperature this room is asked for, for the cold-day estimate."""
        return max([self.comfort_temp] + [t for day in self.programmes for _, t in day])

    @property
    def programmes(self) -> list[list[Step]]:
        """The typed-in programme for each weekday, Monday first."""
        days = []
        for name in WEEKDAYS:
            try:
                days.append(parse_program(self.config.get(CONF_PROGRAM_PREFIX + name)))
            except TimetableError:  # rejected by the form, so not expected
                days.append([])
        return days

    @property
    def is_nest_room(self) -> bool:
        return bool(self.config.get(CONF_NEST_ROOM))

    @property
    def temperature_sensors(self) -> list[str]:
        return sensor_list(self.config.get(CONF_TEMP_SENSOR))

    @property
    def humidity_sensors(self) -> list[str]:
        return sensor_list(self.config.get(CONF_HUMIDITY_SENSORS))


@dataclass
class HouseData:
    """Published to entities after each run."""

    rooms: dict[str, RoomState] = field(default_factory=dict)
    outdoor: float | None = None
    boiler_firing: bool = False
    nest_setpoint: float | None = None
    control_enabled: bool = False
    away_minutes: float | None = None  # everyone out: minutes allowed to recover


class AiThermostatCoordinator(DataUpdateCoordinator[HouseData]):
    """Runs the control loop for one house."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self.house = HouseData()
        self._last_nest_change: datetime | None = None
        self._away_since: datetime | None = None

    # ----------------------------------------------------------------- setup

    @property
    def settings(self) -> dict[str, Any]:
        return {**self.config_entry.data, **self.config_entry.options}

    async def async_load(self) -> None:
        """Load learned models and per-room settings from storage."""
        saved = await self._store.async_load() or {}
        saved_rooms: dict[str, Any] = saved.get("rooms", {})
        self.house.control_enabled = bool(saved.get("control_enabled", False))

        for sub_id, sub in self.config_entry.subentries.items():
            if sub.subentry_type != SUBENTRY_ROOM:
                continue
            self.house.rooms[sub_id] = self._room_from(sub, saved_rooms.get(sub_id, {}))

    def _room_from(self, sub: ConfigSubentry, saved: dict[str, Any]) -> RoomState:
        cfg = dict(sub.data)
        if "model" in saved:
            model = RoomModel.from_dict(saved["model"])
        else:
            model = RoomModel.from_room_details(
                cfg.get(CONF_AREA_M2),
                cfg.get(CONF_RADIATOR_W),
                int(cfg.get(CONF_WINDOWS, 0)),
                int(cfg.get(CONF_EXTERNAL_DOORS, 0)),
            )
        return RoomState(
            subentry_id=sub.subentry_id,
            config=cfg,
            model=model,
            comfort_temp=float(saved.get("comfort_temp", cfg.get(CONF_COMFORT))),
            eco_temp=float(saved.get("eco_temp", cfg.get(CONF_ECO))),
            enabled=bool(saved.get("enabled", True)),
            typical_input=float(saved.get("typical_input", 0.6)),
        )

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "control_enabled": self.house.control_enabled,
            "rooms": {
                sub_id: {
                    "model": room.model.as_dict(),
                    "comfort_temp": room.comfort_temp,
                    "eco_temp": room.eco_temp,
                    "enabled": room.enabled,
                    "typical_input": room.typical_input,
                }
                for sub_id, room in self.house.rooms.items()
            },
        }

    def save_soon(self) -> None:
        self._store.async_delay_save(self._data_to_save, 30)

    async def async_save_now(self) -> None:
        await self._store.async_save(self._data_to_save())

    # ----------------------------------------------------- user-facing knobs

    async def async_set_control(self, enabled: bool) -> None:
        self.house.control_enabled = enabled
        self.save_soon()
        await self.async_request_refresh()

    async def async_set_room_value(self, sub_id: str, key: str, value: Any) -> None:
        room = self.house.rooms[sub_id]
        setattr(room, key, value)
        self.save_soon()
        await self.async_request_refresh()

    # ------------------------------------------------------------- the loop

    async def _async_update_data(self) -> HouseData:
        now = dt_util.utcnow()
        settings = self.settings
        house = self.house

        house.outdoor = self._outdoor_temperature(settings[CONF_OUTDOOR])
        nest = self.hass.states.get(settings[CONF_NEST])
        house.boiler_firing = bool(
            nest and nest.attributes.get(ATTR_HVAC_ACTION) == HVACAction.HEATING
        )
        flow = self._float_state(settings.get(CONF_FLOW))
        ret = self._float_state(settings.get(CONF_RETURN))
        outdoor = house.outdoor if house.outdoor is not None else 5.0
        away_hours = self._away_hours(settings, now)
        house.away_minutes = round(away_hours * 60) if away_hours is not None else None

        for room in house.rooms.values():
            self._learn_and_decide(room, now, outdoor, house.boiler_firing, flow, ret, away_hours)

        # Work out the Nest setpoint even when only observing, so it can be
        # compared with what the Nest is actually doing.
        house.nest_setpoint = self._plan_nest(nest, settings)

        if house.control_enabled:
            await self._apply_trvs()
            await self._apply_nest(nest, house.nest_setpoint, settings, now)

        self.save_soon()
        return house

    def _learn_and_decide(
        self,
        room: RoomState,
        now: datetime,
        outdoor: float,
        firing: bool,
        flow: float | None,
        ret: float | None,
        away_hours: float | None,
    ) -> None:
        cfg = room.config
        readings = {e: self._float_state(e) for e in room.temperature_sensors}
        temp = combine(readings.values(), cfg.get(CONF_TEMP_COMBINE))
        sensors_read = frozenset(e for e, v in readings.items() if v is not None)
        # With several sensors, one dropping out (or coming back) moves the
        # combined reading without the room changing. Do not mistake that for
        # an open window, or learn from it.
        sensors_changed = bool(room.sensors_read) and sensors_read != room.sensors_read
        room.sensors_read = sensors_read
        room.humidity = combine(
            (self._float_state(e) for e in room.humidity_sensors), COMBINE_AVERAGE
        )
        room.dew_point = dew_point(temp, room.humidity)
        valve_open = self._any_trv_heating(cfg.get(CONF_TRVS) or [])
        u = heating_input(firing, valve_open, flow, ret, temp) if temp is not None else 0.0
        window_since = self._opened_since(cfg.get(CONF_OPENINGS) or [])

        minutes = (now - room.last_time).total_seconds() / 60 if room.last_time else 0.0
        # Only judge the drop over a normal-length interval, not a quick extra run.
        if (
            minutes >= 3
            and not sensors_changed
            and is_falling_fast(room.last_temp, temp, minutes, room.last_input > 0)
        ):
            room.suspected_open_until = now + SUSPECTED_OPEN_HOLD
        falling_fast = bool(room.suspected_open_until and now < room.suspected_open_until)

        # Learn from what happened since the last run, using the heating input
        # that applied during it. Open windows would teach it the wrong thing.
        if window_since is not None or falling_fast or sensors_changed:
            room.window.reset(temp)
        else:
            room.window.add(room.model, temp, room.last_input, outdoor, minutes / 60)
        if u > 0:
            room.typical_input += TYPICAL_INPUT_SMOOTHING * (u - room.typical_input)

        target, mode, next_change, next_target = self._schedule(room, now)
        was_demanding = bool(room.decision and room.decision.demand)
        room.decision = decide_room(
            RoomInputs(
                now=now,
                temperature=temp,
                outdoor=outdoor,
                target=target,
                mode=mode,
                next_change=next_change,
                next_target=next_target,
                window_open_since=window_since,
                falling_fast=falling_fast,
                was_demanding=was_demanding,
                typical_input=room.typical_input,
                enabled=room.enabled,
                away_hours=away_hours,
                away_floor=room.eco_temp,
            ),
            room.model,
        )
        room.temperature = temp
        room.heating_input = u
        room.last_temp, room.last_input, room.last_time = temp, u, now

    async def _apply_trvs(self) -> None:
        for room in self.house.rooms.values():
            decision = room.decision
            if decision is None:
                continue
            cfg = room.config
            for trv in cfg.get(CONF_TRVS) or []:
                state = self.hass.states.get(trv)
                if state is None or state.state == STATE_OFF:
                    continue
                current = state.attributes.get(ATTR_TEMPERATURE)
                if current is None or abs(float(current) - decision.target) >= 0.25:
                    await self._call(
                        CLIMATE_DOMAIN,
                        SERVICE_SET_TEMPERATURE,
                        {ATTR_ENTITY_ID: trv, ATTR_TEMPERATURE: decision.target},
                    )
            # Give TRVs that support it (e.g. Sonoff TRVZB) the room reading,
            # so they regulate on the room, not the hot air next to the valve.
            if room.temperature is not None:
                for number in cfg.get(CONF_TRV_EXTERNAL_TEMP) or []:
                    await self._call(
                        "number",
                        "set_value",
                        {ATTR_ENTITY_ID: number, "value": round(room.temperature, 1)},
                    )

    def _plan_nest(self, nest: State | None, settings: dict[str, Any]) -> float | None:
        if nest is None or nest.state in (STATE_OFF, "unavailable", "unknown"):
            # Heating turned off at the Nest (e.g. summer): leave it alone.
            return None
        nest_room = next((r for r in self.house.rooms.values() if r.is_nest_room), None)
        others = [r for r in self.house.rooms.values() if not r.is_nest_room]
        setpoint = decide_nest_setpoint(
            BoilerInputs(
                nest_room_target=nest_room.decision.target
                if nest_room and nest_room.decision
                else None,
                nest_room_demand=bool(
                    nest_room and nest_room.decision and nest_room.decision.demand
                ),
                other_rooms_demand=any(r.decision and r.decision.demand for r in others),
                nest_measured=_to_float(nest.attributes.get(ATTR_CURRENT_TEMPERATURE)),
                idle_setpoint=float(settings.get(CONF_IDLE_SETPOINT, DEFAULT_IDLE_SETPOINT)),
                call_offset=float(settings.get(CONF_CALL_OFFSET, DEFAULT_CALL_OFFSET)),
                max_setpoint=float(settings.get(CONF_MAX_SETPOINT, DEFAULT_MAX_SETPOINT)),
            )
        )
        return setpoint

    async def _apply_nest(
        self,
        nest: State | None,
        setpoint: float | None,
        settings: dict[str, Any],
        now: datetime,
    ) -> None:
        if nest is None or setpoint is None:
            return
        current = _to_float(nest.attributes.get(ATTR_TEMPERATURE))
        if current is not None and abs(current - setpoint) < 0.25:
            return
        # The Nest cloud API is rate limited, so do not chatter.
        min_gap = float(settings.get(CONF_MIN_NEST_INTERVAL, DEFAULT_MIN_NEST_INTERVAL))
        if (
            self._last_nest_change is not None
            and (now - self._last_nest_change).total_seconds() < min_gap * 60
        ):
            return
        await self._call(
            CLIMATE_DOMAIN,
            SERVICE_SET_TEMPERATURE,
            {ATTR_ENTITY_ID: nest.entity_id, ATTR_TEMPERATURE: setpoint},
        )
        self._last_nest_change = now

    # -------------------------------------------------------------- helpers

    async def _call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except Exception:  # noqa: BLE001 - one bad device must not stop the loop
            _LOGGER.warning("Could not call %s.%s with %s", domain, service, data, exc_info=True)

    def _float_state(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        return _to_float(state.state) if state else None

    def _outdoor_temperature(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        if entity_id.startswith("weather."):
            return _to_float(state.attributes.get(ATTR_TEMPERATURE))
        return _to_float(state.state)

    def _any_trv_heating(self, trvs: list[str]) -> bool:
        if not trvs:
            return True  # no TRV: the radiator is always open
        for trv in trvs:
            state = self.hass.states.get(trv)
            if state is None:
                continue
            action = state.attributes.get(ATTR_HVAC_ACTION)
            # A TRV that does not report its action is assumed open.
            if action is None or action == HVACAction.HEATING:
                return True
        return False

    def _opened_since(self, sensors: list[str]) -> datetime | None:
        opened = [
            state.last_changed
            for entity_id in sensors
            if (state := self.hass.states.get(entity_id)) and state.state == STATE_ON
        ]
        return min(opened) if opened else None

    def _away_hours(self, settings: dict[str, Any], now: datetime) -> float | None:
        """Hours of heating allowed while everyone is out, or None if someone is in.

        Based on how long the nearest person would take to get home, less a
        margin for noticing they have set off and for being warm early. A
        sensor that cannot be read counts as someone at home.
        """
        sensors = settings.get(CONF_OCCUPANT_DISTANCES) or []
        nearest_km: float | None = None
        for entity_id in sensors:
            km = self._distance_km(entity_id)
            if km is None or km <= HOME_RADIUS_KM:
                nearest_km = None
                break
            nearest_km = km if nearest_km is None else min(nearest_km, km)
        if nearest_km is None:
            self._away_since = None
            return None
        if self._away_since is None:
            self._away_since = now
        if now - self._away_since < AWAY_DELAY:
            return None
        speed_kmh = DistanceConverter.convert(
            float(settings.get(CONF_TRAVEL_SPEED, DEFAULT_TRAVEL_SPEED)),
            UnitOfLength.MILES,
            UnitOfLength.KILOMETERS,
        )
        margin = float(settings.get(CONF_TRAVEL_MARGIN, DEFAULT_TRAVEL_MARGIN)) / 60
        return max(0.0, nearest_km / max(1.0, speed_kmh) - margin)

    def _distance_km(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        value = _to_float(state.state) if state else None
        if value is None:
            return None
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT, UnitOfLength.KILOMETERS)
        try:
            return DistanceConverter.convert(value, unit, UnitOfLength.KILOMETERS)
        except Exception:  # noqa: BLE001 - unknown unit: assume someone is home
            return None

    def _schedule(
        self, room: RoomState, now: datetime
    ) -> tuple[float, Mode, datetime | None, float | None]:
        """Return (target now, mode, when it next changes, next target).

        The room's own day programmes win if any are typed in;
        otherwise a schedule helper switches between comfort and eco;
        with neither, the room stays at comfort.
        """
        cfg = room.config
        programmes = Programmes(room.programmes)
        if not programmes.empty:
            state = programme_state(dt_util.as_local(now), programmes)
            if state is not None:
                change = dt_util.as_utc(state.next_change) if state.next_change else None
                return state.target, Mode.SCHEDULED, change, state.next_target

        comfort = (room.comfort_temp, Mode.COMFORT, None, None)
        entity_id = cfg.get(CONF_SCHEDULE)
        if not entity_id:
            return comfort
        helper = self.hass.states.get(entity_id)
        if helper is None or helper.state == STATE_ON:
            return comfort
        next_event = helper.attributes.get("next_event")
        if isinstance(next_event, str):
            next_event = dt_util.parse_datetime(next_event)
        if isinstance(next_event, datetime):
            return room.eco_temp, Mode.ECO, dt_util.as_utc(next_event), room.comfort_temp
        return room.eco_temp, Mode.ECO, None, None


def _to_float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
