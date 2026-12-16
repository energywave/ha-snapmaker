"""Data update coordinator for the Snapmaker 2.0 integration."""

from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass
from datetime import timedelta
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    SnapmakerAuthError,
    SnapmakerClient,
    SnapmakerConnectInfo,
    SnapmakerDisconnectedError,
    SnapmakerError,
)
from .const import (
    CONF_CONNECTION,
    CONF_KEEP_ALIVE,
    DEFAULT_KEEP_ALIVE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    JOB_STATES,
    KEEP_ALIVE_INTERVAL,
    KEEP_ALIVE_RETRY,
    LOGGER,
    OPTIMISTIC_HOLD,
    STATE_UNKNOWN,
    TOOLHEAD_CNC,
    TOOLHEAD_DUAL_EXTRUDER,
    TOOLHEAD_EXTRUDER,
    TOOLHEAD_LASER,
    TOOLHEAD_UNKNOWN,
)

type SnapmakerConfigEntry = ConfigEntry[SnapmakerCoordinator]

STORAGE_VERSION = 1


def storage_key(entry: ConfigEntry) -> str:
    """Return the key of the snapshot store of a config entry."""
    return f"{DOMAIN}.{entry.entry_id}"


@dataclass(slots=True)
class SnapmakerData:
    """What the integration knows about the printer."""

    status: dict[str, Any]
    enclosure: dict[str, Any] | None = None

    @property
    def job_state(self) -> str:
        """Return the lowercased job state."""
        state = str(self.status.get("status") or STATE_UNKNOWN).lower()
        return state if state in JOB_STATES else STATE_UNKNOWN

    @property
    def toolhead(self) -> str:
        """Return the kind of toolhead mounted."""
        head = str(self.status.get("toolHead") or "")
        if head.startswith("TOOLHEAD_3DPRINTING"):
            if "nozzleTemperature1" in self.status and "nozzleTemperature" not in self.status:
                return TOOLHEAD_DUAL_EXTRUDER
            return TOOLHEAD_EXTRUDER
        if head.startswith("TOOLHEAD_LASER"):
            return TOOLHEAD_LASER
        if head.startswith("TOOLHEAD_CNC"):
            return TOOLHEAD_CNC
        return TOOLHEAD_UNKNOWN


# Status fields only reported while a job runs; they do not tell the hardware.
_JOB_FIELDS = frozenset(
    {
        "fileName",
        "totalLines",
        "currentLine",
        "estimatedTime",
        "progress",
        "elapsedTime",
        "remainingTime",
    }
)


def _layout(data: SnapmakerData) -> tuple[frozenset[str], frozenset[str] | None]:
    """Return which values the printer reports, to notice a changed toolhead or module."""
    enclosure = None if data.enclosure is None else frozenset(data.enclosure)
    return frozenset(data.status) - _JOB_FIELDS, enclosure


