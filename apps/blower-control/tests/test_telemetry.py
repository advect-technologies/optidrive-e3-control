from dataclasses import replace
from datetime import UTC, datetime, timedelta
from socket import gethostname

import pytest
from blower_control.config import Recording, load_config
from blower_control.state import Phase, Snapshot
from blower_control.telemetry import Samples
from daq_tools import DataPoint
from optidrive_e3 import Status


def test_terse_default():
    config = load_config("config/app.example.toml").recording
    assert not config.enabled
    now = datetime.now(UTC)
    state = Snapshot(
        Phase.RUNNING, Status(True, True, False, False, 0, 42, 4.3, 10), now
    )
    samples = Samples(config)
    assert samples.read(replace(state, phase=Phase.ERROR), now, 1) == []
    assert samples.read(state, now + timedelta(seconds=2), 1) == []
    (point,) = samples.read(state, now, 1)
    assert samples.read(state, now, 1) == []
    assert point.tags == {"id": gethostname(), "serial": "simulation"}
    assert point.fields == {"frequency_hz": 42, "current_a": 4.3, "torque_pct": 10}
    assert point.time == now.timestamp()
    assert point.measurement == "optidrive_e3_metrics"
    assert DataPoint.from_json(point.to_json()) == point


def test_custom():
    now = datetime.now(UTC)
    cfg = Recording(
        status=True, id="blower", serial="001", prefix="e3", tags={"environment": "lab"}
    )
    samples = Samples(cfg)
    state = Snapshot(Phase.FAULTED, Status(False, False, True, False, 12, 0, 0, 0), now)
    metrics, status = samples.read(state, now, 1)
    assert metrics.tags == {"id": "blower", "serial": "001", "environment": "lab"}
    assert status.fields == {"running": False, "fault_code": 12}
    assert status.measurement == "e3_status"


@pytest.mark.parametrize(
    "value",
    [
        "",
        "serial=42",
        "serial=' '",
        "serial='x'\ntags.id='oops'",
        "serial='x'\ntags.env=1",
    ],
)
def test_identity(tmp_path, value):
    file = tmp_path / "app.toml"
    file.write_text(
        '[drive]\nmode="rtu"\n[serial]\nport="COM3"\n[recording]\nenabled=true\n'
        + value
    )
    with pytest.raises(ValueError):
        load_config(file)
