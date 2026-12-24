import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from optidrive_e3.drive import CommunicationError, DriveRejected, ModbusBus, OptidriveE3


@pytest.fixture
def rig():
    with patch("optidrive_e3.drive.AsyncModbusSerialClient", autospec=True) as ctor:
        client = ctor.return_value
        client.connected = True
        reply = MagicMock(registers=[65, 65526, 75, 63488])
        reply.isError.return_value = False
        for method in ("read_holding_registers", "write_registers", "write_register"):
            setattr(client, method, AsyncMock(return_value=reply))
        bus = ModbusBus("COM3")
        return OptidriveE3(bus, 7), client, reply


async def test_decode(rig):
    drive, c, r = rig
    status = await drive.read_status()
    c.read_holding_registers.assert_awaited_once_with(5, count=4, device_id=7)
    assert status.ready and status.running
    assert (status.frequency_hz, status.current_a, status.torque_percent) == (
        -1,
        7.5,
        -50,
    )
    r.registers = [0x1202, 0, 0, 0]
    status = await drive.read_status()
    assert status.tripped and status.fault_code == 18


async def test_commands(rig):
    drive, c, _ = rig
    await drive.set_frequency(12.3)
    c.write_registers.assert_awaited_once_with(1, device_id=7, values=[123])
    await drive.start()
    await drive.stop()
    await drive.reset_fault()
    assert [
        (x.args[0], x.kwargs["values"][0])
        for x in c.write_registers.await_args_list[1:]
    ] == [(0, 1), (0, 0), (0, 4), (0, 0)]


async def test_shared_bus(rig):
    drive, c, r = rig
    r.registers = [123]
    events = []

    async def record(reg, device_id, **kwargs):
        events.append((reg, device_id))
        await asyncio.sleep(0)
        return r

    c.write_register.side_effect = c.read_holding_registers.side_effect = record
    async with asyncio.TaskGroup() as group:
        result = group.create_task(drive.read_parameter(12))
        group.create_task(OptidriveE3(drive.bus, 8).write_parameter(36, 100))
    assert result.result() == 123
    assert events == [(43, 7), (44, 7), (43, 8), (44, 8)]


async def test_errors(rig):
    drive, c, r = rig
    with pytest.raises(ValueError):
        OptidriveE3(drive.bus, 0)
    r.registers = []
    with pytest.raises(CommunicationError):
        await drive.read_status()
    r.isError.return_value = True
    with pytest.raises(DriveRejected):
        await drive.start()
    c.read_holding_registers.side_effect = TimeoutError
    with pytest.raises(CommunicationError):
        await drive.read_status()


async def test_real_client_disconnected():
    bus = ModbusBus("unused")
    with pytest.raises(CommunicationError):
        await OptidriveE3(bus).start()


async def test_pymodbus_requests():
    bus = ModbusBus("unused")
    drive = OptidriveE3(bus, 3)
    reply = MagicMock(registers=[0, 0, 0, 0])
    reply.isError.return_value = False
    with (
        patch.object(type(bus._client), "connected", new=True),
        patch.object(
            bus._client, "execute", new=AsyncMock(return_value=reply)
        ) as execute,
    ):
        await drive.set_frequency(24.5)
        await drive.read_status()
        await drive.write_parameter(12, 3)
    requests = [x.args[1] for x in execute.await_args_list]
    assert [(r.function_code, r.address, r.dev_id) for r in requests] == [
        (16, 1, 3),
        (3, 5, 3),
        (6, 43, 3),
        (6, 44, 3),
    ]
    assert requests[0].registers == [245]


async def test_serial(rig):
    drive, client, reply = rig
    reply.registers = [1, 1, 8745, 57]
    assert await drive.read_serial_number() == "57874501001"
    client.read_holding_registers.assert_awaited_once_with(24, count=4, device_id=7)
    reply.registers = [7, 2, 34, 1]
    assert await drive.read_serial_number() == "01003402007"
    for invalid in (
        [0] * 4,
        [1000, 0, 1, 2],
        [1, 100, 3, 4],
        [1, 2, 10000, 4],
        [1, 2, 3, 100],
    ):
        reply.registers = invalid
        with pytest.raises(CommunicationError):
            await drive.read_serial_number()
