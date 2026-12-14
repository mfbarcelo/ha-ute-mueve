"""Integration-level tests for coordinator, entities, services, diagnostics, and entry lifecycle.

Uses minimal in-memory Home Assistant stubs so the full suite runs fast and
deterministically in CI without requiring a full Home Assistant runtime.
"""

from __future__ import annotations

from datetime import timedelta
from enum import Enum, StrEnum
import importlib
from pathlib import Path
import sys
import types
from typing import Any
import unittest
from zoneinfo import ZoneInfo

import voluptuous as vol

ROOT = Path(__file__).resolve().parents[1]


def _install_ha_stubs() -> None:
    if "homeassistant" in sys.modules:
        return

    ha = types.ModuleType("homeassistant")
    sys.modules["homeassistant"] = ha

    # exceptions
    exc = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        def __init__(
            self,
            *args: Any,
            translation_domain: str | None = None,
            translation_key: str | None = None,
            translation_placeholders: dict[str, str] | None = None,
        ) -> None:
            super().__init__(*args, translation_key or "")
            self.translation_domain = translation_domain
            self.translation_key = translation_key
            self.translation_placeholders = translation_placeholders

    class ConfigEntryAuthFailed(HomeAssistantError):
        pass

    class ServiceValidationError(HomeAssistantError):
        pass

    exc.HomeAssistantError = HomeAssistantError  # type: ignore[attr-defined]
    exc.ConfigEntryAuthFailed = ConfigEntryAuthFailed  # type: ignore[attr-defined]
    exc.ServiceValidationError = ServiceValidationError  # type: ignore[attr-defined]
    sys.modules["homeassistant.exceptions"] = exc

    # const
    const = types.ModuleType("homeassistant.const")

    class Platform(StrEnum):
        SENSOR = "sensor"
        BINARY_SENSOR = "binary_sensor"

    class EntityCategory(StrEnum):
        DIAGNOSTIC = "diagnostic"
        CONFIG = "config"

    class UnitOfEnergy(StrEnum):
        KILO_WATT_HOUR = "kWh"

    const.Platform = Platform  # type: ignore[attr-defined]
    const.EntityCategory = EntityCategory  # type: ignore[attr-defined]
    const.UnitOfEnergy = UnitOfEnergy  # type: ignore[attr-defined]
    const.PERCENTAGE = "%"  # type: ignore[attr-defined]
    sys.modules["homeassistant.const"] = const

    # config_entries
    ce = types.ModuleType("homeassistant.config_entries")

    class ConfigEntryState(Enum):
        LOADED = "loaded"
        NOT_LOADED = "not_loaded"

    class ConfigEntry:
        def __class_getitem__(cls, item: Any) -> type:
            return cls

        def __init__(
            self,
            entry_id: str,
            title: str,
            data: dict[str, Any],
            options: dict[str, Any] | None = None,
            state: ConfigEntryState = ConfigEntryState.LOADED,
        ) -> None:
            self.entry_id = entry_id
            self.title = title
            self.data = dict(data)
            self.options = dict(options or {})
            self.state = state
            self.runtime_data: Any = None
            self.reauth_started = False
            self._update_listeners: list[Any] = []
            self._unload_callbacks: list[Any] = []

        def add_update_listener(self, fn: Any) -> Any:
            self._update_listeners.append(fn)
            return lambda: None

        def async_on_unload(self, fn: Any) -> None:
            self._unload_callbacks.append(fn)

        def async_start_reauth(self, hass: Any) -> None:
            self.reauth_started = True

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs: Any) -> None:
            super().__init_subclass__()

    class OptionsFlow:
        def __init__(self) -> None:
            self.config_entry: Any = None
            self.hass: Any = None

        def async_create_entry(self, *, data: dict[str, Any]) -> dict[str, Any]:
            return {"type": "create_entry", "data": data}

    ce.ConfigEntry = ConfigEntry  # type: ignore[attr-defined]
    ce.ConfigEntryState = ConfigEntryState  # type: ignore[attr-defined]
    ce.ConfigFlow = ConfigFlow  # type: ignore[attr-defined]
    ce.ConfigFlowResult = dict  # type: ignore[attr-defined]
    ce.OptionsFlow = OptionsFlow  # type: ignore[attr-defined]
    sys.modules["homeassistant.config_entries"] = ce

    # core
    core = types.ModuleType("homeassistant.core")

    class SupportsResponse(Enum):
        NONE = "none"
        OPTIONAL = "optional"
        ONLY = "only"

    class ServiceCall:
        def __init__(self, data: dict[str, Any]) -> None:
            self.data = data

    class _ServicesRegistry:
        def __init__(self) -> None:
            self._handlers: dict[tuple[str, str], tuple[Any, Any]] = {}

        def has_service(self, domain: str, service: str) -> bool:
            return (domain, service) in self._handlers

        def async_register(
            self,
            domain: str,
            service: str,
            handler: Any,
            schema: Any = None,
            supports_response: Any = None,
        ) -> None:
            self._handlers[(domain, service)] = (handler, schema)

        async def async_call(self, domain: str, service: str, data: dict[str, Any]) -> Any:
            handler, schema = self._handlers[(domain, service)]
            validated = schema(data) if schema else data
            return await handler(ServiceCall(validated))

    class _ConfigEntriesManager:
        def __init__(self) -> None:
            self._entries: dict[str, list[ConfigEntry]] = {}
            self.reloaded_ids: list[str] = []

        def add(self, domain: str, entry: ConfigEntry) -> None:
            self._entries.setdefault(domain, []).append(entry)

        def async_entries(self, domain: str) -> list[ConfigEntry]:
            return list(self._entries.get(domain, []))

        def async_update_entry(self, entry: ConfigEntry, *, data: dict[str, Any]) -> None:
            entry.data = dict(data)

        async def async_reload(self, entry_id: str) -> None:
            self.reloaded_ids.append(entry_id)

        async def async_forward_entry_setups(self, entry: Any, platforms: Any) -> None:
            return None

        async def async_unload_platforms(self, entry: Any, platforms: Any) -> bool:
            return True

    class HomeAssistant:
        def __init__(self) -> None:
            self.services = _ServicesRegistry()
            self.config_entries = _ConfigEntriesManager()
            self.data: dict[str, Any] = {}
            self._stores: dict[str, Any] = {}
            self.created_tasks: list[Any] = []

        def async_create_task(self, coro: Any) -> Any:
            self.created_tasks.append(coro)
            return coro

    core.HomeAssistant = HomeAssistant  # type: ignore[attr-defined]
    core.ServiceCall = ServiceCall  # type: ignore[attr-defined]
    core.ServiceResponse = dict  # type: ignore[attr-defined]
    core.SupportsResponse = SupportsResponse  # type: ignore[attr-defined]
    core.callback = lambda fn: fn  # type: ignore[attr-defined]
    sys.modules["homeassistant.core"] = core

    # helpers
    helpers = types.ModuleType("homeassistant.helpers")
    sys.modules["homeassistant.helpers"] = helpers

    cv = types.ModuleType("homeassistant.helpers.config_validation")
    cv.string = str  # type: ignore[attr-defined]
    cv.boolean = bool  # type: ignore[attr-defined]
    cv.config_entry_only_config_schema = lambda domain: (lambda cfg: cfg)  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.config_validation"] = cv

    typing_mod = types.ModuleType("homeassistant.helpers.typing")
    typing_mod.ConfigType = dict  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.typing"] = typing_mod

    aio_helper = types.ModuleType("homeassistant.helpers.aiohttp_client")
    aio_helper.async_get_clientsession = lambda hass: object()  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.aiohttp_client"] = aio_helper

    storage = types.ModuleType("homeassistant.helpers.storage")

    class Store:
        def __class_getitem__(cls, item: Any) -> type:
            return cls

        def __init__(self, hass: HomeAssistant, version: int, key: str) -> None:
            self._hass = hass
            self._key = key

        async def async_load(self) -> Any:
            return self._hass._stores.get(self._key)

        async def async_save(self, data: Any) -> None:
            self._hass._stores[self._key] = data

        async def async_remove(self) -> None:
            self._hass._stores.pop(self._key, None)

    storage.Store = Store  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.storage"] = storage

    dr = types.ModuleType("homeassistant.helpers.device_registry")

    class DeviceEntryType(StrEnum):
        SERVICE = "service"

    class DeviceInfo(dict):
        pass

    dr.DeviceEntryType = DeviceEntryType  # type: ignore[attr-defined]
    dr.DeviceInfo = DeviceInfo  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.device_registry"] = dr

    ep = types.ModuleType("homeassistant.helpers.entity_platform")
    ep.AddEntitiesCallback = Any  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.entity_platform"] = ep

    sel = types.ModuleType("homeassistant.helpers.selector")
    for name in (
        "NumberSelector",
        "NumberSelectorConfig",
        "NumberSelectorMode",
        "TextSelector",
        "TextSelectorConfig",
        "TextSelectorType",
    ):
        setattr(
            sel,
            name,
            type(
                name,
                (),
                {
                    "__init__": lambda self, *a, **kw: None,
                    "__call__": lambda self, v: v,
                    "BOX": "box",
                    "TEXT": "text",
                    "PASSWORD": "password",
                },
            ),
        )
    sys.modules["homeassistant.helpers.selector"] = sel

    uc = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(HomeAssistantError):
        def __init__(self, *args: Any, retry_after: float | None = None, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self.retry_after = retry_after

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item: Any) -> type:
            return cls

        def __init__(
            self,
            hass: Any,
            logger: Any,
            *,
            name: str,
            update_interval: timedelta,
            config_entry: Any = None,
        ) -> None:
            self.hass = hass
            self.name = name
            self.update_interval = update_interval
            self.config_entry = config_entry
            self.data: Any = None
            self.last_update_success = True
            self._listeners: list[Any] = []

        async def async_config_entry_first_refresh(self) -> None:
            self.data = await self._async_update_data()

        def async_add_listener(self, fn: Any) -> Any:
            self._listeners.append(fn)
            return lambda: self._listeners.remove(fn) if fn in self._listeners else None

        async def async_request_refresh(self) -> None:
            self.refresh_requested = True

        def notify_listeners(self) -> None:
            for fn in list(self._listeners):
                fn()

    class CoordinatorEntity:
        def __class_getitem__(cls, item: Any) -> type:
            return cls

        def __init__(self, coordinator: DataUpdateCoordinator) -> None:
            self.coordinator = coordinator

        @property
        def available(self) -> bool:
            return self.coordinator.last_update_success

    uc.DataUpdateCoordinator = DataUpdateCoordinator  # type: ignore[attr-defined]
    uc.CoordinatorEntity = CoordinatorEntity  # type: ignore[attr-defined]
    uc.UpdateFailed = UpdateFailed  # type: ignore[attr-defined]
    sys.modules["homeassistant.helpers.update_coordinator"] = uc

    # components
    comp = types.ModuleType("homeassistant.components")
    sys.modules["homeassistant.components"] = comp

    sensor_mod = types.ModuleType("homeassistant.components.sensor")

    class SensorDeviceClass(StrEnum):
        ENERGY = "energy"
        MONETARY = "monetary"

    class SensorStateClass(StrEnum):
        TOTAL = "total"
        TOTAL_INCREASING = "total_increasing"
        MEASUREMENT = "measurement"

    class SensorEntity:
        pass

    from dataclasses import dataclass

    @dataclass(frozen=True, kw_only=True)
    class SensorEntityDescription:
        key: str
        translation_key: str | None = None
        device_class: Any = None
        native_unit_of_measurement: Any = None
        state_class: Any = None
        suggested_display_precision: int | None = None
        icon: str | None = None

    sensor_mod.SensorDeviceClass = SensorDeviceClass  # type: ignore[attr-defined]
    sensor_mod.SensorStateClass = SensorStateClass  # type: ignore[attr-defined]
    sensor_mod.SensorEntity = SensorEntity  # type: ignore[attr-defined]
    sensor_mod.SensorEntityDescription = SensorEntityDescription  # type: ignore[attr-defined]
    sys.modules["homeassistant.components.sensor"] = sensor_mod

    bs_mod = types.ModuleType("homeassistant.components.binary_sensor")

    class BinarySensorDeviceClass(StrEnum):
        BATTERY_CHARGING = "battery_charging"

    class BinarySensorEntity:
        pass

    bs_mod.BinarySensorDeviceClass = BinarySensorDeviceClass  # type: ignore[attr-defined]
    bs_mod.BinarySensorEntity = BinarySensorEntity  # type: ignore[attr-defined]
    sys.modules["homeassistant.components.binary_sensor"] = bs_mod

    diag_mod = types.ModuleType("homeassistant.components.diagnostics")

    def async_redact_data(data: Any, to_redact: set[str]) -> Any:
        if isinstance(data, dict):
            return {
                k: ("**REDACTED**" if k in to_redact else async_redact_data(v, to_redact))
                for k, v in data.items()
            }
        if isinstance(data, list):
            return [async_redact_data(item, to_redact) for item in data]
        return data

    diag_mod.async_redact_data = async_redact_data  # type: ignore[attr-defined]
    sys.modules["homeassistant.components.diagnostics"] = diag_mod


