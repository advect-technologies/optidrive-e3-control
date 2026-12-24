import asyncio
from unittest.mock import AsyncMock

import pytest
from blower_control.config import Config, Control, Drive, Web
from blower_control.controller import BlowerController, CommandError
from blower_control.state import Phase
from optidrive_e3 import DriveRejected, SimulatedDrive


def controller(drive, maximum=50):
    return BlowerController(
        Config(
            Drive("simulation", poll_hz=100),
            None,
            Web(),
            Control(5, maximum, 0.02, 0.15),
        ),
        drive=drive,
    )


async def wait(controller, phase):
    async with asyncio.timeout(1):
        with controller.state.subscribe() as events:
            while True:
                state = await events.get()
                if state.phase == phase:
                    return state


async def test_stage_apply_stop():
    drive = SimulatedDrive(clock=lambda: 0)
    drive.set_frequency = AsyncMock(wraps=drive.set_frequency)
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        with pytest.raises(CommandError):
            await c.start()
        for hz in (4, 51, True, 5.01, float("nan")):
            with pytest.raises(CommandError):
                await c.set_frequency(hz)
        await c.set_frequency(20)
        drive.set_frequency.assert_not_called()
        assert (await c.start()).phase == Phase.RUNNING
        assert (await c.set_frequency(25)).requested_hz == 25
        drive.set_frequency.assert_awaited_with(25)
        assert (await c.stop()).phase == Phase.STOPPED
    assert c.state.latest.phase == Phase.CLOSED


async def test_existing_motion():
    drive = SimulatedDrive(clock=lambda: 0)
    await drive.start()
    drive.start = AsyncMock()
    c = controller(drive, None)
    async with c.running():
        await wait(c, Phase.RUNNING)
        with pytest.raises(CommandError):
            await c.set_frequency(10)
        await c.stop()
    drive.start.assert_not_called()


async def test_trip_and_reset():
    drive = SimulatedDrive()
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        await c.set_frequency(20)
        drive.inject_fault(12)
        assert (await wait(c, Phase.FAULTED)).requested_hz is None
        await c.reset_fault()
        with pytest.raises(CommandError):
            await c.start()


async def test_lost_and_restored():
    drive = SimulatedDrive()
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        await c.set_frequency(20)
        drive.set_connected(False)
        lost = await wait(c, Phase.ERROR)
        assert lost.stale and lost.status and lost.error
        with pytest.raises(CommandError):
            await c.start()
        drive.set_connected(True)
        assert (await wait(c, Phase.STOPPED)).requested_hz is None
        with pytest.raises(CommandError):
            await c.start()


async def test_stop_during_start():
    drive = SimulatedDrive()
    c = controller(drive)
    entered = asyncio.Event()
    release = asyncio.Event()

    async def blocked(hz):
        entered.set()
        await release.wait()

    drive.set_frequency = blocked
    drive.start = AsyncMock()
    async with c.running():
        await wait(c, Phase.STOPPED)
        await c.set_frequency(20)
        start = asyncio.create_task(c.start())
        await asyncio.wait_for(entered.wait(), 1)
        queued = asyncio.create_task(c.start())
        stop = asyncio.create_task(c.stop())
        await asyncio.sleep(0)
        release.set()
        for task in (start, queued):
            with pytest.raises(CommandError):
                await task
        await stop
        drive.start.assert_not_called()


async def test_rejected_write():
    drive = SimulatedDrive()
    drive.start = AsyncMock(side_effect=DriveRejected("rejected"))
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        await c.set_frequency(20)
        with pytest.raises(CommandError, match="rejected"):
            await c.start()
        assert c.state.latest.phase == Phase.STOPPED


async def test_timeout_drops_queued_start():
    drive = SimulatedDrive()
    c = controller(drive)
    drive.start = AsyncMock()
    async with c.running():
        await wait(c, Phase.STOPPED)
        await c.set_frequency(20)
        original = drive.read_status
        drive.read_status = asyncio.Event().wait
        with pytest.raises(CommandError):
            await c.start()
        assert (await wait(c, Phase.ERROR)).stale
        drive.read_status = original
        await wait(c, Phase.STOPPED)
        drive.start.assert_not_called()


async def test_shutdown_releases_waiters():
    drive = SimulatedDrive()
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        drive.read_status = asyncio.Event().wait
        pending = asyncio.create_task(c.set_frequency(20))
        await asyncio.sleep(0)
    with pytest.raises(CommandError):
        await pending
    assert c.state.latest.stale


async def test_critical_failure_terminates_polling():
    drive = SimulatedDrive()
    drive.read_status = AsyncMock(side_effect=RuntimeError("unexpected"))
    c = controller(drive)
    with pytest.raises(ExceptionGroup) as exc:
        async with c.running():
            await asyncio.sleep(0.1)
    assert isinstance(exc.value.exceptions[0], RuntimeError)
    assert c.state.latest.phase == Phase.CLOSED
    drive.read_status.assert_awaited_once()


async def test_staging_cannot_become_live_write():
    drive = SimulatedDrive()
    drive.set_frequency = AsyncMock()
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        await drive.start()
        with pytest.raises(CommandError, match="state changed"):
            await c.set_frequency(10)
        drive.set_frequency.assert_not_called()


async def test_start_bound_to_staged_value():
    drive = SimulatedDrive()
    c = controller(drive)
    async with c.running():
        await wait(c, Phase.STOPPED)
        await c.set_frequency(20)
        entered = asyncio.Event()
        resume = asyncio.Event()
        original = drive.read_status

        async def delayed():
            entered.set()
            await resume.wait()
            return await original()

        drive.read_status = delayed
        change = asyncio.create_task(c.set_frequency(25))
        await asyncio.wait_for(entered.wait(), 1)
        start = asyncio.create_task(c.start())
        await asyncio.sleep(0)
        resume.set()
        await change
        with pytest.raises(CommandError, match="state changed"):
            await start
        assert not (await original()).running


async def test_watch(capsys):
    from blower_control.__main__ import watch

    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await watch("config/app.example.toml")
    assert "stopped" in capsys.readouterr().out


async def test_serial_per_connection():
    drive = SimulatedDrive()
    drive.read_serial_number = AsyncMock(wraps=drive.read_serial_number)
    c = controller(drive)
    async with c.running():
        first = await wait(c, Phase.STOPPED)
        assert first.serial_number == "57874501001"
        await c.set_frequency(20)
        drive.read_serial_number.assert_awaited_once()
        drive.set_connected(False)
        assert (await wait(c, Phase.ERROR)).serial_number is None
        drive.serial_number = "01003402007"
        drive.set_connected(True)
        second = await wait(c, Phase.STOPPED)
        assert second.serial_number == "01003402007"
        assert second.requested_hz is None


async def test_unavailable_serial_retries_without_blocking_control():
    drive = SimulatedDrive()
    drive.read_serial_number = AsyncMock(
        side_effect=[DriveRejected("unsupported"), "01003402007"]
    )
    c = controller(drive)
    async with c.running():
        assert (await wait(c, Phase.STOPPED)).serial_number is None
        await c.set_frequency(20)
        assert (await c.start()).status.running
        drive.read_serial_number.assert_awaited_once()
        c._identity_retry = 0
        assert (await c.stop()).serial_number == "01003402007"
