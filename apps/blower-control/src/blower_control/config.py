import math
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Serial:
    port: str
    baudrate: int = 115200
    timeout: float = 0.25
    parity: str = "N"
    stopbits: int = 1


@dataclass(frozen=True, slots=True)
class Drive:
    mode: str
    address: int = 1
    poll_hz: float = 5.0


@dataclass(frozen=True, slots=True)
class Web:
    host: str = "0.0.0.0"
    port: int = 8080
    update_hz: float = 5.0
    history: int = 500


@dataclass(frozen=True, slots=True)
class Recording:
    sample_hz: float = 1.0


@dataclass(frozen=True, slots=True)
class Control:
    min_hz: float = 0.1
    max_hz: float | None = None
    reconnect_s: float = 1.0
    timeout_s: float = 2.0

    def __post_init__(self):
        for value in (self.min_hz, self.reconnect_s, self.timeout_s):
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError("Expected positive finite control settings")
        if self.max_hz is not None and (
            type(self.max_hz) not in (int, float)
            or not self.min_hz <= self.max_hz <= 3276.7
            or round(self.max_hz, 1) != self.max_hz
        ):
            raise ValueError("Invalid max_hz")
        if round(self.min_hz, 1) != self.min_hz or self.min_hz > 3276.7:
            raise ValueError("Invalid min_hz")


@dataclass(frozen=True, slots=True)
class Config:
    drive: Drive
    serial: Serial | None
    web: Web
    control: Control = Control()
    recording: Recording = Recording()


def _parse(model, data):
    if not isinstance(data, dict):
        raise TypeError(f"{model.__name__} must be a table")
    try:
        obj = model(**data)
    except TypeError as exc:
        raise ValueError(str(exc)) from exc
    for field in fields(obj):
        value = getattr(obj, field.name)
        valid = type(value) is field.type
        if field.type is float:
            valid = type(value) in (float, int) and math.isfinite(value) and value > 0
        if not valid or (isinstance(value, str) and not value.strip()):
            raise ValueError(f"Invalid {model.__name__}.{field.name}")
    return obj


def load_config(path: str | Path) -> Config:
    with Path(path).open("rb") as stream:
        data = tomllib.load(stream)
    drive = _parse(Drive, data.pop("drive", {}))
    web = _parse(Web, data.pop("web", {}))
    recording = _parse(Recording, data.pop("recording", {}))
    if not 0.2 <= web.update_hz <= 30 or not 1 <= web.history <= 10000:
        raise ValueError("Invalid web update rate or history size")
    try:
        control = Control(**data.pop("control", {}))
    except TypeError as exc:
        raise ValueError(str(exc)) from exc
    serial = _parse(Serial, data.pop("serial")) if "serial" in data else None
    if data:
        raise ValueError(f"Unknown sections: {list(data)}")
    if drive.mode not in ("simulation", "rtu") or not 1 <= drive.address <= 247:
        raise ValueError("Expected simulation or rtu and address 1..247")
    if drive.mode == "rtu" and serial is None:
        raise ValueError("rtu requires [serial]")
    if serial and (
        serial.baudrate <= 0
        or serial.parity not in ("N", "E", "O")
        or serial.stopbits not in (1, 2)
    ):
        raise ValueError("Invalid serial settings")
    if not 1 <= web.port <= 65535:
        raise ValueError("Invalid web port")
    return Config(drive, serial, web, control, recording)
