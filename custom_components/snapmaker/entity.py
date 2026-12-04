"""Base entity for the Snapmaker 2.0 integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import EntityDescription
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import SnapmakerAuthError, SnapmakerCommandError, SnapmakerError
from .const import DEFAULT_NAME, DOMAIN, MANUFACTURER
from .coordinator import SnapmakerCoordinator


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
        return self.coordinator.connection_enabled and super().available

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
