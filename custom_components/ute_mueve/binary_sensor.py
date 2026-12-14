"""Binary sensor platform for UTE Mueve."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import UteMueveConfigEntry
from .coordinator import UteMueveCoordinator
from .entity import UteMueveAccountEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: UteMueveConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up UTE Mueve binary sensors from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities([UteMueveActiveRemoteChargeBinarySensor(coordinator)])


class UteMueveActiveRemoteChargeBinarySensor(UteMueveAccountEntity, BinarySensorEntity):
    """Indicates whether a remote charging session is currently active."""

    _attr_translation_key = "active_remote_charge"
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING

    def __init__(self, coordinator: UteMueveCoordinator) -> None:
        super().__init__(coordinator, "active_remote_charge")

    @property
    def is_on(self) -> bool | None:
        if not self.coordinator.data:
            return None
        return self.coordinator.data.active_remote_charge is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if not self.coordinator.data or not self.coordinator.data.active_remote_charge:
            return {}
        return self.coordinator.data.active_remote_charge.to_safe_attributes()
