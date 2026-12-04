"""Tests for setup, entities and actions of the Snapmaker 2.0 integration."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snapmaker.api import (
    SnapmakerAuthError,
    SnapmakerCommandError,
    SnapmakerConnectionError,
)
from custom_components.snapmaker.const import DOMAIN

from .conftest import load_fixture


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_setup_and_states(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Entities are created from the real status of a printing A350."""
    await _setup(hass, mock_config_entry)
    assert mock_config_entry.state is ConfigEntryState.LOADED

    status = hass.states.get("sensor.snapmaker_2_0_a350_status")
    assert status.state == "running"
    assert status.attributes["enclosure"] is True
    assert status.attributes["rotary_module"] is False

    assert hass.states.get("sensor.snapmaker_2_0_a350_progress").state == "32.4"
    assert hass.states.get("sensor.snapmaker_2_0_a350_nozzle_temperature").state == "235.0"
    assert hass.states.get("sensor.snapmaker_2_0_a350_bed_temperature").state == "70.0"
    assert hass.states.get("sensor.snapmaker_2_0_a350_file_name").state == "Test part.gcode"
    assert hass.states.get("sensor.snapmaker_2_0_a350_elapsed_time").state == "6995"
    assert hass.states.get("sensor.snapmaker_2_0_a350_remaining_time").state == "10340"
    assert hass.states.get("sensor.snapmaker_2_0_a350_estimated_end").state not in (
        "unknown",
        "unavailable",
    )
    assert hass.states.get("sensor.snapmaker_2_0_a350_work_speed").state == "30.0"
    assert hass.states.get("sensor.snapmaker_2_0_a350_position_z").state == "12.4"
    assert hass.states.get("sensor.snapmaker_2_0_a350_toolhead").state == "extruder"
    assert hass.states.get("binary_sensor.snapmaker_2_0_a350_filament_runout").state == "off"
    assert hass.states.get("binary_sensor.snapmaker_2_0_a350_enclosure_door").state == "off"
    assert hass.states.get("number.snapmaker_2_0_a350_nozzle_target_temperature").state == "235.0"
    assert hass.states.get("number.snapmaker_2_0_a350_work_speed_factor").state == "100.0"
    light = hass.states.get("light.snapmaker_2_0_a350_enclosure_light")
    assert light.state == "on"
    assert light.attributes["brightness"] == 255
    fan = hass.states.get("fan.snapmaker_2_0_a350_enclosure_fan")
    assert fan.state == "on"
    assert fan.attributes["percentage"] == 100
    assert hass.states.get("switch.snapmaker_2_0_a350_door_detection").state == "off"

    # Dual extruder entities are not created for a single extruder.
    entity_registry = er.async_get(hass)
    assert not entity_registry.async_get("sensor.snapmaker_2_0_a350_nozzle_1_temperature")

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_not_ready(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """An unreachable printer retries the setup."""
    mock_client.async_connect.side_effect = SnapmakerConnectionError("off")
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_auth_failed(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A refused token starts a reauthentication."""
    mock_client.async_connect.side_effect = SnapmakerAuthError("refused")
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]


async def test_pause_only_while_running(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Pause works while running, resume is refused while running."""
    await _setup(hass, mock_config_entry)

    await hass.services.async_call(
        "button",
        "press",
        {ATTR_ENTITY_ID: "button.snapmaker_2_0_a350_pause_job"},
        blocking=True,
    )
    mock_client.async_pause_print.assert_awaited_once()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button",
            "press",
            {ATTR_ENTITY_ID: "button.snapmaker_2_0_a350_resume_job"},
            blocking=True,
        )
    mock_client.async_resume_print.assert_not_awaited()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "button",
            "press",
            {ATTR_ENTITY_ID: "button.snapmaker_2_0_a350_unload_filament"},
            blocking=True,
        )
    mock_client.async_unload_filament.assert_not_awaited()


