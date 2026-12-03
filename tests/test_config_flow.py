"""Tests for the config flow of the Snapmaker 2.0 integration."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snapmaker.api import (
    DiscoveredPrinter,
    SnapmakerAuthError,
    SnapmakerConnectionError,
)
from custom_components.snapmaker.const import CONF_KEEP_ALIVE, DOMAIN


async def _wait_progress(hass: HomeAssistant, flow_id: str) -> dict:
    """Let the approval task run and continue the flow."""
    await hass.async_block_till_done()
    return await hass.config_entries.flow.async_configure(flow_id)


async def test_user_flow(
    hass: HomeAssistant, mock_client: MagicMock, mock_discover: AsyncMock
) -> None:
    """The user enters host and port, accepts on the printer, entry is created."""
    mock_discover.return_value = [
        DiscoveredPrinter(host="192.0.2.10", name="Snapmaker2", model="A350")
    ]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    # The discovered printer is suggested.
    schema_keys = {str(key): key for key in result["data_schema"].schema}
    assert schema_keys[CONF_HOST].default() == "192.0.2.10"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.10", CONF_PORT: 8080}
    )
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert result["progress_action"] == "wait_for_authorization"

    result = await _wait_progress(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Snapmaker 2.0 A350"
    assert result["data"] == {
        CONF_HOST: "192.0.2.10",
        CONF_PORT: 8080,
        CONF_TOKEN: "abc-token",
    }
    assert result["options"] == {CONF_SCAN_INTERVAL: 10, CONF_KEEP_ALIVE: True}


async def test_user_flow_cannot_connect(
    hass: HomeAssistant, mock_client: MagicMock, mock_discover: AsyncMock
) -> None:
    """An unreachable printer shows an error and the user can retry."""
    mock_client.async_request_token.side_effect = SnapmakerConnectionError("off")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.10", CONF_PORT: 8080}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_refused(
    hass: HomeAssistant, mock_client: MagicMock, mock_discover: AsyncMock
) -> None:
    """A refused approval can be retried with a new token."""
    mock_client.async_is_authorized.side_effect = SnapmakerAuthError("no")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.10", CONF_PORT: 8080}
    )
    result = await _wait_progress(hass, result["flow_id"])
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "authorize_failed"
    assert result["errors"] == {"base": "authorization_refused"}

    mock_client.async_is_authorized.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    assert mock_client.async_request_token.await_count == 2
    result = await _wait_progress(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_already_configured(
    hass: HomeAssistant,
    mock_client: MagicMock,
    mock_discover: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """The same printer cannot be added twice."""
    mock_config_entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.10", CONF_PORT: 8080}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Reauthentication stores the new token."""
    mock_config_entry.add_to_hass(hass)
    mock_client.token = "new-token"
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.SHOW_PROGRESS
    result = await _wait_progress(hass, result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_TOKEN] == "new-token"


async def test_reconfigure_flow(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """A new address with a token that still works needs no approval."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_HOST: "192.0.2.20", CONF_PORT: 8080}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data[CONF_HOST] == "192.0.2.20"
    mock_client.async_request_token.assert_not_awaited()


async def test_options_flow(
    hass: HomeAssistant, mock_client: MagicMock, mock_config_entry: MockConfigEntry
) -> None:
    """Interval and keep-alive can be changed."""
    mock_config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 5, CONF_KEEP_ALIVE: True}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert mock_config_entry.options == {CONF_SCAN_INTERVAL: 5, CONF_KEEP_ALIVE: True}
    coordinator = mock_config_entry.runtime_data
    assert coordinator.update_interval.total_seconds() == 5
    assert coordinator.keep_alive is True
