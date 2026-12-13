"""Find My for iPhones: the person's own Apple sign-in, the backup for OwnTracks, and the reminder."""

from __future__ import annotations

import json
import time

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator import findmy as fm
from custom_components.family_locator import findmy_service as fms
from custom_components.family_locator.const import DOMAIN, SOURCE_FINDMY, SOURCE_OWNTRACKS

CLIENT_ID = "https://example.com/app"
APPLE_PW = "correct horse battery staple"


def test_installed_pyicloud_constructs_without_authentication(tmp_path, monkeypatch):
    import pyicloud

    def unexpected_auth(*_args, **_kwargs):
        raise AssertionError("Construction must not authenticate")

    monkeypatch.setattr(pyicloud.PyiCloudService, "authenticate", unexpected_auth)
    api = fm._service("example@example.invalid", None, str(tmp_path))
    assert isinstance(api, pyicloud.PyiCloudService)


class _Content:
    def __init__(self, body):
        self.body = body

    async def iter_chunked(self, size):
        raw = json.dumps(self.body).encode()
        for start in range(0, len(raw), size):
            yield raw[start:start + size]


class Req:
    def __init__(self, method="POST", body=None):
        self.method = method
        self.headers = {"Accept-Language": "en"}
        self._body = body or {}
        self.content = _Content(self._body)

    async def json(self):
        return dict(self._body)


class FakeApple:
    """Apple's side, as the findmy module sees it."""

    def __init__(self):
        self.signed_in = []
        self.point = {"tst": int(time.time()), "lat": 41.40, "lon": -82.20, "acc": 20, "alt": None,
                      "batt": 80, "bs": None, "old": False}
        self.expired = False
        self.fresh = []

    def sign_in(self, apple_id, password, folder):
        if password != APPLE_PW:
            raise fm.SignInFailed("That Apple Account email or password didn't work.")
        self.signed_in.append(apple_id)
        return object(), True

    def resume(self, apple_id, folder):
        if self.expired:
            raise fm.SignInNeeded
        return object()

    def locate(self, api, device_id, fresh):
        if self.expired:
            raise fm.SignInNeeded
        self.fresh.append(fresh)
        return dict(self.point)


@pytest.fixture
def apple(monkeypatch):
    a = FakeApple()
    monkeypatch.setattr(fm, "sign_in", a.sign_in)
    monkeypatch.setattr(fm, "send_code", lambda api: True)
    monkeypatch.setattr(fm, "check_code", lambda api, code: code == "123456")
    monkeypatch.setattr(fm, "devices", lambda api: [
        {"id": "dev-iphone", "name": "Alexa's iPhone", "model": "iPhone 16", "kind": "iPhone"},
        {"id": "dev-ipad", "name": "Alexa's iPad", "model": "iPad Air", "kind": "iPad"},
    ])
    monkeypatch.setattr(fm, "resume", a.resume)
    monkeypatch.setattr(fm, "locate", a.locate)
    monkeypatch.setattr(fms, "QUIET_HOURS", (24, 0))  # no quiet hours in tests
    return a


async def _setup(hass: HomeAssistant):
    await hass.config.async_update(external_url="https://family.example.com")
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    for mid in ("alexa", "dad"):  # the tests share one points file
        await hass.async_add_executor_job(fl.db.delete_member, mid)
    return fl


async def _sign_up(fl, mid, mode="backup"):
    link = await fl.findmy.async_create_link(mid, mode)
    hook = f"flfm_{link['token']}"

    async def post(**body):
        r = await fl.findmy._handle(fl.hass, hook, Req("POST", body))
        return json.loads(r.text)

    page = await fl.findmy._handle(fl.hass, hook, Req("GET"))
    return link, post, page


