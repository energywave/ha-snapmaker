"""Config flow for the Snapmaker 2.0 integration."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_HOST, CONF_PORT, CONF_SCAN_INTERVAL, CONF_TOKEN
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)
import voluptuous as vol

from .api import (
    SnapmakerAuthError,
    SnapmakerClient,
    SnapmakerConnectInfo,
    SnapmakerError,
    async_discover,
)
from .const import (
    AUTHORIZATION_POLL,
    AUTHORIZATION_TIMEOUT,
    CONF_KEEP_ALIVE,
    DEFAULT_KEEP_ALIVE,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LOGGER,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import SnapmakerConfigEntry


def _host_schema(host: str | None = None, port: int = DEFAULT_PORT) -> vol.Schema:
    """Return the schema asking for host and port."""
    return vol.Schema(
        {
            vol.Required(CONF_HOST, default=host or vol.UNDEFINED): cv.string,
            vol.Required(CONF_PORT, default=port): cv.port,
        }
    )


class SnapmakerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for a Snapmaker 2.0."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._host: str = ""
        self._port: int = DEFAULT_PORT
        self._client: SnapmakerClient | None = None
        self._info: SnapmakerConnectInfo | None = None
        self._auth_task: asyncio.Task[None] | None = None
        self._auth_error: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: SnapmakerConfigEntry) -> SnapmakerOptionsFlow:
        """Return the options flow."""
        return SnapmakerOptionsFlow()

    async def _async_request_token(self) -> str | None:
        """Ask the printer for a token; return an error key on failure."""
        self._client = SnapmakerClient(async_get_clientsession(self.hass), self._host, self._port)
        try:
            self._info = await self._client.async_request_token()
        except SnapmakerError as err:
            LOGGER.debug("Cannot connect to %s:%s: %s", self._host, self._port, err)
            return "cannot_connect"
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for host and port of the printer."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            self._port = user_input[CONF_PORT]
            self._async_abort_entries_match({CONF_HOST: self._host})
            if not (error := await self._async_request_token()):
                return await self.async_step_authorize()
            errors["base"] = error
            suggested = self._host
        else:
            found = await async_discover()
            configured = {entry.data[CONF_HOST] for entry in self._async_current_entries()}
            suggested = next((p.host for p in found if p.host not in configured), None)

        return self.async_show_form(
            step_id="user",
            data_schema=_host_schema(suggested, self._port),
            errors=errors,
        )

    async def _async_wait_for_authorization(self) -> None:
        """Wait until the user accepts the connection on the touchscreen."""
        assert self._client is not None
        async with asyncio.timeout(AUTHORIZATION_TIMEOUT):
            while not await self._client.async_is_authorized():
                await asyncio.sleep(AUTHORIZATION_POLL)

    async def async_step_authorize(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait for the approval on the touchscreen."""
        if self._auth_task is None:
            self._auth_task = self.hass.async_create_task(
                self._async_wait_for_authorization(), eager_start=False
            )
        if not self._auth_task.done():
            return self.async_show_progress(
                step_id="authorize",
                progress_action="wait_for_authorization",
                progress_task=self._auth_task,
            )

        self._auth_error = None
        try:
            await self._auth_task
        except TimeoutError:
            self._auth_error = "authorization_timeout"
        except SnapmakerAuthError:
            self._auth_error = "authorization_refused"
        except SnapmakerError as err:
            LOGGER.debug("Error while waiting for the approval: %s", err)
            self._auth_error = "cannot_connect"
        finally:
            self._auth_task = None

        if self._auth_error:
            return self.async_show_progress_done(next_step_id="authorize_failed")
        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_authorize_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Tell the user the approval failed, and let them try again."""
        if user_input is not None:
            # Refused or lost: start over with a new token. After a timeout the
            # request may still be on the touchscreen, so keep waiting for it.
            if self._auth_error != "authorization_timeout" and (
                error := await self._async_request_token()
            ):
                self._auth_error = error
                return self.async_show_form(step_id="authorize_failed", errors={"base": error})
            return await self.async_step_authorize()
        return self.async_show_form(
            step_id="authorize_failed", errors={"base": self._auth_error or "unknown"}
        )

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Create or update the config entry."""
        assert self._client is not None and self._client.token
        data = {
            CONF_HOST: self._host,
            CONF_PORT: self._port,
            CONF_TOKEN: self._client.token,
        }
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(self._get_reauth_entry(), data_updates=data)
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), data_updates=data
            )
        title = (self._info.series if self._info else None) or DEFAULT_NAME
        return self.async_create_entry(
            title=title,
            data=data,
            options={
                CONF_SCAN_INTERVAL: DEFAULT_SCAN_INTERVAL,
                CONF_KEEP_ALIVE: DEFAULT_KEEP_ALIVE,
            },
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Start a reauthentication when the printer refuses the token."""
        self._host = entry_data[CONF_HOST]
        self._port = entry_data[CONF_PORT]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask the user to be ready at the printer."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if not (error := await self._async_request_token()):
                return await self.async_step_authorize()
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            errors=errors,
            description_placeholders={"host": self._host},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change host or port of the printer."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            self._port = user_input[CONF_PORT]
            if self._host != entry.data[CONF_HOST]:
                self._async_abort_entries_match({CONF_HOST: self._host})
            self._client = SnapmakerClient(
                async_get_clientsession(self.hass),
                self._host,
                self._port,
                entry.data[CONF_TOKEN],
            )
            try:
                self._info = await self._client.async_connect()
            except SnapmakerAuthError:
                # Another printer, or the token is gone: ask for approval.
                if not (error := await self._async_request_token()):
                    return await self.async_step_authorize()
                errors["base"] = error
            except SnapmakerError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_finish()

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_host_schema(
                user_input[CONF_HOST] if user_input else entry.data[CONF_HOST],
                user_input[CONF_PORT] if user_input else entry.data[CONF_PORT],
            ),
            errors=errors,
        )


class SnapmakerOptionsFlow(OptionsFlowWithReload):
    """Options of a Snapmaker 2.0: update interval and keep-alive."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            # Keep options set elsewhere, like the state of the connection switch.
            return self.async_create_entry(data={**self.config_entry.options, **user_input})

        options = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
                ): vol.All(
                    NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=1,
                            unit_of_measurement="s",
                            mode=NumberSelectorMode.BOX,
                        )
                    ),
                    vol.Coerce(int),
                ),
                vol.Required(
                    CONF_KEEP_ALIVE,
                    default=options.get(CONF_KEEP_ALIVE, DEFAULT_KEEP_ALIVE),
                ): bool,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
