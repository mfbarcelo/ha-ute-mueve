"""Async API client for UTE Mueve (movilidadelectrica.ute.com.uy/api/v2)."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import inspect
import json
import logging
import math
import re
import secrets
import time
from typing import Any
from urllib.parse import quote, quote_plus, urlparse

import aiohttp

from .const import (
    ALL_STATIONS_FILTER_BODY,
    ALLOWED_IDENTITY_HOSTS,
    DEFAULT_IDENTITY_AUTHORITY,
    HTTP_TIMEOUT_SECONDS,
    ME_BASE_URL,
    ROCME_SETUP_URL,
    STATIONS_CACHE_TTL_SECONDS,
    STATIONS_MIN_REFRESH_COOLDOWN_SECONDS,
    TOKEN_SKEW_SECONDS,
    USER_AGENT_ME,
    USER_AGENT_ROCME,
)
from .models import (
    UteMueveAccount,
    UteMueveCard,
    UteMueveEnergySummary,
    UteMueveNetwork,
    UteMueveRemoteCharge,
    UteMueveStation,
    haversine_meters,
    mask_ci,
    normalize_ci,
)

_LOGGER = logging.getLogger(__name__)
_JWT_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*")
_AUTH_HEADER_RE = re.compile(r"\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE)

RATE_SCOPE_IDENTITY = "identity"
RATE_SCOPE_ME_USER = "me_user"
RATE_SCOPE_ME_ANON = "me_anon"


class UteMueveError(Exception):
    """Base exception for UTE Mueve API errors."""


class UteMueveAuthError(UteMueveError):
    """Authentication failed (invalid credentials or revoked session)."""


class UteMueveConnectionError(UteMueveError):
    """Network or timeout error talking to UTE."""


class UteMueveRateLimitError(UteMueveError):
    """UTE API rate limit exceeded (HTTP 429)."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class UteMueveApiError(UteMueveError):
    """Unexpected upstream HTTP or envelope error."""


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        parsed = float(value)
        return parsed if math.isfinite(parsed) else default
    except (TypeError, ValueError):
        return default


def validate_identity_authority(raw_authority: str) -> str:
    """Strictly validate the dynamic OAuth authority URL returned by UTE bootstrap.

    Prevents credential exfiltration or SSRF if the bootstrap response returns
    an unexpected host, non-HTTPS scheme, userinfo, query, or non-standard port.
    """
    cleaned = raw_authority.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise UteMueveApiError("UTE OAuth bootstrap returned non-HTTPS authority")
    if parsed.username or parsed.password:
        raise UteMueveApiError("UTE OAuth bootstrap authority must not include credentials")
    if parsed.params or parsed.query or parsed.fragment or parsed.path not in ("", "/"):
        raise UteMueveApiError("UTE OAuth bootstrap authority has unexpected path/query")
    try:
        port = parsed.port
    except ValueError as err:
        raise UteMueveApiError("UTE OAuth bootstrap authority has invalid port") from err
    if port not in (None, 443):
        raise UteMueveApiError("UTE OAuth bootstrap authority has unexpected port")
    host = (parsed.hostname or "").lower()
    if host not in ALLOWED_IDENTITY_HOSTS:
        raise UteMueveApiError(
            f"UTE OAuth bootstrap returned untrusted authority host '{host[:100]}'"
        )
    return f"https://{host}"


