"""Validate all location sources before storage or side effects."""
from __future__ import annotations

import math
import time
from typing import Any


def valid_point(msg: dict[str, Any], retention_days: int) -> bool:
    try:
        if isinstance(msg.get("tst"), bool) or not isinstance(msg.get("tst"), int):
            return False
        for key in ("lat", "lon", "tst"):
            if isinstance(msg.get(key), bool):
                return False
        lat, lon, tst = (float(msg[key]) for key in ("lat", "lon", "tst"))
        now = time.time()
        if not all(math.isfinite(v) for v in (lat, lon, tst)):
            return False
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            return False
        if not (now - retention_days * 86400 <= tst <= now + 300):
            return False
        for key in ("acc", "vel", "alt", "cog", "batt", "bs"):
            value = msg.get(key)
            if value is not None and (isinstance(value, bool) or not math.isfinite(float(value))):
                return False
        for key, low, high in (("acc", 0, 1_000_000), ("vel", 0, 2000), ("batt", 0, 100), ("cog", 0, 360), ("bs", 0, 3)):
            if msg.get(key) is not None and not low <= float(msg[key]) <= high:
                return False
        for key in ("conn", "t", "event"):
            if msg.get(key) is not None and (not isinstance(msg[key], str) or len(msg[key]) > 64):
                return False
    except (KeyError, TypeError, ValueError, OverflowError):
        return False
    return True
