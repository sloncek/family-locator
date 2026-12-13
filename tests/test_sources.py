"""Locating someone with a tracker Home Assistant already has (Google Maps, the Home Assistant app).

The idea comes from Family Map by woody4165 (github.com/VicB3C/family-map).
"""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import Event, HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component

from custom_components.family_locator import lifecycle, websocket_api as fl_ws
from custom_components.family_locator.const import DOMAIN, SOURCE_OWNTRACKS
from custom_components.family_locator.crypto import encrypt_payload
from tests.test_encrypted_reply import _Req

CLIENT_ID = "https://example.com/app"
GOOGLE = "device_tracker.google_maps_1234567890"
GOOGLE2 = "device_tracker.google_maps_999"


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    for mid in ("nana", "pop"):  # the tests share one points file
        await hass.async_add_executor_job(fl.db.delete_member, mid)
    return fl


def _google(hass, entity, lat, lon, seen=None, **extra):
    attrs = {"source_type": "gps", "latitude": lat, "longitude": lon, "gps_accuracy": 20,
             "battery_level": 64, "friendly_name": "Nana's phone (Google Maps)", **extra}
    if seen:
        attrs["last_seen"] = seen
    hass.states.async_set(entity, "not_home", attrs)


async def _ws(hass, hass_ws_client, user):
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def _call(ws, **msg):
    await ws.send_json_auto_id(msg)
    return await ws.receive_json()


async def test_switch_to_google_maps_and_back(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20, seen=time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 600)))
    hass.states.async_set("person.nana", "not_home", {
        "device_trackers": ["device_tracker.family_locator_nana", GOOGLE], "friendly_name": "Nana",
    })
    await fl.async_add_member("Nana", person="person.nana")
    ws = await _ws(hass, hass_ws_client, hass_admin_user)

    r = await _call(ws, type="family_locator/sources", member="nana")
    assert r["success"]
    kinds = {c["id"]: c["kind"] for c in r["result"]["sources"]}
    assert kinds == {SOURCE_OWNTRACKS: "owntracks", "findmy": "findmy", GOOGLE: "google"}
    assert r["result"]["current"] == SOURCE_OWNTRACKS

    r = await _call(ws, type="family_locator/set_source", member="nana", source=GOOGLE)
    assert r["success"], r
    info = r["result"]
    assert info["source"] == GOOGLE and info["source_kind"] == "google"
    assert info["encrypted"] is False
    assert info["last"]["lat"] == 41.40  # seeded from where Google last saw her

    # A new Google Maps report becomes a point in her trips, timed by when Google saw her there.
    seen = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 120))
    _google(hass, GOOGLE, 41.42, -82.22, seen=seen)
    await hass.async_block_till_done()
    assert fl.last["nana"]["lat"] == 41.42
    assert abs(fl.last["nana"]["tst"] - (time.time() - 120)) < 5
    assert fl.last["nana"]["batt"] == 64
    st = hass.states.get("device_tracker.family_locator_nana")
    assert st.attributes["latitude"] == 41.42

    # Switching back to OwnTracks stops listening to Google Maps; her history stays.
    r = await _call(ws, type="family_locator/set_source", member="nana", source=SOURCE_OWNTRACKS)
    assert r["success"]
    _google(hass, GOOGLE, 41.50, -82.30)
    await hass.async_block_till_done()
    assert fl.last["nana"]["lat"] == 41.42
    rows = await hass.async_add_executor_job(fl.db.track, "nana", 0, int(time.time()) + 60)
    assert len(rows) == 2


