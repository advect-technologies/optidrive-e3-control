import pytest
from blower_control.config import load_config


def test_example():
    cfg = load_config("config/app.example.toml")
    assert cfg.drive.mode == "simulation" and cfg.web.host == "0.0.0.0"


@pytest.mark.parametrize(
    "extra",
    [
        "address=true",
        "address=0",
        "poll_hz=nan",
        "poll_hz=-1",
        "typo=1",
        "[web]\nport=65536",
        "[other]",
        "[serial]\nport=''",
    ],
)
def test_invalid(tmp_path, extra):
    path = tmp_path / "app.toml"
    path.write_text('[drive]\nmode="simulation"\n' + extra)
    with pytest.raises(ValueError):
        load_config(path)


def test_windows(tmp_path):
    path = tmp_path / "app.toml"
    path.write_text('[drive]\nmode="rtu"')
    with pytest.raises(ValueError):
        load_config(path)
    path.write_text(path.read_text() + '\n[serial]\nport="COM3"')
    assert load_config(path).serial.port == "COM3"
