"""Client for the HTTP API of a Snapmaker 2.0 (the API Luban uses over Wi-Fi).

How a session works, as observed on firmware with API v1:

* ``POST /api/v1/connect`` without a token returns a new token, and the
  touchscreen asks the user to accept the connection. Until then
  ``GET /api/v1/status`` answers ``204 No Content``.
* ``POST /api/v1/connect`` with a token the user accepted before opens a
  session again, without asking.
* The printer closes a session after about five seconds without requests,
  and then answers ``401``. Polling every couple of seconds keeps it open,
  and keeps "connected" on the touchscreen.
* Disconnect on the touchscreen, or ``POST /api/v1/disconnect``, closes the
  session at once with the same ``401``; the token stays valid. With the
  session kept open, a ``401`` sooner than the timeout after a good answer
  can only come from the touchscreen.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import time
from typing import Any

import aiohttp

from .const import LOGGER

DISCOVERY_PORT = 20054
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=10)
# The printer closes an idle session after ~5 s. A session lost sooner after
# the last good answer was closed on the touchscreen, not by the timeout.
MANUAL_DISCONNECT_WINDOW = 4.5


class SnapmakerError(Exception):
    """Base error of the Snapmaker client."""


class SnapmakerConnectionError(SnapmakerError):
    """The printer could not be reached or gave an unusable answer."""


class SnapmakerAuthError(SnapmakerError):
    """The printer did not accept the token."""


class SnapmakerAuthPendingError(SnapmakerAuthError):
    """The connection still waits for approval on the touchscreen."""


class SnapmakerDisconnectedError(SnapmakerError):
    """The session was closed on the touchscreen (Disconnect button)."""


class SnapmakerCommandError(SnapmakerError):
    """The printer refused a command."""


@dataclass(frozen=True, slots=True)
class SnapmakerConnectInfo:
    """What the printer reports when a session is opened."""

    token: str
    series: str | None
    head_type: int | None
    has_enclosure: bool
    readonly: bool

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SnapmakerConnectInfo:
        """Build the info from the answer of /connect."""
        return cls(
            token=str(data["token"]),
            series=data.get("series"),
            head_type=data.get("headType"),
            has_enclosure=bool(data.get("hasEnclosure")),
            readonly=bool(data.get("readonly")),
        )


@dataclass(frozen=True, slots=True)
class DiscoveredPrinter:
    """A printer that answered the UDP discovery broadcast."""

    host: str
    name: str
    model: str | None


class SnapmakerClient:
    """Talk to one Snapmaker 2.0 over HTTP."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        host: str,
        port: int,
        token: str | None = None,
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._base_url = f"http://{host}:{port}/api/v1"
        self._token = token
        self._connect_lock = asyncio.Lock()
        self.last_contact: float = 0.0
        # Time of the last answer that proved the session open.
        self.last_ok: float = 0.0
        # When the session is kept open, a lost session means the user pressed
        # Disconnect on the touchscreen: report it instead of connecting again.
        self.detect_manual_disconnect = False

    @property
    def token(self) -> str | None:
        """Return the current token."""
        return self._token

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> tuple[int, str]:
        """Send a request and return status code and body text."""
        url = f"{self._base_url}/{path}"
        try:
            async with self._session.request(
                method,
                url,
                params=params,
                data=data,
                timeout=REQUEST_TIMEOUT,
            ) as response:
                text = await response.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SnapmakerConnectionError(f"Error talking to {url}: {err!r}") from err
        if response.status < 500:
            self.last_contact = time.monotonic()
        LOGGER.debug("%s %s -> %s %s", method, path, response.status, text[:500])
        return response.status, text

    @staticmethod
    def _json(text: str) -> dict[str, Any]:
        """Decode a JSON object from the printer."""
        try:
            data = json.loads(text)
        except ValueError as err:
            raise SnapmakerConnectionError(f"Invalid JSON from printer: {text[:200]}") from err
        if not isinstance(data, dict):
            raise SnapmakerConnectionError(f"Unexpected answer from printer: {text[:200]}")
        return data

    async def async_request_token(self) -> SnapmakerConnectInfo:
        """Ask the printer for a new token.

        The touchscreen then asks the user to accept the connection.
        """
        status, text = await self._request("POST", "connect")
        if status != 200:
            raise SnapmakerConnectionError(f"Printer refused the connection ({status}): {text}")
        data = self._json(text)
        if not data.get("token"):
            raise SnapmakerConnectionError(f"Printer sent no token: {text}")
        info = SnapmakerConnectInfo.from_dict(data)
        self._token = info.token
        return info

    async def async_connect(self) -> SnapmakerConnectInfo:
        """Open a session with the stored token."""
        if not self._token:
            raise SnapmakerAuthError("No token")
        async with self._connect_lock:
            status, text = await self._request("POST", "connect", data={"token": self._token})
        if status in (401, 403):
            raise SnapmakerAuthError(f"Printer refused the token ({status}): {text}")
        if status == 204:
            raise SnapmakerAuthPendingError("Connection not yet accepted on the touchscreen")
        if status != 200:
            raise SnapmakerConnectionError(f"Printer refused the connection ({status}): {text}")
        data = self._json(text)
        if data.get("token") != self._token:
            # The printer handed out a new token: the old one is no longer
            # accepted and the new one needs approval on the touchscreen.
            raise SnapmakerAuthError("Printer no longer accepts the token")
        self.last_ok = time.monotonic()
        return SnapmakerConnectInfo.from_dict(data)

    async def async_disconnect(self) -> None:
        """Close the session, which frees the touchscreen. The token stays valid."""
        self.last_ok = 0.0
        if not self._token:
            return
        status, text = await self._request("POST", "disconnect", data={"token": self._token})
        if status not in (200, 204, 401):
            raise SnapmakerConnectionError(f"Disconnect failed ({status}): {text}")

    async def _async_session_lost(self, sent: float) -> None:
        """Handle a 401: open the session again, unless the user closed it."""
        if (
            self.detect_manual_disconnect
            and self.last_ok
            and sent - self.last_ok < MANUAL_DISCONNECT_WINDOW
        ):
            self.last_ok = 0.0
            raise SnapmakerDisconnectedError("Disconnected on the touchscreen")
        LOGGER.debug("Session expired, connecting again")
        await self.async_connect()

    async def _async_get(self, path: str) -> dict[str, Any]:
        """GET a resource, opening the session again if it expired."""
        if not self._token:
            raise SnapmakerAuthError("No token")
        for attempt in range(2):
            sent = time.monotonic()
            status, text = await self._request("GET", path, params={"token": self._token})
            if status == 200:
                self.last_ok = time.monotonic()
                return self._json(text)
            if status == 204:
                raise SnapmakerAuthPendingError("Connection not yet accepted on the touchscreen")
            if status == 401 and attempt == 0:
                await self._async_session_lost(sent)
                continue
            if status == 401:
                raise SnapmakerAuthError(f"Printer refused the token: {text}")
            raise SnapmakerConnectionError(f"GET {path} failed ({status}): {text}")
        raise SnapmakerConnectionError(f"GET {path} failed")  # pragma: no cover

    async def async_is_authorized(self) -> bool:
        """Return whether the user accepted the token on the touchscreen.

        Used while waiting for the approval: 204 means not yet.
        """
        if not self._token:
            raise SnapmakerAuthError("No token")
        status, text = await self._request("GET", "status", params={"token": self._token})
        if status == 200:
            return True
        if status == 204:
            return False
        if status == 401:
            # Accepted earlier but the session expired, or refused.
            await self.async_connect()
            return True
        raise SnapmakerConnectionError(f"GET status failed ({status}): {text}")

    async def async_get_status(self) -> dict[str, Any]:
        """Return the machine and job status."""
        return await self._async_get("status")

    async def async_get_enclosure(self) -> dict[str, Any]:
        """Return the enclosure status (light, fan, door detection)."""
        return await self._async_get("enclosure")

    async def async_command(self, path: str, **fields: Any) -> str:
        """Send a command and return the text the printer answers."""
        if not self._token:
            raise SnapmakerAuthError("No token")
        data = {"token": self._token, **{key: str(value) for key, value in fields.items()}}
        for attempt in range(2):
            sent = time.monotonic()
            status, text = await self._request("POST", path, data=data)
            if status in (200, 204):
                self.last_ok = time.monotonic()
                return text
            if status == 401 and attempt == 0:
                await self._async_session_lost(sent)
                continue
            if status == 401:
                raise SnapmakerAuthError(f"Printer refused the token: {text}")
            raise SnapmakerCommandError(text.strip() or f"HTTP {status}")
        raise SnapmakerCommandError(path)  # pragma: no cover

    async def async_pause_print(self) -> None:
        """Pause the running job."""
        await self.async_command("pause_print")

    async def async_resume_print(self) -> None:
        """Resume the paused job."""
        await self.async_command("resume_print")

    async def async_stop_print(self) -> None:
        """Stop the job."""
        await self.async_command("stop_print")

    async def async_load_filament(self) -> None:
        """Load filament."""
        await self.async_command("filament_load")

    async def async_unload_filament(self) -> None:
        """Unload filament."""
        await self.async_command("filament_unload")

    async def async_set_nozzle_temperature(self, temperature: float) -> None:
        """Override the nozzle target temperature."""
        await self.async_command("override_nozzle_temperature", nozzleTemp=_num(temperature))

    async def async_set_extruder_temperature(self, extruder: int, temperature: float) -> None:
        """Set the target temperature of one nozzle of a dual extruder.

        override_nozzle_temperature takes no extruder, so this uses G-code:
        M104 T0 is nozzle 1 and M104 T1 nozzle 2, without changing the
        active one.
        """
        await self.async_command("execute_code", code=f"M104 T{extruder} S{_num(temperature)}")

    async def async_set_bed_temperature(self, temperature: float) -> None:
        """Override the heated bed target temperature."""
        await self.async_command("override_bed_temperature", heatedBedTemp=_num(temperature))

    async def async_set_work_speed(self, percent: float) -> None:
        """Override the work speed factor, in percent."""
        await self.async_command("override_work_speed", workSpeed=_num(percent))

    async def async_adjust_z_offset(self, delta: float) -> None:
        """Move the Z offset by delta mm (relative)."""
        await self.async_command("override_z_offset", zOffset=_num(delta))

    async def async_set_enclosure(self, **fields: Any) -> None:
        """Set enclosure values: led (0-100), fan (0-100), isDoorEnabled (bool)."""
        values = {
            key: ("true" if value else "false") if isinstance(value, bool) else _num(value)
            for key, value in fields.items()
        }
        await self.async_command("enclosure", **values)

    async def async_execute_gcode(self, gcode: str) -> str:
        """Run G-code, one line at a time, and return the printer's answers."""
        results: list[str] = []
        for line in gcode.splitlines():
            if not (line := line.strip()):
                continue
            if text := (await self.async_command("execute_code", code=line)).strip():
                results.append(text)
        return "\n".join(results)


