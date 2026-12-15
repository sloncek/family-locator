"""Crash detection.

A crash stops a car almost instantly. Brakes can't: even a panic stop sheds at most
about 1 g (~22 mph every second), and traffic slows people down over 10-60 seconds.
So a possible crash is a GPS reading at highway speed followed, a second or two
later, by one near zero, at a rate no brakes can produce, and then staying stopped.
Only then is the person asked "Are you OK?", and only if they don't answer (or say
they need help) are the other parents alerted.
"""

from __future__ import annotations

import logging
import math
import secrets
import time
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, HomeAssistant, callback

from . import access
from .i18n import tr

if TYPE_CHECKING:
    from .hub import FamilyLocator

_LOGGER = logging.getLogger(__name__)

MPH_TO_MS = 0.44704
G = 9.81

MIN_MPH = 25          # must have been going at least this fast
STOP_MPH = 5          # ...and then be at or below this
MAX_GAP_S = 6         # between two readings no more than this far apart
MIN_G = 0.9           # faster than brakes can stop a car
CONFIRM_S = 60        # and still stopped (within 100 m) a minute later
ANSWER_S = 60         # time to answer "Are you OK?" before parents are alerted
NUDGE_S = 30          # no answer yet: ring and speak again at this point
MAX_ACC_M = 40        # ignore poor GPS fixes

ACTION_OK = "FAMILY_LOCATOR_OK_"
ACTION_HELP = "FAMILY_LOCATOR_HELP_"
ACTION_ACK = "FAMILY_LOCATOR_ACK_"
EVENT = "family_locator_crash"


