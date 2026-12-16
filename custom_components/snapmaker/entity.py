"""Base entity for the Snapmaker 2.0 integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity, EntityDescription
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SnapmakerAuthError, SnapmakerCommandError, SnapmakerError
from .const import DEFAULT_NAME, DOMAIN, MANUFACTURER
from .coordinator import SnapmakerConfigEntry, SnapmakerCoordinator, SnapmakerData


@callback
def async_add_reported_entities[DescriptionT: EntityDescription](
    entry: SnapmakerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    descriptions: Iterable[DescriptionT],
    exists: Callable[[DescriptionT, SnapmakerData], bool],
    factory: Callable[[SnapmakerCoordinator, DescriptionT], Entity],
) -> None:
    """Add the entities of what the printer reports, now and whenever it reports more.

    Toolheads and modules can be changed while Home Assistant runs: a dual
    extruder reports other values than a single one. Entities are added when
    their values first show up, not only at setup.
    """
    coordinator = entry.runtime_data
    descriptions = tuple(descriptions)
    added: set[str] = set()

    @callback
    def add_new() -> None:
        if (data := coordinator.data) is None:
            return
        new = [d for d in descriptions if d.key not in added and exists(d, data)]
        if not new:
            return
        added.update(d.key for d in new)
        async_add_entities(factory(coordinator, d) for d in new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


def enclosure_reports(field: str) -> Callable[[EntityDescription, SnapmakerData], bool]:
    """Return a check whether the enclosure reports a field."""
    return lambda _, data: data.enclosure is not None and field in data.enclosure


class SnapmakerEntity(CoordinatorEntity[SnapmakerCoordinator]):
    """An entity of a Snapmaker 2.0."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: SnapmakerCoordinator, description: EntityDescription) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_description = description
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        series = coordinator.connect_info.series
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            manufacturer=MANUFACTURER,
            model=series or DEFAULT_NAME,
            name=series or DEFAULT_NAME,
        )

    @property
    def available(self) -> bool:
        """Return whether the entity has fresh data from a connected printer."""
        return (
            self.coordinator.connection_enabled
            and super().available
            and self._is_reported(self.coordinator.data)
        )

    def _is_reported(self, data: SnapmakerData) -> bool:
        """Return whether the printer still reports what this entity shows.

        False after a toolhead change took its values away, for example the
        single nozzle temperature once a dual extruder is mounted.
        """
        return True

    async def _async_command(
        self,
        command: Callable[..., Awaitable[Any]],
        *args: Any,
        allowed_states: Iterable[str] | None = None,
        optimistic: tuple[str, dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> None:
        """Send a command to the printer, then refresh the data.

        optimistic is (section, values): the values the command sets in the
        status or enclosure data. They are shown at once, because the printer
        reports them only a few seconds later.
        """
        if allowed_states is not None:
            state = self.coordinator.data.job_state
            if state not in allowed_states:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_job_state",
                    translation_placeholders={"state": state},
                )
        try:
            await command(*args, **kwargs)
        except SnapmakerAuthError as err:
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except SnapmakerCommandError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="command_failed",
                translation_placeholders={"error": str(err)},
            ) from err
        except SnapmakerError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        if optimistic is not None:
            self.coordinator.async_set_optimistic(*optimistic)
        await self.coordinator.async_request_refresh()
