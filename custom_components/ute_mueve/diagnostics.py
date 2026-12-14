"""Diagnostics support for UTE Mueve (with automatic PII redaction)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import UteMueveConfigEntry
from .const import CONF_CI, CONF_PASSWORD, CONF_REFRESH_TOKEN, CONF_UNIQUE_KEY

TO_REDACT = {
    CONF_CI,
    CONF_PASSWORD,
    CONF_REFRESH_TOKEN,
    CONF_UNIQUE_KEY,
    "title",
    "secret",
    "access_token",
    "account_id",
    "accountId",
    "card_id",
    "cardId",
    "card_ids",
    "cardNumber",
    "alias",
    "docNumber",
    "documentNumber",
    "identifNumber",
    "firstName",
    "lastName",
    "email",
    "phone",
    "telefono",
    "username",
    "urn:ute:username",
    "userId",
    "customerId",
    "payerCardId",
    "firstSixDigits",
    "lastFourDigits",
    "transaction_id",
    "station_id",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: UteMueveConfigEntry,
) -> dict[str, Any]:
    """Return redacted diagnostics for a UTE Mueve config entry."""
    coordinator = getattr(entry, "runtime_data", None)
    data = coordinator.data if coordinator is not None else None

    snapshot: dict[str, Any] = {}
    if data is not None:
        # Anonymize dict keys so RFID card IDs never leak as unredacted keys
        anon_cards: dict[str, Any] = {}
        anon_metrics: dict[str, Any] = {}
        for idx, (cid, card) in enumerate(data.cards.items(), start=1):
            label = f"card_{idx}"
            anon_cards[label] = asdict(card)
            if cid in data.card_metrics:
                anon_metrics[label] = asdict(data.card_metrics[cid])

        snapshot = {
            "cards": anon_cards,
            "card_metrics": anon_metrics,
            "account_metrics": (
                asdict(data.account_metrics) if data.account_metrics else None
            ),
            "accounts": [asdict(acc) for acc in data.accounts],
            "networks": [asdict(net) for net in data.networks],
            "active_remote_charge": (
                data.active_remote_charge.to_safe_attributes()
                if data.active_remote_charge
                else None
            ),
        }

    return async_redact_data(
        {
            "entry": {
                "title": entry.title,
                "data": dict(entry.data),
                "options": dict(entry.options),
            },
            "coordinator": {
                "loaded": coordinator is not None,
                "last_update_success": (
                    coordinator.last_update_success if coordinator is not None else None
                ),
                "update_interval_seconds": (
                    coordinator.update_interval.total_seconds()
                    if coordinator is not None and coordinator.update_interval
                    else None
                ),
                "auth_failed": (
                    coordinator.api.auth_failed if coordinator is not None else None
                ),
            },
            "data": snapshot,
        },
        TO_REDACT,
    )
