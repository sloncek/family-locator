"""The reply to an encrypting phone is ONE {"_type": "encrypted"} object, as OwnTracks expects."""

from __future__ import annotations

import json
import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import DOMAIN
from custom_components.family_locator.crypto import decrypt_payload, encrypt_payload, new_key


async def _setup(hass: HomeAssistant):
    await hass.config.async_update(external_url="https://family.example.com")
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    for mid in ("encann", "encbo"):  # the tests share one points file
        await hass.async_add_executor_job(fl.db.delete_member, mid)
    return fl


class _Content:
    def __init__(self, body):
        self.body = body

    async def iter_chunked(self, size):
        raw = json.dumps(self.body).encode()
        for start in range(0, len(raw), size):
            yield raw[start:start + size]


class _Req:
    def __init__(self, body):
        self._body = body
        self.content = _Content(body)

    headers = {"User-Agent": "OwnTracks/1 CFNetwork Darwin"}

    async def json(self):
        return self._body


async def test_encrypted_reply_is_a_single_object_with_friends_inside(hass, hass_admin_user):
    fl = await _setup(hass)
    ann = await fl.async_add_member("EncAnn")
    bo = await fl.async_add_member("EncBo")
    hass.states.async_set("zone.family", "0", {
        "latitude": 41.5, "longitude": -82.5, "radius": 120, "friendly_name": "Family home",
    })
    now = int(time.time())
    await fl._add_point(bo["id"], {"lat": 41.0, "lon": -82.0, "tst": now})

    hass.states.async_set("person.encann", "home", {"user_id": hass_admin_user.id})
    ann["person"] = "person.encann"
    await fl.async_create_invite(ann["id"])
    assert fl.owntracks_config(ann, "https://family.example.com/hook")["waypoints"] == []
    key = fl.members[ann["id"]]["enc_key"]
    loc = [{"_type": "location", "lat": 41.1, "lon": -82.1, "tst": now}]
    body = [{"_type": "encrypted", "data": encrypt_payload(key, json.dumps(loc))}]
    resp = await fl._handle_location_hook(hass, ann["webhook_id"], _Req(body))

    reply = json.loads(resp.text)
    assert isinstance(reply, dict)  # not [{"_type": "encrypted", ...}]
    assert reply["_type"] == "encrypted"
    inner = json.loads(decrypt_payload(key, reply["data"]))
    assert {m["_type"] for m in inner} >= {"card", "location"}
    waypoint = next(m for m in inner if m["_type"] == "waypoint" and m["desc"] == "Family home")
    assert waypoint["desc"] == "Family home"
    assert (waypoint["lat"], waypoint["lon"]) == (41.5, -82.5)
    assert all(m.get("tid") for m in inner if m["_type"] in ("card", "location"))


async def test_unencrypted_request_is_rejected(hass):
    fl = await _setup(hass)
    ann = await fl.async_add_member("EncAnn")
    bo = await fl.async_add_member("EncBo")
    now = int(time.time())
    await fl._add_point(bo["id"], {"lat": 41.0, "lon": -82.0, "tst": now})
    body = [{"_type": "location", "lat": 41.1, "lon": -82.1, "tst": now}]
    resp = await fl._handle_location_hook(hass, ann["webhook_id"], _Req(body))
    reply = json.loads(resp.text)
    assert isinstance(reply, list)
    assert resp.status in (400, 403)
    assert reply == []
    assert not ann["connected"]
