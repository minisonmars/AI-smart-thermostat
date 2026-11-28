"""Shared entity helpers."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AiThermostatCoordinator, RoomState


class HouseEntity(CoordinatorEntity[AiThermostatCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AiThermostatCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="AI Smart Thermostat",
            manufacturer="ai-smart-thermostat",
        )


class RoomEntity(CoordinatorEntity[AiThermostatCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AiThermostatCoordinator, sub_id: str, key: str) -> None:
        super().__init__(coordinator)
        self._sub_id = sub_id
        room = coordinator.house.rooms[sub_id]
        self._attr_unique_id = f"{sub_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, sub_id)},
            name=f"{room.name} heating",
            manufacturer="ai-smart-thermostat",
            via_device=(DOMAIN, coordinator.config_entry.entry_id),
        )

    @property
    def room(self) -> RoomState:
        return self.coordinator.house.rooms[self._sub_id]