async def test_person_signs_in_themselves(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    link, post, page = await _sign_up(fl, "alexa")
    assert "Hi Alexa! Connect Find My" in page.text
    assert "does not intentionally store it as member data" in page.text
    assert "administrator and any HTTPS-terminating proxy must be trusted" in page.text

    r = await post(step="signin", apple_id="alexa@icloud.com", password="wrong")
    assert r["state"] == "error" and "didn't work" in r["msg"]
    r = await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    assert r["state"] == "code"
    r = await post(step="code", code="000000")
    assert r["state"] == "code" and "didn't work" in r["msg"]
    r = await post(step="code", code="123 456")
    assert r["state"] == "pick"
    assert [d["id"] for d in r["devices"]] == ["dev-iphone", "dev-ipad"]
    r = await post(step="pick", device="dev-iphone")
    assert r["state"] == "done" and "Alexa's iPhone" in r["msg"]

    f = fl.members["alexa"]["findmy"]
    assert f["device"] == "dev-iphone" and f["state"] == "ok" and f["apple_id"] == "alexa@icloud.com"
    # Backup mode: OwnTracks stays the source.
    assert fl.source_of(fl.members["alexa"]) == SOURCE_OWNTRACKS
    # The password is nowhere in what Family Locator stores.
    assert APPLE_PW not in json.dumps(fl.data)
    # The link is used up.
    r = await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    assert r["state"] == "error"


async def test_too_many_wrong_passwords_kill_the_link(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    link, post, _ = await _sign_up(fl, "alexa")
    for _ in range(fms.MAX_TRIES):
        r = await post(step="signin", apple_id="x@icloud.com", password="nope")
    assert link["token"] not in fl.findmy.links
    r = await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    assert r["state"] == "error"


async def test_find_my_only(hass, apple, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, CLIENT_ID)
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/add", "name": "Alexa", "source": SOURCE_FINDMY})
    r = await ws.receive_json()
    assert r["success"], r
    assert r["result"]["invite"]["url"]  # a Find My link, not an OwnTracks one
    token = r["result"]["invite"]["token"]
    assert token in fl.findmy.links and not fl.data["invites"]

    async def post(**body):
        return json.loads((await fl.findmy._handle(hass, f"flfm_{token}", Req("POST", body))).text)

    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    assert fl.source_of(fl.members["alexa"]) == SOURCE_FINDMY
    assert fl.members["alexa"]["source_kind"] == "findmy"

    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert fl.last["alexa"]["lat"] == 41.40 and fl.last["alexa"]["trig"] == "findmy"
    assert apple.fresh == [True]  # asks the iPhone for a fresh fix when Find My is in charge
    info = fl.member_info("alexa")
    assert info["findmy"]["only"] and info["findmy"]["device"] == "Alexa's iPhone"


async def test_backup_fills_in_and_nudges(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    m = fl.members["alexa"]
    m["connected"] = True
    _, post, _ = await _sign_up(fl, "alexa")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")

    sent = []
    fl.findmy._notify = lambda svc, title, msg, data: sent.append((svc, title, msg, data))
    fl._companion = lambda mm: ("mobile_app_alexa" if mm.get("id") == "alexa" else None, None, None, None)

    # OwnTracks reported a minute ago: Find My only keeps the session alive, no fresh fix, no point.
    await fl._add_point("alexa", {"tst": int(time.time()) - 60, "lat": 41.43, "lon": -82.21, "t": "u"})
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert apple.fresh == [False]
    assert fl.last["alexa"]["trig"] == "u"
    assert not fl.findmy.backup_active("alexa")

    # OwnTracks has been quiet for 20 minutes and Find My shows her a few km away.
    fl.findmy._ot_last["alexa"] = time.time() - 20 * 60
    assert fl.findmy.backup_active("alexa")
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert apple.fresh[-1] is True
    assert fl.last["alexa"]["trig"] == "findmy" and fl.last["alexa"]["lat"] == 41.40
    assert fl.member_info("alexa")["findmy"]["backup_active"]
    # She has the Home Assistant app, so the reminder goes to her and opens OwnTracks.
    assert len(sent) == 1 and sent[0][0] == "mobile_app_alexa"
    assert sent[0][3]["url"] == "owntracks:///"

    # No second reminder right away.
    apple.point = {**apple.point, "tst": int(time.time()) + 5, "lat": 41.38}
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert len(sent) == 1

    # OwnTracks is back: Find My steps aside.
    await fl._add_point("alexa", {"tst": int(time.time()) + 10, "lat": 41.37, "lon": -82.19, "t": "u"})
    assert not fl.findmy.backup_active("alexa")


async def test_reminder_goes_to_a_parent_without_her_app(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa", kid=True)
    await fl.async_add_member("Dad")
    dad = await hass.auth.async_create_user("Dad")
    fl.members["dad"]["person"] = "person.dad"
    hass.states.async_set("person.dad", "home", {
        "user_id": dad.id,
        "device_trackers": ["device_tracker.family_locator_dad"],
    })
    fl.data["access"][dad.id] = {
        "see": ["device_tracker.family_locator_alexa"],
        "history": "none",
        "live": False,
    }
    fl.members["alexa"]["connected"] = True
    _, post, _ = await _sign_up(fl, "alexa")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    sent = []
    fl.findmy._notify = lambda svc, title, msg, data: sent.append((svc, title, msg))
    fl._companion = lambda mm: ("mobile_app_dad" if mm.get("id") == "dad" else None, None, None, None)
    await fl._add_point("alexa", {"tst": int(time.time()) - 25 * 60, "lat": 41.43, "lon": -82.21, "t": "u"})
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert [s[0] for s in sent] == ["mobile_app_dad"]
    assert "Alexa's OwnTracks stopped" in sent[0][1]


async def test_apple_ends_the_session(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    _, post, _ = await _sign_up(fl, "alexa", mode="only")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    apple.expired = True
    fl.findmy._notify = lambda *a: None
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert fl.members["alexa"]["findmy"]["state"] == "reauth"
    assert fl.member_info("alexa")["findmy"]["state"] == "reauth"
    # No more checks until they sign in again.
    apple.expired = False
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert apple.fresh == []


async def test_stop_find_my(hass, apple, hass_ws_client, hass_admin_user):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    _, post, _ = await _sign_up(fl, "alexa", mode="only")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, CLIENT_ID)
    ws = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    await ws.send_json_auto_id({"type": "family_locator/findmy_stop", "member": "alexa"})
    r = await ws.receive_json()
    assert r["success"]
    assert "findmy" not in fl.members["alexa"]
    assert fl.source_of(fl.members["alexa"]) == SOURCE_OWNTRACKS


async def test_owntracks_link_offers_find_my_step(hass, apple):
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    inv = await fl.async_create_invite("alexa", findmy_backup=True)
    page = await fl._handle_invite_hook(hass, f"fljoin_{inv['token']}",
                                        type("R", (), {"headers": {"User-Agent": "iPhone", "Accept-Language": "en"}})())
    assert "Set up Find My backup" in page.text
    plain = await fl.async_create_invite("alexa")
    page = await fl._handle_invite_hook(hass, f"fljoin_{plain['token']}",
                                        type("R", (), {"headers": {"User-Agent": "iPhone", "Accept-Language": "en"}})())
    assert "Set up Find My backup" not in page.text
