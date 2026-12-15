"""Locating an iPhone through Apple's Find My, signed in by its owner.

Each person signs in to their own Apple account on their setup page. The password passes through
Home Assistant for sign-in; the integration does not intentionally persist or log it. The Home
Assistant process cannot guarantee secure memory erasure. Family Locator keeps the session Apple
hands back (in .storage/family_locator_findmy/<person>), which is account-scoped even though the
integration requests locations for the chosen iPhone. When Apple ends that session, the person
signs in again themselves.

This uses pyicloud, the same library as Home Assistant's own Apple iCloud integration, and follows
the same sign-in steps. Everything here blocks, so call it from the executor.
"""

from __future__ import annotations

import inspect
import logging
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)


class SignInNeeded(Exception):
    """Apple wants the person to sign in again (the session expired or was revoked)."""


class SessionStale(Exception):
    """Apple's short-lived web session ran out. Renew it from the saved token (no password, no code)."""


class SignInFailed(Exception):
    """The sign-in didn't work. The message is safe to show the person."""


def _lib():
    try:
        import pyicloud  # noqa: PLC0415
        from pyicloud import exceptions as exc  # noqa: PLC0415
    except ImportError as err:  # pragma: no cover - Home Assistant installs it from the manifest
        raise SignInFailed("Find My support isn't installed on this Home Assistant yet. Restart it and try again.") from err
    return pyicloud.PyiCloudService, exc


def _service(apple_id: str, password: str | None, folder: str):
    """A PyiCloudService that hasn't signed in yet, with no background threads.

    Older pyicloud versions don't take every option, so only the ones it knows are passed.
    """
    service_cls, _exc = _lib()
    want = {"with_family": False, "authenticate": False, "refresh_interval": None, "accept_terms": False}
    params = inspect.signature(service_cls.__init__).parameters
    kwargs = {k: v for k, v in want.items() if k in params}
    return service_cls(apple_id, password, folder, **kwargs)


def folder_for(base: str, mid: str) -> str:
    path = Path(base) / mid
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return str(path)


def forget(base: str, mid: str) -> None:
    """Delete the saved Apple session for this person."""
    path = Path(base) / mid
    if path.exists():
        shutil.rmtree(path)


def sign_in(apple_id: str, password: str, folder: str) -> tuple[Any, bool]:
    """Sign in with an Apple account and password. Returns (session, needs a code)."""
    _cls, exc = _lib()
    api = _service(apple_id, password, folder)
    if hasattr(api, "session") and hasattr(api.session, "clear_persistence"):
        api.session.clear_persistence()  # always a fresh sign-in on the setup page
    try:
        api.authenticate()
    except exc.PyiCloud2FARequiredException:
        return api, True
    except exc.PyiCloudFailedLoginException as err:
        if isinstance(err, getattr(exc, "PyiCloudAccountLockedException", ())):
            raise SignInFailed("Apple has locked this account for now. Unlock it on your iPhone, then try again.") from err
        raise SignInFailed("That Apple Account email or password didn't work.") from err
    except exc.PyiCloudAPIResponseException as err:
        if getattr(err, "code", None) in (409, 450):  # a 2FA challenge carried as a status code
            return api, True
        raise SignInFailed("Apple didn't answer properly. Try again in a minute.") from err
    except exc.PyiCloudException as err:
        raise SignInFailed("Couldn't sign in to Apple. Try again in a minute.") from err
    finally:
        _drop_password(api)
    return api, bool(getattr(api, "requires_2fa", False))


def send_code(api: Any) -> bool:
    """Ask Apple to send a 6-digit code to the person's devices (or phone number)."""
    if not hasattr(api, "request_2fa_code"):
        return True  # older pyicloud: Apple pushes the code to trusted devices by itself
    try:
        return api.request_2fa_code() is not False
    except Exception:  # noqa: BLE001 - any failure means "couldn't send"
        _LOGGER.debug("Couldn't request an Apple code", exc_info=True)
        return False


def check_code(api: Any, code: str) -> bool:
    """Check the 6-digit code. On success Apple trusts this session from now on."""
    _cls, exc = _lib()
    try:
        ok = bool(api.validate_2fa_code(code.strip()))
    except exc.PyiCloudException:
        return False
    if ok and not getattr(api, "is_trusted_session", True) and hasattr(api, "trust_session"):
        api.trust_session()
    return ok


