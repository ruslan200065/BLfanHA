"""Controls for the two daily schedule boundaries."""

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory

from .entity import FanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        ScheduleTime(entry.runtime_data, f"{profile}_start")
        for profile in ("day", "night")
    )


class ScheduleTime(FanEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def native_value(self):
        return time.fromisoformat(
            self.coordinator.data["settings"][self.translation_key]
        )

    async def async_set_value(self, value):
        await self.coordinator.act(
            "/v1/settings",
            {
                self.translation_key: value.isoformat(timespec="minutes"),
                "timezone": self.hass.config.time_zone,
            },
        )
