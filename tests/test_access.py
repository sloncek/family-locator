"""Per-login permissions: checked in Home Assistant for every Family Locator request."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN, STORAGE_KEY

CLIENT_ID = "https://example.com/app"
TRK = "device_tracker.family_locator_{}"


async def _token(hass: HomeAssistant, user) -> str:
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return hass.auth.async_create_access_token(refresh)


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    for name in ("Mom", "Dad", "Kid"):
        await fl.async_add_member(name)
    await hass.async_block_till_done()
    return fl


def _person(hass: HomeAssistant, slug: str, user=None) -> None:
    attrs = {"device_trackers": [TRK.format(slug)], "friendly_name": slug.title()}
    if user is not None:
        attrs["user_id"] = user.id
    hass.states.async_set(f"person.{slug}", "home", attrs)


async def _client(hass, hass_ws_client, user):
    return await hass_ws_client(hass, await _token(hass, user))


async def _call(ws, **msg):
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


@pytest.fixture
async def family(hass: HomeAssistant, hass_admin_user):
    """Mom is an admin; Kid is a login added after permissions existed (a fresh install)."""
    fl = await _setup(hass)
    kid = await hass.auth.async_create_user("Kid", group_ids=["system-users"])
    _person(hass, "mom", hass_admin_user)
    _person(hass, "dad")
    _person(hass, "kid", kid)
    return fl, kid


async def test_admin_sees_and_does_everything(hass, hass_ws_client, hass_admin_user, family):
    ws = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="family_locator/members")
    assert r["success"]
    assert {m["id"] for m in r["result"]["members"]} == {"mom", "dad", "kid"}
    assert r["result"]["admin"] is True
    for mid in ("dad", "kid"):
        assert (await _call(ws, type="family_locator/track", member=mid, start=0))["success"]
        assert (await _call(ws, type="family_locator/watch", member=mid))["success"]
    r = await _call(ws, type="family_locator/access/list")
    assert r["success"]
    kid = next(u for u in r["result"]["logins"] if u["name"] == "Kid")
    assert kid["persons"] == ["person.kid"]
    assert kid["perms"] == {"see": [], "history": "own", "live": False}


async def test_new_login_defaults_to_own_trips_and_no_live(hass, hass_ws_client, family):
    _fl, kid = family
    ws = await _client(hass, hass_ws_client, kid)
    r = await _call(ws, type="family_locator/members")
    assert {m["id"] for m in r["result"]["members"]} == {"kid"}
    assert r["result"]["me"] == {"see": [], "history": "own", "live": False}
    assert (await _call(ws, type="family_locator/track", member="kid", start=0))["success"]
    r = await _call(ws, type="family_locator/track", member="mom", start=0)
    assert not r["success"] and r["error"]["code"] == "unauthorized"
    r = await _call(ws, type="family_locator/watch", member="dad")
    assert not r["success"] and r["error"]["code"] == "unauthorized"


async def test_admin_picks_who_a_login_can_see(hass, hass_ws_client, hass_admin_user, family):
    fl, kid = family
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(admin, type="family_locator/access/set", user_id=kid.id, see=["person.mom"], history="all", live=True)
    assert r["success"], r
    ws = await _client(hass, hass_ws_client, kid)
    r = await _call(ws, type="family_locator/members")
    assert {m["id"] for m in r["result"]["members"]} == {"mom", "kid"}  # always themselves
    assert (await _call(ws, type="family_locator/track", member="mom", start=0))["success"]
    assert (await _call(ws, type="family_locator/watch", member="mom"))["success"]
    assert not (await _call(ws, type="family_locator/track", member="dad", start=0))["success"]
    assert not (await _call(ws, type="family_locator/watch", member="dad"))["success"]
    assert "dad" not in fl.watch_until

    # Saved, so it survives a restart.
    assert fl.data["access"][kid.id] == {"see": ["person.mom"], "history": "all", "live": True}


async def test_no_history_blocks_even_their_own(hass, hass_ws_client, hass_admin_user, family):
    _fl, kid = family
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    await _call(admin, type="family_locator/access/set", user_id=kid.id, see="all", history="none", live=False)
    ws = await _client(hass, hass_ws_client, kid)
    assert not (await _call(ws, type="family_locator/track", member="kid", start=0))["success"]


async def test_only_admins_change_permissions(hass, hass_ws_client, family):
    _fl, kid = family
    ws = await _client(hass, hass_ws_client, kid)
    r = await _call(ws, type="family_locator/access/set", user_id=kid.id, see="all", history="all", live=True)
    assert not r["success"] and r["error"]["code"] == "unauthorized"
    r = await _call(ws, type="family_locator/access/list")
    assert not r["success"] and r["error"]["code"] == "unauthorized"


async def test_watch_service_is_admin_only(hass, hass_admin_user, family):
    fl, kid = family
    from homeassistant.core import Context

    with pytest.raises(Unauthorized):
        await hass.services.async_call(DOMAIN, "watch", {"member": "mom"}, blocking=True, context=Context(user_id=kid.id))
    assert "mom" not in fl.watch_until
    await hass.services.async_call(DOMAIN, "watch", {"member": "mom"}, blocking=True, context=Context(user_id=hass_admin_user.id))
    assert "mom" in fl.watch_until
    # Automations (no user) still work.
    await hass.services.async_call(DOMAIN, "watch", {"member": "dad"}, blocking=True)
    assert "dad" in fl.watch_until


async def test_upgrade_requires_explicit_grants_for_existing_logins(hass, hass_ws_client, hass_storage):
    """Updating from 0.2.x: logins that already existed keep everything they could do."""
    teen = await hass.auth.async_create_user("Teen", group_ids=["system-users"])
    hass_storage[STORAGE_KEY] = {"version": 1, "minor_version": 1, "key": STORAGE_KEY, "data": {"members": {}, "invites": {}}}
    fl = await _setup(hass)
    assert teen.id not in fl.data["access"]
    _person(hass, "mom")
    ws = await _client(hass, hass_ws_client, teen)
    assert not (await _call(ws, type="family_locator/track", member="mom", start=0))["success"]
    assert not (await _call(ws, type="family_locator/watch", member="mom"))["success"]

    # A family member's login added after the update starts limited.
    later = await hass.auth.async_create_user("Guest", group_ids=["system-users"])
    _person(hass, "guest", later)
    ws2 = await _client(hass, hass_ws_client, later)
    assert not (await _call(ws2, type="family_locator/track", member="mom", start=0))["success"]


async def test_map_library_is_served_locally(hass, hass_client, family):
    client = await hass_client()
    for path in (
        "/family_locator_static/maplibre-gl.mjs?v=6.4.1",
        "/family_locator_static/maplibre-gl-shared.mjs?v=6.4.1",
        "/family_locator_static/maplibre-gl-worker.mjs?v=6.4.1",
        "/family_locator_static/maplibre-gl.css?v=6.4.1",
    ):
        resp = await client.get(path)
        assert resp.status == 200, path
        assert len(await resp.read()) > 10_000


async def test_admin_hides_someone_from_the_map(hass, hass_ws_client, hass_admin_user, family):
    fl, kid = family
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    r = await _call(admin, type="family_locator/hidden/set", entity_id="person.mqtt", hidden=True)
    assert r["success"] and r["result"]["hidden"] == ["person.mqtt"]
    ws = await _client(hass, hass_ws_client, kid)
    r = await _call(ws, type="family_locator/members")
    assert r["result"]["hidden"] == ["person.mqtt"]
    r = await _call(ws, type="family_locator/hidden/set", entity_id="person.mom", hidden=True)
    assert not r["success"] and r["error"]["code"] == "unauthorized"
    r = await _call(admin, type="family_locator/hidden/set", entity_id="person.mqtt", hidden=False)
    assert r["result"]["hidden"] == []
    assert fl.data["hidden"] == []


async def test_status_sensor_for_phone_widgets(hass, family):
    """A plain-words status per person, for home-screen widgets."""
    import time as _t

    from homeassistant.helpers.dispatcher import async_dispatcher_send

    from custom_components.family_locator.const import SIGNAL_MEMBER_UPDATED

    fl, _kid = family
    assert await async_setup_component(hass, "zone", {})
    await hass.async_block_till_done()
    home = (hass.config.latitude, hass.config.longitude)
    assert hass.states.get("sensor.family_locator_kid_status").state == "Not connected yet"

    fl.last["kid"] = {"tst": _t.time(), "lat": home[0], "lon": home[1], "acc": 10, "vel": 0}
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format("kid"))
    await hass.async_block_till_done()
    st = hass.states.get("sensor.family_locator_kid_status")
    assert st.state.startswith("Home since "), st.state
    assert st.attributes["label"] == "Home"

    fl.last["kid"] = {"tst": _t.time(), "lat": home[0] + 0.2, "lon": home[1], "acc": 10, "vel": 60}
    async_dispatcher_send(hass, SIGNAL_MEMBER_UPDATED.format("kid"))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.family_locator_kid_status").state == "Driving"


async def test_crash_alert_speed_follows_units(hass, family):
    fl, _kid = family
    from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM

    hass.config.units = US_CUSTOMARY_SYSTEM
    assert fl.speed_text(45) == "45 mph"
    hass.config.units = METRIC_SYSTEM
    assert fl.speed_text(45) == "72 km/h"


async def test_wall_display_needs_an_explicit_grant(hass, hass_ws_client, hass_admin_user, family):
    """A login with no phone (wall display, tablet) sees like an admin, but can't change anything."""
    _fl, _kid = family
    tablet = await hass.auth.async_create_user("Kitchen tablet", group_ids=["system-users"])
    hass.states.async_set("person.tablet", "unknown", {"user_id": tablet.id, "device_trackers": []})
    ws = await _client(hass, hass_ws_client, tablet)
    r = await _call(ws, type="family_locator/members")
    assert r["result"]["me"] == {"see": [], "history": "own", "live": False}
    assert not (await _call(ws, type="family_locator/track", member="mom", start=0))["success"]
    assert not (await _call(ws, type="family_locator/watch", member="dad"))["success"]
    r = await _call(ws, type="family_locator/access/set", user_id=tablet.id, see="all", history="all", live=True)
    assert not r["success"]  # still not an admin

    # Listed under "wall displays and other logins", and an admin can still limit it.
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    logins = (await _call(admin, type="family_locator/access/list"))["result"]["logins"]
    row = next(u for u in logins if u["id"] == tablet.id)
    assert row["phone"] is False and row["perms"]["history"] == "own"
    await _call(admin, type="family_locator/access/set", user_id=tablet.id, see="all", history="none", live=False)
    assert not (await _call(ws, type="family_locator/track", member="mom", start=0))["success"]


