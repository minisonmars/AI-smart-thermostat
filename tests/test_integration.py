"""End to end: set up in Home Assistant, add a room, run the loop."""

from datetime import timedelta

from homeassistant import config_entries
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.ai_thermostat.const import DOMAIN

HOUSE = {
    "nest_entity": "climate.nest",
    "outdoor_sensor": "sensor.outdoor",
    "idle_setpoint": 15.0,
    "call_offset": 1.0,
    "max_setpoint": 24.0,
    "min_nest_interval": 5,
}

ROOM = {
    "name": "Bedroom",
    "temperature_sensor": "sensor.bedroom_temp",
    "trvs": ["climate.bedroom_trv"],
    "trv_external_temperature": ["number.bedroom_trv_external"],
    "comfort_temp": 20.0,
    "eco_temp": 16.0,
    "windows": 1,
    "external_doors": 0,
    "nest_in_this_room": False,
}

# What the room form sends: the sensor picker always gives a list.
ROOM_FORM = {**ROOM, "temperature_sensor": ["sensor.bedroom_temp"]}


def set_states(hass: HomeAssistant, bedroom: float = 17.0) -> None:
    hass.states.async_set(
        "climate.nest",
        "heat",
        {"current_temperature": 21.0, "temperature": 19.0, "hvac_action": "idle"},
    )
    hass.states.async_set("sensor.outdoor", "6.0")
    hass.states.async_set("sensor.bedroom_temp", str(bedroom))
    hass.states.async_set(
        "climate.bedroom_trv", "heat", {"temperature": 18.0, "hvac_action": "idle"}
    )
    hass.states.async_set("number.bedroom_trv_external", "0")


async def test_config_flow_creates_entry_and_room(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], HOUSE)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "room"), context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], ROOM_FORM)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert len(entry.subentries) == 1


