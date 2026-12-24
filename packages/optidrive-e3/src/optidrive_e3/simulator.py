import time

from .drive import CommunicationError, DriveRejected, Status, frequency_word


class SimulatedDrive:
    """Lazy, monotonic-time blower model. No background tasks or hardware."""

    def __init__(self, *, clock=time.monotonic, serial_number="57874501001"):
        if (
            not isinstance(serial_number, str)
            or len(serial_number) != 11
            or not serial_number.isascii()
            or not serial_number.isdigit()
            or not int(serial_number)
        ):
            raise ValueError("Expected an 11-digit nonzero serial number")
        self.serial_number = serial_number
        self._clock = clock
        self._last = clock()
        self._target = 0.0
        self._hz = 0.0
        self._run = False
        self._fault = 0
        self._lost = None

    def _advance(self):
        now = self._clock()
        if self._lost is not None and now - self._lost >= 3 and not self._fault:
            self._move(self._lost + 3)
            self._fault = 255
            self._run = False
        self._move(now)

    def _move(self, now):
        delta = (now - self._last) * (5 if self._fault else 10)
        self._last = now
        goal = self._target if self._run else 0
        self._hz += max(-delta, min(delta, goal - self._hz))

    def _check(self):
        self._advance()
        if self._lost is not None:
            raise CommunicationError("Simulated link failure")

    def set_connected(self, connected: bool):
        self._advance()
        if connected:
            self._lost = None
        elif self._lost is None:
            self._lost = self._last

    def inject_fault(self, code: int):
        if type(code) is not int or not 1 <= code <= 255:
            raise ValueError("Expected fault code 1..255")
        self._advance()
        self._fault = code
        self._run = False

    async def read_serial_number(self) -> str:
        self._check()
        return self.serial_number

    async def read_status(self) -> Status:
        self._check()
        load = (self._hz / 50) ** 2
        return Status(
            not self._fault,
            self._run or (self._hz > 0 and not self._fault),
            bool(self._fault),
            False,
            self._fault,
            self._hz,
            10 * load,
            100 * load,
        )

    async def set_frequency(self, hz: float):
        self._check()
        self._target = frequency_word(hz) / 10

    async def start(self):
        self._check()
        if self._fault:
            raise DriveRejected("Simulated trip")
        self._run = True

    async def stop(self):
        self._check()
        self._run = False

    async def reset_fault(self):
        self._check()
        self._fault = 0
        self._run = False
