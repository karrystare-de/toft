"""Files that go through the console: read as they come, never ahead of the call that stores them,
and given in the parts a browser asks for."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from toft.console import transfers
from toft.console.levels import stopping
from toft.console.transfers import Coming, page_left, part_of
from toft.core.errors import HandlerError


def running(work):
    return asyncio.run(asyncio.wait_for(work, 20))


def test_a_file_is_read_in_order_and_ends():
    async def work():
        file = Coming(9)
        read = asyncio.create_task(asyncio.to_thread(lambda: [*iter(lambda: file.read(4), b"")]))
        for part in (b"abcde", b"f", b"ghi"):
            await file.give(part)
        file.end()
        return await read, file.read(1)

    read, after = running(work())
    assert b"".join(read) == b"abcdefghi" and max(map(len, read)) <= 4 and after == b""


def test_the_page_waits_while_the_call_is_behind(monkeypatch):
    monkeypatch.setattr(transfers, "AHEAD", 10)

    async def work():
        file = Coming(20)
        await file.give(b"x" * 9)
        waits = asyncio.create_task(file.give(b"y" * 5))
        await asyncio.sleep(0)
        assert not waits.done()
        assert await asyncio.to_thread(file.read, 3) == b"xxx"  # 11 are left
        done, _ = await asyncio.wait({waits}, timeout=0.05)
        assert not done
        assert await asyncio.to_thread(file.read, 3) == b"xxx"
        await waits

    running(work())


@pytest.mark.parametrize("why", [page_left, stopping])
def test_a_call_that_waits_for_the_file_fails_when_it_stops(why):
    async def work():
        file = Coming(5)
        await file.give(b"ab")
        read = asyncio.create_task(asyncio.to_thread(lambda: [file.read(9) for _ in range(2)]))
        await asyncio.sleep(0.05)
        file.stop(why())
        file.end()  # it can't end any more
        with pytest.raises(HandlerError) as failed:
            await read
        return failed.value.code

    assert running(work()) == why().code


def test_nobody_waits_for_a_call_that_ended(monkeypatch):
    monkeypatch.setattr(transfers, "AHEAD", 1)

    async def work():
        file = Coming(5)
        waits = asyncio.create_task(file.give(b"ab"))
        await asyncio.sleep(0)
        file.drop()
        await waits
        await file.give(b"cd")  # goes nowhere, and holds nothing up
        other = Coming(5)
        waits = asyncio.create_task(other.give(b"ab"))
        await asyncio.sleep(0)
        threading.Thread(target=other.stop, args=(stopping(),)).start()
        await waits

    began = time.monotonic()
    running(work())
    assert time.monotonic() - began < 5


@pytest.mark.parametrize(
    ("asked", "part"),
    [
        ("", None),
        ("bytes=0-", (0, 100)),
        ("bytes=10-19", (10, 20)),
        ("bytes=90-500", (90, 100)),
        ("bytes=-5", (95, 100)),
        ("bytes=-500", (0, 100)),
        ("bytes=-", None),
        ("bytes=5-4", None),
        ("bytes=0-1,5-6", None),
        ("lines=0-1", None),
        ("bytes=0-x", None),
    ],
)
def test_the_part_a_browser_asks_for(asked, part):
    assert part_of(asked, 100) == part


@pytest.mark.parametrize(
    ("asked", "size"),
    [("bytes=100-", 100), ("bytes=100-101", 100), ("bytes=-0", 100), ("bytes=0-", 0)],
)
def test_a_part_the_file_has_not_is_none(asked, size):
    with pytest.raises(ValueError):
        part_of(asked, size)
