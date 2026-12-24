import asyncio
import json
from dataclasses import replace

import pytest
from blower_control.config import load_config
from blower_control.controller import BlowerController
from blower_control.recorder import publish
from blower_control.server import snapshot
from optidrive_e3 import SimulatedDrive


async def test_swap_within_one_batch(tmp_path):
    config = setup_config(tmp_path)
    config = replace(
        config,
        drive=replace(config.drive, poll_hz=40),
        control=replace(config.control, reconnect_s=0.05),
        recording=replace(
            config.recording, events=True, status=True, sample_hz=20, batch_s=60
        ),
    )
    first, second = "01003402007", "57874501001"
    drive = SimulatedDrive(serial_number=first)
    c = BlowerController(config, drive=drive)
    async with asyncio.timeout(5), c.running():
        with c.state.subscribe() as updates:
            while c.recorder.phase != "active":
                await updates.get()
            c.events.add("command", "before")
            drive.set_connected(False)
            while not (await updates.get()).stale:
                pass
            c.events.add("command", "unknown")
            drive.serial_number = second
            drive.set_connected(True)
            while (await updates.get()).serial_number != second:
                pass
            c.events.add("command", "after")
            await asyncio.sleep(0.2)
    (batch,) = (tmp_path / "in").glob("*.jsonl")
    rows = [json.loads(line) for line in batch.read_text().splitlines()]
    for suffix in ("metrics", "status"):
        assert {
            r["tags"]["serial"]
            for r in rows
            if r["measurement"] == "optidrive_e3_" + suffix
        } == {first, second}
    assert {
        r["fields"]["message"]: r["tags"]["serial"]
        for r in rows
        if r["fields"].get("kind") == "command"
    } == {"before": first, "after": second}


def setup_config(tmp_path):
    config = load_config("config/app.example.toml")
    path = tmp_path / "daq.toml"
    path.write_text(f"""
[inbound]
watch_dir = "{tmp_path.as_posix()}/in"
transient_dir = "{tmp_path.as_posix()}/temp"
long_term_dir = "{tmp_path.as_posix()}/persist"
stale_scan_interval = 1
[[sinks]]
name = "test"
type = "file"
[sinks.config]
output_path = "{tmp_path.as_posix()}/output"
format = "jsonl"
inbound_stale_scan_interval=1
""")
    return replace(
        config,
        recording=replace(
            config.recording,
            enabled=True,
            daq_config=str(path),
            batch_s=0.3,
            sample_hz=2,
        ),
    )


async def test_local_sink(tmp_path):
    c = BlowerController(setup_config(tmp_path))
    async with c.running():
        async with asyncio.timeout(12):
            while True:
                await asyncio.sleep(0.15)
                rows = [
                    json.loads(line)
                    for f in (tmp_path / "output").glob("*.jsonl")
                    for line in f.read_text().splitlines()
                ]
                if len(rows) >= 2:
                    break
        assert all(r["measurement"] == "optidrive_e3_metrics" for r in rows)
        assert all(r["tags"]["serial"] == "57874501001" for r in rows)
        assert len({r["time"] for r in rows}) == len(rows)
        assert snapshot(c)["recording"]["last_batch"]


async def test_missing_config_does_not_stop_controller(tmp_path):
    config = setup_config(tmp_path)
    (tmp_path / "daq.toml").unlink()
    c = BlowerController(config)
    async with c.running():
        async with asyncio.timeout(3):
            while c.recorder.phase != "error" or c.state.latest.stale:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        await c.set_frequency(20)
        assert (await c.start()).status.running
        await c.stop()


async def test_shutdown_flush(tmp_path):
    config = setup_config(tmp_path)
    c = BlowerController(
        replace(config, recording=replace(config.recording, batch_s=60, events=True))
    )
    async with c.running():
        async with asyncio.timeout(3):
            while c.recorder.phase != "active":  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        await c.set_frequency(20)
    rows = [
        json.loads(line)
        for file in (tmp_path / "in").glob("*.jsonl")
        for line in file.read_text().splitlines()
    ]
    assert any(row["measurement"] == "optidrive_e3_events" for row in rows)
    assert any(row["measurement"] == "optidrive_e3_metrics" for row in rows)
    assert not list(tmp_path.rglob("*.part"))


def test_atomic(tmp_path):
    publish(tmp_path, ["a", "b"])
    (file,) = tmp_path.iterdir()
    assert file.suffix == ".jsonl" and file.read_text() == "a\nb\n"


def test_retry_failed_batch(tmp_path):
    c = BlowerController(setup_config(tmp_path))
    recorder = c.recorder
    recorder._pending.append("sample")
    with pytest.raises(OSError):
        recorder._flush(tmp_path / "missing")
    recorder._flush(tmp_path)
    assert next(tmp_path.glob("*.jsonl")).read_text() == "sample\n"
