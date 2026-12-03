"""Diagnostics of the Snapmaker 2.0 integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST, CONF_TOKEN
from homeassistant.core import HomeAssistant

from .coordinator import SnapmakerConfigEntry

TO_REDACT = {CONF_HOST, CONF_TOKEN, "token", "fileName"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SnapmakerConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "connect_info": async_redact_data(asdict(coordinator.connect_info), TO_REDACT),
        "status": async_redact_data(coordinator.data.status, TO_REDACT),
        "enclosure": coordinator.data.enclosure,
    }
