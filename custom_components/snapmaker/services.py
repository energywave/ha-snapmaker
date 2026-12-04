"""Actions of the Snapmaker 2.0 integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .api import SnapmakerError
from .const import DOMAIN
from .coordinator import SnapmakerConfigEntry

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_GCODE = "gcode"

SERVICE_SEND_GCODE = "send_gcode"

SEND_GCODE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_GCODE): cv.string,
    }
)


def _get_entry(hass: HomeAssistant, entry_id: str) -> SnapmakerConfigEntry:
    """Return the loaded config entry of a printer."""
    entry: SnapmakerConfigEntry | None = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_found",
            translation_placeholders={"entry_id": entry_id},
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"title": entry.title},
        )
    if not entry.runtime_data.connection_enabled:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="connection_off",
            translation_placeholders={"title": entry.title},
        )
    return entry


async def _async_send_gcode(call: ServiceCall) -> ServiceResponse:
    """Send G-code to the printer."""
    entry = _get_entry(call.hass, call.data[ATTR_CONFIG_ENTRY_ID])
    try:
        result = await entry.runtime_data.client.async_execute_gcode(call.data[ATTR_GCODE])
    except SnapmakerError as err:
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="command_failed",
            translation_placeholders={"error": str(err)},
        ) from err
    return {"result": result}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_GCODE,
        _async_send_gcode,
        schema=SEND_GCODE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
