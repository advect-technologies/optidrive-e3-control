"""Map sampled drive readings to a compact daq-tools schema."""

from datetime import datetime

from daq_tools import DataPoint

from .config import Recording
from .state import Snapshot


class Samples:
    def __init__(self, config: Recording):
        self.config = config
        self.tags = {
            **config.tags,
            "id": config.id,
        }
        self.last = None

    def point(self, suffix, at, serial, **fields):
        return DataPoint(
            time=at.timestamp(),
            measurement=f"{self.config.prefix}_{suffix}",
            tags={**self.tags, "serial": serial},
            fields=fields,
        )

    def read(self, state: Snapshot, now: datetime, max_age: float):
        at = state.measured_at
        status = state.status
        serial = self.config.serial_override or state.serial_number
        if (
            state.stale
            or not serial
            or not at
            or not status
            or at == self.last
            or not 0 <= (now - at).total_seconds() <= max_age
        ):
            return []
        metrics = self.point(
            "metrics",
            at,
            serial,
            frequency_hz=float(status.frequency_hz),
            current_a=float(status.current_a),
            torque_pct=float(status.torque_percent),
        )
        points = [metrics]
        if self.config.status:
            points.append(
                self.point(
                    "status",
                    at,
                    serial,
                    running=status.running,
                    fault_code=status.fault_code,
                )
            )
        self.last = at
        return points

    def event(self, entry, serial):
        return self.point(
            "events",
            datetime.fromisoformat(entry["time"]),
            serial,
            kind=entry["kind"],
            message=entry["message"],
        )
