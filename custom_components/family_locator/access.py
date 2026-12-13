"""Who can see what: per-login permissions that only an admin can change.

Admins always see everything. For every other Home Assistant login an admin can choose:
  - see:     "all", or a list of the people they can see on the map (person.* or a Family Locator tracker)
  - history: "all" (trips of everyone they can see), "own" (only their own trips) or "none"
  - live:    whether tapping someone turns on live, high-accuracy tracking on that person's phone

A login always sees itself. These rules are checked here, in Home Assistant, for every
Family Locator request, not just hidden in the card.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.auth.models import User
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

if TYPE_CHECKING:
    from .hub import FamilyLocator

HISTORY_CHOICES = ("all", "own", "none")

# New and unconfigured non-admin logins see only themselves. Wall displays need an explicit grant.
NEW_LOGIN: dict[str, Any] = {"see": [], "history": "own", "live": False}
FULL: dict[str, Any] = {"see": "all", "history": "all", "live": True}
DISPLAY = NEW_LOGIN


def clean(perms: dict[str, Any] | None) -> dict[str, Any]:
    """Fill gaps and drop anything unexpected from a stored or submitted permission set."""
    p = dict(NEW_LOGIN)
    if not perms:
        return p
    see = perms.get("see", p["see"])
    if see == "all":
        p["see"] = "all"
    elif isinstance(see, list):
        p["see"] = sorted({str(x) for x in see if isinstance(x, str) and x})
    if perms.get("history") in HISTORY_CHOICES:
        p["history"] = perms["history"]
    if "live" in perms:
        p["live"] = bool(perms["live"])
    return p


def has_phone(fl: FamilyLocator, user: User) -> bool:
    """True if this login belongs to a person with at least one tracker (a phone)."""
    for st in fl.hass.states.async_all("person"):
        if st.attributes.get("user_id") == user.id and st.attributes.get("device_trackers"):
            return True
    return False


def perms_for(fl: FamilyLocator, user: User | None) -> dict[str, Any]:
    if user is None:
        return {"see": [], "history": "none", "live": False}
    if user.is_admin:
        return dict(FULL)
    stored = fl.data.get("access", {}).get(user.id)
    if stored is None:
        return dict(NEW_LOGIN) if has_phone(fl, user) else dict(DISPLAY)
    return clean(stored)


def tracker_id(fl: FamilyLocator, mid: str) -> str:
    ent = er.async_get(fl.hass).async_get_entity_id("device_tracker", DOMAIN, f"{DOMAIN}_{mid}")
    return ent or f"device_tracker.{DOMAIN}_{mid}"


def member_keys(fl: FamilyLocator, mid: str) -> set[str]:
    """Every id the card might show this member under: their tracker and any person that uses it."""
    trk = tracker_id(fl, mid)
    keys = {trk}
    linked = fl.members.get(mid, {}).get("person")
    if linked:
        keys.add(linked)
    for st in fl.hass.states.async_all("person"):
        if trk in (st.attributes.get("device_trackers") or []):
            keys.add(st.entity_id)
    return keys


def is_own(fl: FamilyLocator, user: User | None, mid: str) -> bool:
    if user is None:
        return False
    for key in member_keys(fl, mid):
        if key.startswith("person."):
            st = fl.hass.states.get(key)
            if st and st.attributes.get("user_id") == user.id:
                return True
    return False


def can_see(fl: FamilyLocator, user: User | None, mid: str) -> bool:
    p = perms_for(fl, user)
    if p["see"] == "all" or is_own(fl, user, mid):
        return True
    return bool(member_keys(fl, mid) & set(p["see"]))


def can_history(fl: FamilyLocator, user: User | None, mid: str) -> bool:
    p = perms_for(fl, user)
    if is_own(fl, user, mid):
        return p["history"] != "none"
    return p["history"] == "all" and can_see(fl, user, mid)


def can_watch(fl: FamilyLocator, user: User | None, mid: str) -> bool:
    return perms_for(fl, user)["live"] and can_see(fl, user, mid)


async def async_phone_user(fl: FamilyLocator, member: dict[str, Any]) -> User | None:
    """Return the active, uniquely linked Home Assistant user for a member."""
    person = member.get("person")
    if not person:
        return None
    if sum(m.get("person") == person for m in fl.members.values()) != 1:
        return None
    state = fl.hass.states.get(person)
    user_id = state.attributes.get("user_id") if state else None
    if not user_id:
        return None
    if sum(
        st.attributes.get("user_id") == user_id
        for st in fl.hass.states.async_all("person")
    ) != 1:
        return None
    user = await fl.hass.auth.async_get_user(user_id)
    if not user or not user.is_active:
        return None
    return user


async def async_member_for_user(fl: FamilyLocator, user_id: str | None) -> tuple[str, User] | None:
    """Resolve a login only when it is uniquely linked to one active Family Locator member."""
    if not user_id:
        return None
    matches = []
    for mid, member in list(fl.members.items()):
        user = await async_phone_user(fl, member)
        if fl.members.get(mid) is member and user and user.id == user_id:
            matches.append((mid, user))
    return matches[0] if len(matches) == 1 else None


async def async_can_receive(fl: FamilyLocator, recipient: dict[str, Any], subject_mid: str) -> bool:
    """Whether a member's connected phone login may receive subject notifications."""
    user = await async_phone_user(fl, recipient)
    if user is None:
        return False
    return can_see(fl, user, subject_mid)


async def async_list_logins(fl: FamilyLocator) -> list[dict[str, Any]]:
    """Every login a person could use, with what it's allowed to do. For the admin's Permissions screen."""
    people: dict[str, list[str]] = {}
    for st in fl.hass.states.async_all("person"):
        uid = st.attributes.get("user_id")
        if uid:
            people.setdefault(uid, []).append(st.entity_id)
    stored = fl.data.get("access", {})
    out = []
    for user in await fl.hass.auth.async_get_users():
        if user.system_generated or not user.is_active:
            continue
        out.append({
            "id": user.id,
            "name": user.name or "",
            "admin": user.is_admin,
            "persons": sorted(people.get(user.id, [])),
            "phone": has_phone(fl, user),
            "perms": perms_for(fl, user),
            "custom": user.id in stored,
        })
    return sorted(out, key=lambda u: u["name"].lower())
