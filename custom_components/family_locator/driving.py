"""Driving analysis: drives, speeding, hard braking and rapid acceleration.

Pure Python with no Home Assistant imports, so it can be unit-tested on its own. The same code scores
live points (for alerts) and stored history (for the weekly driving report), so a report and the
alerts that fired during that week always agree, and history recorded before this existed is scored
too.

Every number comes from the speed the phone reports with each point: OwnTracks `vel`, in km/h. On
iPhone that is CoreLocation's Doppler speed, which is far steadier than speed worked out from
position changes. Without speed, a point still counts towards a drive's distance but can't create an
event.

Drives use the same rule as the map card's trip list (detectTrips in the frontend). A stop is staying
within about 200 m for 8+ minutes, and a drive is the movement between stops. On top of that, a drive
has to reach driving speed, so walks aren't counted as drives.
"""

from __future__ import annotations

import math
from typing import Any, Iterable

KMH_TO_MPH = 0.621371
MPH_TO_MS = 0.44704
G = 9.81

STOP_RADIUS_MI = 0.12        # same as the card: about 200 m
STOP_MIN_S = 8 * 60          # ...for 8+ minutes
MIN_DRIVE_MI = 0.25
MIN_DRIVE_TOP_MPH = 15       # below this all the way it was a walk or a ride, not a drive

DEFAULT_SPEEDING_MPH = 80
SPEEDING_MIN_S = 10          # over the threshold at least this long
SPEEDING_JOIN_S = 30         # dips under the threshold shorter than this don't end an episode

BRAKE_G = 0.45               # about 10 mph shed per second; normal firm braking is 0.2-0.35 g
ACCEL_G = 0.40
CRASH_G = 0.9                # the crash check's territory (safety.py), counted there instead
PAIR_MIN_S, PAIR_MAX_S = 1, 6
MAX_ACC_M = 40               # ignore poor GPS fixes
BRAKE_FROM_MPH = 15
ACCEL_TO_MPH = 10
DEBOUNCE_S = 30

KINDS = ("speeding", "hard_brake", "rapid_accel")


