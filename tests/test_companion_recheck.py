"""Companion rechecks must not send Android-only notifications to iOS."""
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock

import pytest

from custom_components.family_locator.const import MODE_SIGNIFICANT
from custom_components.family_locator.hub import FamilyLocator


@pytest.mark.parametrize(("os_name", "expected"), [
    ("Android", "command_update_sensors"),
    ("iOS", "request_location_update"),
    ("iPadOS", "request_location_update"),
    ("iPhone OS", "request_location_update"),
    (" android ", "command_update_sensors"),
    ("", None),
    ("unknown", None),
])
def test_command_uses_companion_registration(os_name, expected):
    fl = Mock()
    fl._companion_tracker.return_value = ("device_tracker.phone", SimpleNamespace(config_entry_id="mobile"))
    fl.hass.config_entries.async_get_entry.return_value = SimpleNamespace(
        domain="mobile_app", data={"os_name": os_name},
    )
    # OwnTracks can have a different platform or be unknown.
    assert FamilyLocator._companion_recheck_command(fl, {"platform": "android"}) == expected


def test_no_registration_means_no_command():
    fl = Mock()
    fl._companion_tracker.return_value = None
    assert FamilyLocator._companion_recheck_command(fl, {}) is None
    fl._companion_tracker.return_value = ("device_tracker.phone", SimpleNamespace(config_entry_id="mobile"))
    fl.hass.config_entries.async_get_entry.return_value = None
    assert FamilyLocator._companion_recheck_command(fl, {}) is None


@pytest.mark.parametrize("command", ["request_location_update", "command_update_sensors", None])
async def test_recheck_sends_selected_command_and_only_marks_sent_when_supported(command):
    fl = Mock()
    now = 10000
    fl.last = {"dad": {"tst": now - 3600}}
    fl._started = 0
    fl._rechecked = {}
    fl._unreachable = {}
    fl._is_moving.return_value = False
    fl._checked_at.return_value = now - 3600
    fl._companion.return_value = ("mobile_app_phone", None, None, None)
    fl._companion_recheck_command.return_value = command
    fl.hass.services.async_call = AsyncMock()
    pending = []
    fl.hass.async_create_task.side_effect = pending.append
    member = {"mode": MODE_SIGNIFICANT}

    FamilyLocator._maybe_recheck(fl, "dad", member, now)
    if command is None:
        assert not pending
        assert not fl._rechecked
    else:
        assert fl._rechecked == {"dad": now}
        assert len(pending) == 1
        await pending.pop()
        fl.hass.services.async_call.assert_awaited_once_with(
            "notify", "mobile_app_phone", {"message": command}, blocking=False,
        )
        FamilyLocator._maybe_recheck(fl, "dad", member, now + 30)
        assert not pending
