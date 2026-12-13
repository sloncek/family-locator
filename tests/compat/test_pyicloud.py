"""Offline compatibility checks against installed pyicloud releases."""

import importlib.util
from pathlib import Path

import pyicloud
import pytest
import requests
from pyicloud.services.findmyiphone import AppleDevice, FindMyiPhoneServiceManager


spec = importlib.util.spec_from_file_location(
    "family_locator_findmy_compat",
    Path(__file__).resolve().parents[2] / "custom_components" / "family_locator" / "findmy.py",
)
findmy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(findmy)


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("This compatibility test must not make network requests")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


def test_real_client_authentication_and_two_factor_adapter(tmp_path, monkeypatch):
    calls = []

    def authenticate(api):
        calls.append("authenticate")

    monkeypatch.setattr(pyicloud.PyiCloudService, "authenticate", authenticate)
    monkeypatch.setattr(pyicloud.PyiCloudService, "requires_2fa", property(lambda _api: True))
    monkeypatch.setattr(pyicloud.PyiCloudService, "validate_2fa_code", lambda _api, code: code == "123456")
    monkeypatch.setattr(pyicloud.PyiCloudService, "is_trusted_session", property(lambda _api: False))
    monkeypatch.setattr(pyicloud.PyiCloudService, "trust_session", lambda _api: calls.append("trust"))

    api, needs_code = findmy.sign_in("example@example.invalid", "not-a-real-password", str(tmp_path))
    assert needs_code and isinstance(api, pyicloud.PyiCloudService)
    assert findmy.check_code(api, " 123456 ")
    assert calls == ["authenticate", "trust"]
    assert getattr(api, "_password_raw", None) is None


def test_real_manager_reads_cached_devices_without_extra_locates(tmp_path, monkeypatch):
    calls = []
    data = {
        "id": "test-device", "name": "Test iPhone", "deviceClass": "iPhone",
        "deviceDisplayName": "iPhone", "features": {"LOC": True},
        "batteryLevel": 0.75, "batteryStatus": "Charging",
        "location": {"latitude": 46.0, "longitude": 14.0, "timeStamp": 1700000000000,
                     "horizontalAccuracy": 10, "isOld": False},
    }

    def refresh(manager, locate=True):
        calls.append(locate)
        manager._devices[data["id"]] = AppleDevice(data, {}, manager, "", "", "", "", "")

    monkeypatch.setattr(FindMyiPhoneServiceManager, "_refresh_client_with_reauth", refresh)
    monkeypatch.setattr(pyicloud.PyiCloudService, "authenticate", lambda _api: None)
    monkeypatch.setattr(pyicloud.PyiCloudService, "get_webservice_url", lambda _api, _name: "https://example.invalid")
    api = findmy._service("example@example.invalid", None, str(tmp_path))
    devices = findmy.devices(api)
    assert devices == [{"id": "test-device", "name": "Test iPhone", "model": "iPhone", "kind": "iPhone"}]
    calls.clear()
    point = findmy.locate(api, "test-device", fresh=False)
    assert calls == [False]
    assert (point["lat"], point["lon"], point["batt"], point["bs"]) == (46.0, 14.0, 75, 2)
    calls.clear()
    assert findmy.locate(api, "test-device", fresh=True) == point
    assert calls == [True]
