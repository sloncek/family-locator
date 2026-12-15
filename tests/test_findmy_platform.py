"""Find My only locates iPhones: Android phones aren't offered it."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    await hass.async_add_executor_job(fl.db.delete_member, "sam")
    await fl.async_add_member("Sam")
    return fl


@pytest.mark.parametrize(("platform", "offered"), [("android", False), ("ios", True), (None, True)])
async def test_find_my_offered_only_for_iphones(hass, platform, offered):
    fl = await _setup(hass)
    fl.members["sam"]["platform"] = platform
    kinds = [c["kind"] for c in fl.source_candidates("sam")]
    assert ("findmy" in kinds) is offered


async def test_find_my_already_set_up_is_still_listed(hass):
    """Shown if Find My is already set up, whatever the phone says, so it can still be managed."""
    fl = await _setup(hass)
    fl.members["sam"]["platform"] = "android"
    fl.members["sam"]["findmy"] = {"state": "ok", "device_name": "iPhone"}
    assert "findmy" in [c["kind"] for c in fl.source_candidates("sam")]
