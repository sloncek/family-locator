"""0.7.6: a typed public address at setup (#43), phones found from the app sign-in (#44)."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries, data_entry_flow
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.family_locator.config_flow import clean_public_url
from custom_components.family_locator.const import CONF_PUBLIC_URL, DOMAIN


@pytest.mark.parametrize(("raw", "want"), [
    ("https://ha.example.com", "https://ha.example.com"),
    ("ha.example.com/", "https://ha.example.com"),
    ("https://ha.example.com:8443", "https://ha.example.com:8443"),
    ("http://ha.example.com", None),          # phones need https
    ("https://192.168.1.10:8123", None),      # an IP has no certificate phones accept
    ("https://homeassistant.local:8123", None),
    ("https://ha.example.com/lovelace", None),
    ("", None),
])
def test_clean_public_url(raw, want):
    assert clean_public_url(raw) == want


async def test_setup_asks_for_public_address(hass: HomeAssistant):
    """No Nabu Casa and no Internet URL in Home Assistant: ask for it instead of stopping."""
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert r["type"] == data_entry_flow.FlowResultType.FORM and r["step_id"] == "public_url"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {CONF_PUBLIC_URL: "http://192.168.1.5:8123"})
    assert r["type"] == data_entry_flow.FlowResultType.FORM and r["errors"] == {CONF_PUBLIC_URL: "bad_url"}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {CONF_PUBLIC_URL: "ha.example.com"})
    assert r["type"] == data_entry_flow.FlowResultType.CREATE_ENTRY
    assert r["data"] == {CONF_PUBLIC_URL: "https://ha.example.com"}
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    assert fl.public_url == "https://ha.example.com"
    assert (await fl.async_public_url("abc")).startswith("https://ha.example.com/api/webhook/")


async def test_phones_from_app_sign_in(hass: HomeAssistant):
    """The person's tracker list only has Family Locator; the app is found from the login."""
    from tests.test_findmy import _setup  # noqa: PLC0415

    await hass.config.async_update(external_url="https://family.example.com")
    fl = await _setup(hass)
    user = await hass.auth.async_create_user("Pat")
    app = MockConfigEntry(domain="mobile_app", title="Pat's iPhone",
                          data={"user_id": user.id, "device_name": "Pat's iPhone", "os_name": "iOS"})
    app.add_to_hass(hass)
    dev = dr.async_get(hass).async_get_or_create(config_entry_id=app.entry_id, identifiers={("mobile_app", "pat")}, name="Pat's iPhone")
    er.async_get(hass).async_get_or_create("device_tracker", "mobile_app", "pat_trk", config_entry=app, device_id=dev.id,
                                         suggested_object_id="pats_iphone")
    hass.services.async_register("notify", "mobile_app_pat_s_iphone", lambda call: None)
    assert fl.notify_services_for(user.id) == [{"svc": "mobile_app_pat_s_iphone", "name": "Pat's iPhone"}]
    assert fl.notify_services_for("someone-else") == []
    hass.states.async_set("person.pat", "home", {"user_id": user.id, "device_trackers": ["device_tracker.family_locator_pat"]})
    sel = fl._companion_tracker({"person": "person.pat"})
    assert sel and sel[0] == "device_tracker.pats_iphone"
    assert fl._companion_recheck_command({"person": "person.pat"}) == "request_location_update"


async def test_custom_public_url_wins_over_nabu_casa(hass: HomeAssistant, monkeypatch):
    """#59: a public address set in the options is used even with an active Home Assistant Cloud."""
    import sys  # noqa: PLC0415
    import types  # noqa: PLC0415

    from tests.test_findmy import _setup  # noqa: PLC0415

    cloud = types.ModuleType("homeassistant.components.cloud")  # stand-in: the real one needs camera libraries
    monkeypatch.setitem(sys.modules, "homeassistant.components.cloud", cloud)
    import homeassistant.components as comps  # noqa: PLC0415
    monkeypatch.setattr(comps, "cloud", cloud, raising=False)

    await hass.config.async_update(external_url="https://family.example.com")
    fl = await _setup(hass)
    hass.config.components.add("cloud")
    monkeypatch.setattr(cloud, "async_active_subscription", lambda hass: True, raising=False)

    async def hook(hass, wid):
        return f"https://hooks.nabu.casa/{wid}"

    monkeypatch.setattr(cloud, "async_get_or_create_cloudhook", hook, raising=False)
    assert (await fl.async_public_url("abc")).startswith("https://hooks.nabu.casa/")
    hass.config_entries.async_update_entry(fl.entry, options={**fl.entry.options, CONF_PUBLIC_URL: "https://ha.mine.org"})
    assert (await fl.async_public_url("abc")).startswith("https://ha.mine.org/api/webhook/")


def test_public_url_rejects_credentials_and_invalid_ports():
    from custom_components.family_locator.config_flow import clean_public_url

    assert clean_public_url("https://user:password@ha.example.com") is None
    assert clean_public_url("https://ha.example.com:invalid") is None
    assert clean_public_url("https://ha.example.com:8443") == "https://ha.example.com:8443"
