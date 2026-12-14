#!/usr/bin/env python3
"""Script local de prueba (Fase 1) para validar respuestas reales de UTE Mueve API v2.

Las credenciales (CI / contraseña) NUNCA se guardan en disco ni se aceptan por
argumento CLI (evita exposición en historial de shell o listado de procesos).
Se pasan únicamente por:
  - Prompt interactivo oculto (getpass) por defecto
  - Variables de entorno UTE_MUEVE_CI y UTE_MUEVE_PASSWORD
"""

from __future__ import annotations

import argparse
import base64
import contextlib
from datetime import UTC, date, datetime
import getpass
import gzip
import json
import os
import re
import secrets
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request

ME_BASE_URL = "https://movilidadelectrica.ute.com.uy/api/v2"
ROCME_SETUP_URL = "https://rocme.ute.com.uy/customersapp/customers/setup"
ALLOWED_IDENTITY_HOSTS = frozenset({"identityserver.ute.com.uy"})
USER_AGENT_ME = "Dart/3.4 (dart:io)"
USER_AGENT_ROCME = "Dart/3.7 (dart:io)"

PII_FIELDS_LOWER = frozenset(
    {
        "access_token",
        "account_id",
        "accountid",
        "address",
        "alias",
        "card_id",
        "cardid",
        "cardnumber",
        "customerid",
        "docnumber",
        "documentnumber",
        "email",
        "expirationmonth",
        "expirationyear",
        "firstname",
        "firstsixdigits",
        "identifnumber",
        "lastfourdigits",
        "lastname",
        "password",
        "payercardid",
        "phone",
        "refresh_token",
        "secret",
        "stationid",
        "telefono",
        "transactionid",
        "urn:ute:username",
        "userid",
        "username",
    }
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects so Authorization headers and bodies are never forwarded."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise urllib.error.HTTPError(req.full_url, code, f"Redirect blocked: {msg}", headers, fp)


_NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def normalize_customer_key(raw: str) -> str:
    cleaned = raw.strip()
    if re.fullmatch(r"[\d.\-\s]+", cleaned):
        return re.sub(r"\D", "", cleaned)
    return cleaned


def is_valid_uruguayan_ci(digits: str) -> bool:
    if not re.fullmatch(r"\d{6,8}", digits):
        return False
    padded = digits.zfill(8)
    weights = (2, 9, 8, 7, 6, 3, 4)
    total = sum(int(padded[i]) * weights[i] for i in range(7))
    expected = (10 - (total % 10)) % 10
    return int(padded[7]) == expected


def mask_value(val: str) -> str:
    if len(val) <= 4:
        return "*" * len(val)
    return "*" * (len(val) - 4) + val[-4:]


def redact_obj(obj: Any, secrets_to_scrub: tuple[str, ...] = ()) -> Any:
    if isinstance(obj, dict):
        return {
            k: (
                "<REDACTED>"
                if k.lower() in PII_FIELDS_LOWER and v is not None
                else redact_obj(v, secrets_to_scrub)
            )
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact_obj(item, secrets_to_scrub) for item in obj]
    if isinstance(obj, str):
        cleaned = obj
        for secret in secrets_to_scrub:
            if secret and secret in cleaned:
                cleaned = cleaned.replace(secret, "<REDACTED>")
        return cleaned
    return obj


def validate_authority_url(raw: str) -> str:
    parsed = urllib.parse.urlparse(raw.strip().rstrip("/"))
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError as err:
        raise ValueError("Invalid OAuth authority port") from err
    if (
        parsed.scheme.lower() != "https"
        or parsed.username
        or parsed.password
        or parsed.params
        or parsed.query
        or parsed.fragment
        or parsed.path not in ("", "/")
        or port not in (None, 443)
        or host not in ALLOWED_IDENTITY_HOSTS
    ):
        raise ValueError(f"Untrusted OAuth authority: {host[:100]!r}")
    return f"https://{host}"


def decode_jwt_payload(token: str) -> dict[str, Any]:
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload_b64 = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64.encode("ascii"))
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {}


