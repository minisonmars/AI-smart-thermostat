"""Sensors that show what the controller has learned and decided."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AiThermostatConfigEntry
from .const import DESIGN_OUTDOOR_TEMP
from .controller import Mode
from .coordinator import HouseData, RoomState
from .entity import HouseEntity, RoomEntity


@dataclass(frozen=True, kw_only=True)
class RoomSensorDescription(SensorEntityDescription):
    value: Callable[[RoomState], Any]
    exists: Callable[[RoomState], bool] = lambda r: True


@dataclass(frozen=True, kw_only=True)
class HouseSensorDescription(SensorEntityDescription):
    value: Callable[[HouseData], Any]


ROOM_SENSORS = (
    RoomSensorDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda r: r.temperature,
        # Only worth a sensor of its own when it combines several.
        exists=lambda r: len(r.temperature_sensors) > 1,
    ),
    RoomSensorDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value=lambda r: r.humidity,
        exists=lambda r: len(r.humidity_sensors) > 1,
    ),
    RoomSensorDescription(
        key="dew_point",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value=lambda r: r.dew_point,
        exists=lambda r: bool(r.humidity_sensors),
    ),
    RoomSensorDescription(
        key="target",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda r: r.decision.target if r.decision else None,
    ),
    RoomSensorDescription(
        key="mode",
        device_class=SensorDeviceClass.ENUM,
        options=[m.value for m in Mode],
        value=lambda r: r.decision.mode.value if r.decision else None,
    ),
    RoomSensorDescription(
        key="heat_demand",
        device_class=SensorDeviceClass.ENUM,
        options=["on", "off"],
        value=lambda r: ("on" if r.decision.demand else "off") if r.decision else None,
    ),
    RoomSensorDescription(
        key="preheat_time",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda r: r.decision.preheat_minutes if r.decision else None,
    ),
    RoomSensorDescription(
        key="heat_up_rate",
        native_unit_of_measurement="°C/h",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda r: r.model.k_heat * r.typical_input,
    ),
    RoomSensorDescription(
        key="heat_loss",
        native_unit_of_measurement="%/h",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda r: r.model.k_loss * 100,
    ),
    RoomSensorDescription(
        key="heat_loss_w_per_k",
        native_unit_of_measurement="W/K",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda r: r.model.heat_loss_w_per_k(r.radiator_watts) if r.radiator_watts else None,
    ),
    RoomSensorDescription(
        key="design_heat_load",
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda r: (
            r.model.heat_loss_w_per_k(r.radiator_watts) * (r.warmest_target - DESIGN_OUTDOOR_TEMP)
            if r.radiator_watts
            else None
        ),
    ),
    RoomSensorDescription(
        key="model_confidence",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda r: r.model.confidence * 100,
    ),
)

HOUSE_SENSORS = (
    HouseSensorDescription(
        key="nest_setpoint",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value=lambda h: h.nest_setpoint,
    ),
    HouseSensorDescription(
        key="away_recovery",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda h: h.away_minutes,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AiThermostatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(HouseSensor(coordinator, d) for d in HOUSE_SENSORS)
    for sub_id, room in coordinator.house.rooms.items():
        async_add_entities(
            [RoomSensor(coordinator, sub_id, d) for d in ROOM_SENSORS if d.exists(room)],
            config_subentry_id=sub_id,
        )


class HouseSensor(HouseEntity, SensorEntity):
    entity_description: HouseSensorDescription

    def __init__(self, coordinator, description: HouseSensorDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.house)


class RoomSensor(RoomEntity, SensorEntity):
    entity_description: RoomSensorDescription

    def __init__(self, coordinator, sub_id: str, description: RoomSensorDescription) -> None:
        super().__init__(coordinator, sub_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.room)