async def test_only_their_own_unused_trackers(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    _google(hass, GOOGLE2, 41.30, -82.10)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    hass.states.async_set("person.pop", "not_home", {"device_trackers": [GOOGLE]})
    await fl.async_add_member("Nana", person="person.nana")
    await fl.async_add_member("Pop", person="person.pop")
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    # Not one of her trackers.
    r = await _call(ws, type="family_locator/set_source", member="nana", source=GOOGLE2)
    assert not r["success"] and r["error"]["code"] == "bad_source"
    assert (await _call(ws, type="family_locator/set_source", member="nana", source=GOOGLE))["success"]
    # Already locating Nana, so it can't locate Pop too.
    r = await _call(ws, type="family_locator/set_source", member="pop", source=GOOGLE)
    assert not r["success"] and r["error"]["code"] == "source_in_use"


@pytest.mark.parametrize("operation", ["set", "add"])
async def test_concurrent_tracker_assignment_has_one_owner(hass, hass_ws_client, hass_admin_user, monkeypatch, operation):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    for mid in ("nana", "pop"):
        hass.states.async_set(f"person.{mid}", "not_home", {"device_trackers": [GOOGLE]})
        if operation == "set":
            await fl.async_add_member(mid.title(), person=f"person.{mid}")
    one = await _ws(hass, hass_ws_client, hass_admin_user)
    two = await _ws(hass, hass_ws_client, hass_admin_user)
    entered, release = asyncio.Event(), asyncio.Event()
    original = fl._async_set_source_locked
    arrivals = 0

    async def simultaneous(mid, source):
        nonlocal arrivals
        arrivals += 1
        if arrivals == 2:
            entered.set()
        await release.wait()
        await original(mid, source)

    monkeypatch.setattr(fl, "_async_set_source_locked", simultaneous)
    if operation == "set":
        args = [{"type": "family_locator/set_source", "member": mid, "source": GOOGLE} for mid in ("nana", "pop")]
    else:
        args = [{"type": "family_locator/add", "name": mid.title(), "person": f"person.{mid}", "source": GOOGLE}
                for mid in ("nana", "pop")]
    tasks = [asyncio.create_task(_call(ws, **arg)) for ws, arg in zip((one, two), args)]
    await asyncio.wait_for(entered.wait(), 10)
    release.set()
    results = await asyncio.gather(*tasks)
    assert sum(result["success"] for result in results) == 1
    assert next(result for result in results if not result["success"])["error"]["code"] == "source_in_use"
    owners = [mid for mid, member in fl.members.items() if fl.source_of(member) == GOOGLE]
    assert len(owners) == 1 and fl._sources[GOOGLE] == owners[0]


@pytest.mark.parametrize("change", ["person", "findmy", "replaced"])
async def test_set_source_rechecks_member_under_lock(hass, hass_ws_client, hass_admin_user, monkeypatch, change):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    member = await fl.async_add_member("Nana", person="person.nana")
    if change == "findmy":
        member["findmy"] = {"state": "ok"}
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    lock = lifecycle.member_lock(fl, "nana")
    entered = asyncio.Event()
    original_lock = lifecycle.member_lock

    def observe(owner, mid):
        if owner is fl and mid == "nana":
            entered.set()
        return original_lock(owner, mid)

    async with lock:
        monkeypatch.setattr(lifecycle, "member_lock", observe)
        task = asyncio.create_task(_call(ws, type="family_locator/set_source", member="nana",
                                         source="findmy" if change == "findmy" else GOOGLE))
        await asyncio.wait_for(entered.wait(), 10)
        if change == "person":
            await fl._async_update_member_locked("nana", person="person.other")
        elif change == "findmy":
            member["findmy"]["state"] = "stopping"
        else:
            await fl._async_remove_member_locked("nana", delete_history=False)
            await fl.async_add_member("Nana", person="person.nana")
    result = await task
    assert not result["success"]
    assert result["error"]["code"] == {"person": "bad_source", "findmy": "findmy_not_set_up",
                                        "replaced": "not_found"}[change]
    assert fl.source_of(fl.members["nana"]) == SOURCE_OWNTRACKS


async def test_add_rechecks_tracker_after_person_changes(hass, hass_ws_client, hass_admin_user, monkeypatch):
    fl = await _setup(hass)
    registry = dr.async_get(hass)
    existing_device = registry.async_get_or_create(
        config_entry_id=fl.entry.entry_id, identifiers={(DOMAIN, "nana")}, name="Existing device",
    )
    existing_recent = deque([{"lat": 12.0, "lon": 34.0}], maxlen=200)
    fl._recent["nana"] = existing_recent
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    entered, release = asyncio.Event(), asyncio.Event()
    original = fl_ws._set_source_checked

    async def delayed(*args):
        entered.set()
        await release.wait()
        return await original(*args)

    monkeypatch.setattr(fl_ws, "_set_source_checked", delayed)
    task = asyncio.create_task(_call(ws, type="family_locator/add", name="Nana",
                                     person="person.nana", source=GOOGLE))
    await asyncio.wait_for(entered.wait(), 10)
    await fl.async_update_member("nana", person="person.other")
    release.set()
    result = await task
    assert not result["success"] and result["error"]["code"] == "bad_source"
    assert "nana" not in fl.members
    assert fl._recent["nana"] is existing_recent
    assert registry.async_get_device_by_identifier((DOMAIN, "nana"), fl.entry.entry_id).id == existing_device.id


@pytest.mark.parametrize("operation", ["set", "add"])
async def test_tracker_removed_before_shielded_assignment_is_rejected(
    hass, hass_ws_client, hass_admin_user, monkeypatch, operation,
):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    if operation == "set":
        await fl.async_add_member("Nana", person="person.nana")
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    original_finish = lifecycle.async_finish
    removals = []

    def remove_tracker():
        hass.states.async_set("person.nana", "not_home", {"device_trackers": []})
        removals.append(True)

    async def interleave(awaitable):
        if awaitable.cr_code.co_name in ("_async_set_source_locked", "_set_source_checked_locked"):
            asyncio.get_running_loop().call_soon(remove_tracker)
        return await original_finish(awaitable)

    monkeypatch.setattr(lifecycle, "async_finish", interleave)
    if operation == "set":
        result = await _call(ws, type="family_locator/set_source", member="nana", source=GOOGLE)
    else:
        result = await _call(ws, type="family_locator/add", name="Nana", person="person.nana", source=GOOGLE)
    assert removals == [True]
    assert not result["success"] and result["error"]["code"] == "bad_source"
    assert "nana" not in fl.members or fl.source_of(fl.members["nana"]) == SOURCE_OWNTRACKS
    assert await hass.async_add_executor_job(fl.db.track, "nana", 0, int(time.time()) + 60) == []


async def test_only_admins_change_sources(hass, hass_ws_client):
    fl = await _setup(hass)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    await fl.async_add_member("Nana", person="person.nana")
    user = await hass.auth.async_create_user("Kid", group_ids=["system-users"])
    ws = await _ws(hass, hass_ws_client, user)
    r = await _call(ws, type="family_locator/set_source", member="nana", source=GOOGLE)
    assert not r["success"] and r["error"]["code"] == "unauthorized"


async def test_owntracks_reports_ignored_while_on_another_source(hass):
    fl = await _setup(hass)
    await hass.config.async_update(external_url="https://family.example.com")
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    m = await fl.async_add_member("Nana", person="person.nana")
    await fl.async_create_invite("nana")

    def request(lat, tst):
        body = {"_type": "location", "lat": lat, "lon": 10.0, "tst": tst}
        return _Req({"_type": "encrypted", "data": encrypt_payload(m["enc_key"], json.dumps(body))})

    response = await fl._handle_location_hook(hass, m["webhook_id"], request(10.0, int(time.time()) - 20))
    assert response.status == 200 and m["connected"]
    await fl.async_set_source("nana", GOOGLE)
    before = dict(fl.last["nana"])
    rows = await hass.async_add_executor_job(fl.db.track, "nana", 0, int(time.time()) + 60)
    response = await fl._handle_location_hook(hass, m["webhook_id"], request(11.0, int(time.time()) + 1))
    assert response.status == 200
    assert fl.last["nana"] == before
    assert await hass.async_add_executor_job(fl.db.track, "nana", 0, int(time.time()) + 60) == rows


@pytest.mark.parametrize("change", ["owntracks", "other", "switch_back", "removed", "replaced"])
async def test_queued_tracker_event_rechecked_after_source_change(hass, change):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    _google(hass, GOOGLE2, 41.30, -82.10)
    await fl.async_add_member("Nana")
    await fl.async_set_source("nana", GOOGLE)
    old = hass.states.get(GOOGLE)
    new = State(GOOGLE, "not_home", {"latitude": 41.49, "longitude": -82.29})

    async with lifecycle.member_lock(fl, "nana"):
        fl._on_source_state(Event("state_changed", {
            "entity_id": GOOGLE, "old_state": old, "new_state": new,
        }))
        await asyncio.sleep(0)
        if change in ("owntracks", "switch_back"):
            await fl._async_set_source_locked("nana", SOURCE_OWNTRACKS)
            if change == "switch_back":
                await fl._async_set_source_locked("nana", GOOGLE)
        elif change == "other":
            await fl._async_set_source_locked("nana", GOOGLE2)
        else:
            await fl._async_remove_member_locked("nana", delete_history=False)
            if change == "replaced":
                await fl.async_add_member("Nana")
                await fl._async_set_source_locked("nana", GOOGLE)
        before = dict(fl.last["nana"]) if "nana" in fl.last else None
        rows = await hass.async_add_executor_job(fl.db.track, "nana", 0, int(time.time()) + 60)

    await hass.async_block_till_done()
    assert fl.last.get("nana") == before
    assert await hass.async_add_executor_job(fl.db.track, "nana", 0, int(time.time()) + 60) == rows


async def test_crash_check_only_for_owntracks(hass):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    await fl.async_add_member("Nana", person="person.nana")
    await fl.async_set_source("nana", GOOGLE)
    seen = []
    fl.safety.on_point = lambda *a: seen.append(a)
    _google(hass, GOOGLE, 41.41, -82.21, speed=30)
    await hass.async_block_till_done()
    assert seen == []
    assert fl.members["nana"]["mode"] != 2  # never put in OwnTracks live mode


async def test_add_person_with_google_maps_needs_no_link(hass, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    _google(hass, GOOGLE, 41.40, -82.20)
    hass.states.async_set("person.nana", "not_home", {"device_trackers": [GOOGLE]})
    ws = await _ws(hass, hass_ws_client, hass_admin_user)
    r = await _call(ws, type="family_locator/add", name="Nana", person="person.nana", source=GOOGLE)
    assert r["success"], r
    assert r["result"]["invite"] is None
    assert r["result"]["member"]["source_kind"] == "google"
    assert not fl.data["invites"]
    # A tracker that isn't hers is refused, and nobody half-added is left behind.
    r = await _call(ws, type="family_locator/add", name="Pop", person="person.nana", source=GOOGLE2)
    assert not r["success"]
    assert set(fl.members) == {"nana"}
