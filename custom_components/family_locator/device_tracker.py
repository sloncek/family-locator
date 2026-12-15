"""One location entity per family member."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_MEMBER_ADDED, SIGNAL_MEMBER_UPDATED
from .hub import KMH_TO_MPH, FamilyLocator, member_device_info


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    fl: FamilyLocator = entry.runtime_data
    async_add_entities(MemberTracker(fl, mid) for mid in fl.members)

    @callback
    def _added(mid: str) -> None:
        async_add_entities([MemberTracker(fl, mid)])

    entry.async_on_unload(async_dispatcher_connect(hass, SIGNAL_MEMBER_ADDED, _added))


class MemberTracker(TrackerEntity):
    _attr_has_entity_name = True
    _attr_name = None  # the entity is named after the member's device: just their name
    _attr_should_poll = False

    def __init__(self, fl: FamilyLocator, mid: str) -> None:
        self._fl = fl
        self._mid = mid
        self._attr_unique_id = f"{DOMAIN}_{mid}"
        self.entity_id = f"device_tracker.{DOMAIN}_{mid}"
        self._attr_device_info = member_device_info(fl.members[mid])

    @property
    def available(self) -> bool:
        return self._mid in self._fl.members

    @property
    def _p(self) -> dict[str, Any] | None:
        return self._fl.last.get(self._mid)

    @property
    def source_type(self) -> SourceType:
        return SourceType.GPS

    @property
    def latitude(self) -> float | None:
        return self._p["lat"] if self._p else None

    @property
    def longitude(self) -> float | None:
        return self._p["lon"] if self._p else None

    @property
    def location_accuracy(self) -> float:
        return float(self._p["acc"]) if self._p and self._p.get("acc") is not None else 0

    @property
    def icon(self) -> str:
        return "mdi:human-child" if self._fl.members.get(self._mid, {}).get("kid") else "mdi:account"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        if self._mid not in self._fl.members:
            return {}
        info = self._fl.member_info(self._mid)
        p = self._p or {}
        attrs = {
            "member_id": self._mid,
            "status": info["status"],
            "mode": info["mode"],
            "watching": info["watching"],
            "platform": info.get("platform"),
            "connected": info["connected"],
            "motion": info.get("motion"),  # drive, drive_stopped, walk or stop (movement.py)
        }
        if p:
            attrs["last_seen"] = datetime.fromtimestamp(p["tst"], timezone.utc).isoformat()
            if info.get("checked"):
                attrs["last_checked"] = datetime.fromtimestamp(info["checked"], timezone.utc).isoformat()
            if p.get("vel") is not None:
                attrs["speed_mph"] = round(max(0.0, p["vel"]) * KMH_TO_MPH, 1)
                attrs["speed"] = round(max(0.0, p["vel"]) / 3.6, 2)  # m/s, like the mobile app
            if p.get("cog") is not None:
                attrs["heading"] = p["cog"]
            if p.get("alt") is not None:
                attrs["altitude"] = p["alt"]
            attrs["charging"] = self._fl.battery(self._mid)[1]
        dh = self._fl.drive.get(self._mid)
        if dh:
            attrs["drive_home_miles"] = dh["miles"]
            attrs["drive_home_minutes"] = dh["minutes"]
        return attrs

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, SIGNAL_MEMBER_UPDATED.format(self._mid), self._update)
        )

    @callback
    def _update(self) -> None:
        if self._mid not in self._fl.members:
            self.hass.async_create_task(self.async_remove(force_remove=True))
            return
        self.async_write_ha_state()
