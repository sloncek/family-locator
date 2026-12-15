"""Multi-person alert message templates (#46).

With several people on one alert, the message names whoever triggered it via
a Home Assistant template. A manual test run passes a trigger dict without
entity_id/to_state, and the old template (trigger.to_state...) failed to
render with "'dict object' has no attribute 'to_state'", so nothing was sent.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

JS = (
    Path(__file__).parent.parent
    / "custom_components"
    / "family_locator"
    / "frontend"
    / "family-locator.js"
).read_text(encoding="utf-8")


def _trig_who_template() -> str:
    """Rebuild the trigWho template from the JS source, with a fixed fallback."""
    match = re.search(r'const trigWho = "(\{\{.*?) or " \+ JSON\.stringify\(fallbackWho\) \+ " \}\}";', JS)
    assert match, "trigWho template not found in family-locator.js"
    return match.group(1) + ' or "Sam or Jo" }}'


def _render(template: str, trigger: dict) -> str:
    env = SandboxedEnvironment(undefined=StrictUndefined)
    names = {"person.sam": "Sam Smith", "person.jo": "Jo Jones"}
    return env.from_string(template).render(
        trigger=trigger,
        state_attr=lambda entity_id, attr: names.get(entity_id) if attr == "friendly_name" else None,
    )


def test_multi_person_alert_renders_on_a_manual_test_run() -> None:
    # Home Assistant's manual run trigger dict has no entity_id/to_state/event.
    assert _render(_trig_who_template(), {"platform": None}) == "Sam or Jo"


def test_multi_person_alert_names_whoever_triggered_it() -> None:
    trigger = {"entity_id": "person.jo", "to_state": SimpleNamespace(name="Jo Jones"), "event": "enter"}
    assert _render(_trig_who_template(), trigger) == "Jo"
    # No friendly_name: fall back to the state name, still the first name only.
    trigger = {"entity_id": "person.unknown", "to_state": SimpleNamespace(name="Alex Ray"), "event": "leave"}
    assert _render(_trig_who_template(), trigger) == "Alex"


def test_alert_templates_do_not_dereference_missing_trigger_keys() -> None:
    assert "trigger.to_state" not in JS
    assert "{% if trigger.event" not in JS
    assert "{% if trigger.get('event')" in JS


def test_speeding_alert_reads_event_data_defensively() -> None:
    # Speeding alerts read the event's data; a manual test run has no event either.
    assert "trigger.event.data" not in JS
    env = SandboxedEnvironment(undefined=StrictUndefined)
    evd = "(trigger.get('event').data if trigger.get('event') else {})"
    tpl = "{{ ((" + evd + ".get('name') or '').split(' ')[0]) or \"Sam or Jo\" }} {{ " + evd + ".get('peak_mph') or '?' }} mph"
    assert env.from_string(tpl).render(trigger={"platform": None}) == "Sam or Jo ? mph"
    ev = SimpleNamespace(data={"name": "Leo Carter", "peak_mph": 74})
    assert env.from_string(tpl).render(trigger={"event": ev}) == "Leo 74 mph"
    assert evd in JS