def _num(value: float) -> str:
    """Format a number without a useless decimal part."""
    return str(int(value)) if float(value).is_integer() else str(value)


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    """Collect answers to the discovery broadcast."""

    def __init__(self) -> None:
        self.found: dict[str, DiscoveredPrinter] = {}

    def datagram_received(self, data: bytes, addr: tuple[str | Any, int]) -> None:
        """Parse 'Snapmaker2@192.168.1.2|model:Snapmaker 2 Model A350|status:IDLE'."""
        parts = data.decode(errors="replace").split("|")
        name, _, host = parts[0].partition("@")
        fields = dict(part.split(":", 1) for part in parts[1:] if ":" in part)
        host = host or addr[0]
        self.found[host] = DiscoveredPrinter(host=host, name=name, model=fields.get("model"))


async def async_discover(timeout: float = 2.0) -> list[DiscoveredPrinter]:
    """Find Snapmaker 2.0 printers on the local network by UDP broadcast."""
    loop = asyncio.get_running_loop()
    try:
        transport, protocol = await loop.create_datagram_endpoint(
            _DiscoveryProtocol, local_addr=("0.0.0.0", 0), allow_broadcast=True
        )
    except OSError as err:
        LOGGER.debug("Discovery not possible: %s", err)
        return []
    try:
        transport.sendto(b"discover", ("255.255.255.255", DISCOVERY_PORT))
        await asyncio.sleep(timeout)
    finally:
        transport.close()
    return list(protocol.found.values())
