"""The Snapmaker 2.0 integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN
from .coordinator import (
    STORAGE_VERSION,
    SnapmakerConfigEntry,
    SnapmakerCoordinator,
    storage_key,
)
from .services import async_setup_services

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.FAN,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up the actions of the integration."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SnapmakerConfigEntry) -> bool:
    """Set up a Snapmaker 2.0 from a config entry."""
    coordinator = SnapmakerCoordinator(hass, entry)
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryNotReady:
        # A printer that is switched off is normal: start from the snapshot
        # and keep polling. Only without one is there nothing to set up.
        if not coordinator.async_start_offline():
            raise
    entry.runtime_data = coordinator

    if coordinator.keep_alive:
        coordinator.keep_alive_task = entry.async_create_background_task(
            hass,
            coordinator.async_keep_alive_loop(),
            f"{DOMAIN}_keep_alive_{entry.entry_id}",
        )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: SnapmakerConfigEntry) -> bool:
    """Unload a config entry, and free the touchscreen of the printer."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_release()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: SnapmakerConfigEntry) -> None:
    """Remove the snapshot stored for a config entry."""
    await Store(hass, STORAGE_VERSION, storage_key(entry)).async_remove()
