"""Tests for the connection switch and the Disconnect button of the touchscreen."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snapmaker.api import (
    SnapmakerConnectionError,
    SnapmakerDisconnectedError,
)
from custom_components.snapmaker.const import CONF_CONNECTION, DOMAIN

from .conftest import load_fixture

SWITCH = "switch.snapmaker_2_0_a350_connection"
STATUS = "sensor.snapmaker_2_0_a350_status"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _store_snapshot(hass_storage: dict[str, Any], entry: MockConfigEntry) -> None:
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {
            "connect_info": {
                "token": "abc-token",
                "series": "Snapmaker 2.0 A350",
                "head_type": 1,
                "has_enclosure": True,
                "readonly": False,
            },
            "status": load_fixture("status.json"),
            "enclosure": load_fixture("enclosure.json"),
        },
    }


async def _switch(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call("switch", service, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    await hass.async_block_till_done()


async def test_switch_off_and_on(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Turning the switch off disconnects and stops polling; on connects again."""
    await _setup(hass, mock_config_entry)
    assert hass.states.get(SWITCH).state == STATE_ON

    await _switch(hass, "turn_off")
    mock_client.async_disconnect.assert_awaited_once()
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE
    assert mock_config_entry.options[CONF_CONNECTION] is False
    coordinator = mock_config_entry.runtime_data
    assert coordinator.update_interval is None
    # Changing the option does not reload the entry.
    assert mock_config_entry.state is ConfigEntryState.LOADED

    calls = mock_client.async_get_status.await_count
    await _switch(hass, "turn_on")
    assert mock_client.async_get_status.await_count == calls + 1
    assert hass.states.get(SWITCH).state == STATE_ON
    assert hass.states.get(STATUS).state == "running"
    assert mock_config_entry.options[CONF_CONNECTION] is True
    assert coordinator.update_interval is not None


async def test_touchscreen_disconnect(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Disconnect on the touchscreen turns the switch off instead of reconnecting."""
    await _setup(hass, mock_config_entry)
    mock_client.async_get_status.side_effect = SnapmakerDisconnectedError("touch")
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE
    assert mock_config_entry.options[CONF_CONNECTION] is False
    # It was the printer that closed the session; nothing to send.
    mock_client.async_disconnect.assert_not_awaited()


async def test_setup_while_disconnected(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """With the connection off, setup uses the snapshot and leaves the printer alone."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, options={**mock_config_entry.options, CONF_CONNECTION: False}
    )
    _store_snapshot(hass_storage, mock_config_entry)
    await _setup(hass, mock_config_entry)
    mock_client.async_connect.assert_not_awaited()
    mock_client.async_get_status.assert_not_awaited()
    assert hass.states.get(SWITCH).state == STATE_OFF
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE
    # Entities known from the snapshot exist.
    assert hass.states.get("light.snapmaker_2_0_a350_enclosure_light") is not None

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "send_gcode",
            {"config_entry_id": mock_config_entry.entry_id, "gcode": "M105"},
            blocking=True,
        )


async def test_setup_while_printer_off(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_config_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
) -> None:
    """A switched-off printer loads from the snapshot and connects once it answers."""
    _store_snapshot(hass_storage, mock_config_entry)
    connect_info = mock_client.async_connect.return_value
    mock_client.async_connect.side_effect = SnapmakerConnectionError("off")
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(SWITCH).state == STATE_ON
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE
    assert hass.states.get("light.snapmaker_2_0_a350_enclosure_light").state == STATE_UNAVAILABLE
    mock_client.async_get_status.assert_not_awaited()
    coordinator = mock_config_entry.runtime_data
    assert coordinator.update_interval is not None

    # Still off: the poll fails quietly and the entities stay unavailable.
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(STATUS).state == STATE_UNAVAILABLE

    # Switched on: the next poll opens the session and reads the status.
    mock_client.async_connect.side_effect = None
    mock_client.async_connect.return_value = connect_info
    calls = mock_client.async_connect.await_count
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert mock_client.async_connect.await_count == calls + 1
    assert hass.states.get(STATUS).state == "running"

    # Later polls do not open the session again.
    await coordinator.async_refresh()
    assert mock_client.async_connect.await_count == calls + 1


async def test_setup_while_disconnected_without_snapshot(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Without a snapshot the printer is read once, then let go."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry, options={**mock_config_entry.options, CONF_CONNECTION: False}
    )
    await _setup(hass, mock_config_entry)
    mock_client.async_get_status.assert_awaited_once()
    mock_client.async_disconnect.assert_awaited_once()
    assert hass.states.get(SWITCH).state == STATE_OFF


async def test_unload_frees_touchscreen(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Unloading the integration disconnects from the printer."""
    await _setup(hass, mock_config_entry)
    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    mock_client.async_disconnect.assert_awaited_once()


async def test_options_keep_connection_state(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Saving the options does not forget that the connection is off."""
    await _setup(hass, mock_config_entry)
    await _switch(hass, "turn_off")
    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {"scan_interval": 15, "keep_alive": True}
    )
    await hass.async_block_till_done()
    assert mock_config_entry.options[CONF_CONNECTION] is False
    assert hass.states.get(SWITCH).state == STATE_OFF
