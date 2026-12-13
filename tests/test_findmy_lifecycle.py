import asyncio

import pytest

from custom_components.family_locator import lifecycle


@pytest.mark.asyncio
async def test_async_finish_waits_for_cancelled_caller():
    release = asyncio.Event()
    finished = asyncio.Event()

    async def work():
        await release.wait()
        finished.set()
        return "done"

    task = asyncio.create_task(lifecycle.async_finish(work()))
    await asyncio.sleep(0)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()
