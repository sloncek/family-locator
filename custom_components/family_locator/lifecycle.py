"""Lifecycle helpers for cancelling and serialising integration work."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable
from typing import Any, TypeVar

T = TypeVar("T")

_member_locks: defaultdict[object, dict[str, asyncio.Lock]] = defaultdict(dict)


def member_lock(owner: object, mid: str) -> asyncio.Lock:
    """Return the re-entrant owner/member lock for this Home Assistant loop."""
    return _member_locks[owner].setdefault(mid, asyncio.Lock())


async def async_finish(awaitable: Awaitable[T]) -> T:
    """Finish a transaction even if the HTTP task that started it is cancelled."""
    task = asyncio.ensure_future(awaitable)
    cancelled = False
    while True:
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
            if task.done():
                break
    if cancelled:
        raise asyncio.CancelledError
    return task.result()


async def async_executor(hass: Any, func, *args: Any, **kwargs: Any) -> Any:
    """Run an executor job and wait for it to finish after caller cancellation."""
    return await async_finish(hass.async_add_executor_job(func, *args, **kwargs))
