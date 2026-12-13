"""Setup wizard for Family Locator."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import (
    CONF_CRASH_CHECK,
    CONF_EXTERNAL_SERVICES,
    CONF_MOVE_SPEED_MPH,
    CONF_RETENTION_DAYS,
    CONF_SPEEDING_MPH,
    DEFAULT_CRASH_CHECK,
    DEFAULT_MOVE_SPEED_MPH,
    DEFAULT_RETENTION_DAYS,
    DEFAULT_SPEEDING_MPH,
    DOMAIN,
)


def remote_access(hass: HomeAssistant) -> str | None:
    """How phones will reach this Home Assistant, or None if they can't."""
    try:
        from homeassistant.components import cloud  # noqa: PLC0415

        if "cloud" in hass.config.components and cloud.async_active_subscription(hass):
            return "Home Assistant Cloud (Nabu Casa)"
    except Exception:  # noqa: BLE001
        pass
    try:
        url = get_url(hass, allow_internal=False, allow_ip=False, require_ssl=True, prefer_external=True)
    except NoURLAvailableError:
        return None
    return url


REMOTE_ACCESS_GUIDE = "https://github.com/hurrell87/family-locator/blob/main/docs/remote-access.md"


class FamilyLocatorConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        via = remote_access(self.hass)
        if via is None:
            return self.async_abort(
                reason="no_remote_access",
                description_placeholders={"guide_url": REMOTE_ACCESS_GUIDE},
            )
        if user_input is not None:
            return self.async_create_entry(title="Family Locator", data={})
        return self.async_show_form(step_id="user", description_placeholders={"via": via})

    @staticmethod
    @callback
    def async_get_options_flow(entry: ConfigEntry) -> OptionsFlow:
        return FamilyLocatorOptions()


class FamilyLocatorOptions(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_EXTERNAL_SERVICES, default=o.get(CONF_EXTERNAL_SERVICES, False)): bool,
                vol.Required(CONF_RETENTION_DAYS, default=o.get(CONF_RETENTION_DAYS, DEFAULT_RETENTION_DAYS)):
                    vol.All(vol.Coerce(int), vol.Range(min=1, max=3650)),
                vol.Required(CONF_MOVE_SPEED_MPH, default=o.get(CONF_MOVE_SPEED_MPH, DEFAULT_MOVE_SPEED_MPH)):
                    vol.All(vol.Coerce(int), vol.Range(min=3, max=60)),
                vol.Required(CONF_CRASH_CHECK, default=o.get(CONF_CRASH_CHECK, DEFAULT_CRASH_CHECK)): bool,
                vol.Required(CONF_SPEEDING_MPH, default=o.get(CONF_SPEEDING_MPH, DEFAULT_SPEEDING_MPH)):
                    vol.All(vol.Coerce(int), vol.Range(min=30, max=120)),
            }),
        )