class SnapmakerCoordinator(DataUpdateCoordinator[SnapmakerData]):
    """Poll the printer and keep its session open."""

    config_entry: SnapmakerConfigEntry
    connect_info: SnapmakerConnectInfo

    def __init__(self, hass: HomeAssistant, entry: SnapmakerConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = SnapmakerClient(
            async_get_clientsession(hass),
            entry.data[CONF_HOST],
            entry.data[CONF_PORT],
            entry.data[CONF_TOKEN],
        )
        self.keep_alive: bool = entry.options.get(CONF_KEEP_ALIVE, DEFAULT_KEEP_ALIVE)
        # Only with a kept-open session can a lost session be told apart from
        # one that timed out.
        self.client.detect_manual_disconnect = self.keep_alive
        self.connection_enabled: bool = entry.options.get(CONF_CONNECTION, True)
        self._scan_interval = self.update_interval
        if not self.connection_enabled:
            self.update_interval = None
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, storage_key(entry))
        self._snapshot: SnapmakerData | None = None
        # Which values the saved snapshot holds; saved again when that changes,
        # for example after a toolhead change.
        self._snapshot_layout: tuple[frozenset[str], frozenset[str] | None] | None = None
        # The printer was off at setup: open the session before the next read.
        self._connect_pending = False
        self.keep_alive_task: asyncio.Task[None] | None = None
        # Values set by commands: (section, key) -> (value, until when to keep it).
        self._optimistic: dict[tuple[str, str], tuple[Any, float]] = {}

    async def _async_setup(self) -> None:
        """Learn model and toolhead, from the printer or from the last snapshot."""
        if snapshot := await self._store.async_load():
            self.connect_info = SnapmakerConnectInfo(**snapshot["connect_info"])
            self._snapshot = SnapmakerData(
                status=snapshot["status"], enclosure=snapshot.get("enclosure")
            )
            if not self.connection_enabled:
                # Connection turned off by the user: do not touch the printer.
                return
        try:
            self.connect_info = await self.client.async_connect()
        except SnapmakerAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except SnapmakerError as err:
            if self._snapshot is None:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="cannot_connect",
                    translation_placeholders={"error": str(err)},
                ) from err
            # Most likely switched off: set up from the snapshot, connect later.
            LOGGER.debug("Printer not reachable at setup: %s", err)
            self._connect_pending = True

    @callback
    def async_start_offline(self) -> bool:
        """Start with the entities of the snapshot, unavailable until the printer answers.

        Return False when there is no snapshot to start from.
        """
        if self._snapshot is None:
            return False
        LOGGER.info(
            "%s is not reachable (probably switched off); it will be connected when it answers",
            self.config_entry.title,
        )
        # Not async_set_updated_data: that would mark the stale data as fresh.
        self.data = self._snapshot
        return True

    async def _async_fetch(self) -> SnapmakerData:
        """Read status and enclosure from the printer."""
        try:
            if self._connect_pending:
                self.connect_info = await self.client.async_connect()
                self._connect_pending = False
            status = await self.client.async_get_status()
            enclosure = None
            if self.connect_info.has_enclosure or (status.get("moduleList") or {}).get("enclosure"):
                enclosure = await self.client.async_get_enclosure()
        except SnapmakerDisconnectedError:
            raise
        except SnapmakerAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except SnapmakerError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        data = SnapmakerData(status=status, enclosure=enclosure)
        self._apply_optimistic(data)
        return data

    @staticmethod
    def _section(data: SnapmakerData, section: str) -> dict[str, Any] | None:
        """Return the status or enclosure part of the data."""
        return data.status if section == "status" else data.enclosure

    @callback
    def async_set_optimistic(self, section: str, values: dict[str, Any]) -> None:
        """Show values a command just set, before the printer reports them."""
        if self.data is None or (target := self._section(self.data, section)) is None:
            return
        expires = time.monotonic() + OPTIMISTIC_HOLD.total_seconds()
        for key, value in values.items():
            target[key] = value
            self._optimistic[(section, key)] = (value, expires)
        self.async_update_listeners()

    def _apply_optimistic(self, data: SnapmakerData) -> None:
        """Keep values just set over stale reads, until the printer agrees or time is up."""
        now = time.monotonic()
        for (section, key), (value, expires) in list(self._optimistic.items()):
            target = self._section(data, section)
            if target is None or target.get(key) == value or now >= expires:
                del self._optimistic[(section, key)]
                continue
            target[key] = value

    async def _async_update_data(self) -> SnapmakerData:
        """Fetch the status from the printer."""
        if not self.connection_enabled:
            if self.data is not None:
                return self.data
            if self._snapshot is not None:
                return self._snapshot
            # Turned off but nothing known yet: read once, then let go.
            data = await self._async_fetch()
            await self._async_disconnect()
            await self._async_save_snapshot(data)
            return data
        try:
            data = await self._async_fetch()
        except SnapmakerDisconnectedError as err:
            await self.async_handle_manual_disconnect()
            if self.data is None:
                raise UpdateFailed(
                    translation_domain=DOMAIN, translation_key="disconnected"
                ) from err
            return self.data
        if _layout(data) != self._snapshot_layout:
            await self._async_save_snapshot(data)
        return data

    async def _async_save_snapshot(self, data: SnapmakerData) -> None:
        """Remember what the printer has, to set up while disconnected."""
        self._snapshot_layout = _layout(data)
        await self._store.async_save(
            {
                "connect_info": asdict(self.connect_info),
                "status": data.status,
                "enclosure": data.enclosure,
            }
        )

    async def _async_disconnect(self) -> None:
        """Close the session on the printer, ignoring errors."""
        try:
            await self.client.async_disconnect()
        except SnapmakerError as err:
            LOGGER.debug("Disconnect failed: %s", err)

    @callback
    def _async_store_connection(self, enabled: bool) -> None:
        """Remember the connection state across restarts."""
        self.connection_enabled = enabled
        self.update_interval = self._scan_interval if enabled else None
        entry = self.config_entry
        if entry.options.get(CONF_CONNECTION, True) != enabled:
            self.hass.config_entries.async_update_entry(
                entry, options={**entry.options, CONF_CONNECTION: enabled}
            )
        self.async_update_listeners()

    async def async_set_connection(self, enabled: bool) -> None:
        """Connect to or disconnect from the printer."""
        if enabled == self.connection_enabled:
            return
        self._async_store_connection(enabled)
        if enabled:
            await self.async_refresh()
            return
        if self.data is not None:
            await self._async_save_snapshot(self.data)
        await self._async_disconnect()

    async def async_handle_manual_disconnect(self) -> None:
        """The user pressed Disconnect on the touchscreen: stay disconnected."""
        if not self.connection_enabled:
            return
        LOGGER.info(
            "%s was disconnected on its touchscreen; turn its connection switch on "
            "to connect again",
            self.config_entry.title,
        )
        self._async_store_connection(False)
        if self.data is not None:
            await self._async_save_snapshot(self.data)

    async def async_release(self) -> None:
        """Stop talking to the printer and free its touchscreen."""
        if self.keep_alive_task is not None:
            self.keep_alive_task.cancel()
            self.keep_alive_task = None
        await self.async_shutdown()
        if self.connection_enabled:
            await self._async_disconnect()

    async def async_keep_alive_loop(self) -> None:
        """Ping the printer often enough that it keeps the session open.

        The printer drops a session after ~5 s of silence, which shows as
        connecting and disconnecting on its touchscreen. Polls by the
        coordinator count as pings too, so this only fills the gaps.
        """
        interval = KEEP_ALIVE_INTERVAL.total_seconds()
        while True:
            await asyncio.sleep(1)
            if not self.connection_enabled:
                continue
            if time.monotonic() - self.client.last_contact < interval:
                continue
            try:
                await self.client.async_get_status()
            except SnapmakerDisconnectedError:
                await self.async_handle_manual_disconnect()
            except SnapmakerAuthError:
                # The coordinator starts the reauthentication on its next poll.
                LOGGER.debug("Keep-alive: token refused, waiting for the coordinator")
                await asyncio.sleep(KEEP_ALIVE_RETRY.total_seconds())
            except SnapmakerError as err:
                LOGGER.debug("Keep-alive: printer not reachable: %s", err)
                await asyncio.sleep(KEEP_ALIVE_RETRY.total_seconds())