async def test_actions_take_the_tracker_or_the_member_id(hass, family):
    """The action form's picker sends the tracker entity; YAML may use the bare member id."""
    fl, _kid = family
    tested = []
    fl.safety.test = tested.append  # no phones in tests: just check who it was for
    await hass.services.async_call(DOMAIN, "watch", {"member": TRK.format("mom")}, blocking=True)
    assert "mom" in fl.watch_until
    await hass.services.async_call(DOMAIN, "watch", {"member": "dad"}, blocking=True)
    assert "dad" in fl.watch_until
    await hass.services.async_call(DOMAIN, "test_crash_alert", {"member": TRK.format("kid")}, blocking=True)
    assert tested == ["kid"]


async def test_unknown_member_says_so(hass, family):
    from homeassistant.exceptions import ServiceValidationError

    with pytest.raises(ServiceValidationError, match="mom"):
        await hass.services.async_call(DOMAIN, "test_crash_alert", {"member": "Mom"}, blocking=True)


async def test_setup_config_has_a_follow_region(hass, family):
    """The phone config includes a +follow region with a radius, so iPhone drives report every ~35 s."""
    fl, _kid = family
    m = next(iter(fl.members.values()))
    cfg = fl.owntracks_config(m, "https://example.com/hook")
    assert cfg["waypoints"] == []  # public setup must not reveal locations
    waypoints = fl._waypoints()  # sent only in the authenticated encrypted reply
    follow = [w for w in waypoints if w["desc"] == "+follow"]
    assert len(follow) == 1
    assert follow[0]["rad"] >= 100
    assert follow[0]["lat"] == hass.config.latitude and follow[0]["lon"] == hass.config.longitude
    tsts = [w["tst"] for w in waypoints]
    assert len(tsts) == len(set(tsts))      # OwnTracks keys waypoints by tst


async def test_place_and_tag_metadata_is_admin_only(hass, hass_ws_client, hass_admin_user, family):
    fl, kid = family
    fl.data["places"] = {"zone.home": {"address": "Private address"}}
    fl.data["things"] = [{"entity_id": "device_tracker.test", "name": "Private tag", "kind": "tag"}]
    admin = await _client(hass, hass_ws_client, hass_admin_user)
    result = (await _call(admin, type="family_locator/members"))["result"]
    assert result["places"] == fl.data["places"] and result["things"] == fl.data["things"]
    ws = await _client(hass, hass_ws_client, kid)
    result = (await _call(ws, type="family_locator/members"))["result"]
    assert result["places"] == {} and result["things"] == []
