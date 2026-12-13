"""Crash check on/off (#14, by rickyrickuk) and the "Got it" button on crash alerts (#12, by Jster42)."""

from __future__ import annotations

import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import Context, Event, HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import CONF_CRASH_CHECK, DOMAIN
from custom_components.family_locator.safety import ACTION_ACK


async def _setup(hass: HomeAssistant, **options):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={}, options=options)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    for mid in ("dad", "mom", "kid"):  # the tests share one points file
        await hass.async_add_executor_job(fl.db.delete_member, mid)
    return fl


async def _point(fl, mid, lat):
    await fl._add_point(mid, {"tst": int(time.time()), "lat": lat, "lon": -82.2, "acc": 5, "vel": 60, "t": "u"})


async def test_crash_check_on_by_default(hass):
    fl = await _setup(hass)
    await fl.async_add_member("Dad")
    seen = []
    fl.safety.on_point = lambda *a: seen.append(a)
    await _point(fl, "dad", 41.40)
    assert seen


async def test_crash_check_can_be_turned_off(hass):
    fl = await _setup(hass, **{CONF_CRASH_CHECK: False})
    await fl.async_add_member("Dad")
    seen = []
    fl.safety.on_point = lambda *a: seen.append(a)
    await _point(fl, "dad", 41.40)
    assert seen == []


async def test_got_it_clears_the_alert_and_tells_the_family(hass):
    assert await async_setup_component(hass, "persistent_notification", {})
    fl = await _setup(hass)
    for name, kid in (("Dad", False), ("Mom", False), ("Kid", True)):
        await fl.async_add_member(name, kid=kid)
    phones = {"dad": "mobile_app_dad", "mom": "mobile_app_mom", "kid": "mobile_app_kid"}
    fl._companion = lambda m: (phones.get(m.get("id")), None, None, None)
    sent = []
    fl.safety._notify = lambda svc, title, msg, data: sent.append((svc, title, msg, data))
    fl.safety.cases["dad"] = {"stage": "done", "action_token": "test-nonce", "t": time.time(), "lat": 41.4, "lon": -82.2,
                              "from_mph": 45, "g": 0, "test": False}

    mom = await hass.auth.async_create_user("Mom")
    hass.states.async_set("person.mom", "home", {"user_id": mom.id})
    fl.members["mom"]["person"] = "person.mom"

    def tap(user_id):
        fl.safety._on_action(Event("mobile_app_notification_action", {"action": ACTION_ACK + "dad:test-nonce"},
                                   context=Context(user_id=user_id)))

    tap(mom.id)
    await hass.async_block_till_done()
    clears = [s for s in sent if s[2] == "clear_notification"]
    assert {s[0] for s in clears} == set(phones.values())  # the alert is cleared on every phone
    told = [s for s in sent if s[2] != "clear_notification"]
    # Dad (who had the crash) is told; Mom tapped it; the kid isn't told.
    assert [s[0] for s in told] == ["mobile_app_dad"]
    assert "Mom got the crash alert for Dad" in told[0][2]
    assert fl.safety.cases["dad"]["acked_by"] == "mom"

    # A second tap only clears, without telling everyone again.
    sent.clear()
    tap(None)
    await hass.async_block_till_done()
    assert all(s[2] == "clear_notification" for s in sent)