def _try_parse_json(text: str) -> Any:
    if not text.strip():
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _http_call(
    method: str,
    url: str,
    headers: dict[str, str],
    body: bytes | None = None,
    timeout: int = 20,
) -> tuple[int, dict[str, str], Any]:
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with _NO_REDIRECT_OPENER.open(req, timeout=timeout) as resp:
            raw_bytes = resp.read()
            if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                raw_bytes = gzip.decompress(raw_bytes)
            text = raw_bytes.decode("utf-8", errors="replace")
            return resp.status, dict(resp.headers.items()), _try_parse_json(text)
    except urllib.error.HTTPError as err:
        raw_bytes = err.read()
        if err.headers and err.headers.get("Content-Encoding", "").lower() == "gzip":
            with contextlib.suppress(Exception):
                raw_bytes = gzip.decompress(raw_bytes)
        text = raw_bytes.decode("utf-8", errors="replace")
        hdrs = dict(err.headers.items()) if err.headers else {}
        return err.code, hdrs, _try_parse_json(text)


class UteMueveProbeClient:
    def __init__(self, unique_key: str | None = None, timeout: int = 20) -> None:
        self.unique_key = unique_key or secrets.token_hex(7)[:13]
        self.timeout = timeout
        self.anon_token: str | None = None
        self.user_token: str | None = None
        self.refresh_token: str | None = None
        self.oauth_cfg: dict[str, Any] = {}

    def acquire_anonymous_token(self) -> tuple[int, Any]:
        status, _, payload = _http_call(
            "POST",
            f"{ME_BASE_URL}/token",
            headers={
                "user-agent": USER_AGENT_ME,
                "content-type": "application/json; charset=utf-8",
                "accept-encoding": "gzip",
                "uniquekeyuser": self.unique_key,
            },
            body=json.dumps({"clientIdIDP": "cargaME", "identifier": "Anonymous"}).encode("utf-8"),
            timeout=self.timeout,
        )
        if status == 200 and isinstance(payload, dict) and payload.get("access_token"):
            self.anon_token = str(payload["access_token"])
        return status, payload

    def bootstrap_oauth_config(self) -> tuple[int, dict[str, Any]]:
        status, _, payload = _http_call(
            "POST",
            ROCME_SETUP_URL,
            headers={
                "user-agent": USER_AGENT_ROCME,
                "content-type": "application/json; charset=utf-8",
                "accept-encoding": "gzip",
            },
            body=json.dumps({"registrationId": "", "deviceInfo": []}).encode("utf-8"),
            timeout=self.timeout,
        )
        if status == 200 and isinstance(payload, dict):
            self.oauth_cfg = payload.get("oAuthConfiguration") or {}
        return status, self.oauth_cfg

    def _basic_auth_header(self) -> str:
        client_id = str(self.oauth_cfg.get("client", ""))
        client_secret = str(self.oauth_cfg.get("secret", ""))
        raw = f"{client_id}:{client_secret}".encode()
        return "Basic " + base64.b64encode(raw).decode("ascii")

    def _validated_authority(self) -> str:
        raw = str(self.oauth_cfg.get("authority") or "https://identityserver.ute.com.uy")
        return validate_authority_url(raw)

    def authenticate_user(self, username: str, password: str) -> tuple[int, Any]:
        if not self.oauth_cfg:
            self.bootstrap_oauth_config()
        authority = self._validated_authority()
        form = urllib.parse.urlencode(
            {"grant_type": "password", "username": username, "password": password}
        ).encode("utf-8")
        status, _, payload = _http_call(
            "POST",
            f"{authority}/connect/token",
            headers={
                "user-agent": USER_AGENT_ROCME,
                "content-type": "application/x-www-form-urlencoded; charset=utf-8",
                "authorization": self._basic_auth_header(),
            },
            body=form,
            timeout=self.timeout,
        )
        if status == 200 and isinstance(payload, dict) and payload.get("access_token"):
            self.user_token = str(payload["access_token"])
            if payload.get("refresh_token"):
                self.refresh_token = str(payload["refresh_token"])
        return status, payload

    def test_refresh_token(self) -> tuple[int, Any]:
        if not self.refresh_token:
            raise RuntimeError("No hay refresh_token disponible")
        authority = self._validated_authority()
        form = urllib.parse.urlencode(
            {"grant_type": "refresh_token", "refresh_token": self.refresh_token}
        ).encode("utf-8")
        status, _, payload = _http_call(
            "POST",
            f"{authority}/connect/token",
            headers={
                "user-agent": USER_AGENT_ROCME,
                "content-type": "application/x-www-form-urlencoded; charset=utf-8",
                "authorization": self._basic_auth_header(),
            },
            body=form,
            timeout=self.timeout,
        )
        if status == 200 and isinstance(payload, dict) and payload.get("access_token"):
            self.user_token = str(payload["access_token"])
            if payload.get("refresh_token"):
                self.refresh_token = str(payload["refresh_token"])
        return status, payload

    def me_request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        use_user_token: bool = True,
    ) -> tuple[int, dict[str, str], Any]:
        token = self.user_token if use_user_token else self.anon_token
        if not token:
            raise RuntimeError("Token requerido no adquirido")
        headers = {
            "user-agent": USER_AGENT_ME,
            "accept-encoding": "gzip",
            "uniquekeyuser": self.unique_key,
            "authorization": f"Bearer {token}",
        }
        raw_body: bytes | None = None
        if body is not None:
            headers["content-type"] = "application/json; charset=utf-8"
            raw_body = json.dumps(body).encode("utf-8")
        else:
            headers["content-type"] = "application/json;"
        return _http_call(method, f"{ME_BASE_URL}{path}", headers, raw_body, self.timeout)


