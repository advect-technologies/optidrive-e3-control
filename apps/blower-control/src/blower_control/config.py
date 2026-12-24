import math
import tomllib
import warnings
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from socket import gethostname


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
    simulated_serial: str = "57874501001"


@dataclass(frozen=True, slots=True)
class Web:
    host: str = "0.0.0.0"
    port: int = 8080
    update_hz: float = 5.0
    history: int = 500


@dataclass(frozen=True, slots=True)
class Recording:
    sample_hz: float = 1.0
    enabled: bool = False
    batch_s: float = 5.0
    id: str = field(default_factory=gethostname)
    serial_override: str | None = None
    prefix: str = "optidrive_e3"
    status: bool = False
    events: bool = False
    tags: dict = field(default_factory=dict)
    daq_config: str = "daq.toml"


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
    for item in fields(obj):
        value = getattr(obj, item.name)
        if item.type == (str | None) and value is None:
            continue
        valid = type(value) is item.type
        if item.type == (str | None):
            valid = type(value) is str
        if item.type is float:
            valid = type(value) in (float, int) and math.isfinite(value) and value > 0
        if not valid or (isinstance(value, str) and not value.strip()):
            raise ValueError(f"Invalid {model.__name__}.{item.name}")
    return obj


def load_config(path: str | Path) -> Config:
    with Path(path).open("rb") as stream:
        data = tomllib.load(stream)
    drive = _parse(Drive, data.pop("drive", {}))
    web = _parse(Web, data.pop("web", {}))
    raw_recording = data.pop("recording", {})
    if isinstance(raw_recording, dict) and "serial" in raw_recording:
        if "serial_override" in raw_recording:
            raise ValueError("Use only recording.serial_override")
        warnings.warn(
            "Legacy recording.serial overrides discovery. Remove it for automatic serial tags.",
            UserWarning,
            stacklevel=2,
        )
        raw_recording["serial_override"] = raw_recording.pop("serial")
    recording = _parse(Recording, raw_recording)
    if {"id", "serial"} & recording.tags.keys() or any(
        not key.strip() or not isinstance(value, str) or not value.strip()
        for key, value in recording.tags.items()
    ):
        raise ValueError("Use nonempty string tags. id and serial are reserved.")
    if recording.sample_hz > 100 or recording.batch_s > 3600:
        raise ValueError("Recording supports up to 100 Hz and 3600 second batches")

    recording = replace(
        recording, daq_config=str(Path(path).resolve().parent / recording.daq_config)
    )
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
