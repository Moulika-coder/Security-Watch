"""In-process fan-out of incident events to connected browsers (single-site, single process)."""

import asyncio
from typing import Any

_QUEUE_SIZE = 100


class EventHub:
    def __init__(self) -> None:
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = set()

    def subscribe(self) -> asyncio.Queue:
        """Register the calling coroutine's loop. Must be called from a running event loop."""
        entry = (asyncio.get_running_loop(), asyncio.Queue(maxsize=_QUEUE_SIZE))
        self._subscribers.add(entry)
        return entry[1]

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        self._subscribers = {s for s in self._subscribers if s[1] is not queue}

    def publish(self, event: dict[str, Any]) -> None:
        """Safe to call from any thread, including FastAPI's sync-endpoint worker threads."""
        for loop, queue in list(self._subscribers):
            loop.call_soon_threadsafe(self._offer, queue, event)

    @staticmethod
    def _offer(queue: asyncio.Queue, event: dict[str, Any]) -> None:
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass  # a stalled client must never block alerts; it can refetch the list


hub = EventHub()


def incident_event(kind: str, incident_json: dict[str, Any]) -> dict[str, Any]:
    return {"type": kind, "incident": incident_json}
