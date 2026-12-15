"""0.7.1: the family's speeding speed, read by the card and changed by an admin without a restart."""

from __future__ import annotations

from tests.test_access import _call, _client, family  # noqa: F401  (fixture)


async def test_admin_sets_speeding_speed(hass, hass_ws_client, hass_admin_user, family):  # noqa: F811
    fl, kid = family
    ws = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="family_locator/members")
    assert r["result"]["settings"]["speeding_mph"] == 80
    r = await _call(ws, type="family_locator/settings/set", speeding_mph=70)
    assert r["success"] and r["result"]["speeding_mph"] == 70
    await hass.async_block_till_done()
    # the same hub is still running (no reload) and uses the new speed
    from custom_components.family_locator.const import DOMAIN
    assert hass.data[DOMAIN] is fl
    assert fl.speeding_mph == 70
    r = await _call(ws, type="family_locator/members")
    assert r["result"]["settings"]["speeding_mph"] == 70
    bad = await _call(ws, type="family_locator/settings/set", speeding_mph=10)
    assert not bad["success"]


async def test_only_admins_set_speeding_speed(hass, hass_ws_client, family):  # noqa: F811
    fl, kid = family
    ws = await _client(hass, hass_ws_client, kid)
    r = await _call(ws, type="family_locator/settings/set", speeding_mph=70)
    assert not r["success"]
    assert fl.speeding_mph == 80
