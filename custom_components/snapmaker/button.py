"""Buttons of a Snapmaker 2.0: job control, filament and Z offset."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import SnapmakerClient
from .const import (
    ACTIVE_JOB_STATES,
    JOB_STATES,
    STATE_PAUSED,
    STATE_PAUSING,
    STATE_RUNNING,
    TOOLHEAD_DUAL_EXTRUDER,
    TOOLHEAD_EXTRUDER,
    Z_OFFSET_STEP,
)
from .coordinator import SnapmakerConfigEntry, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities

PARALLEL_UPDATES = 1

_IDLE_STATES = frozenset(JOB_STATES) - ACTIVE_JOB_STATES - {"stopping", "finishing"}


def _is_printer(data: SnapmakerData) -> bool:
    """Return whether a 3D printing toolhead is mounted."""
    return data.toolhead in (TOOLHEAD_EXTRUDER, TOOLHEAD_DUAL_EXTRUDER)


@dataclass(frozen=True, kw_only=True)
class SnapmakerButtonEntityDescription(ButtonEntityDescription):
    """Describes a Snapmaker button."""

    press_fn: Callable[[SnapmakerClient], Awaitable[None]]
    # Job states in which the command makes sense; others are refused.
    allowed_states: frozenset[str]
    exists_fn: Callable[[SnapmakerData], bool] = lambda _: True


BUTTONS: tuple[SnapmakerButtonEntityDescription, ...] = (
    SnapmakerButtonEntityDescription(
        key="pause",
        translation_key="pause",
        press_fn=lambda client: client.async_pause_print(),
        allowed_states=frozenset({STATE_RUNNING}),
    ),
    SnapmakerButtonEntityDescription(
        key="resume",
        translation_key="resume",
        press_fn=lambda client: client.async_resume_print(),
        allowed_states=frozenset({STATE_PAUSED}),
    ),
    SnapmakerButtonEntityDescription(
        key="stop",
        translation_key="stop",
        press_fn=lambda client: client.async_stop_print(),
        allowed_states=frozenset(ACTIVE_JOB_STATES),
    ),
    SnapmakerButtonEntityDescription(
        key="load_filament",
        translation_key="load_filament",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.async_load_filament(),
        allowed_states=_IDLE_STATES,
        exists_fn=_is_printer,
    ),
    SnapmakerButtonEntityDescription(
        key="unload_filament",
        translation_key="unload_filament",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.async_unload_filament(),
        allowed_states=_IDLE_STATES,
        exists_fn=_is_printer,
    ),
    SnapmakerButtonEntityDescription(
        key="z_offset_up",
        translation_key="z_offset_up",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.async_adjust_z_offset(Z_OFFSET_STEP),
        allowed_states=frozenset({STATE_RUNNING, STATE_PAUSING, STATE_PAUSED}),
        exists_fn=_is_printer,
    ),
    SnapmakerButtonEntityDescription(
        key="z_offset_down",
        translation_key="z_offset_down",
        entity_category=EntityCategory.CONFIG,
        press_fn=lambda client: client.async_adjust_z_offset(-Z_OFFSET_STEP),
        allowed_states=frozenset({STATE_RUNNING, STATE_PAUSING, STATE_PAUSED}),
        exists_fn=_is_printer,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    async_add_reported_entities(
        entry,
        async_add_entities,
        BUTTONS,
        lambda description, data: description.exists_fn(data),
        SnapmakerButton,
    )


class SnapmakerButton(SnapmakerEntity, ButtonEntity):
    """A button of a Snapmaker 2.0."""

    entity_description: SnapmakerButtonEntityDescription

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the command fits the mounted toolhead."""
        return self.entity_description.exists_fn(data)

    async def async_press(self) -> None:
        """Send the command."""
        await self._async_command(
            self.entity_description.press_fn,
            self.coordinator.client,
            allowed_states=self.entity_description.allowed_states,
        )
