import pytest
from optidrive_e3 import CommunicationError, DriveRejected, SimulatedDrive


async def test_ramps():
    now = 0
    drive = SimulatedDrive(clock=lambda: now)
    await drive.set_frequency(25)
    now = 10
    assert not (await drive.read_status()).running
    await drive.start()
    now += 1
    assert (await drive.read_status()).frequency_hz == 10
    now += 2
    assert (await drive.read_status()).frequency_hz == 25
    await drive.set_frequency(15)
    now += 1
    assert (await drive.read_status()).frequency_hz == 15
    await drive.stop()
    now += 2
    assert not (await drive.read_status()).running


async def test_watchdog():
    now = 0
    drive = SimulatedDrive(clock=lambda: now)
    await drive.set_frequency(30)
    await drive.start()
    now = 4
    drive.set_connected(False)
    with pytest.raises(CommunicationError):
        await drive.read_status()
    now += 4
    drive.set_connected(True)
    status = await drive.read_status()
    assert status.tripped and status.frequency_hz == 25
    with pytest.raises(DriveRejected):
        await drive.start()
    now += 6
    await drive.reset_fault()
    assert not (await drive.read_status()).running
    drive.inject_fault(12)
    assert (await drive.read_status()).fault_code == 12


@pytest.mark.parametrize("hz", [-1, 0.01, 3276.8, float("nan"), True])
async def test_invalid(hz):
    with pytest.raises(ValueError):
        await SimulatedDrive().set_frequency(hz)
