"""Standalone MicroPython E3 subset. Register numbers below are zero based."""


def frame(data):
    crc = 0xFFFF
    for octet in data:
        crc ^= octet
        for _ in range(8):
            crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return bytes(data) + bytes((crc & 255, crc >> 8))


def word(data, i):
    return data[i] * 256 + data[i + 1]


class Emulator:
    def __init__(self, address=1, watchdog_ms=3000, serial_number="57874501001"):
        if (
            len(serial_number) != 11
            or not serial_number.isdigit()
            or serial_number == "00000000000"
        ):
            raise ValueError("Invalid serial number")
        self.serial_words = [
            int(serial_number[8:]),
            int(serial_number[6:8]),
            int(serial_number[2:6]),
            int(serial_number[:2]),
        ]
        if not 1 <= address <= 247 or watchdog_ms <= 0:
            raise ValueError("Invalid configuration")
        self.address = address
        self.timeout = watchdog_ms
        self.silent = False
        self.age = 0
        self.fault = 0
        self.speed = 0.0
        self.control = [0, 0, 0, 0]
        self.index = 1
        self.params = {1: 500, 12: 3, 31: 0, 63: 1}

    def trip(self, code):
        self.fault = code
        self.control[0] = 0

    def _move(self, ms):
        target = self.control[1] if self.control[0] & 1 else 0
        step = ms * (0.05 if self.fault else 0.1)
        self.speed += max(-step, min(step, target - self.speed))

    def tick(self, ms):
        remaining = self.timeout - self.age
        if self.control[0] & 1 and ms >= remaining:
            self._move(remaining)
            self.trip(255)
            ms -= remaining
        self.age = min(self.timeout, self.age + ms)
        self._move(ms)

    def registers(self):
        running = self.control[0] & 1 or self.speed > 0
        status = (self.fault << 8) | 2 if self.fault else 64 | int(running)
        load = (self.speed / 500) ** 2
        result = {
            5: status,
            6: round(self.speed),
            7: round(load * 100),
            8: round(load * 4096),
            43: self.index,
            44: self.params[self.index],
        }
        for i in range(4):
            result[i] = self.control[i]
            result[24 + i] = self.serial_words[i]
        return result

    def respond(self, data):
        if (
            self.silent
            or len(data) < 4
            or data[0] != self.address
            or frame(data[:-2]) != data
        ):
            return None
        fn = data[1]

        def error(code):
            return frame(bytes((self.address, fn | 128, code)))

        if fn not in (3, 6, 16):
            return error(1)
        if len(data) < 8 or (fn != 16 and len(data) != 8):
            return error(3)
        start, n = word(data, 2), word(data, 4)
        if fn == 3:
            if not 1 <= n <= 125:
                return error(3)
            regs = self.registers()
            out = bytearray((self.address, 3, 2 * n))
            for i in range(start, start + n):
                if i not in regs:
                    return error(2)
                out.extend(bytes((regs[i] >> 8, regs[i] & 255)))
        elif fn == 6:
            if start == 43:
                if n not in self.params:
                    return error(3)
                self.index = n
            elif start == 44 and self.index == 1:
                if self.control[0] & 1 or not 1 <= n <= 500:
                    return error(3)
                self.params[1] = n
                self.control[1] = min(self.control[1], n)
            else:
                return error(2)
            out = data[:6]
        else:
            if not 1 <= n <= 4 or len(data) != 9 + 2 * n or data[6] != 2 * n:
                return error(3)
            if start + n > 4:
                return error(2)
            new = self.control[:]
            new[start : start + n] = [word(data, 7 + 2 * i) for i in range(n)]
            if new[0] not in (0, 1, 4) or new[1] > self.params[1] or new[2] > 4096:
                return error(3)
            if new[0] == 1 and self.fault:
                return error(3)
            if new[0] == 4:
                self.fault = 0
                new[0] = 0
            self.control = new
            out = data[:6]
        self.age = 0
        return frame(out)
