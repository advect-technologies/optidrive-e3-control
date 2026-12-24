import asyncio
from collections import deque
from datetime import UTC, datetime
from uuid import uuid4


class Journal:
    def __init__(self, capacity, on_event=None):
        self._on_event = on_event
        self.entries = deque(maxlen=capacity)
        self.epoch = uuid4().hex
        self.sequence = 0
        self.revision = 0
        self.changed = asyncio.Event()
        self.add("system", "Controller initialized", "Server")

    def add(self, kind, message, source="Drive"):
        self.sequence += 1
        self.entries.append(
            {
                "id": f"{self.epoch}:{self.sequence}",
                "time": datetime.now(UTC).isoformat(),
                "kind": kind,
                "message": message,
                "source": source,
            }
        )
        if self._on_event:
            self._on_event(self.entries[-1])
        self.changed.set()
        self.changed = asyncio.Event()

    def since(self, cursor):
        if not cursor:
            return False, list(self.entries)
        if cursor == self.entries[-1]["id"]:
            return False, []
        for index, item in enumerate(reversed(self.entries)):
            if item["id"] == cursor:
                return False, list(self.entries)[len(self.entries) - index :]
        return True, list(self.entries)

    def observe(self, old, new):
        if new.serial_number and new.serial_number != old.serial_number:
            self.add("system", f"Drive serial · {new.serial_number}")
        if old.phase != new.phase or old.requested_hz != new.requested_hz:
            self.revision += 1
        if old.phase != new.phase:
            kind = (
                "fault" if new.phase in ("communication_error", "faulted") else "state"
            )
            self.add(
                kind,
                f"{old.phase} → {new.phase}" + (f" · {new.error}" if new.error else ""),
            )
        if new.requested_hz != old.requested_hz:

            def label(value):
                return "unset" if value is None else f"{value:.1f} Hz"

            self.add(
                "state",
                f"Setpoint {label(old.requested_hz)} → {label(new.requested_hz)}",
                "Controller",
            )
        if old.status and new.status:
            for key in ("ready", "running", "standby", "tripped", "fault_code"):
                before, after = getattr(old.status, key), getattr(new.status, key)
                if before != after:
                    self.add(
                        "fault" if key in ("tripped", "fault_code") else "state",
                        f"{key.replace('_', ' ').capitalize()} · {before} → {after}",
                    )
        elif new.status and new.status.tripped:
            self.add("fault", f"Trip code {new.status.fault_code}")
