"""Tests for the HTTP client, against recorded printer answers."""

from __future__ import annotations

import time

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.snapmaker.api import (
    SnapmakerAuthError,
    SnapmakerAuthPendingError,
    SnapmakerClient,
    SnapmakerCommandError,
    SnapmakerDisconnectedError,
)

from .conftest import load_fixture

BASE = "http://192.0.2.10:8080/api/v1"


def _client(hass: HomeAssistant, token: str | None = "abc-token") -> SnapmakerClient:
    return SnapmakerClient(async_get_clientsession(hass), "192.0.2.10", 8080, token)


async def test_request_token(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A new token comes with model and toolhead."""
    aioclient_mock.post(f"{BASE}/connect", json=load_fixture("connect.json"))
    client = _client(hass, None)
    info = await client.async_request_token()
    assert info.token == "abc-token"
    assert info.series == "Snapmaker 2.0 A350"
    assert info.has_enclosure
    assert client.token == "abc-token"


async def test_status_reconnects_after_401(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """An expired session is opened again with the same token."""
    calls = iter([(401, "Machine is not connected yet."), (200, load_fixture("status.json"))])

    async def status_handler(method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        code, body = next(calls)
        if isinstance(body, dict):
            return AiohttpClientMockResponse(method, url, json=body, status=code)
        return AiohttpClientMockResponse(method, url, text=body, status=code)

    aioclient_mock.get(f"{BASE}/status", side_effect=status_handler)
    aioclient_mock.post(f"{BASE}/connect", json=load_fixture("connect.json"))
    status = await _client(hass).async_get_status()
    assert status["status"] == "RUNNING"
    assert aioclient_mock.call_count == 3


async def test_connect_new_token_is_auth_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """When the printer hands out another token, the old one is refused."""
    aioclient_mock.post(f"{BASE}/connect", json={**load_fixture("connect.json"), "token": "x"})
    with pytest.raises(SnapmakerAuthError):
        await _client(hass).async_connect()


async def test_status_pending(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """204 means the touchscreen approval is pending."""
    aioclient_mock.get(f"{BASE}/status", status=204)
    client = _client(hass)
    assert await client.async_is_authorized() is False
    with pytest.raises(SnapmakerAuthPendingError):
        await client.async_get_status()


async def test_command(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Commands send the token and form fields."""
    aioclient_mock.post(f"{BASE}/enclosure", text="")
    await _client(hass).async_set_enclosure(led=50, isDoorEnabled=False)
    _, _, data, _ = aioclient_mock.mock_calls[0]
    assert data == {"token": "abc-token", "led": "50", "isDoorEnabled": "false"}


async def test_extruder_temperature(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A nozzle of the dual extruder is set with M104 and its extruder index."""
    aioclient_mock.post(f"{BASE}/execute_code", text="ok")
    await _client(hass).async_set_extruder_temperature(1, 210.0)
    _, _, data, _ = aioclient_mock.mock_calls[0]
    assert data == {"token": "abc-token", "code": "M104 T1 S210"}


async def test_command_refused(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """A refused command raises with the text of the printer."""
    aioclient_mock.post(f"{BASE}/pause_print", status=409, text="Wrong state.")
    with pytest.raises(SnapmakerCommandError, match="Wrong state"):
        await _client(hass).async_pause_print()


async def test_manual_disconnect_detected(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A session lost right after a good answer was closed on the touchscreen."""
    aioclient_mock.get(f"{BASE}/status", status=401, text="Machine is not connected yet.")
    aioclient_mock.post(f"{BASE}/connect", json=load_fixture("connect.json"))
    client = _client(hass)
    client.detect_manual_disconnect = True
    client.last_ok = time.monotonic()
    with pytest.raises(SnapmakerDisconnectedError):
        await client.async_get_status()
    # No attempt to connect again.
    assert [call[1].path for call in aioclient_mock.mock_calls] == ["/api/v1/status"]


async def test_timeout_reconnects_even_with_detection(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A session lost after a long silence timed out: connect again."""
    aioclient_mock.get(f"{BASE}/status", status=401, text="Machine is not connected yet.")
    aioclient_mock.post(f"{BASE}/connect", json=load_fixture("connect.json"))
    client = _client(hass)
    client.detect_manual_disconnect = True
    client.last_ok = time.monotonic() - 10
    with pytest.raises(SnapmakerAuthError):
        # The mock keeps answering 401, so the second try gives up.
        await client.async_get_status()
    assert "/api/v1/connect" in [call[1].path for call in aioclient_mock.mock_calls]


async def test_disconnect(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Disconnect sends the token."""
    aioclient_mock.post(f"{BASE}/disconnect", text="")
    client = _client(hass)
    client.last_ok = 1.0
    await client.async_disconnect()
    _, url, data, _ = aioclient_mock.mock_calls[0]
    assert url.path == "/api/v1/disconnect"
    assert data == {"token": "abc-token"}
    assert client.last_ok == 0.0