def resume(apple_id: str, folder: str) -> Any:
    """Pick up the saved session, without a password. Raises SignInNeeded only if Apple really ended it.

    Apple's sign-in has two parts: a short-lived web session (cookies that run out within about a day)
    and a long-lived session token from "keep me signed in" plus the trust token from the 6-digit code,
    which last for weeks. pyicloud's authenticate() only reuses the web session; once that runs out it
    wants the password, which we never keep. So before asking the person to sign in again, renew the
    web session from the long-lived token, as icloud.com itself does. Only if Apple refuses that too
    (they signed out, changed their password, removed the trusted browser, or the trust ran out) is a new
    sign-in needed.
    """
    _cls, exc = _lib()
    api = _service(apple_id, None, folder)
    try:
        api.authenticate()
        stale = bool(getattr(api, "requires_2fa", False) or getattr(api, "requires_2sa", False))
    except (exc.PyiCloud2FARequiredException, exc.PyiCloudFailedLoginException):
        stale = True
    except exc.PyiCloudAPIResponseException as err:
        if getattr(err, "code", None) not in (401, 403, 409, 421, 450):
            raise  # Apple hiccup (5xx, timeout): try again later, keep the session
        stale = True
    if stale:
        _renew(api, exc)
    return api


def _renew(api: Any, exc: Any) -> None:
    """Renew the web session from the saved long-lived token. Raises SignInNeeded if Apple says no."""
    renew = getattr(api, "_authenticate_with_token", None)
    data = getattr(getattr(api, "session", None), "data", None) or {}
    if renew is None or not data.get("session_token"):
        raise SignInNeeded
    try:
        renew()
    except (exc.PyiCloud2FARequiredException, exc.PyiCloudFailedLoginException) as err:
        raise SignInNeeded from err
    except exc.PyiCloudAPIResponseException as err:
        if getattr(err, "code", None) in (401, 403, 409, 421, 450):
            raise SignInNeeded from err
        raise
    if hasattr(api, "_requires_mfa"):
        try:
            api._requires_mfa = False  # noqa: SLF001 - the renewed session is trusted
        except (AttributeError, TypeError):
            pass
    _LOGGER.debug("Renewed an Apple web session from the saved token")


def devices(api: Any) -> list[dict[str, Any]]:
    """The devices on this Apple account that Find My can locate."""
    out = []
    for dev in _iter_devices(api):
        d = _data(dev)
        if not (d.get("features") or {}).get("LOC", True):
            continue
        out.append({
            "id": d.get("id"),
            "name": d.get("name") or d.get("deviceDisplayName") or "iPhone",
            "model": d.get("deviceDisplayName") or "",
            "kind": d.get("deviceClass") or "",
        })
    # iPhones first: that's the one that goes everywhere with them.
    out.sort(key=lambda x: (x["kind"] != "iPhone", x["name"].lower()))
    return [d for d in out if d["id"]]


def locate(api: Any, device_id: str, fresh: bool) -> dict[str, Any] | None:
    """Where the device is. fresh=True asks the iPhone for a new GPS fix (costs a little battery)."""
    _cls, exc = _lib()
    try:
        mgr = _device_manager(api)
        if hasattr(mgr, "refresh"):
            mgr.refresh(locate=fresh)
        elif hasattr(mgr, "refresh_client"):  # older pyicloud
            mgr.refresh_client()
    except (exc.PyiCloud2FARequiredException, exc.PyiCloudFailedLoginException, getattr(exc, "PyiCloudAuthRequiredException", exc.PyiCloudFailedLoginException)) as err:
        raise SessionStale from err
    except exc.PyiCloudAPIResponseException as err:
        if getattr(err, "code", None) in (401, 403, 421, 450):
            raise SessionStale from err  # the web session ran out: renew it, don't ask them to sign in
        raise
    for dev in _iter_devices(api, mgr):
        d = _data(dev)
        if d.get("id") != device_id:
            continue
        loc = d.get("location") or None
        if not loc or loc.get("latitude") is None:
            return None
        batt = d.get("batteryLevel")
        return {
            "tst": int((loc.get("timeStamp") or 0) / 1000),
            "lat": loc["latitude"],
            "lon": loc["longitude"],
            "acc": loc.get("horizontalAccuracy"),
            "alt": loc.get("altitude"),
            "batt": round(batt * 100) if isinstance(batt, (int, float)) and 0 <= batt <= 1 else None,
            "bs": 2 if d.get("batteryStatus") == "Charging" else None,
            "old": bool(loc.get("isOld")),
        }
    return None


def _device_manager(api: Any):
    # pyicloud 2.7's devices property refreshes an existing manager while checking its truthiness.
    mgr = getattr(api, "_devices", None)
    return mgr if mgr is not None else api.devices


def _iter_devices(api: Any, mgr: Any = None):
    if mgr is None:
        mgr = _device_manager(api)
    devices = getattr(mgr, "devices", None)
    if isinstance(devices, Mapping):
        return list(devices.values())
    try:
        return list(mgr)
    except TypeError:
        return list(getattr(mgr, "devices", {}).values())


def _data(dev: Any) -> dict[str, Any]:
    content = getattr(dev, "_content", None)
    if isinstance(content, dict):
        return content
    d = getattr(dev, "data", None)
    if isinstance(d, dict):
        return d
    return {}


def _drop_password(api: Any) -> None:
    """Keep the password in memory no longer than the sign-in itself needs it."""
    for attr in ("_password_raw", "password", "_password"):
        if hasattr(api, attr):
            try:
                setattr(api, attr, None)
            except (AttributeError, TypeError):
                pass
