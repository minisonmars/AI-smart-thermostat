"""Switches: master control on/off, and per-room heating on/off."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AiThermostatConfigEntry
from .entity import HouseEntity, RoomEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AiThermostatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities([ControlSwitch(coordinator, "control")])
    for sub_id in coordinator.house.rooms:
        async_add_entities(
            [RoomEnabledSwitch(coordinator, sub_id, "room_enabled")],
            config_subentry_id=sub_id,
        )


class ControlSwitch(HouseEntity, SwitchEntity):
    """Off = observe only (learn and show decisions, change nothing)."""

    _attr_icon = "mdi:brain"

    @property
    def is_on(self) -> bool:
        return self.coordinator.house.control_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_control(False)


class RoomEnabledSwitch(RoomEntity, SwitchEntity):
    """Off = hold the room at frost protection."""

    _attr_icon = "mdi:radiator"

    @property
    def is_on(self) -> bool:
        return self.room.enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_room_value(self._sub_id, "enabled", True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_set_room_value(self._sub_id, "enabled", False)
