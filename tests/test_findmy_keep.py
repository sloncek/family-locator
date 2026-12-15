"""Regression: even a client requesting password retention must not persist it."""
import json
from pathlib import Path

from tests.test_findmy import APPLE_PW, _setup, _sign_up, apple  # noqa: F401


async def test_requested_password_retention_is_ignored(hass, apple):  # noqa: F811
    fl = await _setup(hass)
    await fl.async_add_member("Alexa")
    _link, post, _page = await _sign_up(fl, "alexa")
    await post(step="signin", apple_id="alexa@icloud.com", password=APPLE_PW, keep=True)
    await post(step="code", code="123456")
    await post(step="pick", device="dev-iphone")
    assert fl.members["alexa"]["findmy"]["state"] == "ok"
    assert APPLE_PW not in json.dumps(fl.data, default=str)
    assert not list(Path(fl.findmy.base).rglob("keep.bin"))
    assert not (Path(fl.findmy.base) / ".key").exists()
