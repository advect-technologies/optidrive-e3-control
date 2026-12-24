import asyncio
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime

from optidrive_e3 import DriveRejected, ModbusBus, OptidriveE3, SimulatedDrive

from .config import Config
from .events import Journal
from .recorder import Recorder
from .state import Phase, Snapshot, State


class CommandError(Exception):
    """Operator request cannot be completed."""


@dataclass
class _Request:
    action: str
    hz: float | None
    result: asyncio.Future
    observed: Snapshot

    def fail(self, message):
        if not self.result.done():
            self.result.set_exception(CommandError(message))


class BlowerController:
    def __init__(self, config: Config, *, drive=None):
        self.config = config
        self.state = State(lambda old, new: self.events.observe(old, new))
        self.recorder = Recorder(config, self.state)
        self.events = Journal(config.web.history, self.recorder.event)
        self._drive = drive
        if drive is None and config.drive.mode == "simulation":
            self._drive = SimulatedDrive(serial_number=config.drive.simulated_serial)
        self._pending = deque()
        self._wake = asyncio.Event()
        self._active = None
        self._started = False

    @asynccontextmanager
    async def _connection(self):
        if self._drive is not None:
            yield self._drive
        else:
            async with ModbusBus(**asdict(self.config.serial)) as bus:
                yield OptidriveE3(bus, self.config.drive.address)

    def _discard(self, message):
        while self._pending:
            self._pending.popleft().fail(message)

    async def _submit(self, action, hz=None):
        if self.state.latest.stale:
            raise CommandError("Drive offline")
        req = _Request(
            action, hz, asyncio.get_running_loop().create_future(), self.state.latest
        )
        if action == "stop":
            self._discard("Superseded by Stop")
            self._pending.appendleft(req)
        else:
            if (
                len(self._pending) >= 16
                or any(r.action == "stop" for r in self._pending)
                or (self._active and self._active.action == "stop")
            ):
                raise CommandError("Controller busy")
            self._pending.append(req)
        self._wake.set()
        return await req.result

    async def start(self):
        return await self._submit("start")

    async def stop(self):
        return await self._submit("stop")

    async def reset_fault(self):
        return await self._submit("reset")

    async def set_frequency(self, hz: float):
        limits = self.config.control
        if (
            type(hz) not in (float, int)
            or limits.max_hz is None
            or not limits.min_hz <= hz <= limits.max_hz
            or round(hz, 1) != hz
        ):
            raise CommandError("Expected tenths of Hz within configured limits")
        return await self._submit("frequency", hz)

    async def _observe(self, drive):
        serial = self.state.latest.serial_number
        loop = asyncio.get_running_loop()
        if not serial and not self._pending and loop.time() >= self._identity_retry:
            try:
                async with asyncio.timeout(self.config.control.timeout_s):
                    serial = await drive.read_serial_number()
            except (OSError, DriveRejected):
                if not self._identity_retry:
                    self.events.add(
                        "warning", "Drive serial unavailable · retrying", "Controller"
                    )
                self._identity_retry = loop.time() + 30
            if self._pending and self._pending[0].action == "stop":
                return
        async with asyncio.timeout(self.config.control.timeout_s):
            status = await drive.read_status()
        old = self.state.latest
        target = old.requested_hz
        if status.tripped:
            phase = Phase.FAULTED
            target = None
        elif status.running:
            phase = Phase.STOPPING if old.phase == Phase.STOPPING else Phase.RUNNING
        else:
            phase = Phase.STARTING if old.phase == Phase.STARTING else Phase.STOPPED
        self.state.publish(
            Snapshot(phase, status, datetime.now(UTC), target, serial_number=serial)
        )

    async def _execute(self, drive, req):
        snap = self.state.latest
        if req.action != "stop" and (
            snap.phase != req.observed.phase
            or (
                req.action == "start" and snap.requested_hz != req.observed.requested_hz
            )
        ):
            raise CommandError("Drive state changed, review and resubmit")
        if req.action == "stop":
            await drive.stop()
            self.state.publish(replace(snap, phase=Phase.STOPPING))
        elif req.action == "reset":
            if snap.phase != Phase.FAULTED:
                raise CommandError("No active fault")
            await drive.reset_fault()
        elif req.action == "frequency":
            if snap.phase == Phase.RUNNING:
                await drive.set_frequency(req.hz)
            elif snap.phase != Phase.STOPPED:
                raise CommandError("Cannot change frequency in this state")
            self.state.publish(replace(snap, requested_hz=req.hz))
        elif req.action == "start":
            if (
                snap.phase != Phase.STOPPED
                or not snap.status.ready
                or snap.requested_hz is None
            ):
                raise CommandError(
                    "Start requires ready, stopped and a staged frequency"
                )
            await drive.set_frequency(snap.requested_hz)
            if req.result.cancelled() or any(r.action == "stop" for r in self._pending):
                raise CommandError("Start interrupted")
            await drive.start()
            self.state.publish(replace(snap, phase=Phase.STARTING))

    async def _session(self, drive):
        self._identity_retry = 0
        await self._observe(drive)
        while True:
            if not self._pending:
                self._wake.clear()
                try:
                    async with asyncio.timeout(1 / self.config.drive.poll_hz):
                        await self._wake.wait()
                except TimeoutError:
                    await self._observe(drive)
                    continue
            if not self._pending:
                continue
            if self._pending[0].action != "stop":
                await self._observe(drive)
            req = self._active = self._pending.popleft()
            try:
                if req.result.cancelled() and req.action != "stop":
                    continue
                try:
                    async with asyncio.timeout(self.config.control.timeout_s):
                        await self._execute(drive, req)
                except (CommandError, DriveRejected) as exc:
                    req.fail(str(exc))
                else:
                    if self._pending and self._pending[0].action == "stop":
                        req.fail("Stop pending, result unconfirmed")
                        continue
                    await self._observe(drive)
                    if not req.result.done():
                        req.result.set_result(self.state.latest)
            finally:
                req.fail("Command interrupted, outcome unknown")
                self._active = None

    def _offline(self, phase, error):
        self._discard("Connection closed")
        self.state.publish(
            replace(
                self.state.latest,
                phase=phase,
                error=error,
                requested_hz=None,
                serial_number=None,
            )
        )

    async def run(self):
        if self._started:
            raise RuntimeError("Controller already started")
        self._started = True
        try:
            while True:
                try:
                    async with self._connection() as drive:
                        await self._session(drive)
                except (OSError, DriveRejected) as exc:
                    self._offline(Phase.ERROR, str(exc) or type(exc).__name__)
                    await asyncio.sleep(self.config.control.reconnect_s)
        finally:
            self._offline(Phase.CLOSED, None)

    @asynccontextmanager
    async def running(self):
        async with self.recorder.running(), asyncio.TaskGroup() as group:
            worker = group.create_task(self.run(), name="blower-controller")
            try:
                yield self
            finally:
                worker.cancel()
