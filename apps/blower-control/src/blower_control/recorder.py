"""Optional DAQ worker. All sink and filesystem work stays off the control loop."""

import asyncio
import logging
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Full, Queue
from uuid import uuid4

from daq_tools import DAQIngestor

from .telemetry import Samples

log = logging.getLogger(__name__)


def publish(directory, lines):
    """Rename only after close so the watcher never sees a partial JSONL file."""
    stem = datetime.now(UTC).strftime("%Y-%m-%d_%H%M%S_") + uuid4().hex
    temp = directory / (stem + ".part")
    try:
        temp.write_text("".join(line + "\n" for line in lines), encoding="utf-8")
        temp.replace(directory / (stem + ".jsonl"))
    finally:
        temp.unlink(missing_ok=True)


class Recorder:
    def __init__(self, config, state):
        self.config = config.recording
        self.state = state
        self.max_age = 2 / config.drive.poll_hz + config.control.timeout_s
        self._stop = threading.Event()
        self._events = Queue(maxsize=1000)
        self._pending = []
        self.dropped = 0
        self.last_batch = None
        self.phase = "starting" if self.config.enabled else "off"

    def health(self):
        serial = self.config.serial_override or self.state.latest.serial_number
        return {
            "phase": "waiting for serial"
            if not serial and self.phase in ("active", "waiting")
            else self.phase,
            "serial_override": self.config.serial_override,
            "sample_hz": self.config.sample_hz,
            "last_batch": self.last_batch,
            "dropped_events": self.dropped,
        }

    def event(self, entry):
        if self.config.enabled and self.config.events:
            serial = self.config.serial_override or self.state.latest.serial_number
            if not serial:
                return
            try:
                self._events.put_nowait((entry, serial))
            except Full:
                self.dropped += 1

    @asynccontextmanager
    async def running(self):
        if not self.config.enabled:
            yield
            return
        worker = asyncio.create_task(asyncio.to_thread(self._worker))
        try:
            yield
        finally:
            self._stop.set()
            await asyncio.shield(worker)

    def _worker(self):
        while not self._stop.is_set():
            try:
                # MQTT uses add_reader, including on Windows.
                asyncio.run(self._session(), loop_factory=asyncio.SelectorEventLoop)
            except Exception:
                self.phase = "error"
                log.exception("Recorder stopped, retrying in 5 seconds")
                self._stop.wait(5)

    def _ingestor(self):
        ingestor = DAQIngestor.from_config_file(self.config.daq_config)
        directory = Path(ingestor.watch_dir)
        directory.mkdir(parents=True, exist_ok=True)
        destinations = [ingestor.transient_dir, ingestor.long_term_dir]
        for sink in ingestor.config.sinks:
            if sink.type == "file":
                destinations.append(
                    Path(sink.config.get("output_path", "output/data")).resolve()
                )
        if any(path.is_relative_to(directory) for path in destinations):
            raise ValueError(
                "Keep DAQ storage and output outside the incoming directory"
            )
        if not ingestor.config.sinks:
            raise ValueError("Recording requires a DAQ sink")
        return ingestor

    async def _session(self):
        ingestor = self._ingestor()
        async with ingestor:
            if len(ingestor.sinks) != len(ingestor.config.sinks):
                raise ValueError("Could not initialize all DAQ sinks")
            self.phase = "waiting"
            self._flush(ingestor.watch_dir)
            await self._collect(ingestor.watch_dir)
        # Publish the final partial batch after the watcher stops so startup
        # scanning on the next run owns it without racing a sink shutdown.
        self._flush(ingestor.watch_dir)

    def _flush(self, directory):
        if self._pending:
            publish(directory, self._pending)
            self.last_batch = datetime.now(UTC).isoformat()
            self._pending.clear()

    async def _collect(self, directory):
        samples = Samples(self.config)
        clock = asyncio.get_running_loop().time
        due = clock()
        flush = due + self.config.batch_s
        lines = self._pending
        while True:
            now = clock()
            if now >= due:
                # The controller replaces whole immutable snapshots on publication.
                state = self.state.latest
                points = samples.read(state, datetime.now(UTC), self.max_age)
                lines.extend(p.to_json() for p in points)
                if points:
                    self.phase = "active"
                elif (
                    state.stale
                    or state.measured_at is None
                    or (datetime.now(UTC) - state.measured_at).total_seconds()
                    > self.max_age
                ):
                    self.phase = "waiting"
                due += 1 / self.config.sample_hz
                if due <= now:
                    due = now + 1 / self.config.sample_hz
            for _ in range(1000):
                try:
                    entry, serial = self._events.get_nowait()
                except Empty:
                    break
                lines.append(samples.event(entry, serial).to_json())
            if self._stop.is_set():
                return
            if now >= flush or len(lines) >= 1000:
                self._flush(directory)
                flush = now + self.config.batch_s
            await asyncio.sleep(min(0.1, max(0, min(due, flush) - clock())))
