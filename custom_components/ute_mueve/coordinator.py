"""DataUpdateCoordinator for UTE Mueve."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
import inspect
import logging
import time
from typing import Any
from zoneinfo import ZoneInfo

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    UteMueveApiClient,
    UteMueveAuthError,
    UteMueveError,
    UteMueveRateLimitError,
)
from .const import (
    CARD_PACING_DELAY_SECONDS,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL_MINUTES,
    DOMAIN,
    MAX_SCAN_INTERVAL_MINUTES,
    METADATA_CACHE_TTL_SECONDS,
    MIN_SCAN_INTERVAL_MINUTES,
    URUGUAY_TZ,
)
from .models import (
    UteMueveAccount,
    UteMueveCard,
    UteMueveCardMetrics,
    UteMueveData,
    UteMueveEnergySummary,
    UteMueveNetwork,
)

_LOGGER = logging.getLogger(__name__)
URUGUAY_ZONE = ZoneInfo(URUGUAY_TZ)
_UPDATE_FAILED_SUPPORTS_RETRY_AFTER = (
    "retry_after" in inspect.signature(UpdateFailed.__init__).parameters
)


def clamp_scan_minutes(raw: Any) -> int:
    """Clamp polling interval minutes to the supported range."""
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_SCAN_INTERVAL_MINUTES
    return max(MIN_SCAN_INTERVAL_MINUTES, min(MAX_SCAN_INTERVAL_MINUTES, val))


def _sum_summaries(
    summaries: list[UteMueveEnergySummary],
    start_date: str,
    end_date: str,
) -> UteMueveEnergySummary:
    has_data = any(s.has_data for s in summaries)
    return UteMueveEnergySummary(
        start_date=start_date,
        end_date=end_date,
        has_data=has_data,
        wh=sum(s.wh for s in summaries),
        renewable_wh=sum(s.renewable_wh for s in summaries),
        cost_uyu=sum(s.cost_uyu for s in summaries),
    )


def _guard_transient_null(
    previous: UteMueveEnergySummary | None,
    current: UteMueveEnergySummary,
) -> UteMueveEnergySummary:
    """Avoid dropping a non-zero mid-period total to 0 on transient `data: null`."""
    if (
        not current.has_data
        and previous is not None
        and previous.has_data
        and (previous.wh > 0 or previous.cost_uyu > 0)
        and previous.start_date == current.start_date
    ):
        _LOGGER.debug(
            "Ignoring transient empty renewEnergy response for period starting %s",
            current.start_date,
        )
        return replace(previous, end_date=current.end_date)
    return current


class UteMueveCoordinator(DataUpdateCoordinator[UteMueveData]):
    """Coordinate polling UTE Mueve API v2 for a single account."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        api: UteMueveApiClient,
    ) -> None:
        scan_minutes = clamp_scan_minutes(
            config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_MINUTES)
        )
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{config_entry.entry_id}",
            update_interval=timedelta(minutes=scan_minutes),
            config_entry=config_entry,
        )
        self.api = api
        self._cached_cards: dict[str, UteMueveCard] = {}
        self._cached_accounts: list[UteMueveAccount] = []
        self._cached_networks: list[UteMueveNetwork] = []
        self._metadata_fetched_at: float = 0.0

    async def _async_refresh_metadata_if_needed(self) -> None:
        now = time.monotonic()
        if (
            self._metadata_fetched_at > 0
            and (now - self._metadata_fetched_at) < METADATA_CACHE_TTL_SECONDS
        ):
            return

        cards_list = await self.api.async_get_cards()

        try:
            accounts_list = await self.api.async_get_card_accounts()
        except (UteMueveAuthError, UteMueveRateLimitError):
            raise
        except UteMueveError as err:
            if self._metadata_fetched_at > 0:
                _LOGGER.warning("Keeping cached UTE Mueve accounts after error: %s", err)
                accounts_list = list(self._cached_accounts)
            else:
                raise

        try:
            networks_list = await self.api.async_get_networks()
        except (UteMueveAuthError, UteMueveRateLimitError):
            raise
        except UteMueveError as err:
            if self._metadata_fetched_at > 0:
                _LOGGER.warning("Keeping cached UTE Mueve networks after error: %s", err)
                networks_list = list(self._cached_networks)
            else:
                raise

        card_to_account: dict[str, str] = {}
        for acc in accounts_list:
            for cid in acc.card_ids:
                card_to_account[cid] = acc.account_id

        enriched_cards: dict[str, UteMueveCard] = {}
        for card in cards_list:
            enriched_cards[card.card_id] = replace(
                card,
                account_id=card_to_account.get(card.card_id),
            )

        self._cached_cards = enriched_cards
        self._cached_accounts = accounts_list
        self._cached_networks = networks_list
        self._metadata_fetched_at = now

    async def _async_update_data(self) -> UteMueveData:
        prev_data = self.data
        try:
            await self._async_refresh_metadata_if_needed()
            active_remote_charge = await self.api.async_get_active_remote_charge()

            today = datetime.now(URUGUAY_ZONE).date()
            today_str = today.isoformat()
            month_start_str = today.replace(day=1).isoformat()
            year_start_str = today.replace(month=1, day=1).isoformat()

            card_metrics: dict[str, UteMueveCardMetrics] = {}
            card_ids = list(self._cached_cards.keys())
            for idx, card_id in enumerate(card_ids):
                if idx > 0 and CARD_PACING_DELAY_SECONDS > 0:
                    await asyncio.sleep(CARD_PACING_DELAY_SECONDS)

                prev_metrics = (
                    prev_data.card_metrics.get(card_id) if prev_data else None
                )

                year_raw = await self.api.async_get_renew_energy(
                    [card_id], year_start_str, today_str
                )
                year_summary = _guard_transient_null(
                    prev_metrics.year if prev_metrics else None, year_raw
                )

                if year_summary.wh <= 0 and year_summary.cost_uyu <= 0:
                    month_summary = UteMueveEnergySummary(
                        start_date=month_start_str,
                        end_date=today_str,
                        has_data=False,
                    )
                    today_summary = UteMueveEnergySummary(
                        start_date=today_str,
                        end_date=today_str,
                        has_data=False,
                    )
                else:
                    month_raw = await self.api.async_get_renew_energy(
                        [card_id], month_start_str, today_str
                    )
                    month_summary = _guard_transient_null(
                        prev_metrics.month if prev_metrics else None, month_raw
                    )
                    if month_summary.wh <= 0 and month_summary.cost_uyu <= 0:
                        today_summary = UteMueveEnergySummary(
                            start_date=today_str,
                            end_date=today_str,
                            has_data=False,
                        )
                    else:
                        today_raw = await self.api.async_get_renew_energy(
                            [card_id], today_str, today_str
                        )
                        today_summary = _guard_transient_null(
                            prev_metrics.today if prev_metrics else None, today_raw
                        )

                card_metrics[card_id] = UteMueveCardMetrics(
                    today=today_summary,
                    month=month_summary,
                    year=year_summary,
                )

            account_metrics: UteMueveCardMetrics | None = None
            if len(card_metrics) > 1:
                all_metrics = list(card_metrics.values())
                account_metrics = UteMueveCardMetrics(
                    today=_sum_summaries(
                        [m.today for m in all_metrics], today_str, today_str
                    ),
                    month=_sum_summaries(
                        [m.month for m in all_metrics], month_start_str, today_str
                    ),
                    year=_sum_summaries(
                        [m.year for m in all_metrics], year_start_str, today_str
                    ),
                )

            return UteMueveData(
                cards=dict(self._cached_cards),
                card_metrics=card_metrics,
                account_metrics=account_metrics,
                accounts=list(self._cached_accounts),
                networks=list(self._cached_networks),
                active_remote_charge=active_remote_charge,
            )

        except UteMueveAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN,
                translation_key="auth_failed",
            ) from err
        except UteMueveRateLimitError as err:
            if _UPDATE_FAILED_SUPPORTS_RETRY_AFTER:
                raise UpdateFailed(
                    translation_domain=DOMAIN,
                    translation_key="rate_limited",
                    retry_after=err.retry_after,
                ) from err
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
            ) from err
        except UteMueveError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err
