"""'Find My needs X to sign in again' goes out once per problem, not on every retry."""

from __future__ import annotations

import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator import findmy as fm
from custom_components.family_locator.const import DOMAIN
from custom_components.family_locator.findmy_service import NOTICE_CHANNEL


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    await hass.async_add_executor_job(fl.db.delete_member, "reauth_sam")
    m = await fl.async_add_member("Reauth Sam")
    fl.members[m["id"]]["findmy"] = {"apple_id": "sam@example.test", "device": "d1", "state": "ok"}
    return fl, m["id"]


async def test_sign_in_notice_once_per_problem(hass):
    fl, mid = await _setup(hass)
    svc = fl.findmy
    told = []
    svc._tell_admins_reauth = told.append
    answer = {"raise": True}

    def locate(_mid, _f, _fresh):
        if answer["raise"]:
            raise fm.SignInNeeded
        return {"tst": int(time.time()), "lat": 45.5, "lon": -122.6, "acc": 20}

    svc._locate_blocking = locate
    f = fl.members[mid]["findmy"]

    await svc._check(mid, False)                 # Apple ends the session: tell people
    assert told == [mid] and f["state"] == "reauth"

    for _ in range(3):                           # the hourly retry brings it back for a moment, then it fails again
        f["state"] = "ok"
        await svc._check(mid, False)
    assert told == [mid]                         # same problem: no repeats

    answer["raise"] = False                      # really working again (a real location came back)
    f["state"] = "ok"
    await svc._check(mid, False)
    assert "reauth_told" not in f

    answer["raise"] = True                       # weeks later Apple ends it again: that's news
    await svc._check(mid, False)
    assert told == [mid, mid]
    await fl.async_remove_member(mid)


async def test_sign_in_notice_has_its_own_channel(hass, monkeypatch):
    fl, mid = await _setup(hass)
    sent = []
    hass.services.async_register("notify", "mobile_app_phone", lambda call: sent.append(call.data))
    fl._companion = lambda m: ("mobile_app_phone", None, None, None)
    async def allowed(*args):
        return True
    monkeypatch.setattr("custom_components.family_locator.access.async_can_receive", allowed)
    fl.findmy._tell_admins_reauth(mid)
    await hass.async_block_till_done()
    assert sent and all(c["data"]["channel"] == NOTICE_CHANNEL for c in sent)
    await fl.async_remove_member(mid)
