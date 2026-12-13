# Crash check

<p align="center"><img src="../images/crash.jpg" width="45%" alt="Crash check"></p>

## How it decides

While someone is driving, their phone sends a GPS fix every few seconds. Family Locator looks for the pattern of a crash, not just a hard stop:

1. The car was going **25 mph or faster**.
2. Within **about 6 seconds** it's down to **5 mph or less**, which means a slowdown of at least **0.9 g**. Normal hard braking is usually 0.3–0.6 g.
3. The GPS reading was good (within 40 m).
4. **A minute later the phone is still stopped and within 100 m.** This reduces alerts for people who brake hard and drive on.

Only then does it ask.

The checks are intended to reduce false alarms from:
- **Traffic jams:** they slow down gradually.
- **Hard braking:** too gentle, and the car keeps moving afterward.
- **Dropping the phone:** GPS speed doesn't change when a phone falls.
- **GPS jumps:** readings with poor reported accuracy are ignored, but errors can still trigger a false alarm.

## What happens

| Time | What happens |
|---|---|
| 0 s | The phone sounds an **alarm** (even on silent) and a voice asks **"Are you OK?"**. Big buttons appear: **I'm OK** / **Need help**. |
| 30 s | A reminder alarm sounds. |
| 60 s | No answer: eligible adults whose active Home Assistant login may see the person are alerted; a generic notice appears in Home Assistant. |
| Any time | **I'm OK** cancels everything. **Need help** triggers the alert right away. |

When the check escalates (or **Need help** is pressed), it fires the global Home Assistant event
`family_locator_crash`, not when the initial question is asked. The event contains only a `test`
flag, not the person's identity or location. Automations listening for it can add actions such as
flashing lights; other Home Assistant event listeners can also observe it.

### Requirements
- The **Home Assistant app** signed in on the driver's phone (for the alarm) and on the adults' phones (for the alert).
- **iPhone:** allow **Critical Alerts** for the Home Assistant app, or the alarm follows the silent switch.
- **Android:** the alarm plays on the alarm volume, so it sounds even when the ringer is off.

## Testing it safely

**Developer tools → Actions** → choose **Family Locator: Test crash alert** and pick the person under **Member**, or in YAML:

```yaml
action: family_locator.test_crash_alert
data:
  member: device_tracker.family_locator_sam   # their Family Locator tracker (their member id, sam, also works)
```

The test runs the whole sequence but only on **that one phone**. Nobody else is alerted, and every message starts with "TEST".

## Turning it off

Crash check is on by default. To turn it off for everyone: **Settings → Devices & services → Family Locator →
Configure** and untick **Crash check**. Family Locator then never asks "Are you OK?" or alerts anyone after a
sudden stop. The test action above still works, so you can try it before turning it back on.

## Limits

This is a helpful extra, **not an emergency service**. It needs the phone to have GPS, battery and signal, and it can't detect every kind of accident, such as a slow-speed one. In an emergency, call emergency services directly.
