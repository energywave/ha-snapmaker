"""Binary sensors of a Snapmaker 2.0."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import SnapmakerConfigEntry, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class SnapmakerBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describes a Snapmaker binary sensor."""

    field: str

    def value(self, data: SnapmakerData) -> bool | None:
        """Return the state from the status."""
        value = data.status.get(self.field)
        return None if value is None else bool(value)

    def exists(self, data: SnapmakerData) -> bool:
        """Return whether the printer reports this value."""
        return self.field in data.status


BINARY_SENSORS: tuple[SnapmakerBinarySensorEntityDescription, ...] = (
    SnapmakerBinarySensorEntityDescription(
        key="filament_out",
        translation_key="filament_out",
        device_class=BinarySensorDeviceClass.PROBLEM,
        field="isFilamentOut",
    ),
    SnapmakerBinarySensorEntityDescription(
        key="enclosure_door",
        translation_key="enclosure_door",
        device_class=BinarySensorDeviceClass.DOOR,
        field="isEnclosureDoorOpen",
    ),
    SnapmakerBinarySensorEntityDescription(
        key="homed",
        translation_key="homed",
        entity_category=EntityCategory.DIAGNOSTIC,
        field="homed",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_reported_entities(
        entry,
        async_add_entities,
        BINARY_SENSORS,
        lambda description, data: description.exists(data),
        SnapmakerBinarySensor,
    )


class SnapmakerBinarySensor(SnapmakerEntity, BinarySensorEntity):
    """A binary sensor of a Snapmaker 2.0."""

    entity_description: SnapmakerBinarySensorEntityDescription

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the printer still reports the value."""
        return self.entity_description.exists(data)

    @property
    def is_on(self) -> bool | None:
        """Return the state of the binary sensor."""
        return self.entity_description.value(self.coordinator.data)
