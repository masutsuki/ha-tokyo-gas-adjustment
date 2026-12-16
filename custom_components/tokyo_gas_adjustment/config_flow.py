"""A single confirmation adds the price sensor and the built-in schedule."""

import voluptuous as vol

from homeassistant import config_entries

from .const import DOMAIN, NAME, UNIQUE_ID


class TokyoGasConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(UNIQUE_ID)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({}))