def _parse_retry_after(headers: Any) -> float | None:
    """Extract wait duration in seconds from Retry-After or X-Rate-Limit-Reset headers."""
    if not headers:
        return None
    retry_after = headers.get("Retry-After")
    if retry_after is not None:
        try:
            seconds = float(retry_after)
            if math.isfinite(seconds) and seconds > 0:
                return min(seconds, 600.0)
        except (TypeError, ValueError):
            with contextlib.suppress(TypeError, ValueError):
                dt = parsedate_to_datetime(str(retry_after))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=UTC)
                delta = (dt - datetime.now(UTC)).total_seconds()
                if delta > 0:
                    return min(delta, 600.0)

    reset_hdr = headers.get("X-Rate-Limit-Reset")
    if isinstance(reset_hdr, str) and reset_hdr.strip():
        with contextlib.suppress(ValueError):
            iso = reset_hdr.strip().replace("Z", "+00:00")
            if "." in iso and "+" in iso:
                prefix, tz = iso.rsplit("+", 1)
                base, frac = prefix.split(".", 1)
                iso = f"{base}.{frac[:6]}+{tz}"
            reset_dt = datetime.fromisoformat(iso)
            if reset_dt.tzinfo is None:
                reset_dt = reset_dt.replace(tzinfo=UTC)
            delta = (reset_dt - datetime.now(UTC)).total_seconds()
            if delta > 0:
                return min(delta, 600.0)
    return None


async def _read_text_safe(resp: aiohttp.ClientResponse) -> str:
    """Read HTTP body safely without crashing on non-UTF-8 proxy/WAF responses."""
    raw = await resp.read()
    return raw.decode("utf-8", errors="replace")


def _parse_json_safe(text: str, safe_label: str) -> Any:
    """Parse JSON safely, raising UteMueveApiError on HTML or malformed bodies."""
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except ValueError as err:
        raise UteMueveApiError(
            f"UTE Mueve returned non-JSON payload on {safe_label}"
        ) from err


TokenCallback = Callable[[str | None], Awaitable[None] | None]
OAuthConfigCallback = Callable[[dict[str, str]], Awaitable[None] | None]


