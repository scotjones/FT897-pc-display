"""
Radio: talks to a transport using protocol.py, and keeps a RadioState fresh.

Polling order each cycle (this is also the loop an Arduino would run):
  1. 0xF7 read TX status   -> are we transmitting?
  2a. if TX: 0xBD read TX meters (power / ALC / SWR / MOD)
  2b. if RX: 0xE7 read RX status (S-meter, squelch)
  3. 0x03 read frequency + mode
E7 is only valid in RX and BD only in TX, hence the branch.

Control is limited to set_frequency and set_mode. Any other write (PTT,
power, EEPROM...) is refused by _send(). The GUI queues changes on the Poller,
which sends them between polls so reads and writes never collide.
"""

import threading
import time
from typing import Callable, Optional

from . import protocol as P
from .bands import is_tunable

# The only write commands this app will ever send. PTT, power, lock,
# EEPROM writes etc. are refused here, whatever the GUI asks for.
ALLOWED_WRITE_OPS = {P.OP_SET_FREQ, P.OP_SET_MODE}


class Radio:
    def __init__(self, transport, use_tx_meters: bool = True):
        self.t = transport
        self.use_tx_meters = use_tx_meters
        self._lock = threading.Lock()

    # -- low level -------------------------------------------------------------
    def _query(self, command: bytes, reply_len: int) -> bytes:
        with self._lock:
            self.t.reset_input()
            self.t.write(command)
            return self.t.read(reply_len)

    def _send(self, command: bytes) -> None:
        if len(command) != P.CMD_LEN or command[4] not in ALLOWED_WRITE_OPS:
            raise PermissionError(f"refusing to send {command.hex(' ')}")
        with self._lock:
            self.t.reset_input()
            self.t.write(command)
            self.t.read(1)  # ack byte; ignore if it never comes

    # -- reads -----------------------------------------------------------------
    def read_freq_mode(self) -> P.FreqMode:
        r = self._query(P.cmd_read_freq_mode(), 5)
        return P.decode_freq_mode(r)

    def read_rx_status(self) -> P.RxStatus:
        r = self._query(P.cmd_read_rx_status(), 1)
        if len(r) != 1:
            raise TimeoutError("no reply to RX status (0xE7)")
        return P.decode_rx_status(r[0])

    def read_tx_status(self) -> P.TxStatus:
        r = self._query(P.cmd_read_tx_status(), 1)
        if len(r) != 1:
            raise TimeoutError("no reply to TX status (0xF7)")
        return P.decode_tx_status(r[0])

    def read_tx_meters(self) -> Optional[P.TxMeters]:
        r = self._query(P.cmd_read_tx_meters(), 2)
        return P.decode_tx_meters(r)

    def poll(self) -> P.RadioState:
        s = P.RadioState(connected=True)
        s.tx = self.read_tx_status()
        s.raw_log["F7"] = bytes((s.tx.raw,))
        if s.tx.transmitting:
            if self.use_tx_meters:
                s.meters = self.read_tx_meters()
                if s.meters:
                    s.raw_log["BD"] = s.meters.raw
        else:
            s.rx = self.read_rx_status()
            s.raw_log["E7"] = bytes((s.rx.raw,))
        s.freq_mode = self.read_freq_mode()
        s.raw_log["03"] = s.freq_mode.raw
        return s

    # -- control: frequency and mode only ---------------------------------------
    def set_frequency(self, freq_hz: int) -> None:
        if not is_tunable(freq_hz):
            raise ValueError(f"{freq_hz} Hz is outside the FT-897's range")
        self._send(P.cmd_set_freq(freq_hz))

    def set_mode(self, mode: str) -> None:
        self._send(P.cmd_set_mode(mode))

    def close(self) -> None:
        self.t.close()


class Poller(threading.Thread):
    """Background thread: polls the radio and hands each RadioState to a
    callback. The callback runs on this thread, so GUIs should queue it."""

    def __init__(self, radio: Radio, on_state: Callable[[P.RadioState], None],
                 interval: float = 0.15):
        super().__init__(daemon=True)
        self.radio = radio
        self.on_state = on_state
        self.interval = interval
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._pending = {}           # "freq"/"mode" -> latest value wanted
        self._pending_lock = threading.Lock()
        self.on_error = None         # optional callback(str) for failed writes

    def request(self, kind: str, value) -> None:
        """Queue a change ("freq" or "mode"). Only the latest of each kind is
        sent, so spinning the mouse wheel doesn't queue up hundreds of writes."""
        with self._pending_lock:
            self._pending[kind] = value
        self._wake.set()

    def _send_pending(self):
        with self._pending_lock:
            todo, self._pending = self._pending, {}
        # Mode first: changing mode can nudge the frequency on some rigs
        for kind in ("mode", "freq"):
            if kind not in todo:
                continue
            try:
                if kind == "mode":
                    self.radio.set_mode(todo[kind])
                else:
                    self.radio.set_frequency(todo[kind])
            except Exception as e:
                if self.on_error:
                    self.on_error(f"{kind} change failed: {e}")

    def run(self):
        fails = 0
        while not self._stop.is_set():
            self._send_pending()
            try:
                state = self.radio.poll()
                fails = 0
            except Exception as e:  # timeouts, bad BCD, unplugged lead...
                fails += 1
                state = P.RadioState(connected=False, error=str(e))
                if fails > 3:
                    time.sleep(1.0)  # back off; the radio may be switched off
            self.on_state(state)
            self._wake.wait(self.interval)
            self._wake.clear()

    def stop(self):
        self._stop.set()
        self._wake.set()