def print_section(title: str) -> None:
    print(f"\n{'=' * 72}\n{title}\n{'=' * 72}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Valida en vivo las respuestas de UTE Mueve API v2 (PII redactada)."
    )
    parser.add_argument(
        "--check-public-only",
        action="store_true",
        help="Solo valida token anónimo y /configuration/appversion sin pedir credenciales.",
    )
    parser.add_argument(
        "--start-date",
        default=f"{date.today().year}-01-01",
        help="Fecha inicial YYYY-MM-DD para /station/renewEnergy (default: inicio del año).",
    )
    parser.add_argument(
        "--end-date",
        default=date.today().isoformat(),
        help="Fecha final YYYY-MM-DD para /station/renewEnergy (default: hoy).",
    )
    parser.add_argument("--timeout", type=int, default=20)
    args = parser.parse_args()

    client = UteMueveProbeClient(timeout=args.timeout)

    print_section("1. Token anónimo (endpoints públicos de cargadores)")
    st, _ = client.acquire_anonymous_token()
    print(f"POST /api/v2/token -> HTTP {st}")
    if st != 200 or not client.anon_token:
        print("Error al adquirir token anónimo.")
        return 1
    st_ver, _, ver_payload = client.me_request(
        "GET", "/configuration/appversion", use_user_token=False
    )
    print(f"GET /configuration/appversion -> HTTP {st_ver}: {json.dumps(ver_payload, ensure_ascii=False)}")

    if args.check_public_only:
        return 0

    raw_ci = os.environ.get("UTE_MUEVE_CI") or getpass.getpass("\nIngresá tu CI (oculta, no se guarda): ")
    ci = normalize_customer_key(raw_ci)
    if not ci:
        print("CI vacía.", file=sys.stderr)
        return 2
    print(
        f"\nCI detectada ({mask_value(ci)}): dígito verificador="
        f"{'OK' if is_valid_uruguayan_ci(ci) else 'INVÁLIDO'}"
    )

    password = os.environ.get("UTE_MUEVE_PASSWORD") or getpass.getpass(
        "Ingresá tu contraseña de Mi UTE / UTE Mueve (oculta, no se guarda): "
    )
    if not password:
        print("Contraseña vacía.", file=sys.stderr)
        return 2

    print_section("2. Bootstrap OAuth2 + Login en identityserver.ute.com.uy")
    st_cfg, cfg = client.bootstrap_oauth_config()
    print(f"POST /customersapp/customers/setup -> HTTP {st_cfg} | client={cfg.get('client')!r}")
    if st_cfg != 200 or not cfg.get("secret"):
        print("No se pudo obtener oAuthConfiguration.")
        return 1

    st_auth, auth_payload = client.authenticate_user(ci, password)
    print(f"POST /connect/token (password) -> HTTP {st_auth}")
    if st_auth != 200 or not client.user_token:
        err_code = auth_payload.get("error") if isinstance(auth_payload, dict) else "unknown"
        print(f"Error de login (código={err_code!r}).")
        return 1

    scrub = tuple(s for s in (ci, password, client.user_token, client.refresh_token) if s)
    claims = redact_obj(decode_jwt_payload(client.user_token), scrub)
    exp = claims.get("exp")
    exp_str = (
        datetime.fromtimestamp(exp, tz=UTC).isoformat()
        if isinstance(exp, (int, float))
        else "?"
    )
    print(f"JWT usuario OK: aud={claims.get('aud')!r}, scope={claims.get('scope')!r}, exp={exp_str}")
    print(f"refresh_token recibido: {bool(client.refresh_token)}")

    if client.refresh_token:
        st_ref, _ = client.test_refresh_token()
        print(f"POST /connect/token (refresh_token) -> HTTP {st_ref}")

    print_section("3. GET /api/v2/remotecharge/user/{ci}")
    st_rc, hdr_rc, rc_payload = client.me_request(
        "GET", f"/remotecharge/user/{urllib.parse.quote(ci, safe='')}"
    )
    print(f"HTTP {st_rc} | X-Rate-Limit-Remaining={hdr_rc.get('X-Rate-Limit-Remaining')}")
    print(json.dumps(redact_obj(rc_payload, scrub), indent=2, ensure_ascii=False))

    print_section("4. GET /api/v2/card/{ci}")
    st_card, _, card_payload = client.me_request(
        "GET", f"/card/{urllib.parse.quote(ci, safe='')}"
    )
    print(f"HTTP {st_card}")
    print(json.dumps(redact_obj(card_payload, scrub), indent=2, ensure_ascii=False))

    card_ids: list[str] = []
    if isinstance(card_payload, dict) and isinstance(card_payload.get("data"), list):
        for entry in card_payload["data"]:
            if isinstance(entry, dict) and entry.get("cardId"):
                card_ids.append(str(entry["cardId"]))

    print_section("5. POST /api/v2/card/accounts/")
    st_acc, _, acc_payload = client.me_request(
        "POST", "/card/accounts/", body={"docType": "CI", "docNumber": ci, "onlyUte": False}
    )
    print(f"HTTP {st_acc}")
    print(json.dumps(redact_obj(acc_payload, scrub), indent=2, ensure_ascii=False))

    print_section("6. GET /api/v2/network/{ci}")
    st_net, _, net_payload = client.me_request(
        "GET", f"/network/{urllib.parse.quote(ci, safe='')}"
    )
    print(f"HTTP {st_net}")
    print(json.dumps(redact_obj(net_payload, scrub), indent=2, ensure_ascii=False))

    if card_ids:
        print_section(
            f"7. POST /api/v2/station/renewEnergy  "
            f"({len(card_ids)} tarjeta(s), {args.start_date} .. {args.end_date})"
        )
        st_re, _, re_payload = client.me_request(
            "POST",
            "/station/renewEnergy",
            body={"CardNumber": card_ids, "StartDate": args.start_date, "EndDate": args.end_date},
        )
        print(f"HTTP {st_re}")
        print(json.dumps(redact_obj(re_payload, scrub), indent=2, ensure_ascii=False))
        if isinstance(re_payload, dict) and isinstance(re_payload.get("data"), dict):
            d = re_payload["data"]
            kwh = (d.get("accEnergy") or 0.0) / 1000.0
            ren_kwh = (d.get("accRenewEnergy") or 0.0) / 1000.0
            cost = d.get("accCost") or 0.0
            pct = (ren_kwh / kwh * 100.0) if kwh > 0 else 0.0
            print(
                f"\nResumen: {kwh:.3f} kWh totales | {ren_kwh:.3f} kWh renovables "
                f"({pct:.1f}%) | $ {cost:.2f} UYU"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