def miles(a: dict[str, Any], b: dict[str, Any]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 7917.5 * math.asin(math.sqrt(min(1.0, h)))


def mph(p: dict[str, Any]) -> float | None:
    v = p.get("vel")
    if v is None:
        return None
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v < 0:
        return None  # OwnTracks sends -1 for "unknown": missing, not 0 mph (a false hard brake, #68)
    return v * KMH_TO_MPH


def _good(p: dict[str, Any]) -> bool:
    acc = p.get("acc")
    return acc is None or acc <= MAX_ACC_M


# ---------------------------------------------------------------- drives
def detect_drives(pts: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """Movement between stops. `pts` must be sorted by tst. A port of the card's detectTrips."""
    if len(pts) < 2:
        return []
    stops: list[dict[str, Any]] = []
    a = 0
    n = len(pts)
    for i in range(1, n + 1):
        p = pts[i] if i < n else None
        if p is not None and miles(pts[a], p) < STOP_RADIUS_MI:
            continue
        t0, last_in = pts[a]["tst"], pts[i - 1]["tst"]
        leave = last_in
        if p is not None:
            gap = p["tst"] - last_in
            travel = (miles(pts[i - 1], p) / 25) * 3600 + 60
            if gap > 5 * 60:
                leave = max(last_in, p["tst"] - travel)
        else:
            leave = now
        if leave - t0 >= STOP_MIN_S:
            stops.append({"a": a, "b": i - 1, "t0": t0, "t1": leave, "open": p is None})
        a = i

    drives: list[dict[str, Any]] = []

    def mk(i0: int, i1: int, t0: float, t1: float, live: bool) -> None:
        seg = pts[i0:i1 + 1]
        if len(seg) < 2:
            return
        dist = v_calc = 0.0
        for k in range(1, len(seg)):
            dd = miles(seg[k - 1], seg[k])
            dist += dd
            dt = (seg[k]["tst"] - seg[k - 1]["tst"]) / 3600
            if dt >= 0.5 / 60:
                v_calc = max(v_calc, dd / dt)
        v_rep = max((mph(s) or 0.0 for s in seg), default=0.0)
        top = v_rep or v_calc
        if dist < MIN_DRIVE_MI or top < MIN_DRIVE_TOP_MPH:
            return
        dur = max(60.0, t1 - t0)
        drives.append({
            "t0": int(t0), "t1": int(t1), "miles": round(dist, 2), "minutes": round(dur / 60, 1),
            "top_mph": round(top), "avg_mph": round(dist / (dur / 3600), 1), "live": live,
            "from": {"lat": seg[0]["lat"], "lon": seg[0]["lon"]},
            "to": {"lat": seg[-1]["lat"], "lon": seg[-1]["lon"]},
        })

    last = pts[-1]
    if not stops:
        mk(0, n - 1, pts[0]["tst"], last["tst"], now - last["tst"] < 15 * 60)
    else:
        if stops[0]["a"] > 0:
            mk(0, stops[0]["a"], pts[0]["tst"], stops[0]["t0"], False)
        for k in range(len(stops) - 1):
            mk(stops[k]["b"], stops[k + 1]["a"], stops[k]["t1"], stops[k + 1]["t0"], False)
        tail = stops[-1]
        if not tail["open"] and tail["b"] < n - 1:
            mk(tail["b"], n - 1, tail["t1"], last["tst"], True)
    return drives


# ---------------------------------------------------------------- events
def detect_events(pts: list[dict[str, Any]], speeding_mph: float = DEFAULT_SPEEDING_MPH) -> list[dict[str, Any]]:
    """Speeding episodes, hard braking and rapid acceleration. `pts` sorted by tst."""
    events: list[dict[str, Any]] = []

    # Speeding: points at or over the threshold, joined across short dips. Only time actually over the
    # threshold counts toward the 10-second minimum, so two short bursts with a dip between them aren't a
    # sustained stretch (#68); the event still runs from the first to the last fast point.
    ep: list[dict[str, Any]] = []
    over = 0.0

    def close() -> None:
        if len(ep) >= 2 and over >= SPEEDING_MIN_S:
            peak = max(ep, key=lambda q: mph(q) or 0)
            events.append({
                "kind": "speeding", "tst": int(ep[0]["tst"]), "end": int(ep[-1]["tst"]),
                "seconds": int(ep[-1]["tst"] - ep[0]["tst"]),
                "mph": round(mph(ep[0]) or 0), "peak_mph": round(mph(peak) or 0),
                "lat": peak["lat"], "lon": peak["lon"],
            })

    prev_fast = False
    for p in pts:
        v = mph(p)
        if v is None or not _good(p):
            continue  # unknown speed or a poor fix: neither over nor under
        if v < speeding_mph:
            prev_fast = False
            continue
        if ep and p["tst"] - ep[-1]["tst"] > SPEEDING_JOIN_S:
            close()
            ep, over = [], 0.0
        if ep and prev_fast:
            over += p["tst"] - ep[-1]["tst"]
        ep.append(p)
        prev_fast = True
    close()

    # Hard braking and rapid acceleration: speed change between two close, accurate points.
    last_at: dict[str, float] = {}
    for prev, p in zip(pts, pts[1:]):
        dt = p["tst"] - prev["tst"]
        v0, v1 = mph(prev), mph(p)
        if v0 is None or v1 is None or not (PAIR_MIN_S <= dt <= PAIR_MAX_S):
            continue
        if not (_good(prev) and _good(p)):
            continue
        g = (v1 - v0) * MPH_TO_MS / dt / G
        kind = None
        if g <= -BRAKE_G and v0 >= BRAKE_FROM_MPH and not (-g >= CRASH_G and v1 <= 5):
            kind = "hard_brake"
        elif g >= ACCEL_G and v1 >= ACCEL_TO_MPH:
            kind = "rapid_accel"
        if kind is None or p["tst"] - last_at.get(kind, -1e12) < DEBOUNCE_S:
            continue
        last_at[kind] = p["tst"]
        events.append({
            "kind": kind, "tst": int(prev["tst"]), "end": int(p["tst"]), "seconds": int(dt),
            "mph": round(v0), "peak_mph": round(max(v0, v1)), "to_mph": round(v1),
            "g": round(abs(g), 2), "lat": p["lat"], "lon": p["lon"],
        })

    events.sort(key=lambda e: e["tst"])
    return events


# ---------------------------------------------------------------- report
def summarize(drives: Iterable[dict[str, Any]], events: Iterable[dict[str, Any]]) -> dict[str, Any]:
    drives = list(drives)
    counts = {k: 0 for k in KINDS}
    for e in events:
        counts[e["kind"]] += 1
    return {
        "drives": len(drives),
        "miles": round(sum(d["miles"] for d in drives), 1),
        "minutes": round(sum(d["minutes"] for d in drives)),
        "top_mph": max((d["top_mph"] for d in drives), default=0),
        **counts,
    }


def analyze(pts: list[dict[str, Any]], now: float, speeding_mph: float = DEFAULT_SPEEDING_MPH) -> dict[str, Any]:
    """Drives with the events that happened during each. Events outside any drive are dropped, so a
    GPS glitch on a walk or at the kitchen table can't count against anyone."""
    drives = detect_drives(pts, now)
    events = detect_events(pts, speeding_mph)
    kept: list[dict[str, Any]] = []
    for d in drives:
        # Overlap, not containment: a drive's start is when the phone left the stop's ~200 m circle,
        # so a hard launch or the first seconds of speeding can begin just before it.
        mine = [e for e in events if e["end"] >= d["t0"] - 30 and e["tst"] <= d["t1"] + 5]
        d["events"] = {k: sum(1 for e in mine if e["kind"] == k) for k in KINDS}
        kept.extend(mine)
    return {"drives": drives, "events": kept}


def week_report(pts: list[dict[str, Any]], weeks: list[tuple[int, int]], now: float,
                speeding_mph: float = DEFAULT_SPEEDING_MPH) -> list[dict[str, Any]]:
    """One entry per (start, end) week, newest last. A drive belongs to the week it started in."""
    res = analyze(pts, now, speeding_mph)
    out = []
    for start, end in weeks:
        ds = [d for d in res["drives"] if start <= d["t0"] < end]
        es = [e for e in res["events"] if start <= e["tst"] < end]
        out.append({"start": start, "end": end, "totals": summarize(ds, es), "drives": ds, "events": es})
    return out
