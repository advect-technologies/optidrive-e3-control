# Pico E3 bench emulator

Use an isolated test bus with only the Pico and a USB-RS485 adapter.
Disconnect real drives. The emulator can answer at the same address as a VFD.

## Install

1. Fit the Waveshare Pico-2CH-RS485 to the original Pico with the USB ends aligned.
   Use CH0 (GP0 TX and GP1 RX) by default. CHANNEL = 1 selects CH1 (GP4 TX
   and GP5 RX). See the [Waveshare pinout](https://www.waveshare.com/wiki/Pico-2CH-RS485).
2. Install [MicroPython for the original Pico](https://micropython.org/download/RPI_PICO/)
   and connect its USB data cable. Back up any existing main.py, config.py
   and e3.py before copying. The commands below replace those files.
3. From this directory, substitute the Pico USB port for COM5.

```sh
uvx mpremote connect COM5 fs cp config.py e3.py main.py :/
uvx mpremote connect COM5 reset
uvx mpremote connect COM5 repl
```

Use a separate USB-RS485 adapter for the host. Match the differential
terminals according to the two boards' labels and documentation. Defaults
are node 1, 115200 baud, 8N1. Change config.py and reboot to override.
Only one channel runs at a time.

Set SERIAL_NUMBER in config.py to an 11-digit string for registers 25–28.
The default is "57874501001". For an existing Pico installation, update
all three files together and reboot. Older firmware lacks the serial block.

## Read-only bench check

From the repository root after uv sync --all-packages, use the **adapter**
port, e.g. COM6 on Windows or /dev/ttyUSB0 on Linux.

```sh
uv run --no-sync python firmware/pico-emulator/monitor.py COM6
```

Expect ready and stopped at zero Hz. Use the Pico USB console to send a
single character while monitoring. Reboot to restore defaults after testing.

| Key | Expected result |
|---|---|
| s | Print zero-based registers and silent flag on USB |
| f | Inject trip 12, clear Run |
| d | Suppress responses until reconnected |
| c | Restore responses without clearing trips |

If the host closes the serial connection after repeated timeouts, restart
the monitor after reconnecting. Ctrl+C in the monitor exits the host tool.
Ctrl+C on the Pico interrupts firmware execution.

## Scope

The [register table](../../docs/modbus-registers.md) describes the supported
status block and control addresses. FC16 supports stop, run and reset.
Words 3 and 4 are stored only. FC06 selects P-01, P-12, P-31 or P-63 via
register 44. Only P-01 is writable via 45 (1–500 tenths Hz, Run clear).
Changes are volatile. Unsupported requests can return exception 1, 2 or 3.
Invalid CRC, broadcast and other addresses receive no reply.

The model uses synthetic load, a 10 Hz/s ramp and 5 Hz/s coast. Successful
addressed requests feed the watchdog. Three seconds without one while
running clears Run and trips with synthetic code 255. This is a simplified
bench model. Verify physical timing and real fault behavior separately.
