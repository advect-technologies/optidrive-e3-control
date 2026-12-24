import importlib.util
from pathlib import Path
from unittest.mock import patch

import pytest
from optidrive_e3 import DriveRejected, ModbusBus, OptidriveE3
from pymodbus.framer import FramerRTU
from pymodbus.pdu import DecodePDU

spec = importlib.util.spec_from_file_location("e3", Path(__file__).parents[1] / "e3.py")
e3 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e3)


def test_vectors():
    pico = e3.Emulator()
    assert e3.frame(bytes.fromhex("01030000000a")).hex() == "01030000000ac5cd"
    assert pico.respond(bytes.fromhex("0103000500040000")) is None
    assert pico.respond(e3.frame(bytes.fromhex("020300050004"))) is None
    for request, code in [
        ("0101", 1),
        ("010300090001", 2),
        ("0110000000010101", 3),
        ("01100000000204000101f5", 3),
    ]:
        assert pico.respond(e3.frame(bytes.fromhex(request)))[2] == code
    assert pico.control == [0] * 4


async def test_driver_over_rtu():
    pico = e3.Emulator(7)
    bus = ModbusBus("unused")
    drive = OptidriveE3(bus, 7)
    codec = FramerRTU(DecodePDU(False))

    async def exchange(no_response_expected, request, **kwargs):
        reply = pico.respond(codec.buildFrame(request))
        consumed, response = codec.handleFrame(reply, 7, 0)
        assert consumed == len(reply)
        return response

    with (
        patch.object(type(bus._client), "connected", new=True),
        patch.object(bus._client, "execute", new=exchange),
    ):
        assert (await drive.read_status()).ready
        assert await drive.read_serial_number() == "57874501001"
        await drive.write_parameter(1, 400)
        assert await drive.read_parameter(1) == 400
        with pytest.raises(DriveRejected):
            await drive.set_frequency(41)
        await drive.set_frequency(20)
        assert not (await drive.read_status()).running
        await drive.start()
        pico.tick(1000)
        assert (await drive.read_status()).frequency_hz == 10
        pico.tick(1000)
        assert (await drive.read_status()).frequency_hz == 20
        await drive.stop()
        pico.tick(2100)
        assert not (await drive.read_status()).running
        await drive.start()
        pico.silent = True
        assert pico.respond(e3.frame(bytes.fromhex("070300050004"))) is None
        pico.tick(4000)
        pico.silent = False
        status = await drive.read_status()
        assert status.tripped and status.fault_code == 255 and status.frequency_hz == 15
        pico.tick(4000)
        await drive.reset_fault()
        assert not (await drive.read_status()).running
        pico.trip(12)
        assert (await drive.read_status()).fault_code == 12
