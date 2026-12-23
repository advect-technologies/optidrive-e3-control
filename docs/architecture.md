# Blower control architecture

Target hardware is the ODE-3-340140-3F42 on a Raspberry Pi RS485 bus.
The installable optidrive-e3 package owns serial transactions and engineering
units. Each node has a separate drive instance sharing one bus. No device
is started or reset on connection.

## Application plan

A native asyncio TaskGroup will supervise one controller for one blower.
The controller serializes operator intents, prioritizes Stop, enforces site
limits and publishes immutable snapshots with freshness and fault state.
The driver lock only serializes wire transactions. A controller failure
must cancel polling so traffic cannot mask failure from the drive watchdog.

The aiohttp server will bind to 0.0.0.0 on the secured network. All browsers
have equal authority. Same-origin JSON commands go through the controller.
Vanilla JS clients receive current state over SSE with bounded queues.
Closing a browser never changes operation. Stage frequency while stopped,
apply changes explicitly while running. Only manual Start can initiate motion,
including a future TOML sequence. Stop cancels any sequence.

On communication loss mark telemetry stale, reject commands, discard pending
starts and abort sequences. Verify P-36 trip/coast and P-63 addressed traffic
during commissioning. Observe state after recovery without replay or reset.
An independent recorder will batch JSONL for daq-tools with separate TOML.
Logging failures must not block control.

## Verification

Use the in-process simulator for application tests. A future independent
MicroPython emulator on a first-generation Pico and Waveshare Pico-2CH-RS485
will exercise framing, timing and link failures before physical drive tests.
