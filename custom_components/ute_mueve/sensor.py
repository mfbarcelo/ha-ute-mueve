"""Sensor platform for UTE Mueve."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import UteMueveConfigEntry
from .const import CURRENCY_UYU, DOMAIN
from .coordinator import URUGUAY_ZONE, UteMueveCoordinator
from .entity import UteMueveAccountEntity, UteMueveCardEntity
from .models import UteMueveCard, UteMueveCardMetrics, UteMueveEnergySummary

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class UteMueveMetricSensorDescription(SensorEntityDescription):
    """Describes an energy/cost/renewable sensor extracted from UteMueveCardMetrics."""

    period_fn: Callable[[UteMueveCardMetrics], UteMueveEnergySummary]
    value_fn: Callable[[UteMueveEnergySummary], float | None]
    attrs_fn: Callable[[UteMueveEnergySummary], dict[str, Any]]
    uses_last_reset: bool = False


def _period_last_reset(summary: UteMueveEnergySummary | None) -> datetime | None:
    if summary is None or not summary.start_date:
        return None
    try:
        dt = datetime.fromisoformat(summary.start_date)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=URUGUAY_ZONE)
    return dt


def _energy_attrs(summary: UteMueveEnergySummary) -> dict[str, Any]:
    return {
        "start_date": summary.start_date,
        "end_date": summary.end_date,
        "has_data": summary.has_data,
        "wh": round(summary.wh, 2),
        "renewable_kwh": summary.renewable_kwh,
        "renewable_pct": summary.renewable_pct,
    }


def _cost_attrs(summary: UteMueveEnergySummary) -> dict[str, Any]:
    avg = round(summary.cost_uyu / summary.kwh, 2) if summary.kwh > 0 else None
    return {
        "start_date": summary.start_date,
        "end_date": summary.end_date,
        "has_data": summary.has_data,
        "kwh": summary.kwh,
        "avg_uyu_per_kwh": avg,
    }


def _renewable_attrs(summary: UteMueveEnergySummary) -> dict[str, Any]:
    return {
        "start_date": summary.start_date,
        "end_date": summary.end_date,
        "has_data": summary.has_data,
        "total_kwh": summary.kwh,
        "renewable_kwh": summary.renewable_kwh,
    }


METRIC_SENSOR_DESCRIPTIONS: tuple[UteMueveMetricSensorDescription, ...] = (
    UteMueveMetricSensorDescription(
        key="energy_today",
        translation_key="energy_today",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        period_fn=lambda m: m.today,
        value_fn=lambda s: s.kwh,
        attrs_fn=_energy_attrs,
        uses_last_reset=True,
    ),
    UteMueveMetricSensorDescription(
        key="energy_month",
        translation_key="energy_month",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        period_fn=lambda m: m.month,
        value_fn=lambda s: s.kwh,
        attrs_fn=_energy_attrs,
        uses_last_reset=True,
    ),
    UteMueveMetricSensorDescription(
        key="energy_year",
        translation_key="energy_year",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        period_fn=lambda m: m.year,
        value_fn=lambda s: s.kwh,
        attrs_fn=_energy_attrs,
        uses_last_reset=True,
    ),
    UteMueveMetricSensorDescription(
        key="cost_today",
        translation_key="cost_today",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_UYU,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        period_fn=lambda m: m.today,
        value_fn=lambda s: round(s.cost_uyu, 2),
        attrs_fn=_cost_attrs,
        uses_last_reset=True,
    ),
    UteMueveMetricSensorDescription(
        key="cost_month",
        translation_key="cost_month",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_UYU,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        period_fn=lambda m: m.month,
        value_fn=lambda s: round(s.cost_uyu, 2),
        attrs_fn=_cost_attrs,
        uses_last_reset=True,
    ),
    UteMueveMetricSensorDescription(
        key="cost_year",
        translation_key="cost_year",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY_UYU,
        state_class=SensorStateClass.TOTAL,
        suggested_display_precision=2,
        period_fn=lambda m: m.year,
        value_fn=lambda s: round(s.cost_uyu, 2),
        attrs_fn=_cost_attrs,
        uses_last_reset=True,
    ),
    UteMueveMetricSensorDescription(
        key="renewable_month",
        translation_key="renewable_month",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        period_fn=lambda m: m.month,
        value_fn=lambda s: s.renewable_pct,
        attrs_fn=_renewable_attrs,
    ),
    UteMueveMetricSensorDescription(
        key="renewable_year",
        translation_key="renewable_year",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        period_fn=lambda m: m.year,
        value_fn=lambda s: s.renewable_pct,
        attrs_fn=_renewable_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UteMueveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up UTE Mueve sensors from a config entry, with dynamic card discovery."""
    coordinator = entry.runtime_data
    known_card_ids: set[str] = set()
    account_totals_added = False

    def _build_new_entities(include_base: bool) -> list[SensorEntity]:
        nonlocal account_totals_added
        entities: list[SensorEntity] = []
        if include_base:
            entities.append(UteMueveEnabledNetworksSensor(coordinator))

        if coordinator.data:
            for card_id, card in coordinator.data.cards.items():
                if card_id in known_card_ids:
                    continue
                known_card_ids.add(card_id)
                entities.append(UteMueveCardStatusSensor(coordinator, card))
                for description in METRIC_SENSOR_DESCRIPTIONS:
                    entities.append(
                        UteMueveCardMetricSensor(coordinator, card, description)
                    )

            if coordinator.data.account_metrics is not None and not account_totals_added:
                account_totals_added = True
                for description in METRIC_SENSOR_DESCRIPTIONS:
                    entities.append(
                        UteMueveAccountMetricSensor(coordinator, description)
                    )
        return entities

    def _sync_renamed_card_devices() -> None:
        if not coordinator.data or not hasattr(dr, "async_get"):
            return
        dev_reg = dr.async_get(hass)
        for card_id, card in coordinator.data.cards.items():
            device = dev_reg.async_get_device(
                identifiers={(DOMAIN, f"card_{entry.entry_id}_{card_id}")}
            )
            if device is None:
                continue
            expected_name = (
                f"UTE Mueve {card.alias}" if card.alias else f"UTE Mueve {card.card_id}"
            )
            expected_model = (
                f"RFID Card ({card.card_use_type_desc})"
                if card.card_use_type_desc
                else "RFID Card"
            )
            if device.name != expected_name or device.model != expected_model:
                dev_reg.async_update_device(
                    device.id,
                    name=expected_name,
                    model=expected_model,
                )

    async_add_entities(_build_new_entities(include_base=True))

    @callback
    def _async_check_new_cards() -> None:
        new_entities = _build_new_entities(include_base=False)
        if new_entities:
            async_add_entities(new_entities)
        _sync_renamed_card_devices()

    entry.async_on_unload(coordinator.async_add_listener(_async_check_new_cards))


