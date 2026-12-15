"""0.7.9 (#68): unknown speed isn't 0 mph, speeding needs 10 s actually over, long history comes in pages."""

from __future__ import annotations

from custom_components.family_locator import driving

KMH = 1 / driving.KMH_TO_MPH


def pt(t, mph, lat=41.0):
    return {"tst": 1_800_000_000 + t, "lat": lat + t * 0.0001, "lon": -82.0, "acc": 5, "vel": mph * KMH if mph is not None else -1}


def kinds(pts, limit=80):
    return [e["kind"] for e in driving.detect_events(pts, limit)]


def test_unknown_speed_is_not_a_hard_brake():
    pts = [pt(0, 30), pt(2, None), pt(4, 30)]
    pts[1]["vel"] = -1
    assert "hard_brake" not in kinds(pts)
    assert driving.mph(pts[1]) is None


def test_two_short_bursts_are_not_sustained_speeding():
    pts = [pt(0, 85), pt(1, 85)] + [pt(t, 79) for t in range(3, 30, 3)] + [pt(30, 85), pt(31, 85)]
    assert "speeding" not in kinds(pts)


def test_real_sustained_speeding_still_counts():
    pts = [pt(t, 86) for t in range(0, 14, 2)]
    ev = driving.detect_events(pts, 80)
    assert [e["kind"] for e in ev] == ["speeding"] and ev[0]["seconds"] == 12


def test_speeding_with_a_short_dip_is_one_event():
    pts = [pt(t, 86) for t in range(0, 8, 2)] + [pt(9, 78)] + [pt(t, 86) for t in range(11, 21, 2)]
    ev = [e for e in driving.detect_events(pts, 80) if e["kind"] == "speeding"]
    assert len(ev) == 1 and ev[0]["seconds"] == 19


async def test_track_comes_in_pages(hass, hass_ws_client, hass_admin_user, monkeypatch):
    from custom_components.family_locator import websocket_api as wsa
    from tests.test_access import _call, _client, _person, _setup

    fl = await _setup(hass)
    _person(hass, "kid")
    for t in range(25):
        fl.db.add("kid", {"tst": 1_800_000_000 + t, "lat": 41.0, "lon": -82.0, "acc": 5, "received": 1_800_000_000 + t, "backfilled": 0})
    assert len(fl.db.track("kid", 0, 1_900_000_000, 100)) == 25, (list(fl.members), fl.db.track("kid", 0, 1_900_000_000, 100)[:2])
    monkeypatch.setattr(wsa, "TRACK_PAGE", 10)
    ws = await _client(hass, hass_ws_client, hass_admin_user)
    got, start, pages = [], 0, 0
    while True:
        r = (await _call(ws, type="family_locator/track", member="kid", start=start, end=1_900_000_000))["result"]
        got += [row[0] for row in r["points"]]
        pages += 1
        if not r["more"]:
            break
        start = r["next_start"]
    assert (pages, len(got)) == (3, 25) and got == sorted(set(got))
