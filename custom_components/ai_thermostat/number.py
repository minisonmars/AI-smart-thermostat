"""Per-room comfort and eco temperatures, adjustable from the dashboard."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AiThermostatConfigEntry
from .entity import RoomEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AiThermostatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    for sub_id in coordinator.house.rooms:
        async_add_entities(
            [
                RoomTemperatureNumber(coordinator, sub_id, "comfort_temp", 12, 26),
                RoomTemperatureNumber(coordinator, sub_id, "eco_temp", 7, 20),
            ],
            config_subentry_id=sub_id,
        )


class RoomTemperatureNumber(RoomEntity, NumberEntity):
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, sub_id: str, key: str, low: float, high: float) -> None:
        super().__init__(coordinator, sub_id, key)
        self._key = key
        self._attr_native_min_value = low
        self._attr_native_max_value = high

    @property
    def native_value(self) -> float:
        return getattr(self.room, self._key)

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_room_value(self._sub_id, self._key, float(value))
