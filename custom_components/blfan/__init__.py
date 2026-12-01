"""Home Assistant integration for the BLfanHA host service."""

from datetime import timedelta

from homeassistant.const import CONF_TOKEN, CONF_URL, Platform
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import BackendAuthError, BackendClient, BackendError
from .const import DOMAIN

import logging

PLATFORMS = [
    Platform.SENSOR,
    Platform.SELECT,
    Platform.BUTTON,
    Platform.BINARY_SENSOR,
    Platform.NUMBER,
    Platform.TIME,
]
_LOGGER = logging.getLogger(__name__)


class FanCoordinator(DataUpdateCoordinator):
    """Keep all BLfanHA entities in sync with one host."""

    def __init__(self, hass, entry, client):
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=5),
        )
        self.client = client

    async def _async_update_data(self):
        try:
            return await self.client.request()
        except BackendAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except BackendError as err:
            raise UpdateFailed(str(err)) from err

    async def act(self, path, payload):
        try:
            data = await self.client.request(path, payload)
        except BackendError as err:
            raise HomeAssistantError(str(err)) from err
        self.async_set_updated_data(data)


async def async_setup_entry(hass, entry):
    client = BackendClient(
        async_get_clientsession(hass), entry.data[CONF_URL], entry.data[CONF_TOKEN]
    )
    coordinator = FanCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
