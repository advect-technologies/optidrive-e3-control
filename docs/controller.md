# Async blower controller

One BlowerController per blower owns the polling and command loop. Keep it
alive for the application lifetime, independent of browser connections.

```python
import asyncio
from blower_control.config import load_config
from blower_control.controller import BlowerController
from blower_control.state import Phase


async def monitor():
    controller = BlowerController(load_config("config/app.example.toml"))
    async with controller.running():
        with controller.state.subscribe() as events:
            while True:
                state = await events.get()
                events.task_done()
                if state.phase != Phase.CONNECTING:
                    print(state)
                    return


asyncio.run(monitor())
```

The running context starts a TaskGroup and yields immediately. Wait for
a fresh snapshot before accepting input. Consume state.latest for a single
read or subscribe for updates. Each subscriber receives the current value
and has one replaceable slot. Intermediate states can be skipped. Use
measured_at (UTC) for sample age. The stale property identifies missing
or disconnected data even when the last good status remains visible.
The optional [recorder](recording.md) samples independently and checks freshness.

## Operator actions

Await each method. Success returns a snapshot after readback. Inspect phase,
status and requested_hz separately. Acknowledgement alone cannot confirm motion.

| Method | Behavior |
| --- | --- |
| set_frequency(hz) | Stage locally when stopped. Apply immediately when running. |
| start() | Require stopped, ready and staged. Write frequency then Run. |
| stop() | Discard queued requests and issue normal Stop at the next opportunity. |
| reset_fault() | Reset a tripped drive. Never starts or restores a setpoint. |

Use start only from explicit operator input. A phase change before execution
invalidates non-Stop requests. A changed setpoint invalidates a queued Start.
Stop cannot interrupt an in-flight serial transaction. It can prevent Run
between the frequency and control writes. Starting and stopping persist
until observed running or stopped respectively, or until fault, link loss
or another applicable action. An unconfirmed Start needs operator attention.
A normal stop retains the requested setpoint. A trip or link failure clears it.

CommandError reports busy, rejected, superseded or uncertain requests.
Never automatically retry a write. Cancellation cannot undo a transmitted
command. Closing the controller cancels polling and closes the connection
without sending Stop. Verify the commissioned watchdog response independently.

## Settings

The example uses simulation. Configure [control] min_hz and max_hz with site
limits in 0.1 Hz increments before enabling physical motion. Without max_hz
no target can be staged. The default minimum is 0.1 Hz. The controller caps
the pending queue at 16 and always accepts Stop while online. timeout_s
(default 2) bounds each status read and each command write sequence.
The serial timeout is separate. reconnect_s (default 1) is the delay before
reopening a failed connection. drive.poll_hz sets the idle poll interval.
Command checks and readbacks add traffic. Select these values with the
drive watchdog in mind. A short outage can recover before the drive trips.
Reconnection only observes actual state. It never replays commands or
guarantees a physical stop.
