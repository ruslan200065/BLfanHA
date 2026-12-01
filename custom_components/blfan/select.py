"""Fan profile selection."""

from homeassistant.components.select import SelectEntity

from .const import PROFILES
from .entity import FanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([FanProfile(entry.runtime_data, "profile")])


class FanProfile(FanEntity, SelectEntity):
    _attr_options = PROFILES
    _attr_icon = "mdi:fan"

    @property
    def current_option(self):
        return self.coordinator.data["profile"]

    @property
    def extra_state_attributes(self):
        return {"active_profile": self.coordinator.data["active_profile"]}

    async def async_select_option(self, option):
        if option == "schedule":
            await self.coordinator.act(
                "/v1/settings", {"timezone": self.hass.config.time_zone}
            )
        await self.coordinator.act("/v1/profile", {"profile": option})
