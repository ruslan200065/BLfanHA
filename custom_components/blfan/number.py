"""Editable starting PWM for the two configurable profiles."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory, PERCENTAGE

from .const import percent_to_pwm, pwm_to_percent
from .entity import FanEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        ProfilePWM(entry.runtime_data, f"{profile}_pwm") for profile in ("day", "night")
    )


class ProfilePWM(FanEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 0.1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_icon = "mdi:fan"

    @property
    def native_value(self):
        return pwm_to_percent(self.coordinator.data["settings"][self.translation_key])

    async def async_set_native_value(self, value):
        await self.coordinator.act(
            "/v1/settings", {self.translation_key: percent_to_pwm(value)}
        )
