"""Enclosure light of a Snapmaker 2.0."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ColorMode,
    LightEntity,
    LightEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util.percentage import (
    percentage_to_ranged_value,
    ranged_value_to_percentage,
)

from .coordinator import SnapmakerConfigEntry, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities, enclosure_reports

PARALLEL_UPDATES = 1

BRIGHTNESS_RANGE = (1, 255)

ENCLOSURE_LIGHT = LightEntityDescription(key="enclosure_light", translation_key="enclosure_light")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the enclosure light."""
    async_add_reported_entities(
        entry, async_add_entities, [ENCLOSURE_LIGHT], _REPORTED, SnapmakerEnclosureLight
    )


_REPORTED = enclosure_reports("led")


class SnapmakerEnclosureLight(SnapmakerEntity, LightEntity):
    """The light of the enclosure; the printer takes 0-100 %."""

    _attr_color_mode = ColorMode.BRIGHTNESS
    _attr_supported_color_modes = {ColorMode.BRIGHTNESS}
    _last_level = 100

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the enclosure is still there."""
        return _REPORTED(self.entity_description, data)

    @property
    def _level(self) -> int | None:
        """Return the light level in percent."""
        enclosure = self.coordinator.data.enclosure or {}
        level = enclosure.get("led")
        return int(level) if isinstance(level, (int, float)) else None

    @property
    def is_on(self) -> bool | None:
        """Return whether the light is on."""
        level = self._level
        return None if level is None else level > 0

    @property
    def brightness(self) -> int | None:
        """Return the brightness, 0-255."""
        level = self._level
        if not level:
            return None
        return round(percentage_to_ranged_value(BRIGHTNESS_RANGE, level))

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the light on."""
        if (brightness := kwargs.get(ATTR_BRIGHTNESS)) is not None:
            level = max(1, ranged_value_to_percentage(BRIGHTNESS_RANGE, brightness))
        else:
            level = self._level or self._last_level
        await self._async_command(
            self.coordinator.client.async_set_enclosure,
            led=level,
            optimistic=("enclosure", {"led": level}),
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the light off."""
        if self._level:
            self._last_level = self._level
        await self._async_command(
            self.coordinator.client.async_set_enclosure,
            led=0,
            optimistic=("enclosure", {"led": 0}),
        )
