"""Base entity classes for UTE Mueve."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER
from .coordinator import UteMueveCoordinator
from .models import UteMueveCard


class UteMueveAccountEntity(CoordinatorEntity[UteMueveCoordinator]):
    """Base entity attached to the UTE Mueve Account hub device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: UteMueveCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"account_{entry_id}")},
            name=coordinator.config_entry.title,
            manufacturer=MANUFACTURER,
            model="UTE Mueve",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data is not None


class UteMueveCardEntity(CoordinatorEntity[UteMueveCoordinator]):
    """Base entity attached to an individual UTE Mueve RFID card device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: UteMueveCoordinator,
        card: UteMueveCard,
        key: str,
    ) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._card_id = card.card_id
        self._attr_unique_id = f"{entry_id}_{card.card_id.lower()}_{key}"

        device_name = (
            f"UTE Mueve {card.alias}" if card.alias else f"UTE Mueve {card.card_id}"
        )
        model = (
            f"RFID Card ({card.card_use_type_desc})"
            if card.card_use_type_desc
            else "RFID Card"
        )
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"card_{entry_id}_{card.card_id}")},
            via_device=(DOMAIN, f"account_{entry_id}"),
            name=device_name,
            manufacturer=MANUFACTURER,
            model=model,
            serial_number=card.card_id,
        )

    @property
    def _card(self) -> UteMueveCard | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.cards.get(self._card_id)

    @property
    def available(self) -> bool:
        return super().available and self._card is not None
