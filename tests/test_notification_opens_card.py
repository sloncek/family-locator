"""A tapped Family Locator notification opens the card, on the page an admin last opened it on."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN
from custom_components.family_locator.hub import valid_card_page


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    assert await async_setup_component(hass, "persistent_notification", {})  # the crash alert posts one
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return hass.data[DOMAIN]


@pytest.mark.parametrize(
    ("path", "ok"),
    [
        ("/family-locator/0", True),
        ("/lovelace/map", True),
        ("/dashboard-family/people%20map", True),
        ("/", False),                       # the default page: nothing to gain, keep the app's own default
        ("//evil.example/x", False),        # another site
        ("https://evil.example/", False),
        ("/api/webhook/abc", False),
        ("/auth/authorize", False),
        ("/x?y=<script>", False),
        ("", False),
        (None, False),
        ("/" + "a" * 250, False),
    ],
)
def test_only_pages_on_this_home_assistant(path, ok):
    assert valid_card_page(path) is ok


async def test_open_card_data(hass):
    fl = await _setup(hass)
    fl.data.pop("card_page", None)
    assert fl.open_card() == {}  # unknown yet: the app opens its default page
    await fl.async_set_card_page("/family-locator/0")
    assert fl.open_card() == {"clickAction": "/family-locator/0", "url": "/family-locator/0"}
    await fl.async_set_card_page("https://evil.example/")  # ignored
    assert fl.card_page == "/family-locator/0"


async def test_admin_card_reports_its_page(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    fl.data.pop("card_page", None)
    ws = await hass_ws_client(hass)
    await ws.send_json({"id": 1, "type": "family_locator/members", "page": "/family-locator/0"})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert fl.card_page == "/family-locator/0"


async def test_crash_alert_opens_the_card_not_a_fixed_dashboard(hass, monkeypatch):
    fl = await _setup(hass)
    await fl.async_set_card_page("/family-locator/0")
    sent = []
    hass.services.async_register("notify", "mobile_app_phone", lambda call: sent.append(call.data.get("data") or {}))
    m = await fl.async_add_member("Crash Kim")
    other = await fl.async_add_member("Crash Lee")
    fl._companion = lambda mm: ("mobile_app_phone", None, None, None)
    case = {"t": 0, "lat": 45.5, "lon": -122.6, "from_mph": 40, "test": False, "stage": "asking"}
    async def allowed(*args):
        return True
    monkeypatch.setattr("custom_components.family_locator.access.async_can_receive", allowed)
    fl.safety.cases[m["id"]] = case
    fl.safety._alert(m["id"], case, "didn't answer")
    await hass.async_block_till_done()
    sent = [d for d in sent if "actions" in d]  # the alert itself, not the alarm sound around it
    assert sent, "someone gets the crash alert"
    assert all(d["clickAction"] == "/family-locator/0" for d in sent)
    for mid in (m["id"], other["id"]):
        await fl.async_remove_member(mid)


async def test_crash_alert_without_a_known_page_stays_in_ha(hass, monkeypatch):
    fl = await _setup(hass)
    fl.data.pop("card_page", None)
    sent = []
    hass.services.async_register("notify", "mobile_app_phone", lambda call: sent.append(call.data.get("data") or {}))
    m = await fl.async_add_member("Crash Max")
    other = await fl.async_add_member("Crash Ned")
    fl._companion = lambda mm: ("mobile_app_phone", None, None, None)
    async def allowed(*args):
        return True
    monkeypatch.setattr("custom_components.family_locator.access.async_can_receive", allowed)
    case = {"t": 0, "lat": 45.5, "lon": -122.6, "from_mph": 40, "test": False, "stage": "asking"}
    fl.safety.cases[m["id"]] = case
    fl.safety._alert(m["id"], case, "didn't answer")
    await hass.async_block_till_done()
    sent = [d for d in sent if "actions" in d]
    assert sent and all(d["clickAction"] == "/mobile-dashboard/home" for d in sent)
    for mid in (m["id"], other["id"]):
        await fl.async_remove_member(mid)
