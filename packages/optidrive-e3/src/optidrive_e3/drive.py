import asyncio
from dataclasses import dataclass
from typing import Protocol

from pymodbus.client import AsyncModbusSerialClient
from pymodbus.exceptions import ModbusException


class CommunicationError(OSError):
    """Transport failure or invalid response."""


class DriveRejected(Exception):
    """Modbus exception response."""


@dataclass(frozen=True, slots=True)
class Status:
    ready: bool
    running: bool
    tripped: bool
    standby: bool
    fault_code: int
    frequency_hz: float
    current_a: float
    torque_percent: float


class Drive(Protocol):
    async def read_serial_number(self) -> str: ...
    async def read_status(self) -> Status: ...
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    async def set_frequency(self, hz: float) -> None: ...
    async def reset_fault(self) -> None: ...


def frequency_word(hz):
    if type(hz) not in (float, int) or not 0 <= hz <= 3276.7 or round(hz, 1) != hz:
        raise ValueError(
            "Expected nonnegative frequency in tenths of Hz within signed 16-bit range"
        )
    return round(hz * 10)


def signed(word):
    return word - 65536 if word >= 32768 else word


class ModbusBus:
    def __init__(
        self, port: str, *, baudrate=115200, timeout=0.25, parity="N", stopbits=1
    ):
        self._client = AsyncModbusSerialClient(
            port,
            baudrate=baudrate,
            timeout=timeout,
            parity=parity,
            stopbits=stopbits,
            retries=0,
            reconnect_delay=0,
        )
        self.lock = asyncio.Lock()

    async def __aenter__(self):
        try:
            if not await self._client.connect():
                raise CommunicationError("Could not connect")
        except ModbusException as exc:
            self._client.close()
            raise CommunicationError("Could not connect") from exc
        except BaseException:
            self._client.close()
            raise
        return self

    async def __aexit__(self, *exc):
        self._client.close()

    async def _request(self, method, node, register, **kwargs):
        if not self._client.connected:
            raise CommunicationError("Bus disconnected")
        try:
            response = await getattr(self._client, method)(
                register - 1, device_id=node, **kwargs
            )
        except (OSError, ModbusException) as exc:
            raise CommunicationError(f"Node {node}, register {register}") from exc
        if response.isError():
            raise DriveRejected(f"Node {node}, register {register}: {response}")
        if "count" in kwargs and len(response.registers) != kwargs["count"]:
            raise CommunicationError("Unexpected register count")
        return response.registers


class OptidriveE3:
    def __init__(self, bus: ModbusBus, address: int = 1):
        if type(address) is not int or not 1 <= address <= 247:
            raise ValueError("Expected unicast address 1..247")
        self.bus = bus
        self.address = address

    async def read_serial_number(self) -> str:
        """Read P0-30 in one FC03 transaction (Fieldbus Guide §11.4.3)."""
        async with self.bus.lock:
            words = await self.bus._request(
                "read_holding_registers", self.address, 25, count=4
            )
        parts = []
        for value, width in zip(reversed(words), (2, 4, 2, 3), strict=True):
            if not 0 <= value < 10**width:
                raise CommunicationError("Invalid serial register value")
            parts.append(f"{value:0{width}d}")
        if not any(words):
            raise CommunicationError("Unprogrammed drive serial number")
        return "".join(parts)

    async def read_status(self) -> Status:
        async with self.bus.lock:
            word, hz, amps, torque = await self.bus._request(
                "read_holding_registers", self.address, 6, count=4
            )
        return Status(
            bool(word & 64),
            bool(word & 1),
            bool(word & 2),
            bool(word & 4),
            word >> 8,
            signed(hz) / 10,
            amps / 10,
            signed(torque) * 100 / 4096,
        )

    async def _control(self, register, value):
        async with self.bus.lock:
            await self.bus._request(
                "write_registers", self.address, register, values=[value]
            )

    async def start(self):
        await self._control(1, 1)

    async def stop(self):
        await self._control(1, 0)

    async def set_frequency(self, hz: float):
        await self._control(2, frequency_word(hz))

    async def reset_fault(self):
        async with self.bus.lock:
            for word in (4, 0):
                await self.bus._request(
                    "write_registers", self.address, 1, values=[word]
                )

    async def _parameter(self, index, value=None):
        if type(index) is not int or not 1 <= index <= 65535:
            raise ValueError("Invalid parameter index")
        async with self.bus.lock:
            await self.bus._request("write_register", self.address, 44, value=index)
            if value is None:
                words = await self.bus._request(
                    "read_holding_registers", self.address, 45, count=1
                )
                return words[0]
            await self.bus._request("write_register", self.address, 45, value=value)

    async def read_parameter(self, index: int) -> int:
        return await self._parameter(index)

    async def write_parameter(self, index: int, value: int) -> None:
        if type(value) is not int or not 0 <= value <= 65535:
            raise ValueError("Expected unsigned raw word")
        await self._parameter(index, value)