async def test_command_refused(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A refused command raises an error for the user."""
    await _setup(hass, mock_config_entry)
    mock_client.async_stop_print.side_effect = SnapmakerCommandError("busy")
    with pytest.raises(HomeAssistantError, match="busy"):
        await hass.services.async_call(
            "button",
            "press",
            {ATTR_ENTITY_ID: "button.snapmaker_2_0_a350_stop_job"},
            blocking=True,
        )


async def test_controls(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Light, fan, switch and numbers send the right values."""
    await _setup(hass, mock_config_entry)

    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: "light.snapmaker_2_0_a350_enclosure_light", "brightness": 128},
        blocking=True,
    )
    mock_client.async_set_enclosure.assert_awaited_with(led=50)
    await hass.services.async_call(
        "light",
        "turn_off",
        {ATTR_ENTITY_ID: "light.snapmaker_2_0_a350_enclosure_light"},
        blocking=True,
    )
    mock_client.async_set_enclosure.assert_awaited_with(led=0)

    await hass.services.async_call(
        "fan",
        "set_percentage",
        {ATTR_ENTITY_ID: "fan.snapmaker_2_0_a350_enclosure_fan", "percentage": 40},
        blocking=True,
    )
    mock_client.async_set_enclosure.assert_awaited_with(fan=40)

    await hass.services.async_call(
        "switch",
        "turn_on",
        {ATTR_ENTITY_ID: "switch.snapmaker_2_0_a350_door_detection"},
        blocking=True,
    )
    mock_client.async_set_enclosure.assert_awaited_with(isDoorEnabled=True)

    await hass.services.async_call(
        "number",
        "set_value",
        {
            ATTR_ENTITY_ID: "number.snapmaker_2_0_a350_bed_target_temperature",
            "value": 60,
        },
        blocking=True,
    )
    mock_client.async_set_bed_temperature.assert_awaited_with(60.0)

    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: "number.snapmaker_2_0_a350_work_speed_factor", "value": 120},
        blocking=True,
    )
    mock_client.async_set_work_speed.assert_awaited_with(120.0)
    assert hass.states.get("number.snapmaker_2_0_a350_work_speed_factor").state == "120.0"


async def test_send_gcode(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """The send_gcode action returns the answer of the printer."""
    await _setup(hass, mock_config_entry)
    mock_client.async_execute_gcode = AsyncMock(return_value="ok")
    response = await hass.services.async_call(
        DOMAIN,
        "send_gcode",
        {"config_entry_id": mock_config_entry.entry_id, "gcode": "M105"},
        blocking=True,
        return_response=True,
    )
    assert response == {"result": "ok"}
    mock_client.async_execute_gcode.assert_awaited_once_with("M105")

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "send_gcode",
            {"config_entry_id": "nope", "gcode": "M105"},
            blocking=True,
        )


async def test_idle_printer(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Job values are empty when the printer is idle."""
    status = load_fixture("status.json")
    status.update(status="IDLE", printStatus="Idle")
    mock_client.async_get_status.return_value = status
    await _setup(hass, mock_config_entry)
    assert hass.states.get("sensor.snapmaker_2_0_a350_status").state == "idle"
    assert hass.states.get("sensor.snapmaker_2_0_a350_file_name").state == "unknown"
    assert hass.states.get("sensor.snapmaker_2_0_a350_remaining_time").state == "unknown"
    assert hass.states.get("sensor.snapmaker_2_0_a350_estimated_end").state == "unknown"


async def test_optimistic_state_over_stale_read(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A command's value is shown at once, even if the printer still reports the old one."""
    # Like the real printer, every read returns new data.
    mock_client.async_get_status.side_effect = lambda: load_fixture("status.json")
    mock_client.async_get_enclosure.side_effect = lambda: load_fixture("enclosure.json")
    await _setup(hass, mock_config_entry)
    light = "light.snapmaker_2_0_a350_enclosure_light"
    coordinator = mock_config_entry.runtime_data

    # The printer keeps reporting led=100 right after the command.
    await hass.services.async_call("light", "turn_off", {ATTR_ENTITY_ID: light}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(light).state == "off"
    await coordinator.async_refresh()
    assert hass.states.get(light).state == "off"

    # Once the printer agrees, its value is used again.
    mock_client.async_get_enclosure.side_effect = lambda: {
        **load_fixture("enclosure.json"),
        "led": 0,
    }
    await coordinator.async_refresh()
    assert hass.states.get(light).state == "off"
    assert not coordinator._optimistic

    # The same for target temperatures in the status.
    number = "number.snapmaker_2_0_a350_bed_target_temperature"
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: number, "value": 60}, blocking=True
    )
    await coordinator.async_refresh()
    assert hass.states.get(number).state == "60.0"


async def test_optimistic_state_expires(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """When the printer never takes the value, the printer wins after a while."""
    # Like the real printer, every read returns new data.
    mock_client.async_get_status.side_effect = lambda: load_fixture("status.json")
    mock_client.async_get_enclosure.side_effect = lambda: load_fixture("enclosure.json")
    await _setup(hass, mock_config_entry)
    light = "light.snapmaker_2_0_a350_enclosure_light"
    coordinator = mock_config_entry.runtime_data
    await hass.services.async_call("light", "turn_off", {ATTR_ENTITY_ID: light}, blocking=True)
    with patch(
        "custom_components.snapmaker.coordinator.time.monotonic",
        return_value=time.monotonic() + 60,
    ):
        await coordinator.async_refresh()
    assert hass.states.get(light).state == "on"
