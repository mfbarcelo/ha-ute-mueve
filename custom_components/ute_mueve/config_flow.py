"""Config flow, reauth, reconfigure, and options flow for UTE Mueve."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
import logging
import secrets
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.storage import Store
import voluptuous as vol

from .api import (
    UteMueveApiClient,
    UteMueveApiError,
    UteMueveAuthError,
    UteMueveConnectionError,
    UteMueveRateLimitError,
)
from .const import (
    CONF_CI,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    CONF_SCAN_INTERVAL,
    CONF_UNIQUE_KEY,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    MIN_SCAN_INTERVAL_MINUTES,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
)
from .coordinator import clamp_scan_minutes
from .models import hash_ci, is_valid_uruguayan_ci, mask_ci, normalize_ci

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CI): TextSelector(
            TextSelectorConfig(type=TextSelectorType.TEXT)
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)

PASSWORD_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


class UteMueveConfigFlow(ConfigFlow, domain=DOMAIN):  # type: ignore[call-arg]
    """Handle a config flow for UTE Mueve."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return UteMueveOptionsFlowHandler()

    async def _async_validate_credentials(
        self,
        ci: str,
        password: str,
        unique_key: str,
    ) -> tuple[UteMueveApiClient | None, str | None]:
        """Validate credentials against UTE IdentityServer + UTE Mueve API."""
        session = async_get_clientsession(self.hass)
        client = UteMueveApiClient(
            session=session,
            ci=ci,
            password=password,
            unique_key=unique_key,
        )
        try:
            await client.async_authenticate(force_password=True)
            await client.async_get_cards()
        except UteMueveAuthError:
            return None, "invalid_auth"
        except UteMueveRateLimitError:
            return None, "rate_limited"
        except (UteMueveConnectionError, UteMueveApiError):
            return None, "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error during UTE Mueve authentication")
            return None, "unknown"
        return client, None

    async def _async_save_entry_auth(
        self,
        entry_id: str,
        unique_key: str,
        refresh_token: str | None,
        oauth_config: dict[str, str] | None,
    ) -> None:
        store: Store[dict[str, Any]] = Store(
            self.hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}_{entry_id}"
        )
        stored_raw = await store.async_load()
        stored: dict[str, Any] = dict(stored_raw) if isinstance(stored_raw, dict) else {}
        stored["unique_key"] = unique_key
        if refresh_token:
            stored["refresh_token"] = refresh_token
        else:
            stored.pop("refresh_token", None)
        if oauth_config:
            stored["oauth_config"] = dict(oauth_config)
        await store.async_save(stored)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}
        suggested_ci = ""

        if user_input is not None:
            raw_ci = str(user_input.get(CONF_CI, ""))
            suggested_ci = raw_ci
            password = str(user_input.get(CONF_PASSWORD, ""))
            ci = normalize_ci(raw_ci)

            if not is_valid_uruguayan_ci(ci):
                errors[CONF_CI] = "invalid_ci"
            else:
                await self.async_set_unique_id(hash_ci(ci))
                self._abort_if_unique_id_configured()

                unique_key = secrets.token_hex(7)[:13]
                client, error_key = await self._async_validate_credentials(
                    ci, password, unique_key
                )
                if error_key:
                    errors["base"] = error_key
                elif client is not None:
                    # Hand off acquired tokens in memory so first async_setup_entry avoids a 2nd ROPC login
                    pending = self.hass.data.setdefault(DOMAIN, {}).setdefault(
                        "_pending_auth", {}
                    )
                    pending[unique_key] = {
                        "refresh_token": client.refresh_token,
                        "oauth_config": client.oauth_config,
                    }
                    data: dict[str, Any] = {
                        CONF_CI: ci,
                        CONF_PASSWORD: password,
                        CONF_UNIQUE_KEY: unique_key,
                    }
                    return self.async_create_entry(
                        title=f"UTE Mueve ({mask_ci(ci)})",
                        data=data,
                    )

        schema = (
            self.add_suggested_values_to_schema(USER_SCHEMA, {CONF_CI: suggested_ci})
            if suggested_ci
            else USER_SCHEMA
        )
        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle re-authentication when stored credentials or tokens expire."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm new password for existing UTE Mueve config entry."""
        reauth_entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        ci = str(reauth_entry.data[CONF_CI])

        if user_input is not None:
            password = str(user_input.get(CONF_PASSWORD, ""))
            unique_key = str(
                reauth_entry.data.get(CONF_UNIQUE_KEY) or secrets.token_hex(7)[:13]
            )
            client, error_key = await self._async_validate_credentials(
                ci, password, unique_key
            )
            if error_key:
                errors["base"] = error_key
            elif client is not None:
                await self._async_save_entry_auth(
                    reauth_entry.entry_id,
                    unique_key,
                    client.refresh_token,
                    client.oauth_config,
                )
                cleaned = {
                    k: v
                    for k, v in reauth_entry.data.items()
                    if k != CONF_REFRESH_TOKEN
                }
                cleaned[CONF_PASSWORD] = password
                cleaned[CONF_UNIQUE_KEY] = unique_key
                return self.async_update_reload_and_abort(
                    reauth_entry,
                    data=cleaned,
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=PASSWORD_SCHEMA,
            description_placeholders={"ci_masked": mask_ci(ci)},
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Allow proactively updating password without waiting for auth failure."""
        reconfigure_entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        ci = str(reconfigure_entry.data[CONF_CI])

        if user_input is not None:
            password = str(user_input.get(CONF_PASSWORD, ""))
            unique_key = str(
                reconfigure_entry.data.get(CONF_UNIQUE_KEY) or secrets.token_hex(7)[:13]
            )
            client, error_key = await self._async_validate_credentials(
                ci, password, unique_key
            )
            if error_key:
                errors["base"] = error_key
            elif client is not None:
                await self._async_save_entry_auth(
                    reconfigure_entry.entry_id,
                    unique_key,
                    client.refresh_token,
                    client.oauth_config,
                )
                cleaned = {
                    k: v
                    for k, v in reconfigure_entry.data.items()
                    if k != CONF_REFRESH_TOKEN
                }
                cleaned[CONF_PASSWORD] = password
                cleaned[CONF_UNIQUE_KEY] = unique_key
                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data=cleaned,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=PASSWORD_SCHEMA,
            description_placeholders={"ci_masked": mask_ci(ci)},
            errors=errors,
        )


class UteMueveOptionsFlowHandler(OptionsFlow):
    """Handle UTE Mueve integration options without tearing down the integration."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        if user_input is not None:
            minutes = clamp_scan_minutes(user_input[CONF_SCAN_INTERVAL])
            if self.config_entry.state is ConfigEntryState.LOADED:
                coordinator = getattr(self.config_entry, "runtime_data", None)
                if coordinator is not None:
                    new_interval = timedelta(minutes=minutes)
                    if coordinator.update_interval != new_interval:
                        coordinator.update_interval = new_interval
                        self.hass.async_create_task(coordinator.async_request_refresh())
            return self.async_create_entry(
                data={CONF_SCAN_INTERVAL: minutes},
            )

        current_interval = clamp_scan_minutes(
            self.config_entry.options.get(
                CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES
            )
        )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=current_interval,
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL_MINUTES,
                        max=MAX_SCAN_INTERVAL_MINUTES,
                        step=5,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="min",
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
