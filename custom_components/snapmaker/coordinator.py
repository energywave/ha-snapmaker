"""Data update coordinator for the Snapmaker 2.0 integration."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    SnapmakerAuthError,
    SnapmakerClient,
    SnapmakerConnectInfo,
    SnapmakerError,
)
from .const import (
    CONF_KEEP_ALIVE,
    DEFAULT_KEEP_ALIVE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    JOB_STATES,
    KEEP_ALIVE_INTERVAL,
    KEEP_ALIVE_RETRY,
    LOGGER,
    STATE_UNKNOWN,
    TOOLHEAD_CNC,
    TOOLHEAD_DUAL_EXTRUDER,
    TOOLHEAD_EXTRUDER,
    TOOLHEAD_LASER,
    TOOLHEAD_UNKNOWN,
)

type SnapmakerConfigEntry = ConfigEntry[SnapmakerCoordinator]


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
        # Last work speed factor set from Home Assistant; the printer does not
        # report it back.
        self.work_speed_factor: float | None = None

    async def _async_setup(self) -> None:
        """Open the session once, to learn model and toolhead."""
        try:
            self.connect_info = await self.client.async_connect()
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

    async def _async_update_data(self) -> SnapmakerData:
        """Fetch the status from the printer."""
        try:
            status = await self.client.async_get_status()
            enclosure = None
            if self.connect_info.has_enclosure or (status.get("moduleList") or {}).get("enclosure"):
                enclosure = await self.client.async_get_enclosure()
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
        return SnapmakerData(status=status, enclosure=enclosure)

    async def async_keep_alive_loop(self) -> None:
        """Ping the printer often enough that it keeps the session open.

        The printer drops a session after ~5 s of silence, which shows as
        connecting and disconnecting on its touchscreen. Polls by the
        coordinator count as pings too, so this only fills the gaps.
        """
        interval = KEEP_ALIVE_INTERVAL.total_seconds()
        while True:
            await asyncio.sleep(interval)
            if time.monotonic() - self.client.last_contact < interval:
                continue
            try:
                await self.client.async_get_status()
            except SnapmakerAuthError:
                # The coordinator starts the reauthentication on its next poll.
                LOGGER.debug("Keep-alive: token refused, waiting for the coordinator")
                await asyncio.sleep(KEEP_ALIVE_RETRY.total_seconds())
            except SnapmakerError as err:
                LOGGER.debug("Keep-alive: printer not reachable: %s", err)
                await asyncio.sleep(KEEP_ALIVE_RETRY.total_seconds())
