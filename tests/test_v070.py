"""0.7.0: tags and trackers on the map, setup-link version, status that follows the latest speed."""

from __future__ import annotations

from tests.test_access import _call, _client, family  # noqa: F401  (fixture)


async def test_admin_adds_and_removes_tags(hass, hass_ws_client, hass_admin_user, family):  # noqa: F811
    fl, kid = family
    hass.states.async_set("device_tracker.tile_keys", "not_home", {"latitude": 41.0, "longitude": -82.0})
    ws = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="family_locator/things/set", things=[
        {"entity_id": "device_tracker.tile_keys", "name": " Car keys ", "kind": "keys"},
        {"entity_id": "device_tracker.tile_keys", "name": "Duplicate", "kind": "keys"},
    ])
    assert r["success"]
    assert r["result"]["things"] == [{"entity_id": "device_tracker.tile_keys", "name": "Car keys", "kind": "keys"}]
    r = await _call(ws, type="family_locator/members")
    assert r["result"]["things"][0]["name"] == "Car keys"
    # every member now says which setup link they have
    assert all("cfg_ver" in m for m in r["result"]["members"])
    # a bad kind or entity is refused
    bad = await _call(ws, type="family_locator/things/set", things=[{"entity_id": "light.kitchen", "name": "x"}])
    assert not bad["success"]
    r = await _call(ws, type="family_locator/things/set", things=[])
    assert r["result"]["things"] == []


async def test_only_admins_change_tags(hass, hass_ws_client, family):  # noqa: F811
    fl, kid = family
    ws = await _client(hass, hass_ws_client, kid)
    r = await _call(ws, type="family_locator/things/set", things=[])
    assert not r["success"]


async def test_new_setup_link_marks_the_new_config(hass, family):  # noqa: F811
    fl, kid = family
    hass.config.external_url = "https://example.ui.nabu.casa"
    assert fl.member_info("dad")["cfg_ver"] == 1
    await fl.async_create_invite("dad")
    assert fl.member_info("dad")["cfg_ver"] == 2
