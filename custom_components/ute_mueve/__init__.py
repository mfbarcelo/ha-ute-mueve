"""The UTE Mueve integration."""

from __future__ import annotations

import logging
import secrets
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import UteMueveApiClient
from .const import (
    CONF_CI,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    CONF_UNIQUE_KEY,
    DOMAIN,
    STORAGE_KEY_PREFIX,
    STORAGE_VERSION,
)
from .coordinator import UteMueveCoordinator
from .services import async_setup_services

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type UteMueveConfigEntry = ConfigEntry[UteMueveCoordinator]


def _auth_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    return Store(hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}_{entry_id}")


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up UTE Mueve domain actions once."""
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: UteMueveConfigEntry) -> bool:
    """Set up UTE Mueve from a config entry."""
    session = async_get_clientsession(hass)
    store = _auth_store(hass, entry.entry_id)
    stored_raw = await store.async_load()
    stored: dict[str, Any] = dict(stored_raw) if isinstance(stored_raw, dict) else {}
    store_dirty = False

    unique_key = stored.get("unique_key") or entry.data.get(CONF_UNIQUE_KEY)
    if not unique_key:
        unique_key = secrets.token_hex(7)[:13]
        stored["unique_key"] = unique_key
        store_dirty = True

    # Consume one-time auth handoff from initial ConfigFlow setup (avoids duplicate ROPC login)
    pending_auth = hass.data.get(DOMAIN, {}).get("_pending_auth", {}).pop(str(unique_key), None)
    if isinstance(pending_auth, dict):
        if pending_auth.get("refresh_token") and not stored.get("refresh_token"):
            stored["refresh_token"] = pending_auth["refresh_token"]
            store_dirty = True
        if isinstance(pending_auth.get("oauth_config"), dict) and not stored.get("oauth_config"):
            stored["oauth_config"] = pending_auth["oauth_config"]
            store_dirty = True

    # Migrate and permanently scrub legacy CONF_REFRESH_TOKEN from entry.data
    refresh_token: str | None = stored.get("refresh_token")
    if CONF_REFRESH_TOKEN in entry.data:
        if not refresh_token and entry.data.get(CONF_REFRESH_TOKEN):
            refresh_token = str(entry.data[CONF_REFRESH_TOKEN])
            stored["refresh_token"] = refresh_token
            store_dirty = True
        cleaned_data = {k: v for k, v in entry.data.items() if k != CONF_REFRESH_TOKEN}
        hass.config_entries.async_update_entry(entry, data=cleaned_data)

    if store_dirty:
        await store.async_save(stored)

    oauth_config = (
        stored.get("oauth_config")
        if isinstance(stored.get("oauth_config"), dict)
        else None
    )

    async def _handle_refresh_token(new_refresh_token: str | None) -> None:
        if new_refresh_token:
            stored["refresh_token"] = new_refresh_token
        else:
            stored.pop("refresh_token", None)
        await store.async_save(stored)

    async def _handle_oauth_config(new_cfg: dict[str, str]) -> None:
        stored["oauth_config"] = dict(new_cfg)
        await store.async_save(stored)

    api = UteMueveApiClient(
        session=session,
        ci=str(entry.data[CONF_CI]),
        password=str(entry.data[CONF_PASSWORD]),
        refresh_token=stored.get("refresh_token"),
        unique_key=str(unique_key),
        oauth_config=oauth_config,
        on_refresh_token=_handle_refresh_token,
        on_oauth_config=_handle_oauth_config,
    )

    coordinator = UteMueveCoordinator(hass, entry, api)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_setup_services(hass)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: UteMueveConfigEntry) -> bool:
    """Unload a UTE Mueve config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: UteMueveConfigEntry) -> None:
    """Remove persisted token store when a config entry is deleted."""
    await _auth_store(hass, entry.entry_id).async_remove()
