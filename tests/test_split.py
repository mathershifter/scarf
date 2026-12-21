import asyncio
from dataclasses import dataclass

import pytest

from scarf.split import QueueClosed, SplitQueue


@dataclass(frozen=True)
class Progress:
    copied: int


@dataclass(frozen=True)
class Failure:
    message: str


def test_ranked_eviction_drops_highest_rank_and_preserves_fifo():
    queue: SplitQueue[str] = SplitQueue(maxsize=3)
    assert queue.put_nowait("protected", rank=0)
    assert queue.put_nowait("high-rank", rank=5)
    assert queue.put_nowait("low-rank", rank=2)

    assert queue.put_nowait("replacement", rank=2)

    assert [queue.get_nowait() for _ in range(3)] == [
        "protected",
        "low-rank",
        "replacement",
    ]


def test_new_item_is_rejected_when_its_rank_exceeds_all_queued_ranks():
    queue: SplitQueue[str] = SplitQueue(maxsize=2)
    queue.put_nowait("rank-one", rank=1)
    queue.put_nowait("rank-two", rank=2)

    assert not queue.put_nowait("rank-three", rank=3)
    assert queue.qsize() == 2
    assert [queue.get_nowait(), queue.get_nowait()] == ["rank-one", "rank-two"]


def test_same_rank_overflow_evicts_oldest_queued_item_of_that_rank():
    queue: SplitQueue[str] = SplitQueue(maxsize=2)
    queue.put_nowait("oldest", rank=4)
    queue.put_nowait("next", rank=4)

    assert queue.put_nowait("new", rank=4)
    assert [queue.get_nowait(), queue.get_nowait()] == ["next", "new"]


def test_rank_zero_items_are_protected_from_eviction():
    queue: SplitQueue[str] = SplitQueue(maxsize=2)
    queue.put_nowait("protected-first", rank=0)
    queue.put_nowait("droppable", rank=3)

    assert queue.put_nowait("protected-second", rank=0)
    assert queue.put_nowait("protected-third", rank=0)
    assert queue.qsize() == 3
    assert not queue.put_nowait("droppable", rank=1)
    assert [queue.get_nowait() for _ in range(3)] == [
        "protected-first",
        "protected-second",
        "protected-third",
    ]


@pytest.mark.asyncio
async def test_queue_is_generic_for_progress_and_failure_payloads():
    queue: SplitQueue[Progress | Failure] = SplitQueue(maxsize=2)
    progress = Progress(copied=12)
    failure = Failure(message="remote read failed")

    assert queue.put_nowait(progress, rank=0)
    assert queue.put_nowait(failure, rank=1)

    assert await queue.get() is progress
    assert await queue.get() is failure


@pytest.mark.asyncio
async def test_get_waits_until_an_item_is_put():
    queue: SplitQueue[str] = SplitQueue()
    waiter = asyncio.create_task(queue.get())
    await asyncio.sleep(0)
    assert not waiter.done()

    queue.put_nowait("ready")

    assert await asyncio.wait_for(waiter, timeout=1) == "ready"


@pytest.mark.asyncio
async def test_put_uses_same_immediate_soft_cap_policy_as_put_nowait():
    queue: SplitQueue[str] = SplitQueue(maxsize=1)
    queue.put_nowait("first", rank=0)

    assert await asyncio.wait_for(queue.put("second", rank=0), timeout=1)
    assert not await queue.put("droppable", rank=1)
    assert queue.qsize() == 2
    assert [await queue.get(), await queue.get()] == ["first", "second"]


@pytest.mark.asyncio
async def test_close_wakes_waiting_reader_with_queue_closed():
    queue: SplitQueue[str] = SplitQueue()
    waiter = asyncio.create_task(queue.get())
    await asyncio.sleep(0)
    assert not waiter.done()

    queue.close()

    with pytest.raises(QueueClosed):
        await asyncio.wait_for(waiter, timeout=1)


@pytest.mark.asyncio
async def test_closed_queue_drains_items_before_raising_closed():
    queue: SplitQueue[str] = SplitQueue()
    queue.put_nowait("first")
    queue.put_nowait("second")
    queue.close()

    assert await queue.get() == "first"
    assert await queue.get() == "second"
    with pytest.raises(QueueClosed):
        await queue.get()
    with pytest.raises(QueueClosed):
        queue.get_nowait()


@pytest.mark.asyncio
async def test_closed_queue_rejects_new_items():
    queue: SplitQueue[str] = SplitQueue()
    queue.close()

    with pytest.raises(QueueClosed):
        queue.put_nowait("late")
    with pytest.raises(QueueClosed):
        await queue.put("late")


@pytest.mark.parametrize("rank", [-1, 1.5, True])
def test_put_rejects_invalid_rank(rank):
    queue: SplitQueue[str] = SplitQueue()

    with pytest.raises(ValueError, match="rank must be a non-negative integer"):
        queue.put_nowait("invalid", rank=rank)


def test_unbounded_queue_reports_size_and_never_full():
    queue: SplitQueue[int] = SplitQueue()

    assert queue.maxsize == 0
    assert queue.empty()
    assert not queue.full()
    queue.put_nowait(1)
    assert queue.qsize() == 1
    assert not queue.empty()
    assert not queue.full()


def test_get_nowait_raises_when_open_queue_is_empty():
    queue: SplitQueue[str] = SplitQueue()

    with pytest.raises(asyncio.QueueEmpty):
        queue.get_nowait()
