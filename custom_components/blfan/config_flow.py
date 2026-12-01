"""UI configuration, reauthentication and host-side profile settings."""

from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_TOKEN, CONF_URL
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import BackendAuthError, BackendClient, BackendError
from .const import DOMAIN, percent_to_pwm, pwm_to_percent


def validate_url(value):
    try:
        url = urlsplit(value)
        _ = url.port
    except ValueError as err:
        raise vol.Invalid("Invalid backend address") from err
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in ("", "/")
    ):
        raise vol.Invalid("Use a complete base URL without a path or credentials")
    return value.rstrip("/")


CONNECTION = vol.Schema(
    {
        vol.Required(CONF_URL, default="http://127.0.0.1:8765"): str,
        vol.Required(CONF_TOKEN): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
    }
)


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                user_input = {
                    **user_input,
                    CONF_URL: validate_url(user_input[CONF_URL]),
                }
                status = await self._validate(user_input)
            except vol.Invalid:
                errors["base"] = "invalid_url"
            except BackendAuthError:
                errors["base"] = "invalid_auth"
            except BackendError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(status["id"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="BLfanHA", data=user_input)
        return self.async_show_form(
            step_id="user", data_schema=CONNECTION, errors=errors
        )

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        entry = self._get_reauth_entry()
        errors = {}
        if user_input is not None:
            data = {**entry.data, **user_input}
            try:
                status = await self._validate(data)
            except BackendAuthError:
                errors["base"] = "invalid_auth"
            except BackendError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(status["id"])
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )
        schema = vol.Schema(
            {
                vol.Required(CONF_TOKEN): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.PASSWORD)
                )
            }
        )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=schema, errors=errors
        )

    async def _validate(self, data):
        return await BackendClient(
            async_get_clientsession(self.hass), data[CONF_URL], data[CONF_TOKEN]
        ).request()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        coordinator = self.config_entry.runtime_data
        settings = coordinator.data["settings"]
        errors = {}
        if user_input is not None:
            try:
                await coordinator.act(
                    "/v1/settings",
                    {
                        **user_input,
                        "day_pwm": percent_to_pwm(user_input["day_pwm"]),
                        "night_pwm": percent_to_pwm(user_input["night_pwm"]),
                        "timezone": self.hass.config.time_zone,
                    },
                )
            except HomeAssistantError:
                errors["base"] = "settings_rejected"
            else:
                return self.async_create_entry(title="", data={})
        schema = vol.Schema(
            {
                vol.Required("day_start", default=settings["day_start"]): str,
                vol.Required("night_start", default=settings["night_start"]): str,
                vol.Required(
                    "day_pwm", default=pwm_to_percent(settings["day_pwm"])
                ): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
                vol.Required(
                    "night_pwm", default=pwm_to_percent(settings["night_pwm"])
                ): vol.All(vol.Coerce(float), vol.Range(min=0, max=100)),
                vol.Required(
                    "stress_seconds", default=settings["stress_seconds"]
                ): vol.All(vol.Coerce(int), vol.Range(min=5, max=180)),
                vol.Required("stress_limit", default=settings["stress_limit"]): vol.All(
                    vol.Coerce(int), vol.Range(min=60, max=90)
                ),
                vol.Required(
                    "stress_workers", default=settings["stress_workers"]
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=16)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
