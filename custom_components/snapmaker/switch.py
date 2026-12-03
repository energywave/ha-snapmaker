"""Door detection switch of a Snapmaker 2.0 enclosure."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SnapmakerConfigEntry
from .entity import SnapmakerEntity

PARALLEL_UPDATES = 1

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
    """Set up the switch."""
    coordinator = entry.runtime_data
    enclosure = coordinator.data.enclosure
    if enclosure is not None and "isDoorEnabled" in enclosure:
        async_add_entities([SnapmakerDoorDetectionSwitch(coordinator, DOOR_DETECTION)])


class SnapmakerDoorDetectionSwitch(SnapmakerEntity, SwitchEntity):
    """Pause the job when the enclosure door opens."""

    @property
    def is_on(self) -> bool | None:
        """Return whether door detection is on."""
        value = (self.coordinator.data.enclosure or {}).get("isDoorEnabled")
        return None if value is None else bool(value)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn door detection on."""
        await self._async_command(self.coordinator.client.async_set_enclosure, isDoorEnabled=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn door detection off."""
        await self._async_command(self.coordinator.client.async_set_enclosure, isDoorEnabled=False)
