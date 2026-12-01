"""Start and stop the bounded CPU load test."""

from homeassistant.components.button import ButtonEntity

from .entity import FanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        [
            StressButton(entry.runtime_data, "stress_start", "start"),
            StressButton(entry.runtime_data, "stress_stop", "stop"),
        ]
    )


class StressButton(FanEntity, ButtonEntity):
    def __init__(self, coordinator, key, action):
        super().__init__(coordinator, key)
        self.action = action
        self._attr_icon = "mdi:play" if action == "start" else "mdi:stop"

    async def async_press(self):
        await self.coordinator.act(f"/v1/stress/{self.action}", {})
