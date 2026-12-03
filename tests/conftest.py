"""Fixtures for the Snapmaker 2.0 tests."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, CONF_TOKEN
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.snapmaker.api import SnapmakerConnectInfo
from custom_components.snapmaker.const import CONF_KEEP_ALIVE, DOMAIN

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> dict[str, Any]:
    """Load a JSON fixture."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable the custom integration in every test."""


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Return a config entry."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Snapmaker 2.0 A350",
        data={CONF_HOST: "192.0.2.10", CONF_PORT: 8080, CONF_TOKEN: "abc-token"},
        options={CONF_SCAN_INTERVAL: 10, CONF_KEEP_ALIVE: False},
    )


@pytest.fixture
def mock_client() -> Generator[MagicMock]:
    """Mock the client used by coordinator and config flow."""
    connect_info = SnapmakerConnectInfo.from_dict(load_fixture("connect.json"))
    with (
        patch(
            "custom_components.snapmaker.coordinator.SnapmakerClient", autospec=True
        ) as client_class,
        patch("custom_components.snapmaker.config_flow.SnapmakerClient", new=client_class),
    ):
        client = client_class.return_value
        client.token = "abc-token"
        client.last_contact = 0.0
        client.async_connect = AsyncMock(return_value=connect_info)
        client.async_request_token = AsyncMock(return_value=connect_info)
        client.async_is_authorized = AsyncMock(return_value=True)
        client.async_get_status = AsyncMock(return_value=load_fixture("status.json"))
        client.async_get_enclosure = AsyncMock(return_value=load_fixture("enclosure.json"))
        yield client


@pytest.fixture
def mock_discover() -> Generator[AsyncMock]:
    """Mock the UDP discovery."""
    with patch(
        "custom_components.snapmaker.config_flow.async_discover",
        AsyncMock(return_value=[]),
    ) as discover:
        yield discover
