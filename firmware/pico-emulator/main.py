"""MicroPython entry point for the original RP2040 Pico."""

import select
import sys
import time

from e3 import Emulator
from machine import UART, Pin

from config import ADDRESS, BAUD, CHANNEL, SERIAL_NUMBER, WATCHDOG_MS


def run():
    pin = (0, 4)[CHANNEL]
    uart = UART(
        CHANNEL,
        baudrate=BAUD,
        tx=Pin(pin),
        rx=Pin(pin + 1),
        bits=8,
        parity=None,
        stop=1,
        timeout=0,
        timeout_char=0,
        rxbuf=512,
    )
    drive = Emulator(ADDRESS, WATCHDOG_MS, SERIAL_NUMBER)
    console = select.poll()
    console.register(sys.stdin, select.POLLIN)
    gap = max(1750, (38500000 + BAUD - 1) // BAUD)
    last = time.ticks_ms()
    received = time.ticks_us()
    buf = bytearray()
    print("E3 emulator: f trip, d disconnect, c connect, s status")
    while True:
        now = time.ticks_ms()
        if now != last:
            drive.tick(time.ticks_diff(now, last))
            last = now
        if uart.any():
            chunk = uart.read(256)
            if chunk and len(buf) <= 256:
                buf.extend(chunk)
            received = time.ticks_us()
        elif buf and time.ticks_diff(time.ticks_us(), received) >= gap:
            if len(buf) <= 256:
                reply = drive.respond(bytes(buf))
                if reply:
                    uart.write(reply)
            buf = bytearray()
        elif not buf and console.poll(0):
            key = sys.stdin.read(1)
            if key == "f":
                drive.trip(12)
            elif key in ("d", "c"):
                drive.silent = key == "d"
            elif key == "s":
                print(drive.registers(), drive.silent)
        time.sleep_us(100)


run()
