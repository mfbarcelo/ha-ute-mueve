"""Service handlers for UTE Mueve."""

from __future__ import annotations

from datetime import date, datetime, time
import math
import re
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
import voluptuous as vol

from .api import UteMueveAuthError, UteMueveError
from .const import (
    ATTR_CARD_IDS,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_END_DATE,
    ATTR_FORCE_REFRESH,
    ATTR_LATITUDE,
    ATTR_LONGITUDE,
    ATTR_MAX_DISTANCE_M,
    ATTR_START_DATE,
    DOMAIN,
    MAX_ENERGY_QUERY_DAYS,
    SERVICE_FIND_NEAREST_STATION,
    SERVICE_GET_ENERGY_SUMMARY,
)
from .coordinator import UteMueveCoordinator

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$")


def _parse_iso_bound(value: Any, *, is_end: bool = False) -> tuple[str, datetime]:
    """Parse strict YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS calendar timestamp."""
    text = str(value).strip()
    if _DATE_ONLY_RE.match(text):
        try:
            parsed_d = date.fromisoformat(text)
        except ValueError as err:
            raise vol.Invalid(f"Invalid calendar date: {text}") from err
        bound_time = time(23, 59, 59) if is_end else time(0, 0, 0)
        return text, datetime.combine(parsed_d, bound_time)

    if _DATETIME_RE.match(text):
        try:
            parsed_dt = datetime.fromisoformat(text)
        except ValueError as err:
            raise vol.Invalid(f"Invalid calendar datetime: {text}") from err
        return text, parsed_dt

    raise vol.Invalid(
        f"Date must be YYYY-MM-DD or YYYY-MM-DDTHH:MM:SS (got: {text[:32]})"
    )


def _validate_iso_date_str(value: Any) -> str:
    text, _ = _parse_iso_bound(value)
    return text


def _validate_finite_float(min_val: float, max_val: float) -> Any:
    def _validator(value: Any) -> float:
        if isinstance(value, bool):
            raise vol.Invalid("Must be a number, not boolean")
        try:
            parsed = float(value)
        except (TypeError, ValueError) as err:
            raise vol.Invalid("Must be a number") from err
        if not math.isfinite(parsed):
            raise vol.Invalid("Must be a finite number")
        if parsed < min_val or parsed > max_val:
            raise vol.Invalid(f"Value must be between {min_val} and {max_val}")
        return parsed

    return _validator


def _normalize_card_ids(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        raw = [c.strip() for c in value.split(",") if c.strip()]
    elif isinstance(value, list):
        raw = [str(c).strip() for c in value if c is not None and str(c).strip()]
    else:
        raise vol.Invalid(
            "card_ids must be a list of strings or a comma-separated string"
        )
    return list(dict.fromkeys(raw))


GET_ENERGY_SUMMARY_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_START_DATE): _validate_iso_date_str,
        vol.Required(ATTR_END_DATE): _validate_iso_date_str,
        vol.Optional(ATTR_CARD_IDS): _normalize_card_ids,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)

FIND_NEAREST_STATION_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_LATITUDE): _validate_finite_float(-90.0, 90.0),
        vol.Required(ATTR_LONGITUDE): _validate_finite_float(-180.0, 180.0),
        vol.Optional(ATTR_MAX_DISTANCE_M, default=500.0): _validate_finite_float(
            1.0, 50000.0
        ),
        vol.Optional(ATTR_FORCE_REFRESH, default=False): cv.boolean,
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
    }
)


