"""
Byte transports: a real serial port, or a simulated FT-897.

Both expose the same tiny interface, so the Radio class never knows which
one it is talking to:
    write(data: bytes) -> None
    read(n: int) -> bytes        (may return fewer bytes on timeout)
    reset_input() -> None
    close() -> None
"""

import math
import random
import time

from . import protocol as P


class SerialTransport:
    def __init__(self, port: str, baud: int = 9600, timeout: float = 0.3):
        import serial  # pyserial; imported here so demo mode works without it
        ser = serial.Serial()  # configure before opening
        ser.port = port
        ser.baudrate = baud
        ser.bytesize = serial.EIGHTBITS
        ser.parity = serial.PARITY_NONE
        ser.stopbits = serial.STOPBITS_TWO
        ser.timeout = timeout
        ser.write_timeout = timeout
        # Some USB CAT leads key the rig with RTS or DTR. Set both low
        # *before* opening, so the port never asserts them, not even briefly.
        ser.dtr = False
        ser.rts = False
        ser.open()
        self._ser = ser

    def write(self, data: bytes) -> None:
        self._ser.write(data)
        self._ser.flush()

    def read(self, n: int) -> bytes:
        return self._ser.read(n)

    def reset_input(self) -> None:
        self._ser.reset_input_buffer()

    def close(self) -> None:
        self._ser.close()


def list_serial_ports():
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    return [(p.device, p.description) for p in sorted(list_ports.comports())]


class SimulatedFT897:
    """Pretends to be an FT-897 at the byte level.

    It decodes the same 5-byte commands and answers with the same reply
    bytes as a real radio, so the protocol code gets exercised for real.
    It tunes around 20 m, fades signals in and out, keys up now and then,
    and has a scattering of fixed "stations" so a band sweep finds something.
    """

    def __init__(self, auto_tx: bool = True):
        self.freq_hz = 14_195_000
        self.mode_byte = 0x01  # USB
        self.other_vfo = (7_100_000, 0x00)
        self.vfo_b = False
        self.split = False
        self.dig_submode = 5   # USER-U
        self._out = bytearray()
        self._t0 = time.monotonic()
        self.auto_tx = auto_tx
        self._tx_until = 0.0
        self._next_tx = self._t0 + 15
        rnd = random.Random(897)
        # fixed carriers: (freq_hz, strength 0..15)
        self.stations = [(f, rnd.randint(5, 14)) for f in
                         (1_840_000, 3_573_000, 3_650_000, 3_700_000, 7_074_000,
                          7_090_000, 7_130_000, 7_155_000, 10_136_000,
                          14_074_000, 14_195_000, 14_230_000, 14_270_000,
                          18_100_000, 21_074_000, 21_250_000, 24_915_000,
                          28_074_000, 28_500_000, 50_313_000, 144_174_000,
                          145_500_000, 145_725_000, 433_500_000)]
        for _ in range(120):
            base = rnd.choice((3_600_000, 7_000_000, 14_000_000, 21_000_000))
            self.stations.append((base + rnd.randint(0, 300) * 1000, rnd.randint(2, 10)))

    # -- transport interface -------------------------------------------------
    def write(self, data: bytes) -> None:
        if len(data) != P.CMD_LEN:
            return
        self._out += self._handle(data)

    def read(self, n: int) -> bytes:
        time.sleep(0.005)  # a real radio takes ~60 ms; keep demo snappy
        chunk, self._out = bytes(self._out[:n]), self._out[n:]
        return chunk

    def reset_input(self) -> None:
        self._out.clear()

    def close(self) -> None:
        pass

    # -- radio behaviour -----------------------------------------------------
    def _transmitting(self) -> bool:
        if not self.auto_tx:
            return False
        now = time.monotonic()
        if now >= self._next_tx and now >= self._tx_until:
            self._tx_until = now + random.uniform(3, 6)
            self._next_tx = self._tx_until + random.uniform(20, 40)
        return now < self._tx_until

    def _signal(self, t: float) -> int:
        best = 1 + random.random() * 1.5            # band noise
        for f, strength in self.stations:
            off = abs(self.freq_hz - f)
            if off < 3000:
                best = max(best, strength * (1 - off / 3000) + math.sin(t / 3 + f) * 1.5)
        return max(0, min(15, int(best + random.uniform(-0.7, 0.7))))

    def _handle(self, c: bytes) -> bytes:
        op = c[4]
        t = time.monotonic() - self._t0
        tx = self._transmitting()

        if op == P.OP_READ_FREQ_MODE:
            return bytes(P.freq_to_bcd(self.freq_hz)) + bytes((self.mode_byte,))

        if op == P.OP_READ_RX_STATUS:
            s = self._signal(t)
            squelch = 0x80 if s < 3 else 0x00
            return bytes((squelch | s,))

        if op == P.OP_READ_TX_STATUS:
            if not tx:
                return b"\xff"
            po = max(0, min(15, int(9 + 4 * math.sin(t * 4) + random.uniform(-2, 2))))
            return bytes((po | (0x20 if self.split else 0),))

        if op == P.OP_READ_TX_METERS:
            if not tx:
                return b"\x00"
            pwr = max(0, min(15, int(9 + 4 * math.sin(t * 4))))
            alc = max(0, min(15, int(3 + 3 * math.sin(t * 5))))
            swr = 2
            mod = max(0, min(15, int(7 + 6 * math.sin(t * 6))))
            return bytes((pwr << 4 | alc, swr << 4 | mod))

        if op == P.OP_READ_EEPROM:
            addr = c[0] << 8 | c[1]
            mem = {P.EEPROM_VFO: 0x01 if self.vfo_b else 0x00,
                   P.EEPROM_SPLIT: 0x80 if self.split else 0x00,
                   P.EEPROM_DIG_MODE: self.dig_submode << 5}
            return bytes((mem.get(addr, 0), mem.get(addr + 1, 0)))

        if op == P.OP_SET_FREQ:
            self.freq_hz = P.bcd_to_freq(c[:4])
        elif op == P.OP_SET_MODE:
            self.mode_byte = c[0]
        elif op == P.OP_TOGGLE_VFO:
            (self.freq_hz, self.mode_byte), self.other_vfo = \
                self.other_vfo, (self.freq_hz, self.mode_byte)
            self.vfo_b = not self.vfo_b
        elif op in (P.OP_SPLIT_ON, P.OP_SPLIT_OFF):
            self.split = op == P.OP_SPLIT_ON
        return b"\x00"
