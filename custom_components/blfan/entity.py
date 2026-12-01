"""Entities shared by BLfanHA platforms."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


class FanEntity(CoordinatorEntity):
    """Base entity with a stable device ID supplied by the backend."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, key):
        super().__init__(coordinator)
        uid = coordinator.data["id"]
        self._attr_translation_key = key
        self._attr_unique_id = f"{uid}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, uid)},
            name="BLfanHA",
            model="IT8613E fan controller",
        )
