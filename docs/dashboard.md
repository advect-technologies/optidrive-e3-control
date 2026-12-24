# Blower dashboard

Run with --serve as described in the README. Use one process per serial
bus. The controller runs independently of open tabs. Closing a tab or
clearing the local log has no effect on the drive or other clients.

## Operator controls

Apply stages a setpoint while stopped. Press Start to write that setpoint
and issue Run. Apply while running writes immediately. Escape discards a
draft. If someone changes the target during an edit, review the displayed
requested frequency before applying. Stop takes priority over queued
commands. Reset clears a trip without restarting. See [controller behavior](controller.md)
and [commissioning notes](modbus-registers.md) before connecting a drive.

The measured output frequency can differ from the requested frequency.
A blank request means the controller has no retained setpoint. Drive
disconnection dims last-known values. The server indicator tracks the
browser stream separately. A lost connection cannot confirm a physical stop.

## Rates and history

| TOML key | Default | Purpose |
| --- | --- | --- |
| drive.poll_hz | 5 | Idle polling, with additional command readbacks |
| web.update_hz | 5 | Per-browser snapshot rate, 0.2–30 Hz |
| web.history | 500 | In-memory journal capacity, 1–10000 entries |
| recording.sample_hz | 1 | Local sampling when recording is enabled |

[Recording](recording.md) defaults to off. Web snapshots sample the latest controller state
without initiating reads. Increasing web.update_hz beyond polling can repeat
measurements. Discrete events are captured on publication and streamed
independently. History is lost on server restart. Pausing freezes the local
log view and resuming shows retained entries. Session labels identify page
loads and are client supplied. They are not authenticated identities.

## HTTP API

All endpoints use /api/v1. GET state returns the latest snapshot with a
revision token. GET config returns public settings. GET health returns 503
while offline. GET events returns retained history oldest first. GET stream
is an EventSource endpoint with snapshot and log events. Last-Event-ID
replays retained entries. A history_reset event precedes a full replay if
the cursor is outside the journal.

POST JSON to control/frequency with hz and the latest revision. Send revision
to control/start and control/reset. Stop accepts an empty JSON object at
control/stop even if the revision changed. A stale revision or rejected
command returns 409. Never blindly retry. Browser requests must be same-origin.
No authentication or TLS is provided. Do not expose the service publicly.

## Optional browser test

With Microsoft Edge installed, run from the repository root.

```sh
uv run --locked --all-packages --with playwright python scripts/browser_check.py
```

This uses two headless sessions against a loopback-only simulated drive.
It exercises validation, shared commands, edits, event filtering and bursts,
fault reset, loss of communications and recovery.
