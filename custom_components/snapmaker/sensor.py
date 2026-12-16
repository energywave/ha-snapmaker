"""Sensors of a Snapmaker 2.0."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import ACTIVE_JOB_STATES, JOB_STATES, TOOLHEADS
from .coordinator import SnapmakerConfigEntry, SnapmakerData
from .entity import SnapmakerEntity, async_add_reported_entities

PARALLEL_UPDATES = 0


def _number(key: str, scale: float = 1.0) -> Callable[[SnapmakerData], float | None]:
    """Return a function reading a number from the status."""

    def value(data: SnapmakerData) -> float | None:
        raw = data.status.get(key)
        if raw is None:
            return None
        try:
            return float(raw) * scale
        except (TypeError, ValueError):
            return None

    return value


def _has(*keys: str) -> Callable[[SnapmakerData], bool]:
    """Return a function telling whether the status has all keys."""
    return lambda data: all(key in data.status for key in keys)


def _job_number(key: str) -> Callable[[SnapmakerData], int | None]:
    """Return a whole number that only means something while a job runs."""
    read = _number(key)

    def value(data: SnapmakerData) -> int | None:
        if data.job_state not in ACTIVE_JOB_STATES:
            return None
        number = read(data)
        return None if number is None else round(number)

    return value


def _estimated_end(data: SnapmakerData) -> datetime | None:
    """Return when the job should end, rounded to the minute."""
    if data.job_state not in ACTIVE_JOB_STATES:
        return None
    remaining = data.status.get("remainingTime")
    if not isinstance(remaining, (int, float)) or remaining <= 0:
        return None
    end = dt_util.utcnow() + timedelta(seconds=remaining)
    return end.replace(second=0, microsecond=0)


def _file_name(data: SnapmakerData) -> str | None:
    """Return the name of the job file."""
    if data.job_state not in ACTIVE_JOB_STATES:
        return None
    return data.status.get("fileName") or None


def _progress(data: SnapmakerData) -> float | None:
    """Return the job progress in percent."""
    progress = data.status.get("progress")
    if not isinstance(progress, (int, float)):
        return None
    return round(progress * 100, 1)


def _status_attributes(data: SnapmakerData) -> dict[str, Any]:
    """Return the modules the printer reports as attributes of the state."""
    modules = data.status.get("moduleList") or {}
    return {
        "enclosure": modules.get("enclosure"),
        "rotary_module": modules.get("rotaryModule"),
        "emergency_stop_button": modules.get("emergencyStopButton"),
        "air_purifier": modules.get("airPurifier"),
    }


@dataclass(frozen=True, kw_only=True)
class SnapmakerSensorEntityDescription(SensorEntityDescription):
    """Describes a Snapmaker sensor."""

    value_fn: Callable[[SnapmakerData], Any]
    exists_fn: Callable[[SnapmakerData], bool] = lambda _: True
    attributes_fn: Callable[[SnapmakerData], dict[str, Any]] | None = None


def _temperature(key: str, field: str, enabled: bool = True) -> SnapmakerSensorEntityDescription:
    """Describe a temperature sensor."""
    return SnapmakerSensorEntityDescription(
        key=key,
        entity_registry_enabled_default=enabled,
        translation_key=key,
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=0,
        value_fn=_number(field),
        exists_fn=_has(field),
    )


def _position(key: str, field: str) -> SnapmakerSensorEntityDescription:
    """Describe a position or offset sensor in mm."""
    return SnapmakerSensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.DISTANCE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfLength.MILLIMETERS,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_number(field),
        exists_fn=_has(field),
    )


def _duration(key: str, field: str) -> SnapmakerSensorEntityDescription:
    """Describe a job duration in seconds."""
    return SnapmakerSensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        suggested_display_precision=0,
        value_fn=_job_number(field),
    )


SENSORS: tuple[SnapmakerSensorEntityDescription, ...] = (
    SnapmakerSensorEntityDescription(
        key="status",
        translation_key="status",
        device_class=SensorDeviceClass.ENUM,
        options=JOB_STATES,
        value_fn=lambda data: data.job_state,
        attributes_fn=_status_attributes,
    ),
    SnapmakerSensorEntityDescription(
        key="print_status",
        translation_key="print_status",
        value_fn=lambda data: data.status.get("printStatus") or None,
        exists_fn=_has("printStatus"),
    ),
    SnapmakerSensorEntityDescription(
        key="progress",
        translation_key="progress",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=_progress,
    ),
    SnapmakerSensorEntityDescription(
        key="file_name",
        translation_key="file_name",
        value_fn=_file_name,
    ),
    _duration("elapsed_time", "elapsedTime"),
    _duration("remaining_time", "remainingTime"),
    _duration("estimated_time", "estimatedTime"),
    SnapmakerSensorEntityDescription(
        key="estimated_end",
        translation_key="estimated_end",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_estimated_end,
    ),
    # Single extruder; its target is shown and set by a number entity.
    _temperature("nozzle_temperature", "nozzleTemperature"),
    # Dual extruder. The targets are shown and set by number entities too;
    # these sensors stay for compatibility, disabled on new installs.
    _temperature("nozzle_1_temperature", "nozzleTemperature1"),
    _temperature("nozzle_1_target_temperature", "nozzleTargetTemperature1", enabled=False),
    _temperature("nozzle_2_temperature", "nozzleTemperature2"),
    _temperature("nozzle_2_target_temperature", "nozzleTargetTemperature2", enabled=False),
    _temperature("bed_temperature", "heatedBedTemperature"),
    SnapmakerSensorEntityDescription(
        key="work_speed",
        translation_key="work_speed",
        device_class=SensorDeviceClass.SPEED,
        state_class=SensorStateClass.MEASUREMENT,
        # The printer reports the feed rate in mm/min.
        native_unit_of_measurement=UnitOfSpeed.MILLIMETERS_PER_SECOND,
        suggested_display_precision=0,
        value_fn=_number("workSpeed", 1 / 60),
        exists_fn=_has("workSpeed"),
    ),
    SnapmakerSensorEntityDescription(
        key="current_line",
        translation_key="current_line",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_job_number("currentLine"),
    ),
    SnapmakerSensorEntityDescription(
        key="total_lines",
        translation_key="total_lines",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_job_number("totalLines"),
    ),
    _position("position_x", "x"),
    _position("position_y", "y"),
    _position("position_z", "z"),
    _position("offset_x", "offsetX"),
    _position("offset_y", "offsetY"),
    _position("offset_z", "offsetZ"),
    SnapmakerSensorEntityDescription(
        key="toolhead",
        translation_key="toolhead",
        device_class=SensorDeviceClass.ENUM,
        options=TOOLHEADS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.toolhead,
    ),
    SnapmakerSensorEntityDescription(
        key="door_switch_count",
        translation_key="door_switch_count",
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.status.get("doorSwitchCount"),
        exists_fn=_has("doorSwitchCount"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    async_add_reported_entities(
        entry,
        async_add_entities,
        SENSORS,
        lambda description, data: description.exists_fn(data),
        SnapmakerSensor,
    )


class SnapmakerSensor(SnapmakerEntity, SensorEntity):
    """A sensor of a Snapmaker 2.0."""

    entity_description: SnapmakerSensorEntityDescription

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the printer still reports the value."""
        return self.entity_description.exists_fn(data)

    @property
    def native_value(self) -> Any:
        """Return the state of the sensor."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the attributes of the sensor."""
        if self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(self.coordinator.data)