class UteMueveEnabledNetworksSensor(UteMueveAccountEntity, SensorEntity):
    """Number and details of charging networks enabled for the account."""

    _attr_translation_key = "enabled_networks"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: UteMueveCoordinator) -> None:
        super().__init__(coordinator, "enabled_networks")

    @property
    def native_value(self) -> int | None:
        if not self.coordinator.data:
            return None
        return len(self.coordinator.data.networks)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data:
            return {}
        return {
            "network_ids": [n.network_id for n in self.coordinator.data.networks],
            "networks": [
                {
                    "id": n.network_id,
                    "description": n.description,
                    "source": n.source,
                }
                for n in self.coordinator.data.networks
            ],
            "card_count": len(self.coordinator.data.cards),
            "account_count": len(self.coordinator.data.accounts),
        }


class UteMueveCardStatusSensor(UteMueveCardEntity, SensorEntity):
    """Status of an individual UTE Mueve RFID card."""

    _attr_translation_key = "card_status"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: UteMueveCoordinator, card: UteMueveCard) -> None:
        super().__init__(coordinator, card, "card_status")

    @property
    def native_value(self) -> str | None:
        card = self._card
        return card.status if card else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        card = self._card
        if not card:
            return {}
        return {
            "card_id": card.card_id,
            "alias": card.alias,
            "status_date": card.status_date,
            "owner": card.owner,
            "shared": card.shared,
            "card_use_type": card.card_use_type,
            "card_use_type_desc": card.card_use_type_desc,
        }


class UteMueveCardMetricSensor(UteMueveCardEntity, SensorEntity):
    """Energy, cost, or renewable percentage sensor for a single RFID card."""

    entity_description: UteMueveMetricSensorDescription

    def __init__(
        self,
        coordinator: UteMueveCoordinator,
        card: UteMueveCard,
        description: UteMueveMetricSensorDescription,
    ) -> None:
        super().__init__(coordinator, card, description.key)
        self.entity_description = description

    def _summary(self) -> UteMueveEnergySummary | None:
        if not self.coordinator.data:
            return None
        metrics = self.coordinator.data.card_metrics.get(self._card_id)
        if not metrics:
            return None
        return self.entity_description.period_fn(metrics)

    @property
    def native_value(self) -> float | None:
        summary = self._summary()
        if summary is None:
            return None
        return self.entity_description.value_fn(summary)

    @property
    def last_reset(self) -> datetime | None:
        if not self.entity_description.uses_last_reset:
            return None
        return _period_last_reset(self._summary())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        summary = self._summary()
        if summary is None:
            return {"card_id": self._card_id}
        attrs = self.entity_description.attrs_fn(summary)
        attrs["card_id"] = self._card_id
        return attrs


class UteMueveAccountMetricSensor(UteMueveAccountEntity, SensorEntity):
    """Combined account-level energy/cost sensor (created when >1 RFID cards exist)."""

    entity_description: UteMueveMetricSensorDescription

    def __init__(
        self,
        coordinator: UteMueveCoordinator,
        description: UteMueveMetricSensorDescription,
    ) -> None:
        super().__init__(coordinator, f"total_{description.key}")
        self.entity_description = description

    @property
    def available(self) -> bool:
        return (
            super().available
            and self.coordinator.data is not None
            and self.coordinator.data.account_metrics is not None
        )

    def _summary(self) -> UteMueveEnergySummary | None:
        if not self.coordinator.data or not self.coordinator.data.account_metrics:
            return None
        return self.entity_description.period_fn(self.coordinator.data.account_metrics)

    @property
    def native_value(self) -> float | None:
        summary = self._summary()
        if summary is None:
            return None
        return self.entity_description.value_fn(summary)

    @property
    def last_reset(self) -> datetime | None:
        if not self.entity_description.uses_last_reset:
            return None
        return _period_last_reset(self._summary())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        summary = self._summary()
        card_ids = (
            list(self.coordinator.data.cards.keys()) if self.coordinator.data else []
        )
        if summary is None:
            return {"card_ids": card_ids}
        attrs = self.entity_description.attrs_fn(summary)
        attrs["card_ids"] = card_ids
        return attrs
