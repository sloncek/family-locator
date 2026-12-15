"""Parking after a drive: a live phone that goes quiet at low speed goes back to battery-saver."""

from __future__ import annotations

import time

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.family_locator.const import (
    DOMAIN,
    MODE_MOVE,
    MODE_SIGNIFICANT,
    STATUS_NO_SIGNAL,
    STOP_MINUTES,
)


async def _setup(hass: HomeAssistant):
    assert await async_setup_component(hass, "http", {})
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fl = hass.data[DOMAIN]
    await hass.async_add_executor_job(fl.db.delete_member, "sam")
    await fl.async_add_member("Sam")
    return fl


def _driving_then_quiet(fl, quiet_s: float, kmh: float) -> float:
    """Sam is in live mode; the last report was `quiet_s` ago at `kmh`."""
    now = time.time()
    fl.members["sam"]["mode"] = MODE_MOVE
    fl._pending.pop("sam", None)
    fl.last["sam"] = {"tst": int(now - quiet_s), "lat": 41.4, "lon": -82.2, "vel": kmh}
    return now


async def test_parked_phone_goes_back_to_battery_saver(hass):
    fl = await _setup(hass)
    now = _driving_then_quiet(fl, STOP_MINUTES * 60 + 30, kmh=3)
    fl._maybe_end_drive("sam", fl.members["sam"], now)
    assert fl.members["sam"]["mode"] == MODE_SIGNIFICANT
    assert fl.status("sam")["status"] != STATUS_NO_SIGNAL


async def test_no_signal_flash_while_waiting_to_switch(hass):
    """Between 2 minutes and the switch, a slow live phone isn't reported as lost."""
    fl = await _setup(hass)
    now = _driving_then_quiet(fl, 3 * 60, kmh=0)
    fl._maybe_end_drive("sam", fl.members["sam"], now)
    assert fl.members["sam"]["mode"] == MODE_MOVE  # not quiet long enough yet
    assert fl.status("sam")["status"] != STATUS_NO_SIGNAL


async def test_quiet_at_speed_is_still_no_signal(hass):
    """Last heard on the highway, then nothing: that's a real loss of signal."""
    fl = await _setup(hass)
    now = _driving_then_quiet(fl, STOP_MINUTES * 60 + 30, kmh=100)
    fl._maybe_end_drive("sam", fl.members["sam"], now)
    assert fl.members["sam"]["mode"] == MODE_MOVE
    assert fl.status("sam")["status"] == STATUS_NO_SIGNAL


async def test_someone_watching_live_keeps_it_live(hass):
    fl = await _setup(hass)
    now = _driving_then_quiet(fl, STOP_MINUTES * 60 + 30, kmh=0)
    fl.watch_until["sam"] = now + 600
    fl._maybe_end_drive("sam", fl.members["sam"], now)
    assert fl.members["sam"]["mode"] == MODE_MOVE