async def test_observe_only_then_control(hass: HomeAssistant) -> None:
    set_states(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(data=ROOM, subentry_type="room", title="Bedroom", unique_id=None)
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Starts in observe-only mode: decides but changes nothing.
    assert hass.states.get("switch.ai_smart_thermostat_ai_control").state == "off"
    assert hass.states.get("sensor.bedroom_heating_mode").state == "comfort"
    assert hass.states.get("sensor.bedroom_heating_heat_demand").state == "on"
    # The planned Nest setpoint is shown even in observe-only mode.
    assert float(hass.states.get("sensor.ai_smart_thermostat_thermostat_setpoint").state) == 22.0
    # Replace the real services (loaded as dependencies) with recorders.
    climate_calls = async_mock_service(hass, "climate", "set_temperature")
    number_calls = async_mock_service(hass, "number", "set_value")
    await entry.runtime_data.async_refresh()
    assert climate_calls == [] and number_calls == []

    await hass.services.async_call(
        "switch",
        "turn_on",
        {"entity_id": "switch.ai_smart_thermostat_ai_control"},
        blocking=True,
    )
    await hass.async_block_till_done()

    targets = {_one(c.data["entity_id"]): c.data["temperature"] for c in climate_calls}
    assert targets["climate.bedroom_trv"] == 20.0
    # Bedroom needs heat, so the Nest is pushed above its own reading.
    assert targets["climate.nest"] == 22.0
    assert number_calls[0].data["value"] == 17.0


async def test_comfort_number_changes_target(hass: HomeAssistant) -> None:
    set_states(hass, bedroom=19.0)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(data=ROOM, subentry_type="room", title="Bedroom", unique_id=None)
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    await hass.services.async_call(
        "number",
        "set_value",
        {"entity_id": "number.bedroom_heating_comfort_temperature", "value": 21.5},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.bedroom_heating_target_temperature").state) == 21.5


def _one(entity_id):
    return entity_id[0] if isinstance(entity_id, list) else entity_id


async def test_sudden_drop_holds_window_open(hass: HomeAssistant, freezer) -> None:

    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    set_states(hass, bedroom=19.5)
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(data=ROOM, subentry_type="room", title="Bedroom", unique_id=None)
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.bedroom_heating_mode").state == "comfort"

    hass.states.async_set("sensor.bedroom_temp", "19.0")  # -6 degC/h
    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.bedroom_heating_mode").state == "window_open"

    # Still held open on the next run even though the drop has stopped.
    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.bedroom_heating_mode").state == "window_open"


async def test_day_programmes(hass: HomeAssistant, freezer) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-12-01 12:00:00+00:00")  # Tuesday midday
    set_states(hass, bedroom=19.0)
    room = {
        **ROOM,
        "program_mon": "06:00 22.5, 08:00 16, 17:00 22.5, 21:30 20.5",
        "program_wed": "07:00 21, 22:00 18",
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(data=room, subentry_type="room", title="Bedroom", unique_id=None)
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    # Tuesday is blank, so it copies Monday.
    assert hass.states.get("sensor.bedroom_heating_mode").state == "scheduled"
    assert float(hass.states.get("sensor.bedroom_heating_target_temperature").state) == 16.0

    freezer.move_to("2026-12-02 12:00:00+00:00")  # Wednesday has its own
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.bedroom_heating_target_temperature").state) == 21.0


async def test_away_when_everyone_is_out(hass: HomeAssistant, freezer) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    freezer.move_to("2026-12-01 12:00:00+00:00")
    set_states(hass, bedroom=20.0)
    for person, miles in (("ben", "40.0"), ("corrine", "0.0")):
        hass.states.async_set(f"sensor.{person}_distance", miles, {"unit_of_measurement": "mi"})
    house = {
        **HOUSE,
        "occupant_distance_sensors": ["sensor.ben_distance", "sensor.corrine_distance"],
        "travel_speed_mph": 30,
        "travel_margin": 30,
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=house,
        subentries_data=[
            ConfigSubentryData(data=ROOM, subentry_type="room", title="Bedroom", unique_id=None)
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.bedroom_heating_mode").state == "comfort"

    # Corrine leaves too; after 15 minutes the house counts as empty.
    hass.states.async_set("sensor.corrine_distance", "60.0", {"unit_of_measurement": "mi"})
    for _ in range(4):
        freezer.tick(timedelta(minutes=5, seconds=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert hass.states.get("sensor.bedroom_heating_mode").state == "away"
    # 40 miles at 30 mph = 80 minutes, less the 30 minute margin.
    assert float(hass.states.get("sensor.ai_smart_thermostat_away_recovery_time").state) == 50
    assert float(hass.states.get("sensor.bedroom_heating_target_temperature").state) < 20.0

    hass.states.async_set("sensor.ben_distance", "0.0", {"unit_of_measurement": "mi"})
    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.bedroom_heating_mode").state == "comfort"


async def test_room_form_rejects_bad_programme(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=HOUSE)
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "room"), context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**ROOM_FORM, "program_thu": "6 till 8"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"program_thu": "invalid_program"}


HALL_LANDING = {
    **ROOM,
    "name": "Hall and landing",
    "temperature_sensor": ["sensor.hall_temp", "sensor.landing_temp"],
    "temperature_combine": "average",
    "humidity_sensors": ["sensor.hall_humidity", "sensor.landing_humidity"],
    "trvs": [],
    "trv_external_temperature": [],
}


async def test_room_with_two_sensors(hass: HomeAssistant, freezer) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    set_states(hass)
    hass.states.async_set("sensor.hall_temp", "18.0")
    hass.states.async_set("sensor.landing_temp", "19.0")
    hass.states.async_set("sensor.hall_humidity", "60")
    hass.states.async_set("sensor.landing_humidity", "64")
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(
                data=HALL_LANDING, subentry_type="room", title="Hall and landing", unique_id=None
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    prefix = "sensor.hall_and_landing_heating_"
    assert float(hass.states.get(prefix + "room_temperature").state) == 18.5
    assert float(hass.states.get(prefix + "humidity").state) == 62.0
    assert 10.5 < float(hass.states.get(prefix + "dew_point").state) < 11.5

    # The warmer sensor drops out: the reading falls 0.5 degC in 5 minutes,
    # which would look like an open window if it were the room cooling.
    hass.states.async_set("sensor.landing_temp", "unavailable")
    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(hass.states.get(prefix + "room_temperature").state) == 18.0
    assert hass.states.get(prefix + "mode").state == "comfort"


async def test_coldest_sensor(hass: HomeAssistant) -> None:
    set_states(hass)
    hass.states.async_set("sensor.hall_temp", "18.0")
    hass.states.async_set("sensor.landing_temp", "19.0")
    room = {**HALL_LANDING, "temperature_combine": "coldest", "humidity_sensors": []}
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(
                data=room, subentry_type="room", title="Hall and landing", unique_id=None
            )
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert float(hass.states.get("sensor.hall_and_landing_heating_room_temperature").state) == 18.0
    # No humidity sensors, so no humidity or dew point entities.
    assert hass.states.get("sensor.hall_and_landing_heating_dew_point") is None


async def test_room_form_takes_several_sensors(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data=HOUSE)
    entry.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "room"), context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], HALL_LANDING)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    sub = next(iter(entry.subentries.values()))
    assert sub.data["temperature_sensor"] == ["sensor.hall_temp", "sensor.landing_temp"]


async def test_old_room_can_add_a_second_sensor(hass: HomeAssistant) -> None:
    """A room saved with one sensor (a plain id) opens and saves in the new form."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data=HOUSE,
        subentries_data=[
            ConfigSubentryData(data=ROOM, subentry_type="room", title="Bedroom", unique_id=None)
        ],
    )
    entry.add_to_hass(hass)
    sub_id = next(iter(entry.subentries))
    result = await entry.start_subentry_reconfigure_flow(hass, sub_id)
    assert result["type"] is FlowResultType.FORM
    sensors = ["sensor.bedroom_temp", "sensor.bedroom_temp_2"]
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**ROOM, "temperature_sensor": sensors}
    )
    assert result["type"] is FlowResultType.ABORT
    assert entry.subentries[sub_id].data["temperature_sensor"] == sensors
