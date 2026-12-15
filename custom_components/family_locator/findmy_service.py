"""Find My for iPhones: each person signs in to their own Apple account, then Family Locator uses it
either as their only source or as a backup for OwnTracks.

* Setup: an admin sends a link (or ticks "Also use Find My as a backup" when adding someone). The
  person signs in to Apple on that page themselves, enters Apple's code and picks their iPhone.
  The password passes through Home Assistant and is not intentionally persisted; only Apple's
  account-scoped session is kept.
* Backup: while OwnTracks reports, Find My is only checked now and then to keep the session alive.
  When OwnTracks goes quiet, Find My fills in: every minute while they move, every 5 minutes when
  they're away, every 15 at home. As soon as OwnTracks reports again, it takes over.
* Nudge: if OwnTracks is quiet but Find My shows they've gone somewhere, OwnTracks was closed. They
  get a notification to open it (through the Home Assistant app if they have it), or an admin does.
"""

from __future__ import annotations

import logging
import math
import secrets
import time
from typing import TYPE_CHECKING, Any

from aiohttp import web

from homeassistant.components import webhook
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send

from . import access, findmy as fm
from .const import DOMAIN, SIGNAL_MEMBER_UPDATED, SOURCE_FINDMY, SOURCE_OWNTRACKS
from .i18n import from_accept_language, tr
from .page import render_findmy_page
from .http_security import SETUP_HEADERS, read_json_limited
from . import lifecycle

if TYPE_CHECKING:
    from .hub import FamilyLocator

_LOGGER = logging.getLogger(__name__)

LINK_HOURS = 24
PENDING_SECONDS = 15 * 60       # time to finish signing in once the password was accepted
MAX_TRIES = 5                   # wrong passwords or codes before a link stops working
OT_QUIET = 15 * 60              # OwnTracks silent this long -> Find My fills in
KEEPALIVE = 30 * 60             # while OwnTracks works, touch the Apple session this often
MOVING_EVERY = 60
AWAY_EVERY = 5 * 60
HOME_EVERY = 15 * 60
REAUTH_RETRY = 60 * 60          # after Apple refused, try the saved token again this often
# Android notification channel for Find My and "open OwnTracks" notices. Its own channel, so it can be
# turned off in the phone's notification settings without silencing crash alarms or arrive/leave alerts.
NOTICE_CHANNEL = "Family Locator notices"
NUDGE_EVERY = 3 * 3600
NUDGE_METERS = 300
QUIET_HOURS = (22, 7)


def _json(data, *, status=200):
    return web.json_response(data, status=status, headers=SETUP_HEADERS)


def _hook(token: str) -> str:
    return f"flfm_{token}"


