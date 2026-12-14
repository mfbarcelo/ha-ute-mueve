"""Async unit tests for UteMueveApiClient (security, resilience, and endpoints)."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
from pathlib import Path
import sys
import time
import types
from typing import Any
import unittest

ROOT = Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "ute_mueve"


def _ensure_fake_aiohttp() -> None:
    if "aiohttp" in sys.modules:
        return
    fake = types.ModuleType("aiohttp")

    class ClientError(Exception):
        pass

    class BasicAuth:
        def __init__(self, login: str, password: str = "") -> None:
            self.login = login
            self.password = password

    class ClientTimeout:
        def __init__(self, total: float | None = None) -> None:
            self.total = total

    class ClientSession:
        pass

    class ClientResponse:
        pass

    fake.ClientError = ClientError  # type: ignore[attr-defined]
    fake.BasicAuth = BasicAuth  # type: ignore[attr-defined]
    fake.ClientTimeout = ClientTimeout  # type: ignore[attr-defined]
    fake.ClientSession = ClientSession  # type: ignore[attr-defined]
    fake.ClientResponse = ClientResponse  # type: ignore[attr-defined]
    sys.modules["aiohttp"] = fake


def _load_pkg_module(mod_name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(mod_name, file_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


_ensure_fake_aiohttp()
if "ute_mueve_pkg" not in sys.modules:
    pkg = types.ModuleType("ute_mueve_pkg")
    pkg.__path__ = [str(PKG_DIR)]  # type: ignore[attr-defined]
    sys.modules["ute_mueve_pkg"] = pkg

const_mod = _load_pkg_module("ute_mueve_pkg.const", PKG_DIR / "const.py")
models_mod = _load_pkg_module("ute_mueve_pkg.models", PKG_DIR / "models.py")
api_mod = _load_pkg_module("ute_mueve_pkg.api", PKG_DIR / "api.py")


def _make_jwt(exp_offset_s: int = 3600) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
    payload_bytes = json.dumps({"exp": int(time.time()) + exp_offset_s}).encode()
    payload = base64.urlsafe_b64encode(payload_bytes).decode().rstrip("=")
    return f"{header}.{payload}.sig"


class _FakeResponse:
    def __init__(
        self, status: int, body: Any, headers: dict[str, str] | None = None
    ) -> None:
        self.status = status
        self._body = body
        self.headers = headers or {}

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: Any) -> None:
        return None

    async def read(self) -> bytes:
        if isinstance(self._body, bytes):
            return self._body
        if isinstance(self._body, str):
            return self._body.encode("utf-8")
        return json.dumps(self._body).encode("utf-8")


class _FakeSession:
    def __init__(self, handler) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []

    def post(self, url: str, **kwargs: Any) -> _FakeResponse:
        return self.request("POST", url, **kwargs)

    def request(self, method: str, url: str, **kwargs: Any) -> _FakeResponse:
        call = {"method": method, "url": url, **kwargs}
        self.calls.append(call)
        res = self._handler(call)
        if len(res) == 3:
            return _FakeResponse(res[0], res[1], res[2])
        return _FakeResponse(res[0], res[1])


def _ok_bootstrap() -> tuple[int, dict[str, Any]]:
    return 200, {
        "oAuthConfiguration": {
            "authority": "https://identityserver.ute.com.uy",
            "client": "customers_mobile_app",
            "secret": "test-secret",
        }
    }


class TestUteMueveApiClient(unittest.IsolatedAsyncioTestCase):
    async def test_validate_identity_authority_rejects_untrusted_urls(self) -> None:
        self.assertEqual(
            api_mod.validate_identity_authority("https://identityserver.ute.com.uy/"),
            "https://identityserver.ute.com.uy",
        )
        for bad in (
            "http://identityserver.ute.com.uy",
            "https://evil.example.com",
            "https://127.0.0.1",
            "https://user:pass@identityserver.ute.com.uy",
            "https://identityserver.ute.com.uy:8443",
            "https://identityserver.ute.com.uy:abc",
            "https://identityserver.ute.com.uy/;param=1",
            "https://identityserver.ute.com.uy/extra",
            "https://identityserver.ute.com.uy.evil.com",
        ):
            with self.assertRaises(api_mod.UteMueveApiError):
                api_mod.validate_identity_authority(bad)

    async def test_bootstrap_login_refresh_and_user_endpoints(self) -> None:
        rotated_tokens: list[str | None] = []
        saved_cfgs: list[dict[str, str]] = []

        async def on_refresh(tok: str | None) -> None:
            rotated_tokens.append(tok)

        async def on_cfg(cfg: dict[str, str]) -> None:
            saved_cfgs.append(cfg)

        def handler(call: dict[str, Any]) -> tuple[int, Any]:
            url = call["url"]
            if url.endswith("/customers/setup"):
                return _ok_bootstrap()
            if url.endswith("/connect/token"):
                grant = call["data"]["grant_type"]
                if grant == "password":
                    return 200, {
                        "access_token": _make_jwt(3600),
                        "refresh_token": "rt-1",
                        "expires_in": 3600,
                    }
                return 200, {
                    "access_token": _make_jwt(3600),
                    "refresh_token": "rt-2",
                    "expires_in": 3600,
                }
            if "/card/12345672" in url:
                return 200, {
                    "data": [
                        {
                            "cardId": "AC99999",
                            "alias": "EV Demo",
                            "status": "Habilitada",
                            "statusDate": "2026-01-10T00:00:00",
                            "owner": True,
                            "cardUseType": 1,
                            "cardUseTypeDesc": "Particular",
                            "shared": False,
                        }
                    ],
                    "success": True,
                }
            if url.endswith("/card/accounts/"):
                return 200, {
                    "data": [
                        {
                            "accountId": "111222333",
                            "uso": "Particular",
                            "cardData": [{"cardId": "AC99999"}],
                        }
                    ],
                    "success": True,
                }
            if "/network/12345672" in url:
                return 200, {
                    "data": [
                        {"networkId": "PUBLIC", "networkDesc": "Pública", "source": "CargaME"},
                        {"networkId": "ONE", "networkDesc": "eOne", "source": "EMSP"},
                    ],
                    "success": True,
                }
            if "/remotecharge/user/12345672" in url:
                return 200, {"data": None, "success": True}
            if url.endswith("/station/renewEnergy"):
                return 200, {
                    "data": {
                        "accEnergy": 25000.0,
                        "accRenewEnergy": 20000.0,
                        "accCost": 450.5,
                    },
                    "success": True,
                }
            raise AssertionError(f"Unhandled URL: {url}")

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler),
            ci="1.234.567-2",
            password="secret",
            unique_key="0123456789abc",
            on_refresh_token=on_refresh,
            on_oauth_config=on_cfg,
        )

        cards = await client.async_get_cards()
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0].card_id, "AC99999")
        self.assertEqual(rotated_tokens, ["rt-1"])
        self.assertEqual(len(saved_cfgs), 1)

        accounts = await client.async_get_card_accounts()
        self.assertEqual(accounts[0].account_id, "111222333")

        networks = await client.async_get_networks()
        self.assertEqual([n.network_id for n in networks], ["PUBLIC", "ONE"])

        self.assertIsNone(await client.async_get_active_remote_charge())

        summary = await client.async_get_renew_energy(["AC99999"], "2026-11-01", "2026-11-30")
        self.assertTrue(summary.has_data)
        self.assertEqual(summary.kwh, 25.0)
        self.assertEqual(summary.renewable_pct, 80.0)
        self.assertEqual(summary.cost_uyu, 450.5)

        # Force expiry via monotonic clock -> refreshes cleanly
        client._user_token_expires_at = 0.0
        await client.async_authenticate()
        self.assertEqual(rotated_tokens, ["rt-1", "rt-2"])

    async def test_refresh_token_preserved_on_503_and_429(self) -> None:
        password_attempts = 0

        def handler_503(call: dict[str, Any]):
            nonlocal password_attempts
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            if call["data"]["grant_type"] == "password":
                password_attempts += 1
            return 503, "<html>Service Unavailable</html>"

        c503 = api_mod.UteMueveApiClient(
            session=_FakeSession(handler_503),
            ci="12345672",
            password="pw",
            refresh_token="rt-valid",
        )
        with self.assertRaises(api_mod.UteMueveApiError):
            await c503.async_authenticate()
        self.assertEqual(c503.refresh_token, "rt-valid")
        self.assertEqual(password_attempts, 0)

        def handler_429(call: dict[str, Any]):
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            return 429, "", {"Retry-After": "45"}

        c429 = api_mod.UteMueveApiClient(
            session=_FakeSession(handler_429),
            ci="12345672",
            password="pw",
            refresh_token="rt-valid",
        )
        with self.assertRaises(api_mod.UteMueveRateLimitError) as ctx:
            await c429.async_authenticate()
        self.assertEqual(c429.refresh_token, "rt-valid")
        self.assertEqual(ctx.exception.retry_after, 45.0)
        # Immediate second call hits cooldown without touching network
        with self.assertRaises(api_mod.UteMueveRateLimitError):
            await c429.async_authenticate()

    async def test_auth_circuit_breaker_prevents_password_hammering(self) -> None:
        login_calls = 0

        def handler(call: dict[str, Any]):
            nonlocal login_calls
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            login_calls += 1
            return 400, {"error": "invalid_grant", "error_description": "invalid_username_or_password"}

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler),
            ci="12345672",
            password="wrong-password",
        )
        with self.assertRaises(api_mod.UteMueveAuthError):
            await client.async_authenticate()
        self.assertTrue(client.auth_failed)
        self.assertEqual(login_calls, 1)

        # Second call fails fast via circuit breaker without sending password again
        with self.assertRaises(api_mod.UteMueveAuthError):
            await client.async_authenticate()
        self.assertEqual(login_calls, 1)

    async def test_html_error_page_and_non_utf8_do_not_crash_and_scrub_pii(self) -> None:
        def handler_html(call: dict[str, Any]):
            if call["url"].endswith("/customers/setup"):
                return 200, b"<html>Maintenance \xff\xfe 12345672</html>"
            raise AssertionError("Should fail at bootstrap")

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler_html),
            ci="12345672",
            password="super-secret-password",
        )
        with self.assertRaises(api_mod.UteMueveApiError) as ctx:
            await client.async_authenticate()
        self.assertNotIn("12345672", str(ctx.exception))
        self.assertNotIn("super-secret-password", str(ctx.exception))

        def handler_500_echo(call: dict[str, Any]):
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            if call["url"].endswith("/connect/token"):
                return 200, {"access_token": _make_jwt(3600), "expires_in": 3600}
            return 500, "Server failed for CI 12345672 with secret super-secret-password"

        client2 = api_mod.UteMueveApiClient(
            session=_FakeSession(handler_500_echo),
            ci="12345672",
            password="super-secret-password",
        )
        with self.assertRaises(api_mod.UteMueveApiError) as ctx2:
            await client2.async_get_cards()
        self.assertNotIn("12345672", str(ctx2.exception))
        self.assertNotIn("super-secret-password", str(ctx2.exception))

    async def test_concurrent_401_reauthenticates_once(self) -> None:
        token_counter = 0

        def handler(call: dict[str, Any]):
            nonlocal token_counter
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            if call["url"].endswith("/connect/token"):
                token_counter += 1
                return 200, {"access_token": f"tok-{token_counter}", "expires_in": 3600}
            auth_hdr = call["headers"]["authorization"]
            if auth_hdr == "Bearer tok-1":
                return 401, ""
            return 200, {"data": [], "success": True}

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler),
            ci="12345672",
            password="pw",
        )
        await client.async_authenticate()
        self.assertEqual(token_counter, 1)

        await asyncio.gather(client.async_get_cards(), client.async_get_networks())
        self.assertEqual(token_counter, 2)

    async def test_station_cache_empty_protection_and_force_refresh_cooldown(self) -> None:
        station_calls = 0

        def handler(call: dict[str, Any]):
            nonlocal station_calls
            if call["url"].endswith("/api/v2/token"):
                return 200, {"access_token": _make_jwt(3600), "expires_in": 3600}
            if call["url"].endswith("/station/statusFiltered"):
                station_calls += 1
                if station_calls == 1:
                    return 200, {
                        "data": [
                            {
                                "id": 3,
                                "name": "Palacio de la Luz - Aguilar",
                                "lat": -34.885144,
                                "lng": -56.195179,
                                "chargeNetworkName": "PUBLIC",
                            }
                        ],
                        "success": True,
                    }
                # Second call simulates empty maintenance response
                return 200, {"data": [], "success": True}
            raise AssertionError(f"Unhandled URL: {call['url']}")

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler),
            ci="12345672",
            password="pw",
        )
        station, dist, count = await client.async_find_nearest_station(
            -34.8852, -56.1952, max_distance_m=500.0
        )
        self.assertIsNotNone(station)
        assert station is not None
        self.assertEqual(station.name, "Palacio de la Luz - Aguilar")
        self.assertIsNotNone(dist)
        assert dist is not None
        self.assertLess(dist, 50.0)
        self.assertEqual(count, 1)
        self.assertEqual(station_calls, 1)

        # force_refresh within 5-minute cooldown uses cache
        _, _, count2 = await client.async_find_nearest_station(
            -34.8852, -56.1952, max_distance_m=500.0, force_refresh=True
        )
        self.assertEqual(station_calls, 1)
        self.assertEqual(count2, 1)

        # Expire cooldown, simulate empty response -> preserves previous valid cache!
        client._stations_cached_at = time.monotonic() - 400.0
        st3, _, count3 = await client.async_find_nearest_station(
            -34.8852, -56.1952, max_distance_m=500.0, force_refresh=True
        )
        self.assertEqual(station_calls, 2)
        self.assertIsNotNone(st3)
        self.assertEqual(count3, 1)

        # NaN coordinate is rejected cleanly
        with self.assertRaises(api_mod.UteMueveApiError):
            await client.async_find_nearest_station(float("nan"), -56.1952)

    async def test_redirects_disabled_3xx_rejected_and_scoped_rate_limit(self) -> None:
        redirect_flags: list[bool | None] = []

        def handler(call: dict[str, Any]):
            redirect_flags.append(call.get("allow_redirects"))
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            if call["url"].endswith("/connect/token"):
                return 200, {"access_token": _make_jwt(3600), "expires_in": 3600}
            if "/card/" in call["url"]:
                return 307, "", {"Location": "https://evil.example.com/steal"}
            if "/network/" in call["url"]:
                return 429, "", {"Retry-After": "60"}
            if call["url"].endswith("/api/v2/token"):
                return 200, {"access_token": _make_jwt(3600), "expires_in": 3600}
            if call["url"].endswith("/station/statusFiltered"):
                return 200, {
                    "data": [
                        {"id": 1, "name": "Station A", "lat": -34.9, "lng": -56.2}
                    ],
                    "success": True,
                }
            raise AssertionError(f"Unhandled URL: {call['url']}")

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler),
            ci="12345672",
            password="pw",
        )
        with self.assertRaises(api_mod.UteMueveApiError):
            await client.async_get_cards()
        self.assertTrue(all(flag is False for flag in redirect_flags))

        # Rate limit on user endpoint must NOT block anonymous station catalog
        with self.assertRaises(api_mod.UteMueveRateLimitError):
            await client.async_get_networks()
        stations = await client.async_get_stations()
        self.assertEqual(len(stations), 1)

    async def test_sanitize_runs_before_truncation(self) -> None:
        prefix = "x" * 195
        secret = "SuperSecretToken999"

        def handler(call: dict[str, Any]):
            if call["url"].endswith("/customers/setup"):
                return _ok_bootstrap()
            if call["url"].endswith("/connect/token"):
                return 200, {"access_token": _make_jwt(3600), "expires_in": 3600}
            return 500, f"{prefix}{secret}tail"

        client = api_mod.UteMueveApiClient(
            session=_FakeSession(handler),
            ci="12345672",
            password=secret,
        )
        with self.assertRaises(api_mod.UteMueveApiError) as ctx:
            await client.async_get_cards()
        self.assertNotIn("Super", str(ctx.exception))
        self.assertNotIn(secret, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
