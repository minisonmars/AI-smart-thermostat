"""Config flow: one entry for the house, one subentry per room.

Everything is set up from the Home Assistant UI, so it works from a phone.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    COMBINE_OPTIONS,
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
    DEFAULT_COMBINE,
    DEFAULT_COMFORT,
    DEFAULT_ECO,
    DEFAULT_IDLE_SETPOINT,
    DEFAULT_MAX_SETPOINT,
    DEFAULT_MIN_NEST_INTERVAL,
    DEFAULT_TRAVEL_MARGIN,
    DEFAULT_TRAVEL_SPEED,
    DOMAIN,
    SUBENTRY_ROOM,
)
from .readings import sensor_list
from .timetable import WEEKDAYS, TimetableError, parse_program


def _temp_number(minimum: float, maximum: float, step: float = 0.5) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement="°C",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _whole_number(minimum: int, maximum: int, unit: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=1,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _house_tuning_schema(defaults: dict[str, Any]) -> dict:
    occupants = defaults.get(CONF_OCCUPANT_DISTANCES)
    return {
        vol.Optional(
            CONF_OCCUPANT_DISTANCES,
            description={"suggested_value": occupants} if occupants else None,
        ): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", device_class="distance", multiple=True)
        ),
        vol.Required(
            CONF_TRAVEL_SPEED, default=defaults.get(CONF_TRAVEL_SPEED, DEFAULT_TRAVEL_SPEED)
        ): _whole_number(5, 70, "mph"),
        vol.Required(
            CONF_TRAVEL_MARGIN,
            default=defaults.get(CONF_TRAVEL_MARGIN, DEFAULT_TRAVEL_MARGIN),
        ): _whole_number(0, 120, "min"),
        vol.Required(
            CONF_IDLE_SETPOINT,
            default=defaults.get(CONF_IDLE_SETPOINT, DEFAULT_IDLE_SETPOINT),
        ): _temp_number(10, 20),
        vol.Required(
            CONF_CALL_OFFSET,
            default=defaults.get(CONF_CALL_OFFSET, DEFAULT_CALL_OFFSET),
        ): _temp_number(0.5, 3),
        vol.Required(
            CONF_MAX_SETPOINT,
            default=defaults.get(CONF_MAX_SETPOINT, DEFAULT_MAX_SETPOINT),
        ): _temp_number(18, 28),
        vol.Required(
            CONF_MIN_NEST_INTERVAL,
            default=defaults.get(CONF_MIN_NEST_INTERVAL, DEFAULT_MIN_NEST_INTERVAL),
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=1,
                max=30,
                step=1,
                unit_of_measurement="min",
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
    }


class AiThermostatConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the house: Nest, outdoor temperature and optional eBUS sensors."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        if user_input is not None:
            return self.async_create_entry(title="AI Smart Thermostat", data=user_input)

        schema = vol.Schema(
            {
                vol.Required(CONF_NEST): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="climate")
                ),
                vol.Required(CONF_OUTDOOR): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=["sensor", "weather"])
                ),
                vol.Optional(CONF_FLOW): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
                ),
                vol.Optional(CONF_RETURN): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor", device_class="temperature")
                ),
                **_house_tuning_schema({}),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return AiThermostatOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ROOM: RoomSubentryFlow}


class AiThermostatOptionsFlow(OptionsFlow):
    """Change the house tuning values."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema(_house_tuning_schema(current))
        )


def _room_schema(defaults: dict[str, Any]) -> vol.Schema:
    def opt(key: str) -> vol.Optional:
        if key in defaults and defaults[key] not in (None, [], ""):
            return vol.Optional(key, description={"suggested_value": defaults[key]})
        return vol.Optional(key)

    # Rooms set up before several sensors were allowed stored a single id.
    temp_sensors = sensor_list(defaults.get(CONF_TEMP_SENSOR)) or vol.UNDEFINED

    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, vol.UNDEFINED)): str,
            vol.Required(CONF_TEMP_SENSOR, default=temp_sensors): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="temperature", multiple=True
                )
            ),
            vol.Required(
                CONF_TEMP_COMBINE, default=defaults.get(CONF_TEMP_COMBINE, DEFAULT_COMBINE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=COMBINE_OPTIONS,
                    translation_key=CONF_TEMP_COMBINE,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            opt(CONF_HUMIDITY_SENSORS): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class="humidity", multiple=True
                )
            ),
            opt(CONF_TRVS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="climate", multiple=True)
            ),
            opt(CONF_TRV_EXTERNAL_TEMP): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="number", multiple=True)
            ),
            opt(CONF_OPENINGS): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            **{opt(CONF_PROGRAM_PREFIX + day): selector.TextSelector() for day in WEEKDAYS},
            opt(CONF_SCHEDULE): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="schedule")
            ),
            vol.Required(
                CONF_COMFORT, default=defaults.get(CONF_COMFORT, DEFAULT_COMFORT)
            ): _temp_number(12, 26),
            vol.Required(CONF_ECO, default=defaults.get(CONF_ECO, DEFAULT_ECO)): _temp_number(
                7, 20
            ),
            opt(CONF_AREA_M2): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1,
                    max=100,
                    step=0.5,
                    unit_of_measurement="m²",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            opt(CONF_RADIATOR_W): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=100,
                    max=10000,
                    step=50,
                    unit_of_measurement="W",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(
                CONF_WINDOWS, default=defaults.get(CONF_WINDOWS, 1)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=20, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_EXTERNAL_DOORS, default=defaults.get(CONF_EXTERNAL_DOORS, 0)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=5, step=1, mode=selector.NumberSelectorMode.BOX
                )
            ),
            vol.Required(
                CONF_NEST_ROOM, default=defaults.get(CONF_NEST_ROOM, False)
            ): selector.BooleanSelector(),
        }
    )


def _validate_room(user_input: dict[str, Any], nest_room_taken: bool) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not sensor_list(user_input.get(CONF_TEMP_SENSOR)):
        errors[CONF_TEMP_SENSOR] = "no_temperature_sensor"
    if user_input.get(CONF_NEST_ROOM) and nest_room_taken:
        errors[CONF_NEST_ROOM] = "nest_room_taken"
    for key in (CONF_PROGRAM_PREFIX + day for day in WEEKDAYS):
        try:
            parse_program(user_input.get(key))
        except TimetableError:
            errors[key] = "invalid_program"
    return errors


class RoomSubentryFlow(ConfigSubentryFlow):
    """Add or change a room."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_room(user_input, self._other_nest_room(None))
            if not errors:
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=_room_schema(user_input or {}), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_room(user_input, self._other_nest_room(subentry.subentry_id))
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(),
                    subentry,
                    title=user_input[CONF_NAME],
                    data=user_input,
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_room_schema(user_input or dict(subentry.data)),
            errors=errors,
        )

    def _other_nest_room(self, own_id: str | None) -> bool:
        return any(
            sub.data.get(CONF_NEST_ROOM)
            for sub_id, sub in self._get_entry().subentries.items()
            if sub_id != own_id and sub.subentry_type == SUBENTRY_ROOM
        )
