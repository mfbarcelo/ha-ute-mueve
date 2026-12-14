"""Data models and helper utilities for UTE Mueve."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import re
from typing import Any


def normalize_ci(raw: str) -> str:
    """Strip dots, dashes, and whitespace from a Uruguayan CI."""
    return re.sub(r"\D", "", raw.strip())


def hash_ci(raw: str) -> str:
    """Return a deterministic domain-prefixed pseudonym for ConfigEntry deduplication.

    Note: Because Uruguayan national IDs span a small numeric space (~10^7 values),
    this is deterministic pseudonymization for duplicate detection, NOT irreversible
    anonymization. Entity and device registry IDs should use ``entry.entry_id``.
    """
    digits = normalize_ci(raw)
    return hashlib.sha256(f"ute_mueve:{digits}".encode("utf-8")).hexdigest()[:24]


def is_valid_uruguayan_ci(raw: str) -> bool:
    """Validate a Uruguayan CI (6-8 digits) using the official check digit algorithm."""
    digits = normalize_ci(raw)
    if not re.fullmatch(r"\d{6,8}", digits):
        return False
    padded = digits.zfill(8)
    weights = (2, 9, 8, 7, 6, 3, 4)
    total = sum(int(padded[idx]) * weights[idx] for idx in range(7))
    expected = (10 - (total % 10)) % 10
    return int(padded[7]) == expected


def mask_ci(ci: str) -> str:
    """Mask a CI keeping only the last 4 digits."""
    digits = normalize_ci(ci)
    if len(digits) <= 4:
        return "*" * len(digits)
    return "*" * (len(digits) - 4) + digits[-4:]


def haversine_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in meters between two WGS84 coordinates."""
    earth_radius_m = 6_371_000.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    return 2.0 * earth_radius_m * math.asin(min(1.0, math.sqrt(a)))


@dataclass(frozen=True)
class UteMueveCard:
    """An RFID card registered under a UTE Mueve account."""

    card_id: str
    alias: str = ""
    status: str | None = None
    status_date: str | None = None
    owner: bool = True
    card_use_type: int | None = None
    card_use_type_desc: str | None = None
    shared: bool = False
    account_id: str | None = None

    @property
    def display_name(self) -> str:
        """Human-friendly card label."""
        if self.alias and self.alias.strip():
            return f"{self.alias.strip()} ({self.card_id})"
        return self.card_id


@dataclass(frozen=True)
class UteMueveAccount:
    """An electric mobility billing account returned by /card/accounts/."""

    account_id: str
    uso: str | None = None
    card_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class UteMueveNetwork:
    """A charging network enabled for the user."""

    network_id: str
    description: str
    source: str | None = None


@dataclass(frozen=True)
class UteMueveEnergySummary:
    """Aggregated energy and cost returned by /station/renewEnergy."""

    start_date: str
    end_date: str
    has_data: bool = False
    wh: float = 0.0
    renewable_wh: float = 0.0
    cost_uyu: float = 0.0

    @property
    def kwh(self) -> float:
        return round(max(0.0, self.wh) / 1000.0, 3)

    @property
    def renewable_kwh(self) -> float:
        return round(max(0.0, self.renewable_wh) / 1000.0, 3)

    @property
    def renewable_pct(self) -> float | None:
        if self.wh <= 0:
            return None
        pct = (self.renewable_wh / self.wh) * 100.0
        return round(max(0.0, min(100.0, pct)), 1)

    def to_service_dict(self, card_ids: list[str]) -> dict[str, Any]:
        return {
            "start_date": self.start_date,
            "end_date": self.end_date,
            "card_ids": card_ids,
            "has_data": self.has_data,
            "wh": round(max(0.0, self.wh), 2),
            "kwh": self.kwh,
            "renewable_wh": round(max(0.0, self.renewable_wh), 2),
            "renewable_kwh": self.renewable_kwh,
            "renewable_pct": self.renewable_pct,
            "cost_uyu": round(max(0.0, self.cost_uyu), 2),
            "currency": "UYU",
        }


@dataclass(frozen=True)
class UteMueveRemoteCharge:
    """Active remote charging session returned by /remotecharge/user/{ci}.

    Only allowlisted non-PII telemetry fields are extracted and exposed.
    """

    transaction_id: str | None = None
    station_id: str | None = None
    connector_id: str | None = None
    status: str | None = None
    start_time: str | None = None
    energy_kwh: float | None = None
    cost: float | None = None

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> UteMueveRemoteCharge:
        """Extract only allowlisted non-PII fields from an upstream session dict."""
        tx_id: str | None = None
        for key in ("transactionId", "idTransaction", "transaction_id", "id"):
            val = raw.get(key)
            if val is not None and str(val).strip():
                tx_id = str(val).strip()
                break

        def _opt_str(key: str) -> str | None:
            val = raw.get(key)
            return str(val).strip() if val is not None and str(val).strip() else None

        def _opt_float(key: str) -> float | None:
            val = raw.get(key)
            if val is None:
                return None
            try:
                f = float(val)
                return f if math.isfinite(f) else None
            except (TypeError, ValueError):
                return None

        return cls(
            transaction_id=tx_id,
            station_id=_opt_str("stationId"),
            connector_id=_opt_str("connectorId"),
            status=_opt_str("status"),
            start_time=_opt_str("startTime"),
            energy_kwh=_opt_float("energyKwh"),
            cost=_opt_float("cost"),
        )

    def to_safe_attributes(self) -> dict[str, Any]:
        """Return strictly allowlisted non-PII attributes for HA state/diagnostics."""
        attrs: dict[str, Any] = {
            "transaction_id": self.transaction_id,
            "station_id": self.station_id,
            "connector_id": self.connector_id,
            "status": self.status,
        }
        if self.start_time is not None:
            attrs["start_time"] = self.start_time
        if self.energy_kwh is not None:
            attrs["energy_kwh"] = round(self.energy_kwh, 3)
        if self.cost is not None:
            attrs["cost"] = round(self.cost, 2)
        return attrs


@dataclass(frozen=True)
class UteMueveStation:
    """Public charging station returned by /station/statusFiltered."""

    station_id: str
    name: str
    lat: float
    lng: float
    network: str | None = None
    source: str | None = None
    status: int | str | None = None
    status_details: str | None = None
    address: str | None = None

    def to_service_dict(self, distance_m: float | None = None) -> dict[str, Any]:
        data: dict[str, Any] = {
            "station_id": self.station_id,
            "name": self.name,
            "lat": self.lat,
            "lng": self.lng,
            "network": self.network,
            "source": self.source,
            "status": self.status,
            "status_details": self.status_details,
        }
        if self.address:
            data["address"] = self.address
        if distance_m is not None and math.isfinite(distance_m):
            data["distance_m"] = round(distance_m, 1)
        return data


@dataclass(frozen=True)
class UteMueveCardMetrics:
    """Period energy/cost metrics for one RFID card (or combined account)."""

    today: UteMueveEnergySummary
    month: UteMueveEnergySummary
    year: UteMueveEnergySummary


@dataclass
class UteMueveData:
    """Full coordinator snapshot."""

    cards: dict[str, UteMueveCard] = field(default_factory=dict)
    card_metrics: dict[str, UteMueveCardMetrics] = field(default_factory=dict)
    account_metrics: UteMueveCardMetrics | None = None
    accounts: list[UteMueveAccount] = field(default_factory=list)
    networks: list[UteMueveNetwork] = field(default_factory=list)
    active_remote_charge: UteMueveRemoteCharge | None = None
