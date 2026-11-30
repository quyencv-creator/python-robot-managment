"""Snapshot hub: one poller of Fleet State fans out to every WebSocket client (≤ 5 Hz, never per-message)."""

import asyncio
import contextlib
from typing import Any

import httpx

from fleet.observability.logging import get_logger

log = get_logger("api.hub")


class SnapshotHub:
    def __init__(self, fleet_state_url: str, interval_s: float = 0.2) -> None:
        self.url, self.interval_s = fleet_state_url.rstrip("/"), interval_s
        self.latest: dict[str, Any] = {"ts": 0, "counts": {}, "robots": []}
        self.version = 0
        self._changed = asyncio.Condition()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._poll())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _poll(self) -> None:
        async with httpx.AsyncClient(timeout=2) as c:
            while True:
                try:
                    r = await c.get(f"{self.url}/snapshot")
                    r.raise_for_status()
                    await self.publish(r.json())
                except httpx.HTTPError as e:
                    log.warning("snapshot_poll_failed", error=str(e))
                await asyncio.sleep(self.interval_s)

    async def publish(self, snap: dict[str, Any]) -> None:
        async with self._changed:
            self.latest, self.version = snap, self.version + 1
            self._changed.notify_all()

    async def wait_newer(self, version: int) -> tuple[int, dict[str, Any]]:
        async with self._changed:
            await self._changed.wait_for(lambda: self.version > version)
            return self.version, self.latest