if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Ensure aiohttp stub is present before importing integration
if "aiohttp" not in sys.modules:
    import tests.test_api  # noqa: F401

_install_ha_stubs()

ute_init = importlib.import_module("custom_components.ute_mueve")
ute_api = importlib.import_module("custom_components.ute_mueve.api")
ute_const = importlib.import_module("custom_components.ute_mueve.const")
ute_cfg = importlib.import_module("custom_components.ute_mueve.config_flow")
ute_coord = importlib.import_module("custom_components.ute_mueve.coordinator")
ute_diag = importlib.import_module("custom_components.ute_mueve.diagnostics")
ute_models = importlib.import_module("custom_components.ute_mueve.models")
ute_sensor = importlib.import_module("custom_components.ute_mueve.sensor")
ute_bs = importlib.import_module("custom_components.ute_mueve.binary_sensor")
ute_services = importlib.import_module("custom_components.ute_mueve.services")

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers.update_coordinator import UpdateFailed


class _FakeApi:
    def __init__(self, cards: list[Any] | None = None) -> None:
        self.ci = "12345672"
        self.auth_failed = False
        self.cards = cards if cards is not None else []
        self.accounts = [ute_models.UteMueveAccount("9876543210", "Particular", ("AC00001",))]
        self.networks = [ute_models.UteMueveNetwork("PUBLIC", "Pública", "CargaME")]
        self.remote_charge: Any = None
        self.card_calls = 0
        self.renew_calls: list[tuple[list[str], str, str]] = []
        self.renew_handler: Any = None
        self.fail_auth = False
        self.fail_rate_limit = False

    async def async_get_cards(self) -> list[Any]:
        if self.fail_auth:
            raise ute_api.UteMueveAuthError("bad creds")
        if self.fail_rate_limit:
            raise ute_api.UteMueveRateLimitError("429", retry_after=42.0)
        self.card_calls += 1
        return list(self.cards)

    async def async_get_card_accounts(self) -> list[Any]:
        return list(self.accounts)

    async def async_get_networks(self) -> list[Any]:
        return list(self.networks)

    async def async_get_active_remote_charge(self) -> Any:
        return self.remote_charge

    async def async_get_renew_energy(
        self, card_ids: list[str], start_date: str, end_date: str
    ) -> Any:
        if self.fail_auth:
            raise ute_api.UteMueveAuthError("bad creds")
        self.renew_calls.append((list(card_ids), start_date, end_date))
        if self.renew_handler:
            return self.renew_handler(card_ids, start_date, end_date)
        return ute_models.UteMueveEnergySummary(
            start_date=start_date,
            end_date=end_date,
            has_data=True,
            wh=15000.0,
            renewable_wh=12000.0,
            cost_uyu=270.0,
        )

    async def async_find_nearest_station(
        self, latitude: float, longitude: float, max_distance_m: float = 500.0, force_refresh: bool = False
    ) -> tuple[Any, float | None, int]:
        st = ute_models.UteMueveStation(
            station_id="3", name="Estación Test", lat=-34.885, lng=-56.195, network="PUBLIC"
        )
        return st, 12.34, 275


