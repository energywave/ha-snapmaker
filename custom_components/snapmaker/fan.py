"""Enclosure fan of a Snapmaker 2.0."""

from __future__ import annotations

from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityDescription, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SnapmakerConfigEntry, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities, enclosure_reports

PARALLEL_UPDATES = 1

ENCLOSURE_FAN = FanEntityDescription(key="enclosure_fan", translation_key="enclosure_fan")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the enclosure fan."""
    async_add_reported_entities(
        entry, async_add_entities, [ENCLOSURE_FAN], _REPORTED, SnapmakerEnclosureFan
    )


_REPORTED = enclosure_reports("fan")


class SnapmakerEnclosureFan(SnapmakerEntity, FanEntity):
    """The fan of the enclosure; the printer takes 0-100 %."""

    _attr_supported_features = (
        FanEntityFeature.SET_SPEED | FanEntityFeature.TURN_ON | FanEntityFeature.TURN_OFF
    )
    _last_percentage = 100

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the enclosure is still there."""
        return _REPORTED(self.entity_description, data)

    @property
    def percentage(self) -> int | None:
        """Return the speed in percent."""
        enclosure = self.coordinator.data.enclosure or {}
        speed = enclosure.get("fan")
        return int(speed) if isinstance(speed, (int, float)) else None

    @property
    def is_on(self) -> bool | None:
        """Return whether the fan runs."""
        speed = self.percentage
        return None if speed is None else speed > 0

    async def async_set_percentage(self, percentage: int) -> None:
        """Set the speed."""
        if self.percentage:
            self._last_percentage = self.percentage
        await self._async_command(
            self.coordinator.client.async_set_enclosure,
            fan=int(percentage),
            optimistic=("enclosure", {"fan": int(percentage)}),
        )

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Turn the fan on."""
        if percentage is None:
            percentage = self.percentage or self._last_percentage
        await self.async_set_percentage(percentage)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the fan off."""
        await self.async_set_percentage(0)
