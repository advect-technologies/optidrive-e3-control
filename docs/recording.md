# Recording with daq-tools

Recording is opt-in for --serve and --watch. Single snapshot reads do not
start a recorder. The example uses the local file sink only.

## Try a local recording

From the repository root, copy config/app.example.toml to config/app.toml
and set enabled = true in [recording]. Keep simulation mode for the first
test. Leave daq_config = "daq.example.toml" to use the example file sink.

```sh
uv sync --locked --all-packages
uv run --no-sync python -m blower_control config/app.toml --serve
```

Open the dashboard. After a few seconds look for JSONL in blower-data/output.
A new sample uses the drive read timestamp in Unix seconds. Multiple tabs
do not increase the number of samples or serial reads.

The controller reads the 11-digit serial from registers 25–28 on connection
and after reconnecting. The dashboard and state API show the detected
serial_number. Compare it with the nameplate during commissioning. A swap
without a detected disconnect requires restarting the controller.

Remove any old recording.serial setting to enable automatic tagging. The
legacy key still acts as an override with a startup warning. Use
recording.serial_override only when a fixed tag is intentional. It takes
precedence across reconnects and does not change the detected serial.
When discovery fails, monitoring and control continue. Without an override,
the recorder skips samples and events until identification succeeds. The
controller retries on an idle poll after 30 seconds. Buffered points keep
their original serial.

Both simulators default to the guide's example serial 57874501001.
Set drive.simulated_serial for Python or SERIAL_NUMBER in Pico config.py
to distinguish test devices. A production example follows.

```toml
[recording]
enabled = true
id = "blower-01"
sample_hz = 1.0
batch_s = 5.0
prefix = "optidrive_e3"
status = false
events = false
daq_config = "daq.toml"

[recording.tags]
environment = "field"
```

Omit id to use the hostname. Optional global tags are strings and cannot
override id or serial. Keep high-cardinality values such as timestamps and
session IDs out of tags. The default sink configuration adds no public IP.

| Measurement | Fields | When written |
| --- | --- | --- |
| optidrive_e3_metrics | frequency_hz, current_a, torque_pct | Every fresh sample |
| optidrive_e3_status | running, fault_code | Same cadence if status is enabled |
| optidrive_e3_events | kind, message | One per journal entry if events are enabled |

The prefix changes all three names. Metrics are measured values, without
a requested setpoint. The recorder skips offline, duplicate and over-age
samples. The age limit is two idle polling intervals plus the controller
timeout. Sampling uses the latest reading without averaging. Brief trips
between samples can be missed unless event recording is enabled.

## Storage and failure behavior

The DAQ config filename is relative to the application TOML file.
Copy config/daq.example.toml to config/daq.toml to customize sinks. Paths
inside the DAQ file are relative to the process working directory. Use
absolute paths for services. Keep incoming dedicated to this one ingestor,
with transient, storage and output outside that directory. Do not run
multiple instances on the same folders. Set up rotation and retention
appropriate to available space.

The recorder runs daq-tools on its own asyncio loop in a worker thread.
Batches publish by same-directory rename after close, every batch_s or
around 1000 points. A partial batch on graceful shutdown is left in
incoming for the next startup scan. Use persistent incoming storage for
restart recovery. On a Pi, transient_dir can use /dev/shm/blower/transient
to reduce SD writes. Any files held in RAM are lost on reboot. Keep
long_term_dir on persistent storage.

The dashboard reports local sampling. Hover over the indicator for the
last local batch publication and dropped event count. The health endpoint
also includes these values. A green indicator does not confirm remote
delivery. Inspect daq-tools sink logs and retry directories separately.

Configuration errors in app.toml are startup errors. Ingestor startup or
publication exceptions put the recorder into error and retry after five
seconds while control continues. The current unpublished batch is retained
in memory for retry. Sampling gaps during failure are not backfilled.
Optional journal forwarding buffers up to 1000 pending events and counts
overflow. Unpublished memory buffers are lost on process failure.
