"""A FIFO queue which uses rank only to decide what to drop when full."""

import asyncio
from collections import deque


class QueueClosed(RuntimeError):
    """Raised when putting to or getting from a closed queue."""


class SplitQueue[T]:
    """A generic FIFO queue with ranked overflow handling.

    Rank ``0`` items are protected from eviction. Positive ranks are droppable;
    when the queue is full, the highest-ranked queued item is evicted first.
    If a new item has a higher rank than all queued items, the new item is
    rejected and ``put_nowait()`` returns ``False``. Equal ranks evict the
    oldest queued item. Retrieval remains FIFO among items which are retained.

    ``maxsize`` is a soft limit: protected items can make the queue grow past
    it when no droppable item is available. A non-positive ``maxsize`` makes
    the queue unbounded. Queue operations must run on the same event loop.
    """

    def __init__(self, maxsize: int = 0) -> None:
        self._maxsize = maxsize
        self._items: deque[tuple[T, int]] = deque()
        self._items_ready = asyncio.Event()
        self._closed = False

    @property
    def maxsize(self) -> int:
        return self._maxsize

    def qsize(self) -> int:
        return len(self._items)

    def empty(self) -> bool:
        return not self._items

    def full(self) -> bool:
        """Return whether the soft size limit has been reached."""
        return self._maxsize > 0 and self.qsize() >= self._maxsize

    def put_nowait(self, item: T, *, rank: int = 0) -> bool:
        """Insert *item*, returning false if the new item is discarded.

        A protected item is retained even if that makes the queue exceed its
        soft size limit. A droppable item is rejected if it ranks higher than
        every queued item.
        """
        self._check_open()
        if not isinstance(rank, int) or isinstance(rank, bool) or rank < 0:
            raise ValueError("rank must be a non-negative integer")

        if not self.full():
            self._items.append((item, rank))
            self._items_ready.set()
            return True

        victim_index: int | None = None
        highest_rank = 0
        for index, (_, queued_rank) in enumerate(self._items):
            if queued_rank > highest_rank:
                highest_rank = queued_rank
                victim_index = index

        if victim_index is None:
            if rank > 0:
                return False

        elif rank > highest_rank:
            return False

        if victim_index is not None:
            del self._items[victim_index]
        self._items.append((item, rank))
        self._items_ready.set()
        return True

    async def put(self, item: T, *, rank: int = 0) -> bool:
        """Insert an item using the same overflow policy as ``put_nowait``."""
        return self.put_nowait(item, rank=rank)

    def get_nowait(self) -> T:
        """Remove and return the oldest retained item."""
        if not self._items:
            if self._closed:
                raise QueueClosed("queue is closed")
            raise asyncio.QueueEmpty

        item, _ = self._items.popleft()
        if not self._items:
            self._items_ready.clear()
        return item

    async def get(self) -> T:
        """Wait for and return the oldest retained item."""
        while True:
            self._items_ready.clear()
            if self._items:
                return self.get_nowait()
            if self._closed:
                raise QueueClosed("queue is closed")
            await self._items_ready.wait()

    def close(self) -> None:
        """Wake blocked readers and writers and reject future puts."""
        self._closed = True
        self._items_ready.set()

    def _check_open(self) -> None:
        if self._closed:
            raise QueueClosed("queue is closed")
