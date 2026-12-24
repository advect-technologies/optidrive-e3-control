# optidrive-e3-control
Python Controller for Invertek Optidrive E3

## Quick start

Install uv and run from the repository root.

```sh
uv sync --locked --all-packages
uv run --no-sync python -m blower_control config/app.example.toml
uv run --no-sync pytest
uv run --no-sync ruff check .
uv run --no-sync ruff format --check .
```

The command reads one simulated status snapshot and exits. To read hardware,
copy the example, select mode "rtu" and match the serial settings and address.
Review [commissioning considerations](docs/modbus-registers.md) first.
See the [Pico emulator and bench check](firmware/pico-emulator/README.md).

## Web dashboard

```sh
uv run --no-sync python -m blower_control config/app.example.toml --serve
```

Open [localhost:8080](http://localhost:8080) or use the host's LAN address.
The example starts in simulation. All reachable clients have equal control
without authentication. Use only on the intended secured network.
Apply a frequency before selecting Start. See the [dashboard guide](docs/dashboard.md).

For continuous read-only polling with automatic reconnection, run
`uv run --no-sync python -m blower_control config/app.example.toml --watch`.
Use Ctrl+C to exit. See the [controller API](docs/controller.md) and
[architecture](docs/architecture.md).

## Optional telemetry recording

See [recording with daq-tools](docs/recording.md) to enable local JSONL
output or configure sinks. The default 1 Hz sample rate is independent
of dashboard updates. Recording is disabled in the example.

## Independent library

Install the packages/optidrive-e3 directory with uv add in another project.
The following example uses only the software simulator.

```python
import asyncio
from optidrive_e3 import SimulatedDrive


async def demo():
    drive = SimulatedDrive()
    await drive.set_frequency(20)
    await drive.start()
    await asyncio.sleep(1)
    print(await drive.read_status())
    await drive.stop()


asyncio.run(demo())
```

For multiple physical nodes create one ModbusBus async context inside
the event loop and pass that bus to each OptidriveE3(bus, address).
Use read_serial_number() for the 11-digit serial and read_status() for
a single coherent status register block. A successful write
acknowledges the command only. Confirm motion through subsequent reads.

The simulator uses illustrative ramps and synthetic load, with a three-second
link-loss trip (synthetic code 255). Use set_connected(False) and
inject_fault(code) to test failures. It does not emulate raw parameters.