def _meters(a: dict[str, Any], b: dict[str, Any]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 12_742_000 * math.asin(math.sqrt(h))


class CrashWatch:
    def __init__(self, fl: FamilyLocator) -> None:
        self.fl = fl
        self.hass: HomeAssistant = fl.hass
        self.cases: dict[str, dict[str, Any]] = {}
        self._unsub = self.hass.bus.async_listen("mobile_app_notification_action", self._on_action)

    def unload(self) -> None:
        self._unsub()

    # ----- detection -----
    @callback
    def on_point(self, mid: str, prev: dict[str, Any] | None, p: dict[str, Any]) -> None:
        case = self.cases.get(mid)
        if case and case["stage"] == "watch":
            # Moving again, or clearly somewhere else: it was a stop, not a crash.
            if self.fl._mph(p) > STOP_MPH + 3 or _meters(case, p) > 100:
                _LOGGER.info("Crash check cleared because the member started moving again")
                self.cases.pop(mid, None)
            return
        if case or prev is None:
            return
        dt = p["tst"] - prev["tst"]
        v0, v1 = self.fl._mph(prev), self.fl._mph(p)
        if not (0 < dt <= MAX_GAP_S and v0 >= MIN_MPH and v1 <= STOP_MPH):
            return
        if (prev.get("acc") or 0) > MAX_ACC_M or (p.get("acc") or 0) > MAX_ACC_M:
            return
        g = (v0 - v1) * MPH_TO_MS / dt / G
        if g < MIN_G:
            return
        _LOGGER.warning("Possible crash detected; starting confirmation flow")
        self.cases[mid] = {
            "stage": "watch", "t": p["tst"], "lat": p["lat"], "lon": p["lon"],
            "from_mph": round(v0), "g": round(g, 1), "test": False,
        }

    @callback
    def tick(self, now: float) -> None:
        for mid, case in list(self.cases.items()):
            if mid not in self.fl.members:
                self.cases.pop(mid, None)
            elif case["stage"] == "watch" and now - case["t"] >= CONFIRM_S:
                self._ask(mid, case, now)
            elif case["stage"] == "asked" and now - case["asked"] >= ANSWER_S:
                self._alert(mid, case, "didn't answer")
            elif case["stage"] == "asked" and not case.get("nudged") and now - case["asked"] >= NUDGE_S:
                case["nudged"] = True
                self._send_ask(mid, case, again=True)
            elif case["stage"] == "done" and now - case.get("closed", now) > 3600:
                self.cases.pop(mid, None)

    def test(self, mid: str) -> None:
        """Run the whole flow for a member, clearly marked as a test."""
        p = self.fl.last.get(mid) or {"lat": 0.0, "lon": 0.0}
        case = {"stage": "watch", "t": time.time(), "lat": p["lat"], "lon": p["lon"], "from_mph": 45, "g": 0, "test": True}
        self.cases[mid] = case
        self._ask(mid, case, time.time())

    # ----- asking and alerting -----
    def _notify(self, svc: str, title: str, message: str, data: dict[str, Any]) -> None:
        self.hass.async_create_task(
            self.hass.services.async_call("notify", svc, {"title": title, "message": message, "data": data}, blocking=False)
        )

    @staticmethod
    def _loud(tag: str) -> dict[str, Any]:
        """Hardest-to-miss notification the Home Assistant app can show, on iPhone and Android.

        Android: rings through the alarm stream (alarms get through silent mode), at once, can't be
        swiped away while locked. iPhone: a Critical Alert, which sounds even on mute and in Focus.
        Each app ignores the other platform's keys.
        """
        return {
            "tag": tag,
            # Android
            "ttl": 0, "priority": "high", "channel": "alarm_stream", "importance": "max",
            "persistent": True, "sticky": "true", "vibrationPattern": "0,900,300,900,300,900",
            # iPhone
            "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}, "interruption-level": "critical"},
        }

    def _speak(self, mid: str, text: str) -> None:
        """Say it out loud on Android (through the car too, if the phone is on its Bluetooth)."""
        m = self.fl.members.get(mid) or {}
        svc = self.fl._companion(m)[0]
        if svc and m.get("platform") == "android":
            self._notify(svc, "", "TTS", {"ttl": 0, "priority": "high", "media_stream": "alarm_stream_max", "tts_text": text})

    def _ask(self, mid: str, case: dict[str, Any], now: float) -> None:
        m = self.fl.members[mid]
        svc = self.fl._companion(m)[0]
        case["action_token"] = secrets.token_urlsafe(18)
        case["asked"] = now
        if not svc:
            self._alert(mid, case, "has no Home Assistant app to ask")
            return
        case["stage"] = "asked"
        self._send_ask(mid, case)

    def _send_ask(self, mid: str, case: dict[str, Any], again: bool = False) -> None:
        svc = self.fl._companion(self.fl.members[mid])[0]
        if not svc:
            return
        pre = tr("TEST: ") if case["test"] else ""
        left = tr("30 seconds") if again else tr("a minute")
        test = tr("This is a test.") + " " if case["test"] else ""
        data = self._loud(f"fl_crash_{mid}")
        data["actions"] = [
            {"action": ACTION_OK + mid + ":" + case["action_token"], "title": tr("I'm OK")},
            {"action": ACTION_HELP + mid + ":" + case["action_token"], "title": tr("Need help")},
        ]
        self._notify(
            svc, pre + tr("Are you OK?"),
            tr("It looks like you stopped suddenly from {speed}. If you don't answer in {left}, your family will be alerted.",
               speed=self.fl.speed_text(case["from_mph"]), left=left),
            data,
        )
        self._speak(mid, test + tr("Possible crash detected. Are you OK? Tap I'm OK on your phone, or your family will be alerted in {left}.", left=left))

    def _clear(self, mid: str) -> None:
        svc = self.fl._companion(self.fl.members.get(mid) or {})[0]
        if svc:
            self._notify(svc, "", "clear_notification", {"tag": f"fl_crash_{mid}"})

    def _clear_alert(self, mid: str) -> None:
        """Clear the sticky crash alert from every phone and dismiss the HA persistent notification."""
        for om in self.fl.members.values():
            svc = self.fl._companion(om)[0]
            if svc:
                self._notify(svc, "", "clear_notification", {"tag": f"fl_crash_alert_{mid}"})
        case = self.cases.get(mid)
        if notification_id := (case or {}).get("notification_id"):
            self.hass.async_create_task(
                self.hass.services.async_call(
                    "persistent_notification", "dismiss", {"notification_id": notification_id}, blocking=False
                )
            )

    def _alert(self, mid: str, case: dict[str, Any], why: str) -> None:
        m = self.fl.members[mid]
        first = m["name"].split(" ")[0]
        case["stage"] = "done"
        case["action_token"] = secrets.token_urlsafe(18)
        case["notification_id"] = f"fl_crash_{secrets.token_urlsafe(12)}"
        case["closed"] = time.time()
        pre = tr("TEST: ") if case["test"] else ""
        test = tr("This is a test.") + " " if case["test"] else ""
        why_text = tr(why)
        when = self.fl.clock(case["t"])
        msg = tr("{name} stopped suddenly from {speed} at {time} and {why}. Tap to see where.",
                 name=first, speed=self.fl.speed_text(case["from_mph"]), time=when, why=why_text)
        data = self._loud(f"fl_crash_alert_{mid}")
        # Keep location coordinates out of external URLs.
        data.update(self.fl.open_card() or {"clickAction": "/mobile-dashboard/home", "url": "/mobile-dashboard/home"})
        data.update({
            "actions": [
                {"action": ACTION_ACK + mid + ":" + case["action_token"], "title": tr("Got it")},
            ],
        })
        self.hass.async_create_task(self._send_crash_alert_notifications(
            mid, case, first, pre, test, msg, why_text, data,
        ))
        self.hass.async_create_task(
            self.hass.services.async_call(
                "persistent_notification", "create",
                {"title": tr("Family Locator safety alert"),
                 "message": tr("A crash alert is active. Check an authorized Family Locator notification for details."),
                 "notification_id": case["notification_id"]},
                blocking=False,
            )
        )
        self.hass.bus.async_fire(EVENT, {"test": case["test"]})
        _LOGGER.warning("Crash alert started; recipient authorization is being checked")

    async def _send_crash_alert_notifications(
        self, mid: str, case: dict[str, Any], first: str, pre: str,
        test: str, msg: str, why_text: str, data: dict[str, Any],
    ) -> None:
        sent = 0
        for oid, om in list(self.fl.members.items()):
            if self.cases.get(mid) is not case:
                return
            if case["test"]:
                allowed = oid == mid
            else:
                allowed = oid != mid and not om.get("kid")
                if allowed:
                    allowed = await access.async_can_receive(self.fl, om, mid)
            if not allowed:
                continue
            if self.cases.get(mid) is not case or self.fl.members.get(oid) is not om or mid not in self.fl.members:
                continue
            svc = self.fl._companion(om)[0]
            if svc:
                self._notify(svc, pre + tr("Possible crash: {name}", name=first), msg, dict(data))
                self._speak(oid, test + tr("Family Locator alert. {name} may have been in a crash and {why}.",
                                           name=first, why=why_text))
                sent += 1
        _LOGGER.info("Crash alert delivery completed for %s authorized phone(s)", sent)

    async def _on_ack(self, mid: str, event: Event) -> None:
        """Clear the alert everywhere and tell the rest of the family who has it (first tap wins)."""
        case = self.cases.get(mid)
        if not case or case.get("stage") != "done" or case.get("acked_by"):
            return
        member = access.async_member_for_user(self.fl, event.context.user_id)
        acker = await member if member else None
        if not acker:
            return
        acker_id, user = acker
        acker_member = self.fl.members.get(acker_id)
        if (not acker_member or acker_member.get("kid")
                or not await access.async_can_receive(self.fl, acker_member, mid)):
            return
        if (self.cases.get(mid) is not case or case.get("acked_by") or case.get("stage") != "done"
                or mid not in self.fl.members or self.fl.members.get(acker_id) is not acker_member
                or acker_id == mid):
            return
        self._clear_alert(mid)
        acker_name = self.fl.members[acker_id]["name"].split(" ")[0]
        case["acked_by"] = acker_id or acker_name
        case["closed"] = time.time()
        m = self.fl.members.get(mid)
        first = m["name"].split(" ")[0] if m else mid
        tag = {"tag": f"fl_crash_ack_{mid}"}
        if case["test"]:
            svc = self.fl._companion(m or {})[0]
            if svc:
                self._notify(svc, tr("TEST: Crash alert acknowledged"), tr("{name} got the test alert.", name=acker_name), tag)
        else:
            msg = tr("{name} got the crash alert for {person} and is on it.", name=acker_name, person=first)
            for oid, om in list(self.fl.members.items()):
                if oid == acker_id or om.get("kid"):
                    continue
                if not await access.async_can_receive(self.fl, om, mid):
                    continue
                if (self.cases.get(mid) is not case or self.fl.members.get(oid) is not om
                        or mid not in self.fl.members):
                    continue
                svc = self.fl._companion(om)[0]
                if svc:
                    self._notify(svc, tr("Crash alert: {name}", name=first), msg, tag)
        _LOGGER.info("Crash alert acknowledged")

    @callback
    def _on_action(self, event: Event) -> None:
        action = event.data.get("action") or ""
        if not isinstance(action, str):
            return
        base, sep, token = action.rpartition(":")
        if not sep:
            return
        prefix = next((p for p in (ACTION_OK, ACTION_HELP, ACTION_ACK) if base.startswith(p)), None)
        case = self.cases.get(base[len(prefix):]) if prefix else None
        if not case or not token or not case.get("action_token"):
            return
        if not secrets.compare_digest(token, case["action_token"]):
            return
        action = base
        if action.startswith(ACTION_ACK):
            if case["stage"] != "done":
                return
            self.hass.async_create_task(self._on_ack(action[len(ACTION_ACK):], event))
            return
        for prefix in (ACTION_OK, ACTION_HELP):
            if action.startswith(prefix):
                mid = action[len(prefix):]
                case = self.cases.get(mid)
                if not case or case["stage"] != "asked":
                    return
                if prefix == ACTION_OK:
                    _LOGGER.info("A member answered the crash check")
                    case["stage"] = "done"
                    case["closed"] = time.time()
                    self._clear(mid)
                else:
                    self._alert(mid, case, "asked for help")
                return
