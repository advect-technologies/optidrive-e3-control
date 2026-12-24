import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from optidrive_e3 import Status


class Phase(StrEnum):
    CONNECTING = "connecting"
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    FAULTED = "faulted"
    ERROR = "communication_error"
    CLOSED = "closed"


@dataclass(frozen=True, slots=True)
class Snapshot:
    phase: Phase = Phase.CONNECTING
    status: Status | None = None
    measured_at: datetime | None = None
    requested_hz: float | None = None
    error: str | None = None

    @property
    def stale(self):
        return self.phase in (Phase.CONNECTING, Phase.ERROR, Phase.CLOSED)


class State:
    """Each subscriber holds only the latest immutable snapshot."""

    def __init__(self, on_change=None):
        self._on_change = on_change
        self.latest = Snapshot()
        self._listeners = set()

    @contextmanager
    def subscribe(self):
        queue = asyncio.Queue(maxsize=1)
        self._listeners.add(queue)
        try:
            queue.put_nowait(self.latest)
            yield queue
        finally:
            self._listeners.remove(queue)

    def publish(self, snapshot: Snapshot):
        if self._on_change:
            self._on_change(self.latest, snapshot)
        self.latest = snapshot
        for queue in self._listeners:
            if queue.full():
                queue.get_nowait()
                queue.task_done()
            queue.put_nowait(snapshot)
