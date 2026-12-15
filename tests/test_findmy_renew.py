"""0.7.4: Apple's short web session running out renews from the saved token instead of asking for a new sign-in."""

from __future__ import annotations

import time

import pytest

from custom_components.family_locator import findmy as fm
from custom_components.family_locator import findmy_service as fms
from tests.test_findmy import APPLE_PW, _setup, _sign_up, apple  # noqa: F401


async def _connected(fl):
    await fl.async_add_member("Alexa")
    _link, post, _page = await _sign_up(fl, "alexa")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    return fl.members["alexa"]["findmy"]


class Exc:
    class PyiCloudException(Exception):
        pass

    class PyiCloud2FARequiredException(PyiCloudException):
        pass

    class PyiCloudFailedLoginException(PyiCloudException):
        pass

    class PyiCloudAPIResponseException(PyiCloudException):
        def __init__(self, msg="", code=None):
            super().__init__(msg)
            self.code = code


class Session:
    def __init__(self, token):
        self.data = {"session_token": token} if token else {}


def fake_service(*, web_ok, token, token_ok):
    class Service:
        calls = []

        def __init__(self, apple_id, password, folder, **kw):
            self.session = Session(token)
            self.requires_2fa = False

        def authenticate(self):
            Service.calls.append("authenticate")
            if not web_ok:
                raise Exc.PyiCloudFailedLoginException("No password set")

        def _authenticate_with_token(self):
            Service.calls.append("token")
            if not token_ok:
                raise Exc.PyiCloudFailedLoginException("Invalid authentication token.")

    return Service


@pytest.mark.parametrize(("web_ok", "token", "token_ok", "result", "calls"), [
    (True, "t", True, "ok", ["authenticate"]),                   # web session still good
    (False, "t", True, "ok", ["authenticate", "token"]),         # web session ran out: renewed, no sign-in
    (False, "t", False, "signin", ["authenticate", "token"]),    # Apple refused the token: sign in again
    (False, None, True, "signin", ["authenticate"]),             # nothing saved to renew from
])
def test_resume_renews_from_token(monkeypatch, tmp_path, web_ok, token, token_ok, result, calls):
    svc = fake_service(web_ok=web_ok, token=token, token_ok=token_ok)
    monkeypatch.setattr(fm, "_lib", lambda: (svc, Exc))
    if result == "ok":
        assert fm.resume("a@b.c", str(tmp_path)) is not None
    else:
        with pytest.raises(fm.SignInNeeded):
            fm.resume("a@b.c", str(tmp_path))
    assert svc.calls == calls


def test_resume_keeps_session_on_apple_outage(monkeypatch, tmp_path):
    class Busy(fake_service(web_ok=True, token="t", token_ok=True)):
        def authenticate(self):
            raise Exc.PyiCloudAPIResponseException("busy", 503)
    monkeypatch.setattr(fm, "_lib", lambda: (Busy, Exc))
    with pytest.raises(Exc.PyiCloudAPIResponseException):
        fm.resume("a@b.c", str(tmp_path))  # not SignInNeeded: try again later


async def test_stale_session_is_renewed_not_reauth(hass, apple):  # noqa: F811
    fl = await _setup(hass)
    f = await _connected(fl)
    assert f["state"] == "ok"
    state = {"stale_once": True, "resumed": 0}

    def locate(api, device_id, fresh):
        if state["stale_once"]:
            state["stale_once"] = False
            raise fm.SessionStale
        return dict(apple.point)

    def resume(apple_id, folder, base=None):
        state["resumed"] += 1
        return object()

    hass_fm = fl.findmy
    hass_fm._api["alexa"] = object()
    import custom_components.family_locator.findmy as fmod
    fmod_locate, fmod_resume = fmod.locate, fmod.resume
    fmod.locate, fmod.resume = locate, resume
    try:
        await hass_fm._check("alexa", True)
    finally:
        fmod.locate, fmod.resume = fmod_locate, fmod_resume
    assert f["state"] == "ok"
    assert state["resumed"] == 1


async def test_reauth_recovers_when_token_still_good(hass, apple):  # noqa: F811
    fl = await _setup(hass)
    f = await _connected(fl)
    f["state"] = "reauth"
    fl.findmy._api.pop("alexa", None)
    apple.expired = True
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert f["state"] == "reauth"  # Apple still says no: keep waiting
    apple.expired = False
    fl.findmy._next["alexa"] = 0
    fl.findmy.tick(time.time())
    await hass.async_block_till_done()
    assert f["state"] == "ok"
    assert fl.findmy._next["alexa"] <= time.time() + fms.REAUTH_RETRY