class FindMyService:
    def __init__(self, fl: FamilyLocator) -> None:
        self.fl = fl
        self.hass: HomeAssistant = fl.hass
        self.base = self.hass.config.path(".storage", "family_locator_findmy")
        self._signing: set[str] = set()
        self._api: dict[str, Any] = {}          # member -> signed-in session (in memory only)
        self._pending: dict[str, dict] = {}      # link token -> sign-in in progress
        self._next: dict[str, float] = {}        # member -> when to check Find My next
        self._busy: set[str] = set()
        self._ot_last: dict[str, float] = {}     # member -> last OwnTracks report
        self._fm_pts: dict[str, list] = {}       # member -> last few Find My points (to see movement)
        self._nudged: dict[str, float] = {}
        self._ot_pt: dict[str, dict] = {}        # member -> where OwnTracks last put them

    @property
    def links(self) -> dict[str, dict[str, Any]]:
        return self.fl.data.setdefault("fm_links", {})

    # ---------- lifecycle ----------
    def load(self) -> list[str]:
        now = time.time()
        expired_hooks = []
        for token, link in list(self.links.items()):
            if link["expires"] > now and not link.get("used") and link["member"] in self.fl.members:
                self._register(token)
            else:
                self.links.pop(token)
                expired_hooks.append(_hook(token))
        for mid, p in self.fl.last.items():
            if p.get("trig") not in ("findmy", "tracker"):
                self._ot_last[mid] = p["tst"]
                self._ot_pt[mid] = p
        return expired_hooks

    async def async_cleanup_startup(self) -> None:
        await self.hass.async_add_executor_job(_clean_pending_folders, self.base)

    def unload(self) -> None:
        for token in self.links:
            webhook.async_unregister(self.hass, _hook(token))

    # ---------- links ----------
    async def async_prepare_link(self) -> tuple[str, str]:
        token = secrets.token_urlsafe(18)
        try:
            return token, await self.fl.async_public_url(_hook(token))
        except Exception as err:
            try:
                await self.fl.async_cleanup_prepared(None, token)
            except Exception as cleanup_err:
                raise ExceptionGroup("Find My preparation and cleanup failed", [err, cleanup_err]) from err
            raise

    async def async_create_link(self, mid: str, mode: str, hours: int = LINK_HOURS,
                                prepared: tuple[str, str] | None = None) -> dict[str, Any]:
        async with lifecycle.member_lock(self.fl, mid):
            return await lifecycle.async_finish(self._async_create_link_locked(mid, mode, hours, prepared))

    async def _async_create_link_locked(self, mid: str, mode: str, hours: int = LINK_HOURS,
                                        prepared: tuple[str, str] | None = None) -> dict[str, Any]:
        """A setup link for just the Find My step. mode: backup (OwnTracks stays) or only."""
        token, url = prepared or await self.async_prepare_link()
        try:
            for old_token, link in list(self.links.items()):
                if link["member"] == mid:
                    await self._drop(old_token)
            self.links[token] = {"member": mid, "mode": mode, "expires": int(time.time() + hours * 3600), "used": False, "tries": 0}
            self._register(token)
            await self.fl.async_save()
        except Exception as err:
            try:
                await self.fl.async_cleanup_prepared(None, token)
            except Exception as cleanup_err:
                raise ExceptionGroup("Find My link creation and cleanup failed", [err, cleanup_err]) from err
            raise
        return {"token": token, "url": url,
                "expires": self.links[token]["expires"], "member": mid}

    async def async_link_url(self, token: str) -> str:
        return await self.fl.async_public_url(_hook(token))

    def _unlink(self, token: str) -> None:
        self.links.pop(token, None)
        webhook.async_unregister(self.hass, _hook(token))

    async def _drop(self, token: str, *, defer_errors: bool = False) -> None:
        self._unlink(token)
        self.fl._mark_cloudhook_cleanup(_hook(token))
        await self.fl.async_save()
        await self._discard_pending(token)
        await self.fl._delete_cloudhook(_hook(token), defer_errors=defer_errors)

    async def _discard_pending(self, token: str) -> None:
        await self.hass.async_add_executor_job(fm.forget, self.base, f"pending_{token}")
        self._pending.pop(token, None)

    async def async_cleanup(self, now: float) -> None:
        member_ids = set(self.fl.members)
        member_ids.update(link.get("member") for link in self.links.values() if link.get("member"))
        member_ids.update(p.get("member") for p in self._pending.values() if p.get("member"))
        for mid in member_ids:
            async with lifecycle.member_lock(self.fl, mid):
                await lifecycle.async_finish(self._async_cleanup_member_locked(mid, now))

    async def _async_cleanup_member_locked(self, mid: str, now: float) -> None:
        changed = False
        for token, link in list(self.links.items()):
            if link["member"] == mid and token not in self._signing and (link["expires"] <= now or link.get("used")):
                await self._drop(token)
                changed = True
        for token, pend in list(self._pending.items()):
            if pend.get("member") == mid and token not in self._signing and now - pend["t"] > PENDING_SECONDS:
                await self._discard_pending(token)
        if changed:
            await self.fl.async_save()

    @callback
    def _register(self, token: str) -> None:
        webhook.async_register(
            self.hass, DOMAIN, "Family Locator: Find My sign-in", _hook(token),
            self._handle, local_only=False, allowed_methods=("GET", "POST"),
        )

    # ---------- the sign-in page and its steps ----------
    async def _handle(self, hass: HomeAssistant, webhook_id: str, request: web.Request) -> web.Response:
        token = webhook_id.removeprefix("flfm_")
        link = self.links.get(token)
        lang = from_accept_language(request.headers.get("Accept-Language"))
        ok = link and link["expires"] > time.time() and not link.get("used") and link["member"] in self.fl.members
        if request.method == "GET":
            m = self.fl.members[link["member"]] if ok else None
            return web.Response(text=render_findmy_page(m, link and link.get("mode"), lang), content_type="text/html",
                                headers=SETUP_HEADERS)
        if not ok:
            return _json({"state": "error", "msg": tr("This link has expired", lang)})
        if (getattr(request, "content_length", None) or 0) > 16384:
            return _json({"state": "error", "msg": "Bad request"}, status=413)
        try:
            body = await read_json_limited(request, 16384)
        except web.HTTPRequestEntityTooLarge:
            return _json({"state": "error", "msg": "Bad request"}, status=413)
        except (ValueError, UnicodeDecodeError, RecursionError):
            return _json({"state": "error", "msg": "Bad request"}, status=400)
        if not isinstance(body, dict):
            return _json({"state": "error", "msg": "Bad request"}, status=400)
        mid = link["member"]
        async with lifecycle.member_lock(self.fl, mid):
            return await lifecycle.async_finish(self._handle_step_locked(token, link, mid, body, lang))

    async def _handle_step_locked(self, token: str, link: dict[str, Any], mid: str,
                                  body: dict[str, Any], lang: str) -> web.Response:
        if (self.links.get(token) is not link or self.fl.members.get(mid) is None
                or link.get("used") or link["expires"] <= time.time()):
            return _json({"state": "error", "msg": tr("This link has expired", lang)})
        if token in self._signing:
            return _json({"state": "error", "msg": "Sign-in in progress"}, status=429)
        step = body.get("step")
        self._signing.add(token)
        try:
            if step in ("code", "resend", "pick"):
                pend = self._pending.get(token)
                if not pend or time.time() - pend["t"] > PENDING_SECONDS:
                    await self._discard_pending(token)
                    return _json({"state": "signin", "msg": "Sign in again."})
            if step == "signin":
                return _json(await self._step_signin(token, link, mid, body, lang))
            if step == "code":
                return _json(await self._step_code(token, link, body, lang))
            if step == "resend":
                pend = self._pending.get(token)
                if pend and time.time() - pend.get("sent", 0) < 60:
                    return _json({"state": "code", "msg": "Please wait a minute before requesting another code."}, status=429)
                if pend:
                    pend["sent"] = time.time()
                sent = bool(pend) and await self.hass.async_add_executor_job(fm.send_code, pend["api"])
                return _json({"state": "code", "msg": tr("New code sent.", lang) if sent else tr("Couldn't send a new code. Try again in a minute.", lang)})
            if step == "pick":
                return _json(await self._step_pick_locked(token, link, mid, body, lang))
        except fm.SignInFailed as err:
            return _json({"state": "error", "msg": tr(str(err), lang)})
        except Exception:  # noqa: BLE001 - never leak details (or a password) to the page or the log
            _LOGGER.warning("Find My sign-in step %s failed for %s", step, mid)
            return _json({"state": "error", "msg": tr("Something went wrong. Try again in a minute.", lang)})
        finally:
            self._signing.discard(token)
        return _json({"state": "error", "msg": "Bad request"})

    async def _tried(self, token: str, link: dict[str, Any]) -> bool:
        link["tries"] = link.get("tries", 0) + 1
        if link["tries"] >= MAX_TRIES:
            await self._drop(token)
            await self.fl.async_save()
            return True
        await self.fl.async_save()
        return False

    async def _step_signin(self, token, link, mid, body, lang) -> dict[str, Any]:
        if link.get("attempts", 0) >= 10:
            await self._drop(token)
            await self.fl.async_save()
            return {"state": "error", "msg": "Too many tries. Ask for a new link."}
        link["attempts"] = link.get("attempts", 0) + 1
        await self.fl.async_save()
        apple_id = str(body.get("apple_id") or "").strip()
        password = str(body.get("password") or "")
        if not apple_id or not password:
            return {"state": "error", "msg": tr("Enter your Apple Account email and password.", lang)}
        await self._discard_pending(token)
        folder = await self.hass.async_add_executor_job(fm.folder_for, self.base, f"pending_{token}")
        try:
            api, needs_code = await self.hass.async_add_executor_job(fm.sign_in, apple_id, password, folder)
        except fm.SignInFailed:
            await self._discard_pending(token)
            if await self._tried(token, link):
                return {"state": "error", "msg": tr("Too many tries. Ask for a new link.", lang)}
            raise
        except Exception:
            await self._discard_pending(token)
            raise
        finally:
            password = ""  # noqa: F841 - drop our reference right away
            body.pop("password", None)
        if token not in self.links or link["expires"] <= time.time() or mid not in self.fl.members:
            await self._discard_pending(token)
            return {"state": "error", "msg": "This link has expired"}
        self._pending[token] = {
            "api": api, "apple_id": apple_id, "folder": folder, "member": mid,
            "t": time.time(), "sent": time.time(),
        }
        if needs_code:
            sent = await self.hass.async_add_executor_job(fm.send_code, api)
            return {"state": "code", "msg": "" if sent else tr("Apple didn't send a code. Tap Send a new code.", lang)}
        return await self._devices(token, lang)

    async def _step_code(self, token, link, body, lang) -> dict[str, Any]:
        pend = self._pending.get(token)
        if not pend or time.time() - pend["t"] > PENDING_SECONDS:
            return {"state": "signin", "msg": tr("That took a while. Sign in again.", lang)}
        code = "".join(ch for ch in str(body.get("code") or "") if ch.isdigit())
        if len(code) != 6:
            return {"state": "code", "msg": tr("Enter the 6-digit code.", lang)}
        if not await self.hass.async_add_executor_job(fm.check_code, pend["api"], code):
            if await self._tried(token, link):
                return {"state": "error", "msg": tr("Too many tries. Ask for a new link.", lang)}
            return {"state": "code", "msg": tr("That code didn't work. Check it and try again.", lang)}
        return await self._devices(token, lang)

    async def _devices(self, token: str, lang: str) -> dict[str, Any]:
        pend = self._pending[token]
        devs = await self.hass.async_add_executor_job(fm.devices, pend["api"])
        if not devs:
            return {"state": "error", "msg": tr("No devices with Find My on this Apple Account. Turn on Find My on your iPhone (Settings → your name → Find My), then try again.", lang)}
        pend["devices"] = {d["id"]: d for d in devs}
        return {"state": "pick", "devices": [{"id": d["id"], "name": d["name"], "model": d["model"]} for d in devs]}

    async def _step_pick_locked(self, token, link, mid, body, lang) -> dict[str, Any]:
        pend = self._pending.get(token)
        if not pend or "devices" not in pend:
            return {"state": "signin", "msg": tr("Sign in again.", lang)}
        dev = pend["devices"].get(str(body.get("device") or ""))
        if not dev:
            return {"state": "pick", "msg": tr("Pick your iPhone.", lang)}
        # Move the session to this person's own folder; forget any older one.
        await self.hass.async_add_executor_job(fm.forget, self.base, mid)
        await self.hass.async_add_executor_job(_move, pend["folder"], self.base, mid)
        m = self.fl.members[mid]
        m["findmy"] = {"apple_id": pend["apple_id"], "device": dev["id"], "device_name": dev["name"],
                       "model": dev["model"], "state": "ok", "since": int(time.time())}
        self._api.pop(mid, None)  # signs in from the saved session on first use
        self._next[mid] = 0
        if link.get("mode") == "only":
            await self.fl._async_set_source_locked(mid, SOURCE_FINDMY)
        link["used"] = True
        self._pending.pop(token, None)
        await self._drop(token, defer_errors=True)
        await self.fl.async_save()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
        # The page shows messages as plain text, so nothing here is HTML.
        first = m["name"].split(" ")[0]
        return {"state": "done", "msg": tr("All set, {name}! Your family can now see {device} on the map.", lang, name=first, device=dev["name"])}

    # ---------- admin actions ----------
    async def async_stop(self, mid: str) -> None:
        async with lifecycle.member_lock(self.fl, mid):
            await lifecycle.async_finish(self._async_stop_locked(mid))

    async def _async_stop_locked(self, mid: str) -> None:
        m = self.fl.members[mid]
        if f := m.get("findmy"):
            f["state"] = "stopping"
            await self.fl.async_save()
        self._api.pop(mid, None)
        for token, link in list(self.links.items()):
            if link["member"] == mid:
                await self._drop(token)
        for token, pending in list(self._pending.items()):
            if pending.get("member") == mid:
                await self._discard_pending(token)
        await self.hass.async_add_executor_job(fm.forget, self.base, mid)
        m.pop("findmy", None)
        self._next.pop(mid, None)
        if self.fl.source_of(m) == SOURCE_FINDMY:
            await self.fl._async_set_source_locked(mid, SOURCE_OWNTRACKS)
        await self.fl.async_save()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    def info(self, mid: str) -> dict[str, Any] | None:
        m = self.fl.members[mid]
        f = m.get("findmy")
        pending = any(l["member"] == mid for l in self.links.values())
        if not f:
            return {"set": False, "link_pending": pending} if pending else None
        return {
            "set": True, "state": f.get("state", "ok"), "device": f.get("device_name"), "model": f.get("model"),
            "only": self.fl.source_of(m) == SOURCE_FINDMY,
            "backup_active": self.backup_active(mid), "ot_quiet_since": self._ot_last.get(mid),
            "link_pending": pending,
        }

    # ---------- OwnTracks or Find My ----------
    @callback
    def on_owntracks_point(self, mid: str, p: dict[str, Any]) -> None:
        """OwnTracks reported: it's running, so Find My steps back."""
        if p["tst"] >= self._ot_last.get(mid, 0):
            self._ot_last[mid] = p["tst"]
            self._ot_pt[mid] = p
        self._nudged.pop(mid, None)

    def backup_active(self, mid: str) -> bool:
        m = self.fl.members[mid]
        f = m.get("findmy")
        if not f or f.get("state") != "ok" or self.fl.source_of(m) != SOURCE_OWNTRACKS or not m.get("connected"):
            return False
        return time.time() - self._ot_last.get(mid, 0) > OT_QUIET

    def _in_charge(self, mid: str) -> bool:
        """Find My is where this person's location comes from right now."""
        return self.fl.source_of(self.fl.members[mid]) == SOURCE_FINDMY or self.backup_active(mid)

    def _interval(self, mid: str) -> tuple[float, bool]:
        """How long until the next check, and whether to ask the iPhone for a fresh fix."""
        if not self._in_charge(mid):
            return KEEPALIVE, False
        pts = self._fm_pts.get(mid, [])
        if len(pts) >= 2 and pts[-1]["tst"] - pts[-2]["tst"] < 15 * 60 and _meters(pts[-1], pts[-2]) > 150:
            return MOVING_EVERY, True
        last = self.fl.last.get(mid)
        home = self.hass.states.get("zone.home")
        if last and home and home.attributes.get("latitude") is not None:
            d = _meters(last, {"lat": home.attributes["latitude"], "lon": home.attributes["longitude"]})
            if d <= float(home.attributes.get("radius", 100)) + 100:
                return HOME_EVERY, True
        return AWAY_EVERY, True

    def tick(self, now: float) -> None:
        for mid, m in self.fl.members.items():
            f = m.get("findmy")
            if not f or mid in self._busy:
                continue
            if f.get("state") == "reauth":
                # The saved long-lived token may still be good (older versions gave up too early):
                # try renewing from it now and then, so no new link is needed when Apple still agrees.
                if now >= self._next.get(mid, 0):
                    self._next[mid] = now + REAUTH_RETRY
                    self._busy.add(mid)
                    self.hass.async_create_task(self._retry(mid))
                continue
            if f.get("state") != "ok":
                continue
            if now < self._next.get(mid, 0):
                continue
            every, fresh = self._interval(mid)
            self._next[mid] = now + every
            self._busy.add(mid)
            self.hass.async_create_task(self._check(mid, fresh))

    async def _retry(self, mid: str) -> None:
        try:
            async with lifecycle.member_lock(self.fl, mid):
                await lifecycle.async_finish(self._retry_locked(mid))
        finally:
            self._busy.discard(mid)

    async def _retry_locked(self, mid: str) -> None:
        member = self.fl.members.get(mid)
        f = member and member.get("findmy")
        if not f or f.get("state") != "reauth" or not f.get("apple_id"):
            return
        try:
            api = await self.hass.async_add_executor_job(
                lambda: fm.resume(f["apple_id"], fm.folder_for(self.base, mid))
            )
        except Exception:  # noqa: BLE001 - retry later without disclosing credentials
            return
        if self.fl.members.get(mid) is not member or member.get("findmy") is not f:
            return
        self._api[mid] = api
        f["state"] = "ok"
        self._next[mid] = 0
        await self.fl.async_save()
        async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))

    async def _check(self, mid: str, fresh: bool) -> None:
        try:
            async with lifecycle.member_lock(self.fl, mid):
                await lifecycle.async_finish(self._check_locked(mid, fresh))
        finally:
            self._busy.discard(mid)

    async def _check_locked(self, mid: str, fresh: bool) -> None:
        m = self.fl.members.get(mid)
        f = m and m.get("findmy")
        if not f or f.get("state") != "ok":
            return
        try:
            p = await self.hass.async_add_executor_job(self._locate_blocking, mid, f, fresh)
        except fm.SignInNeeded:
            if self.fl.members.get(mid) is not m or m.get("findmy") is not f:
                return
            f["state"] = "reauth"
            self._api.pop(mid, None)
            first_time = not f.get("reauth_told")
            f.setdefault("reauth_told", int(time.time()))
            await self.fl.async_save()
            if first_time:
                self._tell_admins_reauth(mid)
            async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
            return
        except Exception:  # noqa: BLE001 - fail closed: do not publish a location from a failed poll
            _LOGGER.warning("Find My check failed for %s; no location was updated", mid, exc_info=True)
            return
        if self.fl.members.get(mid) is not m or m.get("findmy") is not f:
            return
        if not p:
            return
        if f.pop("reauth_told", None) is not None:
            await self.fl.async_save()
        if not self._in_charge(mid):
            return
        pts = self._fm_pts.setdefault(mid, [])
        if not pts or p["tst"] > pts[-1]["tst"]:
            pts.append(p)
            del pts[:-5]
        last = self.fl.last.get(mid)
        if last and p["tst"] <= last["tst"] + 20:
            return
        if await self.fl._add_point(mid, {**p, "t": "findmy", "conn": "m"}):
            async_dispatcher_send(self.hass, SIGNAL_MEMBER_UPDATED.format(mid))
            self._maybe_nudge(mid, p)

    def _locate_blocking(self, mid: str, f: dict[str, Any], fresh: bool) -> dict[str, Any] | None:
        api = self._api.get(mid)
        if api is not None:
            try:
                return fm.locate(api, f["device"], fresh)
            except fm.SessionStale:
                self._api.pop(mid, None)  # renew below; only a refused renewal means signing in again
        api = fm.resume(f["apple_id"], fm.folder_for(self.base, mid))
        self._api[mid] = api
        try:
            return fm.locate(api, f["device"], fresh)
        except fm.SessionStale as err:
            self._api.pop(mid, None)
            raise fm.SignInNeeded from err

    # ---------- "open OwnTracks again" ----------
    def _maybe_nudge(self, mid: str, p: dict[str, Any]) -> None:
        if not self.backup_active(mid):
            return
        now = time.time()
        if now - self._nudged.get(mid, 0) < NUDGE_EVERY:
            return
        hour = time.localtime(now).tm_hour
        if hour >= QUIET_HOURS[0] or hour < QUIET_HOURS[1]:
            return
        ot = self._last_ot_point(mid)
        if ot is None or _meters(ot, p) < NUDGE_METERS:
            return  # quiet but hasn't gone anywhere: likely just sitting still
        self._nudged[mid] = now
        m = self.fl.members[mid]
        first = m["name"].split(" ")[0]
        since = self.fl.clock(self._ot_last.get(mid, now))
        own = self.fl._companion(m)[0]
        if own:
            self._notify(own, tr("Family Locator isn't running"),
                         tr("OwnTracks stopped at {time}, so your family sees a less exact location. Tap to open OwnTracks.", time=since),
                         {"url": "owntracks:///", "clickAction": "owntracks:///", "tag": f"fl_ot_{mid}", "channel": NOTICE_CHANNEL})
            return
        self.hass.async_create_task(self._notify_stopped_admins(mid, first, since))

    async def _notify_stopped_admins(self, mid: str, first: str, since: str) -> None:
        for oid, o in list(self.fl.members.items()):
            if oid == mid or o.get("kid"):
                continue
            if not await access.async_can_receive(self.fl, o, mid):
                continue
            if self.fl.members.get(oid) is not o or mid not in self.fl.members:
                continue
            svc = self.fl._companion(o)[0]
            if svc:
                self._notify(svc, tr("{name}'s OwnTracks stopped", name=first),
                             tr("{name}'s OwnTracks stopped at {time}. They're still on the map through Find My. Ask them to open OwnTracks.", name=first, time=since),
                             {"tag": f"fl_ot_{mid}", "channel": NOTICE_CHANNEL, **self.fl.open_card()})

    def _tell_admins_reauth(self, mid: str) -> None:
        m = self.fl.members[mid]
        first = m["name"].split(" ")[0]
        self.hass.async_create_task(self._notify_reauth_admins(mid, first))

    async def _notify_reauth_admins(self, mid: str, first: str) -> None:
        for oid, o in list(self.fl.members.items()):
            if o.get("kid"):
                continue
            if not await access.async_can_receive(self.fl, o, mid):
                continue
            if self.fl.members.get(oid) is not o or mid not in self.fl.members:
                continue
            svc = self.fl._companion(o)[0]
            if svc:
                self._notify(svc, tr("Find My needs {name} to sign in again", name=first),
                             tr("Apple ended the Find My session for {name}. In Family Locator, open Phones, tap {name} and choose Reconnect Find My to send them a new link.", name=first),
                             {"tag": f"fl_fm_{mid}", "channel": NOTICE_CHANNEL, **self.fl.open_card()})

    def _notify(self, svc: str, title: str, message: str, data: dict[str, Any]) -> None:
        self.hass.async_create_task(self.hass.services.async_call(
            "notify", svc, {"title": title, "message": message, "data": data}, blocking=False))

    def _last_ot_point(self, mid: str) -> dict[str, Any] | None:
        return self._ot_pt.get(mid)


def _clean_pending_folders(base: str) -> None:
    from pathlib import Path
    for folder in Path(base).glob("pending_*"):
        fm.forget(base, folder.name)


def _move(src: str, base: str, mid: str) -> None:
    import shutil  # noqa: PLC0415
    from pathlib import Path  # noqa: PLC0415

    dest = Path(base) / mid
    if dest.exists():
        shutil.rmtree(dest)
    shutil.move(src, dest)
    dest.chmod(0o700)


def _meters(a: dict[str, Any], b: dict[str, Any]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))