class UteMueveApiClient:
    """Async client handling UTE IdentityServer OAuth2 + UTE Mueve API v2."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        ci: str,
        password: str,
        refresh_token: str | None = None,
        unique_key: str | None = None,
        oauth_config: dict[str, str] | None = None,
        on_refresh_token: TokenCallback | None = None,
        on_oauth_config: OAuthConfigCallback | None = None,
    ) -> None:
        self._session = session
        self._ci = normalize_ci(ci)
        self._password = password
        self._refresh_token = refresh_token
        self._unique_key = unique_key or secrets.token_hex(7)[:13]
        self._on_refresh_token = on_refresh_token
        self._on_oauth_config = on_oauth_config

        self._oauth_authority: str = DEFAULT_IDENTITY_AUTHORITY
        self._oauth_client_id: str | None = None
        self._oauth_client_secret: str | None = None
        if isinstance(oauth_config, dict):
            raw_auth = oauth_config.get("authority")
            if raw_auth:
                try:
                    self._oauth_authority = validate_identity_authority(str(raw_auth))
                except UteMueveApiError:
                    self._oauth_authority = DEFAULT_IDENTITY_AUTHORITY
            if oauth_config.get("client") and oauth_config.get("secret"):
                self._oauth_client_id = str(oauth_config["client"])
                self._oauth_client_secret = str(oauth_config["secret"])

        self._user_token: str | None = None
        self._user_token_expires_at: float = 0.0
        self._user_token_lock = asyncio.Lock()
        self._auth_failed: bool = False

        self._anon_token: str | None = None
        self._anon_token_expires_at: float = 0.0
        self._anon_token_lock = asyncio.Lock()

        self._rate_limit_until: dict[str, float] = {}

        self._stations_cache: list[UteMueveStation] = []
        self._stations_cached_at: float = 0.0
        self._stations_lock = asyncio.Lock()

    @property
    def ci(self) -> str:
        return self._ci

    @property
    def unique_key(self) -> str:
        return self._unique_key

    @property
    def refresh_token(self) -> str | None:
        return self._refresh_token

    @property
    def oauth_config(self) -> dict[str, str] | None:
        """Return cached OAuth bootstrap config if initialized."""
        if not self._oauth_client_id or not self._oauth_client_secret:
            return None
        return {
            "authority": self._oauth_authority,
            "client": self._oauth_client_id,
            "secret": self._oauth_client_secret,
        }

    @property
    def auth_failed(self) -> bool:
        """True when credentials were rejected and reauth is required."""
        return self._auth_failed

    def _timeout(self) -> aiohttp.ClientTimeout:
        return aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECONDS)

    def _safe_path(self, path: str) -> str:
        """Mask the user's CI before including an endpoint path in logs/errors."""
        if self._ci and self._ci in path:
            return path.replace(self._ci, mask_ci(self._ci))
        return path

    def _sanitize(self, text: str) -> str:
        """Scrub CI, credentials, tokens, and auth headers from error strings."""
        cleaned = text
        if self._ci and self._ci in cleaned:
            cleaned = cleaned.replace(self._ci, mask_ci(self._ci))
        encoded_pw = quote_plus(self._password) if self._password else ""
        for secret in (
            self._password,
            encoded_pw,
            self._user_token,
            self._refresh_token,
            self._oauth_client_secret,
            self._anon_token,
            self._unique_key,
        ):
            if secret and secret in cleaned:
                cleaned = cleaned.replace(secret, "<REDACTED>")
        cleaned = _JWT_RE.sub("<REDACTED_JWT>", cleaned)
        cleaned = _AUTH_HEADER_RE.sub(r"\1 <REDACTED>", cleaned)
        return cleaned

    def _check_rate_limit_cooldown(self, scope: str) -> None:
        until = self._rate_limit_until.get(scope, 0.0)
        remaining = until - time.monotonic()
        if remaining > 0:
            raise UteMueveRateLimitError(
                f"UTE Mueve rate limit cooldown active ({math.ceil(remaining)}s remaining)",
                retry_after=remaining,
            )

    def _record_rate_limit(
        self, headers: Any, safe_label: str, scope: str
    ) -> UteMueveRateLimitError:
        retry_after = _parse_retry_after(headers) or 60.0
        current = self._rate_limit_until.get(scope, 0.0)
        self._rate_limit_until[scope] = max(current, time.monotonic() + retry_after)
        return UteMueveRateLimitError(
            f"UTE Mueve rate limit exceeded on {safe_label} (HTTP 429)",
            retry_after=retry_after,
        )

    async def _invoke_refresh_callback(self, new_token: str | None) -> None:
        if self._on_refresh_token is None:
            return
        try:
            res = self._on_refresh_token(new_token)
            if inspect.isawaitable(res):
                await res
        except Exception:
            _LOGGER.debug("Refresh token persistence callback failed", exc_info=True)

    async def _invoke_oauth_callback(self) -> None:
        cfg = self.oauth_config
        if self._on_oauth_config is None or cfg is None:
            return
        try:
            res = self._on_oauth_config(cfg)
            if inspect.isawaitable(res):
                await res
        except Exception:
            _LOGGER.debug("OAuth config persistence callback failed", exc_info=True)

    async def _bootstrap_oauth_config(self, force: bool = False) -> None:
        """Fetch dynamic OAuth client configuration from UTE's bootstrap endpoint."""
        if not force and self._oauth_client_id and self._oauth_client_secret:
            return

        headers = {
            "user-agent": USER_AGENT_ROCME,
            "content-type": "application/json; charset=utf-8",
            "accept-encoding": "gzip",
        }
        try:
            async with self._session.post(
                ROCME_SETUP_URL,
                json={"registrationId": "", "deviceInfo": []},
                headers=headers,
                timeout=self._timeout(),
                allow_redirects=False,
            ) as resp:
                if resp.status == 429:
                    raise self._record_rate_limit(
                        resp.headers, "/customers/setup", RATE_SCOPE_IDENTITY
                    )
                text = await _read_text_safe(resp)
                if resp.status != 200:
                    raise UteMueveApiError(
                        f"UTE OAuth bootstrap returned HTTP {resp.status}: "
                        f"{self._sanitize(text)[:200]}"
                    )
                payload = _parse_json_safe(text, "/customers/setup")
        except (aiohttp.ClientError, TimeoutError) as err:
            if not force and self._oauth_client_id and self._oauth_client_secret:
                _LOGGER.debug(
                    "UTE bootstrap unreachable (%s); reusing cached OAuth config",
                    type(err).__name__,
                )
                return
            raise UteMueveConnectionError(
                f"Error connecting to UTE bootstrap ({type(err).__name__})"
            ) from err

        cfg = payload.get("oAuthConfiguration") if isinstance(payload, dict) else None
        if not isinstance(cfg, dict) or not cfg.get("client") or not cfg.get("secret"):
            raise UteMueveApiError("UTE OAuth bootstrap response missing oAuthConfiguration")

        raw_authority = str(cfg.get("authority") or DEFAULT_IDENTITY_AUTHORITY)
        self._oauth_authority = validate_identity_authority(raw_authority)
        self._oauth_client_id = str(cfg["client"])
        self._oauth_client_secret = str(cfg["secret"])
        await self._invoke_oauth_callback()

    async def _request_identity_token(
        self, form_data: dict[str, str]
    ) -> tuple[int, Any, Any]:
        """Call IdentityServer /connect/token using Basic Auth from bootstrap."""
        await self._bootstrap_oauth_config()
        if not self._oauth_client_id or not self._oauth_client_secret:
            raise UteMueveApiError("UTE OAuth configuration not initialized")

        auth = aiohttp.BasicAuth(self._oauth_client_id, self._oauth_client_secret)
        headers = {
            "user-agent": USER_AGENT_ROCME,
            "content-type": "application/x-www-form-urlencoded; charset=utf-8",
        }
        token_url = f"{self._oauth_authority}/connect/token"

        try:
            async with self._session.post(
                token_url,
                data=form_data,
                headers=headers,
                auth=auth,
                timeout=self._timeout(),
                allow_redirects=False,
            ) as resp:
                status = resp.status
                resp_headers = resp.headers
                text = await _read_text_safe(resp)
                try:
                    body: Any = json.loads(text) if text.strip() else None
                except ValueError:
                    body = text
                return status, body, resp_headers
        except (aiohttp.ClientError, TimeoutError) as err:
            raise UteMueveConnectionError(
                f"Error connecting to UTE IdentityServer ({type(err).__name__})"
            ) from err

    async def _store_user_token(self, token_payload: dict[str, Any]) -> str:
        access_token = str(token_payload["access_token"])
        expires_in = _as_float(token_payload.get("expires_in"), 3600.0)
        ttl = max(60.0, expires_in - TOKEN_SKEW_SECONDS)

        self._user_token = access_token
        self._user_token_expires_at = time.monotonic() + ttl
        self._auth_failed = False

        new_refresh = token_payload.get("refresh_token")
        if isinstance(new_refresh, str) and new_refresh:
            changed = new_refresh != self._refresh_token
            self._refresh_token = new_refresh
            if changed:
                await self._invoke_refresh_callback(new_refresh)

        return access_token

    async def _invalidate_user_token(self, failed_token: str) -> None:
        """Invalidate cached user token inside the lock only if still current."""
        async with self._user_token_lock:
            if self._user_token == failed_token:
                self._user_token = None
                self._user_token_expires_at = 0.0

    async def _invalidate_anon_token(self, failed_token: str) -> None:
        """Invalidate cached anonymous token inside the lock only if still current."""
        async with self._anon_token_lock:
            if self._anon_token == failed_token:
                self._anon_token = None
                self._anon_token_expires_at = 0.0

    async def async_authenticate(self, force_password: bool = False) -> str:
        """Acquire or refresh the user Bearer token."""
        async with self._user_token_lock:
            now = time.monotonic()
            if (
                not force_password
                and self._user_token
                and now < self._user_token_expires_at
            ):
                return self._user_token

            if not force_password and self._auth_failed:
                raise UteMueveAuthError(
                    "UTE authentication previously failed; re-authentication required"
                )

            self._check_rate_limit_cooldown(RATE_SCOPE_IDENTITY)

            # 1. Prefer refresh_token if available
            if not force_password and self._refresh_token:
                status, payload, hdrs = await self._request_identity_token(
                    {
                        "grant_type": "refresh_token",
                        "refresh_token": self._refresh_token,
                    }
                )
                if (
                    status == 200
                    and isinstance(payload, dict)
                    and payload.get("access_token")
                ):
                    return await self._store_user_token(payload)

                if status == 429:
                    raise self._record_rate_limit(
                        hdrs, "/connect/token", RATE_SCOPE_IDENTITY
                    )

                if status >= 500 or 300 <= status < 400:
                    raise UteMueveApiError(
                        f"UTE IdentityServer returned HTTP {status} during token refresh"
                    )

                oauth_err = (
                    payload.get("error") if isinstance(payload, dict) else None
                )
                if status == 400 and oauth_err == "invalid_client":
                    await self._bootstrap_oauth_config(force=True)
                    status, payload, hdrs = await self._request_identity_token(
                        {
                            "grant_type": "refresh_token",
                            "refresh_token": self._refresh_token,
                        }
                    )
                    if (
                        status == 200
                        and isinstance(payload, dict)
                        and payload.get("access_token")
                    ):
                        return await self._store_user_token(payload)
                    if status == 429:
                        raise self._record_rate_limit(
                            hdrs, "/connect/token", RATE_SCOPE_IDENTITY
                        )
                    if status >= 500 or 300 <= status < 400:
                        raise UteMueveApiError(
                            f"UTE IdentityServer returned HTTP {status} after re-bootstrap"
                        )
                    oauth_err = (
                        payload.get("error") if isinstance(payload, dict) else None
                    )
                    if status == 400 and oauth_err == "invalid_client":
                        raise UteMueveApiError(
                            "UTE IdentityServer rejected dynamic OAuth client (invalid_client)"
                        )

                if status in (400, 401):
                    _LOGGER.debug(
                        "UTE Mueve refresh_token rejected (HTTP %s, error=%s); "
                        "falling back to password login",
                        status,
                        oauth_err,
                    )
                    self._refresh_token = None
                    await self._invoke_refresh_callback(None)
                else:
                    raise UteMueveApiError(
                        f"UTE IdentityServer returned unexpected HTTP {status}"
                    )

            # 2. Password grant (ROPC)
            if not self._password:
                self._auth_failed = True
                raise UteMueveAuthError("Missing credentials to authenticate with UTE")

            for attempt in range(2):
                status, payload, hdrs = await self._request_identity_token(
                    {
                        "grant_type": "password",
                        "username": self._ci,
                        "password": self._password,
                    }
                )
                if (
                    status == 200
                    and isinstance(payload, dict)
                    and payload.get("access_token")
                ):
                    return await self._store_user_token(payload)

                if status == 429:
                    raise self._record_rate_limit(
                        hdrs, "/connect/token", RATE_SCOPE_IDENTITY
                    )

                oauth_err = (
                    payload.get("error") if isinstance(payload, dict) else None
                )
                if status == 400 and oauth_err == "invalid_client":
                    if attempt == 0:
                        await self._bootstrap_oauth_config(force=True)
                        continue
                    raise UteMueveApiError(
                        "UTE IdentityServer rejected dynamic OAuth client (invalid_client)"
                    )

                if status in (400, 401):
                    self._auth_failed = True
                    raw_desc = (
                        payload.get("error_description") or payload.get("error")
                        if isinstance(payload, dict)
                        else str(payload)
                    )
                    safe_desc = self._sanitize(str(raw_desc))[:200]
                    raise UteMueveAuthError(
                        f"UTE authentication rejected: {safe_desc}"
                    )

                raise UteMueveApiError(
                    f"UTE IdentityServer returned unexpected HTTP {status}"
                )

            raise UteMueveApiError("UTE authentication failed after bootstrap retry")

    async def _get_anonymous_token(self, force: bool = False) -> str:
        """Acquire or return cached anonymous JWT for public station queries."""
        async with self._anon_token_lock:
            now = time.monotonic()
            if not force and self._anon_token and now < self._anon_token_expires_at:
                return self._anon_token

            self._check_rate_limit_cooldown(RATE_SCOPE_ME_ANON)

            headers = {
                "user-agent": USER_AGENT_ME,
                "content-type": "application/json; charset=utf-8",
                "accept-encoding": "gzip",
                "uniquekeyuser": self._unique_key,
            }
            try:
                async with self._session.post(
                    f"{ME_BASE_URL}/token",
                    json={"clientIdIDP": "cargaME", "identifier": "Anonymous"},
                    headers=headers,
                    timeout=self._timeout(),
                    allow_redirects=False,
                ) as resp:
                    if resp.status == 429:
                        raise self._record_rate_limit(
                            resp.headers, "/api/v2/token", RATE_SCOPE_ME_ANON
                        )
                    text = await _read_text_safe(resp)
                    if resp.status != 200:
                        raise UteMueveApiError(
                            f"UTE Mueve anonymous token returned HTTP {resp.status}: "
                            f"{self._sanitize(text)[:200]}"
                        )
                    payload = _parse_json_safe(text, "/api/v2/token")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise UteMueveConnectionError(
                    f"Error connecting to UTE Mueve token endpoint ({type(err).__name__})"
                ) from err

            if not isinstance(payload, dict) or not payload.get("access_token"):
                raise UteMueveApiError("UTE Mueve anonymous token response invalid")

            token = str(payload["access_token"])
            expires_in = _as_float(payload.get("expires_in"), 3600.0)
            ttl = max(60.0, expires_in - TOKEN_SKEW_SECONDS)

            self._anon_token = token
            self._anon_token_expires_at = time.monotonic() + ttl
            return token

    async def _me_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        use_user_token: bool = True,
    ) -> Any:
        """Perform an authenticated request against movilidadelectrica.ute.com.uy/api/v2."""
        scope = RATE_SCOPE_ME_USER if use_user_token else RATE_SCOPE_ME_ANON
        self._check_rate_limit_cooldown(scope)
        url = f"{ME_BASE_URL}{path}"
        safe_path = self._safe_path(path)

        for attempt in range(2):
            token = (
                await self.async_authenticate()
                if use_user_token
                else await self._get_anonymous_token()
            )
            headers = {
                "authorization": f"Bearer {token}",
                "uniquekeyuser": self._unique_key,
                "user-agent": USER_AGENT_ME,
                "accept-encoding": "gzip",
                "content-type": (
                    "application/json; charset=utf-8"
                    if body is not None
                    else "application/json;"
                ),
            }
            try:
                async with self._session.request(
                    method,
                    url,
                    json=body,
                    headers=headers,
                    timeout=self._timeout(),
                    allow_redirects=False,
                ) as resp:
                    if resp.status == 401 and attempt == 0:
                        if use_user_token:
                            await self._invalidate_user_token(token)
                        else:
                            await self._invalidate_anon_token(token)
                        continue

                    if resp.status == 401:
                        if use_user_token:
                            self._auth_failed = True
                        raise UteMueveAuthError(
                            f"UTE Mueve rejected Bearer token on {safe_path} (HTTP 401)"
                        )
                    if resp.status == 429:
                        raise self._record_rate_limit(resp.headers, safe_path, scope)

                    text = await _read_text_safe(resp)
                    if resp.status >= 500:
                        raise UteMueveApiError(
                            f"UTE Mueve server error HTTP {resp.status} on {safe_path}: "
                            f"{self._sanitize(text)[:200]}"
                        )
                    if resp.status >= 400 or not (200 <= resp.status < 300):
                        raise UteMueveApiError(
                            f"UTE Mueve unexpected HTTP {resp.status} on {safe_path}: "
                            f"{self._sanitize(text)[:200]}"
                        )

                    payload = _parse_json_safe(text, safe_path)
                    if isinstance(payload, dict) and payload.get("success") is False:
                        errors = self._sanitize(str(payload.get("errors") or []))[:200]
                        raise UteMueveApiError(
                            f"UTE Mueve reported failure on {safe_path}: {errors}"
                        )
                    return payload
            except (aiohttp.ClientError, TimeoutError) as err:
                raise UteMueveConnectionError(
                    f"Network error calling UTE Mueve {safe_path} ({type(err).__name__})"
                ) from err

        raise UteMueveAuthError(f"UTE Mueve retry loop exhausted on {safe_path}")

    async def async_get_cards(self) -> list[UteMueveCard]:
        """Return RFID cards registered for the user."""
        payload = await self._me_request("GET", f"/card/{quote(self._ci, safe='')}")
        raw_items = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_items, list):
            return []

        cards: list[UteMueveCard] = []
        for item in raw_items:
            if not isinstance(item, dict) or not item.get("cardId"):
                continue
            raw_status = item.get("status")
            status_str = (
                str(raw_status).strip()
                if raw_status is not None and str(raw_status).strip()
                else None
            )
            cards.append(
                UteMueveCard(
                    card_id=str(item["cardId"]).strip(),
                    alias=str(item.get("alias") or "").strip(),
                    status=status_str,
                    status_date=item.get("statusDate"),
                    owner=bool(item.get("owner", True)),
                    card_use_type=item.get("cardUseType"),
                    card_use_type_desc=item.get("cardUseTypeDesc"),
                    shared=bool(item.get("shared", False)),
                )
            )
        return cards

    async def async_get_card_accounts(self) -> list[UteMueveAccount]:
        """Return mobility accounts linked to the user's CI."""
        payload = await self._me_request(
            "POST",
            "/card/accounts/",
            body={"docType": "CI", "docNumber": self._ci, "onlyUte": False},
        )
        raw_items = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_items, list):
            return []

        accounts: list[UteMueveAccount] = []
        for item in raw_items:
            if not isinstance(item, dict) or item.get("accountId") is None:
                continue
            raw_card_data = item.get("cardData")
            card_data = raw_card_data if isinstance(raw_card_data, list) else []
            card_ids = tuple(
                str(c["cardId"]).strip()
                for c in card_data
                if isinstance(c, dict) and c.get("cardId")
            )
            accounts.append(
                UteMueveAccount(
                    account_id=str(item["accountId"]).strip(),
                    uso=item.get("uso"),
                    card_ids=card_ids,
                )
            )
        return accounts

    async def async_get_networks(self) -> list[UteMueveNetwork]:
        """Return charging networks enabled for the user."""
        payload = await self._me_request("GET", f"/network/{quote(self._ci, safe='')}")
        raw_items = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(raw_items, list):
            return []

        networks: list[UteMueveNetwork] = []
        for item in raw_items:
            if not isinstance(item, dict) or not item.get("networkId"):
                continue
            networks.append(
                UteMueveNetwork(
                    network_id=str(item["networkId"]).strip(),
                    description=str(item.get("networkDesc") or item["networkId"]).strip(),
                    source=item.get("source"),
                )
            )
        return networks

    async def async_get_active_remote_charge(self) -> UteMueveRemoteCharge | None:
        """Return currently active remote charge session, or None when idle."""
        payload = await self._me_request(
            "GET", f"/remotecharge/user/{quote(self._ci, safe='')}"
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if data is None:
            return None
        if isinstance(data, list):
            if not data:
                return None
            first = data[0]
            return UteMueveRemoteCharge.from_raw(first) if isinstance(first, dict) else None
        if isinstance(data, dict) and data:
            return UteMueveRemoteCharge.from_raw(data)
        return None

    async def async_get_renew_energy(
        self,
        card_ids: list[str],
        start_date: str,
        end_date: str,
    ) -> UteMueveEnergySummary:
        """Query aggregated Wh, renewable Wh, and UYU cost for a date range."""
        if not card_ids:
            return UteMueveEnergySummary(start_date=start_date, end_date=end_date)

        payload = await self._me_request(
            "POST",
            "/station/renewEnergy",
            body={
                "CardNumber": card_ids,
                "StartDate": start_date,
                "EndDate": end_date,
            },
        )
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return UteMueveEnergySummary(
                start_date=start_date,
                end_date=end_date,
                has_data=False,
            )

        return UteMueveEnergySummary(
            start_date=start_date,
            end_date=end_date,
            has_data=True,
            wh=max(0.0, _as_float(data.get("accEnergy"), 0.0)),
            renewable_wh=max(0.0, _as_float(data.get("accRenewEnergy"), 0.0)),
            cost_uyu=max(0.0, _as_float(data.get("accCost"), 0.0)),
        )

    async def async_get_stations(
        self, force_refresh: bool = False
    ) -> list[UteMueveStation]:
        """Fetch and cache the public list of charging stations in Uruguay."""
        async with self._stations_lock:
            now = time.monotonic()
            age = now - self._stations_cached_at
            if self._stations_cache:
                if not force_refresh and age < STATIONS_CACHE_TTL_SECONDS:
                    return list(self._stations_cache)
                if force_refresh and age < STATIONS_MIN_REFRESH_COOLDOWN_SECONDS:
                    return list(self._stations_cache)

            payload = await self._me_request(
                "POST",
                "/station/statusFiltered",
                body=ALL_STATIONS_FILTER_BODY,
                use_user_token=False,
            )
            raw_items = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(raw_items, list):
                return list(self._stations_cache)

            stations: list[UteMueveStation] = []
            for item in raw_items:
                if not isinstance(item, dict):
                    continue
                lat = item.get("lat", item.get("latitude"))
                lng = item.get("lng", item.get("longitude"))
                if lat is None or lng is None:
                    continue
                try:
                    lat_f = float(lat)
                    lng_f = float(lng)
                except (TypeError, ValueError):
                    continue
                if not (math.isfinite(lat_f) and math.isfinite(lng_f)):
                    continue
                sid = str(item.get("id", ""))
                stations.append(
                    UteMueveStation(
                        station_id=sid,
                        name=str(item.get("name") or f"Station {sid}").strip(),
                        lat=lat_f,
                        lng=lng_f,
                        network=item.get("chargeNetworkName"),
                        source=item.get("source"),
                        status=item.get("status"),
                        status_details=item.get("statusDetails"),
                        address=item.get("address"),
                    )
                )

            if stations:
                self._stations_cache = stations
                self._stations_cached_at = time.monotonic()
            return list(self._stations_cache)

    async def async_find_nearest_station(
        self,
        latitude: float,
        longitude: float,
        max_distance_m: float = 500.0,
        force_refresh: bool = False,
    ) -> tuple[UteMueveStation | None, float | None, int]:
        """Find the nearest UTE charging station to the given coordinates."""
        if not (
            math.isfinite(latitude)
            and math.isfinite(longitude)
            and math.isfinite(max_distance_m)
        ):
            raise UteMueveApiError("Coordinates and max_distance_m must be finite numbers")

        stations = await self.async_get_stations(force_refresh=force_refresh)
        nearest: UteMueveStation | None = None
        nearest_dist: float | None = None

        for station in stations:
            dist = haversine_meters(latitude, longitude, station.lat, station.lng)
            if nearest_dist is None or dist < nearest_dist:
                nearest = station
                nearest_dist = dist

        if nearest is None or nearest_dist is None or nearest_dist > max_distance_m:
            return None, nearest_dist, len(stations)

        return nearest, nearest_dist, len(stations)
