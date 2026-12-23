import pytest
from blower_control.config import load_config
from blower_control.state import Phase, Snapshot, State


async def test_independent_subscribers():
    state = State()
    with state.subscribe() as slow, state.subscribe() as fast:
        assert (await fast.get()).stale
        state.publish(Snapshot(Phase.STOPPED))
        assert (await fast.get()).phase == Phase.STOPPED
        state.publish(Snapshot(Phase.ERROR, error="lost"))
        assert slow.qsize() == 1
        assert (await slow.get()).error == "lost"
    state.publish(Snapshot())
    assert slow.empty()


@pytest.mark.parametrize(
    "setting",
    [
        "min_hz=0",
        "max_hz=true",
        "max_hz=0.12",
        "timeout_s=nan",
        "reconnect_s=-1",
        "min_hz=20\nmax_hz=10",
    ],
)
def test_limits(tmp_path, setting):
    path = tmp_path / "config.toml"
    path.write_text('[drive]\nmode="simulation"\n[control]\n' + setting)
    with pytest.raises(ValueError):
        load_config(path)
