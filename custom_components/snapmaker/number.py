"""Numbers of a Snapmaker 2.0: target temperatures and work speed."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberDeviceClass,
    NumberEntityDescription,
    NumberMode,
    RestoreNumber,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import SnapmakerClient
from .coordinator import SnapmakerConfigEntry, SnapmakerCoordinator, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class SnapmakerNumberEntityDescription(NumberEntityDescription):
    """Describes a Snapmaker number."""

    # Status field holding the value; None when the printer does not report it.
    field: str | None
    set_fn: Callable[[SnapmakerClient, float], Awaitable[None]]
    exists_field: str


NUMBERS: tuple[SnapmakerNumberEntityDescription, ...] = (
    SnapmakerNumberEntityDescription(
        key="nozzle_target_temperature",
        translation_key="nozzle_target_temperature",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=0,
        native_max_value=275,
        native_step=1,
        mode=NumberMode.BOX,
        field="nozzleTargetTemperature",
        exists_field="nozzleTargetTemperature",
        set_fn=lambda client, value: client.async_set_nozzle_temperature(value),
    ),
    *(
        SnapmakerNumberEntityDescription(
            key=f"nozzle_{nozzle}_target_temperature",
            translation_key=f"nozzle_{nozzle}_target_temperature",
            device_class=NumberDeviceClass.TEMPERATURE,
            native_unit_of_measurement=UnitOfTemperature.CELSIUS,
            native_min_value=0,
            native_max_value=300,
            native_step=1,
            mode=NumberMode.BOX,
            field=f"nozzleTargetTemperature{nozzle}",
            exists_field=f"nozzleTargetTemperature{nozzle}",
            # Nozzle 1 is extruder T0, nozzle 2 is T1.
            set_fn=lambda client, value, extruder=nozzle - 1: client.async_set_extruder_temperature(
                extruder, value
            ),
        )
        for nozzle in (1, 2)
    ),
    SnapmakerNumberEntityDescription(
        key="bed_target_temperature",
        translation_key="bed_target_temperature",
        device_class=NumberDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        mode=NumberMode.BOX,
        field="heatedBedTargetTemperature",
        exists_field="heatedBedTargetTemperature",
        set_fn=lambda client, value: client.async_set_bed_temperature(value),
    ),
    SnapmakerNumberEntityDescription(
        key="work_speed_factor",
        translation_key="work_speed_factor",
        native_unit_of_measurement=PERCENTAGE,
        native_min_value=10,
        native_max_value=300,
        native_step=1,
        mode=NumberMode.BOX,
        field=None,
        exists_field="workSpeed",
        set_fn=lambda client, value: client.async_set_work_speed(value),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers."""
    async_add_reported_entities(
        entry,
        async_add_entities,
        NUMBERS,
        lambda description, data: description.exists_field in data.status,
        SnapmakerNumber,
    )


class SnapmakerNumber(SnapmakerEntity, RestoreNumber):
    """A number of a Snapmaker 2.0."""

    entity_description: SnapmakerNumberEntityDescription

    def __init__(
        self,
        coordinator: SnapmakerCoordinator,
        description: SnapmakerNumberEntityDescription,
    ) -> None:
        """Initialize the number."""
        super().__init__(coordinator, description)
        # Used when the printer does not report the value (work speed factor).
        self._set_value: float | None = None

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the printer still reports the value.

        The single nozzle target goes away when a dual extruder is mounted.
        """
        return self.entity_description.exists_field in data.status

    async def async_added_to_hass(self) -> None:
        """Restore the last value set, for values the printer does not report."""
        await super().async_added_to_hass()
        if self.entity_description.field is None:
            if (last := await self.async_get_last_number_data()) is not None:
                self._set_value = last.native_value
            if self._set_value is None:
                self._set_value = 100.0

    @property
    def native_value(self) -> float | None:
        """Return the current value."""
        if (field := self.entity_description.field) is None:
            return self._set_value
        value = self.coordinator.data.status.get(field)
        return float(value) if isinstance(value, (int, float)) else None

    async def async_set_native_value(self, value: float) -> None:
        """Send the new value to the printer."""
        field = self.entity_description.field
        await self._async_command(
            self.entity_description.set_fn,
            self.coordinator.client,
            value,
            optimistic=("status", {field: value}) if field is not None else None,
        )
        if field is None:
            self._set_value = value
            self.async_write_ha_state()
