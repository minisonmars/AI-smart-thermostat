"""AI Smart Thermostat: learning heating control for Home Assistant."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .const import DOMAIN
from .coordinator import AiThermostatCoordinator

PLATFORMS = [Platform.NUMBER, Platform.SENSOR, Platform.SWITCH]

type AiThermostatConfigEntry = ConfigEntry[AiThermostatCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: AiThermostatConfigEntry) -> bool:
    coordinator = AiThermostatCoordinator(hass, entry)
    await coordinator.async_load()
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    # The house device must exist before room devices point at it.
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name="AI Smart Thermostat",
        manufacturer="ai-smart-thermostat",
    )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Rooms added, changed or removed, or options changed: start again.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: AiThermostatConfigEntry) -> bool:
    await entry.runtime_data.async_save_now()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: AiThermostatConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
