# E3 register subset

Source: [Invertek Fieldbus User Guide V1.02](https://admin.invertekdrives.com/assets/FB8743AC-2A6C-4E8C-A1BF-4FEB344E1EF6/Fieldbus%20User%20Guide%20V1.02.pdf), pp. 7–10, 54–55.

| Manual | Wire | Function | Data |
|---|---|---|---|
| 1 | 0 | 16 | Full control word. Run 1, stop 0, reset 4 then 0 |
| 2 | 1 | 16 | Signed tenths Hz, forward commands only |
| 6 | 5 | 03 | High byte trip code, bits 0 running, 1 tripped, 2 standby, 6 ready |
| 7 | 6 | 03 | Signed tenths Hz |
| 8 | 7 | 03 | Unsigned tenths A |
| 9 | 8 | 03 | Signed torque, 4096 per 100% |
| 25–28 | 24–27 | 03 | P0-30 serial number, four unsigned decimal groups |
| 44 | 43 | 06 | Parameter selector |
| 45 | 44 | 03 / 06 | Raw parameter word |

Use `await drive.read_serial_number()` for a single read. Per §11.4.3
(p. 60), concatenate registers 28, 27, 26 and 25 with decimal widths 2, 4,
2 and 3. The raw response [1, 1, 8745, 57] yields "57874501001".
The driver rejects all-zero or oversized groups as unknown identity.

Control writes clear bits 8 and 9. Do not use with fieldbus-controlled auxiliary
outputs. Parameter writes may persist or change communications. Consult the
programming guide for the specific parameter and firmware before writing.
The driver checks wire ranges only. Enforce motor and blower limits separately.

Verify DI1, P-12, P-31, P-36 trip/coast timeout and P-63 on the actual unit.
Even reads can affect watchdog behavior. Never rely on software as emergency
stopping protection. No commissioning settings are applied automatically.