def _resolve_coordinator(
    hass: HomeAssistant, config_entry_id: str | None
) -> UteMueveCoordinator:
    loaded_entries = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if not loaded_entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_loaded_entry",
        )

    if config_entry_id:
        for entry in loaded_entries:
            if entry.entry_id == config_entry_id:
                return entry.runtime_data
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_found",
            translation_placeholders={"entry_id": config_entry_id[:64]},
        )

    if len(loaded_entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="multiple_entries",
        )

    return loaded_entries[0].runtime_data


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register UTE Mueve domain actions."""
    if not hass.services.has_service(DOMAIN, SERVICE_GET_ENERGY_SUMMARY):

        async def _handle_get_energy_summary(call: ServiceCall) -> ServiceResponse:
            coordinator = _resolve_coordinator(
                hass, call.data.get(ATTR_CONFIG_ENTRY_ID)
            )
            owned_cards = set(coordinator.data.cards.keys()) if coordinator.data else set()
            requested_cards: list[str] = call.data.get(ATTR_CARD_IDS) or []

            if requested_cards:
                invalid_cards = [c for c in requested_cards if c not in owned_cards]
                if invalid_cards:
                    preview = ", ".join(c[:32] for c in invalid_cards[:5])
                    if len(invalid_cards) > 5:
                        preview += ", ..."
                    raise ServiceValidationError(
                        translation_domain=DOMAIN,
                        translation_key="invalid_card_ids",
                        translation_placeholders={"card_ids": preview},
                    )
                card_ids = list(dict.fromkeys(requested_cards))
            else:
                card_ids = sorted(owned_cards)

            if not card_ids:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="no_cards",
                )

            start_str, start_dt = _parse_iso_bound(call.data[ATTR_START_DATE], is_end=False)
            end_str, end_dt = _parse_iso_bound(call.data[ATTR_END_DATE], is_end=True)

            if start_dt > end_dt:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_date_range",
                )
            if (end_dt.date() - start_dt.date()).days > MAX_ENERGY_QUERY_DAYS:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="date_range_too_large",
                    translation_placeholders={"max_days": str(MAX_ENERGY_QUERY_DAYS)},
                )

            try:
                summary = await coordinator.api.async_get_renew_energy(
                    card_ids=card_ids,
                    start_date=start_str,
                    end_date=end_str,
                )
            except UteMueveAuthError as err:
                coordinator.config_entry.async_start_reauth(hass)
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="auth_failed",
                ) from err
            except UteMueveError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="energy_query_failed",
                    translation_placeholders={"error": str(err)},
                ) from err

            return summary.to_service_dict(card_ids)

        hass.services.async_register(
            DOMAIN,
            SERVICE_GET_ENERGY_SUMMARY,
            _handle_get_energy_summary,
            schema=GET_ENERGY_SUMMARY_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )

    if not hass.services.has_service(DOMAIN, SERVICE_FIND_NEAREST_STATION):

        async def _handle_find_nearest_station(call: ServiceCall) -> ServiceResponse:
            coordinator = _resolve_coordinator(
                hass, call.data.get(ATTR_CONFIG_ENTRY_ID)
            )
            lat = float(call.data[ATTR_LATITUDE])
            lon = float(call.data[ATTR_LONGITUDE])
            max_dist = float(call.data[ATTR_MAX_DISTANCE_M])
            force_refresh = bool(call.data[ATTR_FORCE_REFRESH])

            try:
                station, dist, count = await coordinator.api.async_find_nearest_station(
                    latitude=lat,
                    longitude=lon,
                    max_distance_m=max_dist,
                    force_refresh=force_refresh,
                )
            except UteMueveError as err:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="station_query_failed",
                    translation_placeholders={"error": str(err)},
                ) from err

            safe_dist = (
                round(dist, 1) if (dist is not None and math.isfinite(dist)) else None
            )
            return {
                "found": station is not None,
                "station": station.to_service_dict(dist) if station else None,
                "distance_m": safe_dist,
                "cached_stations_count": count,
            }

        hass.services.async_register(
            DOMAIN,
            SERVICE_FIND_NEAREST_STATION,
            _handle_find_nearest_station,
            schema=FIND_NEAREST_STATION_SCHEMA,
            supports_response=SupportsResponse.ONLY,
        )
