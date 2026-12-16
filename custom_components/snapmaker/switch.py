"""Switches of a Snapmaker 2.0: connection and enclosure door detection."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SnapmakerConfigEntry, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities, enclosure_reports

PARALLEL_UPDATES = 1

CONNECTION = SwitchEntityDescription(key="connection", translation_key="connection")

DOOR_DETECTION = SwitchEntityDescription(
    key="door_detection",
    translation_key="door_detection",
    entity_category=EntityCategory.CONFIG,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    async_add_entities([SnapmakerConnectionSwitch(entry.runtime_data, CONNECTION)])
    async_add_reported_entities(
        entry, async_add_entities, [DOOR_DETECTION], _DOOR_REPORTED, SnapmakerDoorDetectionSwitch
    )


_DOOR_REPORTED = enclosure_reports("isDoorEnabled")


class SnapmakerConnectionSwitch(SnapmakerEntity, SwitchEntity):
    """Connect Home Assistant to the printer, or let go of it.

    While connected, the touchscreen only offers Disconnect. Turning this off
    frees the touchscreen; pressing Disconnect there turns this off.
    """

    @property
    def available(self) -> bool:
        """The switch works even while disconnected."""
        return True

    @property
    def is_on(self) -> bool:
        """Return whether Home Assistant is connected to the printer."""
        return self.coordinator.connection_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Connect to the printer."""
        await self.coordinator.async_set_connection(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disconnect from the printer."""
        await self.coordinator.async_set_connection(False)


class SnapmakerDoorDetectionSwitch(SnapmakerEntity, SwitchEntity):
    """Pause the job when the enclosure door opens."""

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the enclosure is still there."""
        return _DOOR_REPORTED(self.entity_description, data)

    @property
    def is_on(self) -> bool | None:
        """Return whether door detection is on."""
        value = (self.coordinator.data.enclosure or {}).get("isDoorEnabled")
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn door detection on."""
        await self._async_command(
            self.coordinator.client.async_set_enclosure,
            isDoorEnabled=True,
            optimistic=("enclosure", {"isDoorEnabled": True}),
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn door detection off."""
        await self._async_command(
            self.coordinator.client.async_set_enclosure,
            isDoorEnabled=False,
            optimistic=("enclosure", {"isDoorEnabled": False}),
        )
