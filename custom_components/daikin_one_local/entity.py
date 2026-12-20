"""Base entity for Daikin One Local."""
from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BRANDS, DOMAIN, mac_from_unique_id
from .coordinator import DaikinOneLocalCoordinator


def brand_name(code: str | None) -> str:
    """Thermostat brand code (DK, AM, GO, GM) -> manufacturer name."""
    if not code:
        return "Daikin"
    return BRANDS.get(code.upper(), code.title())


class DaikinOneLocalEntity(CoordinatorEntity[DaikinOneLocalCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: DaikinOneLocalCoordinator, entry_id: str, key: str) -> None:
        super().__init__(coordinator)
        self._entry_id = entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        root = coordinator.root
        mac = mac_from_unique_id(coordinator.config_entry.unique_id)
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            connections={(CONNECTION_NETWORK_MAC, mac)} if mac else set(),
            name=coordinator.data.get("name") or root.get("model") or "Daikin One",
            manufacturer=brand_name(root.get("brand")),
            model=root.get("model"),
            sw_version=str(root.get("firmware")) if root.get("firmware") is not None else None,
        )