class TestIntegrationModules(unittest.IsolatedAsyncioTestCase):
    async def test_coordinator_zero_cards_caches_metadata_and_transient_null_guard(self) -> None:
        hass = HomeAssistant()
        entry = ConfigEntry("entry-1", "UTE Mueve (****5672)", {"ci": "12345672", "password": "pw"})
        api = _FakeApi(cards=[])
        coord = ute_coord.UteMueveCoordinator(hass, entry, api)  # type: ignore[arg-type]

        data1 = await coord._async_update_data()
        coord.data = data1
        self.assertEqual(api.card_calls, 1)
        self.assertEqual(data1.cards, {})
        # Second poll within 6h must NOT re-fetch metadata even with 0 cards
        await coord._async_update_data()
        self.assertEqual(api.card_calls, 1)

        # Now test transient data:null guard with 1 card
        api2 = _FakeApi(cards=[ute_models.UteMueveCard("AC00001", "Auto 1", "Habilitada")])
        coord2 = ute_coord.UteMueveCoordinator(hass, entry, api2)  # type: ignore[arg-type]
        first = await coord2._async_update_data()
        coord2.data = first
        self.assertEqual(first.card_metrics["AC00001"].year.kwh, 15.0)

        # Simulate transient data:null mid-year -> must keep 15.0 kWh, NOT drop to 0.0!
        api2.renew_handler = lambda cids, s, e: ute_models.UteMueveEnergySummary(
            start_date=s, end_date=e, has_data=False
        )
        second = await coord2._async_update_data()
        self.assertEqual(second.card_metrics["AC00001"].year.kwh, 15.0)
        self.assertTrue(second.card_metrics["AC00001"].year.has_data)

    async def test_coordinator_maps_auth_and_rate_limit_errors(self) -> None:
        hass = HomeAssistant()
        entry = ConfigEntry("entry-1", "UTE Mueve (****5672)", {"ci": "12345672", "password": "pw"})

        api_auth = _FakeApi()
        api_auth.fail_auth = True
        coord_auth = ute_coord.UteMueveCoordinator(hass, entry, api_auth)  # type: ignore[arg-type]
        with self.assertRaises(ConfigEntryAuthFailed) as ctx:
            await coord_auth._async_update_data()
        self.assertEqual(ctx.exception.translation_key, "auth_failed")

        api_rl = _FakeApi()
        api_rl.fail_rate_limit = True
        coord_rl = ute_coord.UteMueveCoordinator(hass, entry, api_rl)  # type: ignore[arg-type]
        with self.assertRaises(UpdateFailed) as ctx2:
            await coord_rl._async_update_data()
        self.assertEqual(ctx2.exception.translation_key, "rate_limited")
        self.assertEqual(ctx2.exception.retry_after, 42.0)

    async def test_sensors_last_reset_shared_card_isolation_and_dynamic_discovery(self) -> None:
        hass = HomeAssistant()
        entry1 = ConfigEntry("entry-1", "UTE Mueve (****5672)", {"ci": "12345672", "password": "pw"})
        entry2 = ConfigEntry("entry-2", "UTE Mueve (****9999)", {"ci": "99999999", "password": "pw"})
        shared_card = ute_models.UteMueveCard("AC00001", "Auto Compartido", "Habilitada", shared=True)

        api1 = _FakeApi(cards=[shared_card])
        api2 = _FakeApi(cards=[shared_card])
        c1 = ute_coord.UteMueveCoordinator(hass, entry1, api1)  # type: ignore[arg-type]
        c2 = ute_coord.UteMueveCoordinator(hass, entry2, api2)  # type: ignore[arg-type]
        c1.data = await c1._async_update_data()
        c2.data = await c2._async_update_data()
        entry1.runtime_data = c1
        entry2.runtime_data = c2

        added1: list[Any] = []
        added2: list[Any] = []
        await ute_sensor.async_setup_entry(hass, entry1, added1.extend)
        await ute_sensor.async_setup_entry(hass, entry2, added2.extend)

        uids1 = {e._attr_unique_id for e in added1}
        uids2 = {e._attr_unique_id for e in added2}
        # Zero unique_id collisions even when sharing the exact same RFID card!
        self.assertTrue(uids1.isdisjoint(uids2))

        # Check last_reset on cost & energy sensors is Uruguay timezone midnight
        cost_month = next(e for e in added1 if e._attr_unique_id.endswith("_cost_month"))
        self.assertIsNotNone(cost_month.last_reset)
        self.assertEqual(cost_month.last_reset.tzinfo, ZoneInfo("America/Montevideo"))
        self.assertEqual(cost_month.last_reset.hour, 0)

        # Ensure raw account_id is NOT exposed in state attributes
        status_sensor = next(e for e in added1 if e._attr_unique_id.endswith("_card_status"))
        self.assertNotIn("account_id", status_sensor.extra_state_attributes)
        net_sensor = next(e for e in added1 if e._attr_unique_id.endswith("_enabled_networks"))
        self.assertNotIn("accounts", net_sensor.extra_state_attributes)

        # Dynamic card discovery: adding a 2nd card automatically registers its entities + account totals
        new_card = ute_models.UteMueveCard("AC00002", "Segundo Auto", "Habilitada")
        api1.cards.append(new_card)
        c1._metadata_fetched_at = 0.0
        c1.data = await c1._async_update_data()
        c1.notify_listeners()
        self.assertTrue(any("ac00002_energy_month" in e._attr_unique_id for e in added1))
        self.assertTrue(any("_total_energy_month" in e._attr_unique_id for e in added1))

        # Removing a card marks its entities unavailable
        c1.data.cards.pop("AC00002")
        c2_status = next(e for e in added1 if e._attr_unique_id.endswith("ac00002_card_status"))
        self.assertFalse(c2_status.available)

    async def test_services_validation_idor_and_reauth_trigger(self) -> None:
        hass = HomeAssistant()
        entry = ConfigEntry("entry-1", "UTE Mueve (****5672)", {"ci": "12345672", "password": "pw"})
        api = _FakeApi(cards=[ute_models.UteMueveCard("AC00001", "EV", "Habilitada")])
        coord = ute_coord.UteMueveCoordinator(hass, entry, api)  # type: ignore[arg-type]
        coord.data = await coord._async_update_data()
        entry.runtime_data = coord
        hass.config_entries.add(ute_const.DOMAIN, entry)
        ute_services.async_setup_services(hass)

        # Valid call works
        res = await hass.services.async_call(
            ute_const.DOMAIN,
            ute_const.SERVICE_GET_ENERGY_SUMMARY,
            {"start_date": "2026-11-01", "end_date": "2026-11-30"},
        )
        self.assertEqual(res["kwh"], 15.0)
        self.assertEqual(res["card_ids"], ["AC00001"])

        # Reject invalid calendar date (Feb 31) and ISO week dates
        with self.assertRaises(vol.Invalid):
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_GET_ENERGY_SUMMARY,
                {"start_date": "2026-02-31", "end_date": "2026-03-01"},
            )
        with self.assertRaises(vol.Invalid):
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_GET_ENERGY_SUMMARY,
                {"start_date": "2026-W01-1", "end_date": "2026-11-30"},
            )

        # Reject inverted date range and inverted same-day timestamps
        with self.assertRaises(ServiceValidationError) as ctx_range:
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_GET_ENERGY_SUMMARY,
                {"start_date": "2026-12-10", "end_date": "2026-12-01"},
            )
        self.assertEqual(ctx_range.exception.translation_key, "invalid_date_range")
        with self.assertRaises(ServiceValidationError):
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_GET_ENERGY_SUMMARY,
                {"start_date": "2026-12-10T23:00:00", "end_date": "2026-12-10T08:00:00"},
            )

        # Reject third-party card ID (IDOR protection)
        with self.assertRaises(ServiceValidationError) as ctx_idor:
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_GET_ENERGY_SUMMARY,
                {"start_date": "2026-11-01", "end_date": "2026-11-30", "card_ids": ["AC_OTHER"]},
            )
        self.assertEqual(ctx_idor.exception.translation_key, "invalid_card_ids")

        # Reject NaN and boolean coordinates
        with self.assertRaises(vol.Invalid):
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_FIND_NEAREST_STATION,
                {"latitude": float("nan"), "longitude": -56.19},
            )
        with self.assertRaises(vol.Invalid):
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_FIND_NEAREST_STATION,
                {"latitude": True, "longitude": -56.19},
            )

        # Auth failure triggers reauth
        api.fail_auth = True
        with self.assertRaises(HomeAssistantError):
            await hass.services.async_call(
                ute_const.DOMAIN,
                ute_const.SERVICE_GET_ENERGY_SUMMARY,
                {"start_date": "2026-11-01", "end_date": "2026-11-30"},
            )
        self.assertTrue(entry.reauth_started)

    async def test_options_flow_updates_interval_and_reschedules_without_reload(self) -> None:
        hass = HomeAssistant()
        entry = ConfigEntry(
            "entry-1",
            "UTE Mueve (****5672)",
            {"ci": "12345672", "password": "pw"},
            options={"scan_interval": 45},
        )
        coord = ute_coord.UteMueveCoordinator(hass, entry, _FakeApi())  # type: ignore[arg-type]
        entry.runtime_data = coord

        flow = ute_cfg.UteMueveOptionsFlowHandler()
        flow.hass = hass
        flow.config_entry = entry
        result = await flow.async_step_init({"scan_interval": 15})
        self.assertEqual(result["data"]["scan_interval"], 15)
        self.assertEqual(coord.update_interval, timedelta(minutes=15))
        self.assertEqual(hass.config_entries.reloaded_ids, [])
        self.assertEqual(len(hass.created_tasks), 1)
        await hass.created_tasks[0]
        self.assertTrue(getattr(coord, "refresh_requested", False))

    async def test_diagnostics_redacts_all_pii_and_card_keys(self) -> None:
        hass = HomeAssistant()
        entry = ConfigEntry(
            "entry-1",
            "UTE Mueve (****5672)",
            {"ci": "12345672", "password": "secret-password", "unique_key": "abc123"},
        )
        api = _FakeApi(cards=[ute_models.UteMueveCard("AC99999", "Mi Auto Secreto", "Habilitada")])
        coord = ute_coord.UteMueveCoordinator(hass, entry, api)  # type: ignore[arg-type]
        coord.data = await coord._async_update_data()
        entry.runtime_data = coord

        diag = await ute_diag.async_get_config_entry_diagnostics(hass, entry)
        dumped = str(diag)
        for sensitive in ("12345672", "secret-password", "AC99999", "Mi Auto Secreto", "9876543210", "5672"):
            self.assertNotIn(sensitive, dumped)
        self.assertIn("card_1", diag["data"]["cards"])


if __name__ == "__main__":
    unittest.main()
