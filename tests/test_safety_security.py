from homeassistant.core import Event

from custom_components.family_locator import access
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


async def test_ambiguous_recipient_login_cannot_receive_crash_ack(hass):
    fl = await _setup(hass)
    subject = await fl.async_add_member("Subject")
    recipient = await fl.async_add_member("Recipient")
    user = await hass.auth.async_create_user("Recipient")
    hass.states.async_set("person.recipient", "home", {"user_id": user.id})
    hass.states.async_set("person.second_login_link", "home", {"user_id": user.id})
    fl.members[recipient["id"]]["person"] = "person.recipient"
    fl.data["access"][user.id] = {
        "see": ["device_tracker.family_locator_subject"],
        "history": "own",
        "live": False,
    }

    assert await access.async_phone_user(fl, fl.members[recipient["id"]]) is None
