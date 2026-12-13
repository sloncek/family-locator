from homeassistant.core import Event

from custom_components.family_locator.safety import ACTION_ACK, ACTION_OK
from tests.test_crash_options import _setup


async def test_empty_and_wrong_phase_crash_actions_are_ignored(hass):
    fl = await _setup(hass)
    member = await fl.async_add_member("Dad")
    case = {"stage": "watch", "action_token": "valid"}
    fl.safety.cases[member["id"]] = case

    fl.safety._on_action(Event("mobile_app_notification_action", {"action": ACTION_OK + "dad:"}))
    fl.safety._on_action(Event("mobile_app_notification_action", {"action": ACTION_ACK + "dad:valid"}))
    assert case["stage"] == "watch"
