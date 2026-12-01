"""Indicate a controller fault or a running CPU test."""

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)

from .entity import FanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            StressStatus(entry.runtime_data, "stress_running"),
            FanFault(entry.runtime_data, "fault"),
        ]
    )


class StressStatus(FanEntity, BinarySensorEntity):
    @property
    def is_on(self):
        return self.coordinator.data["stress"]["running"]

    @property
    def extra_state_attributes(self):
        return {
            key: value
            for key, value in self.coordinator.data["stress"].items()
            if key != "running"
        }


class FanFault(FanEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self):
        return bool(self.coordinator.data["error"])

    @property
    def extra_state_attributes(self):
        return {"detail": self.coordinator.data["error"]}
