"""
Radio: talks to a transport using protocol.py, and keeps a RadioState fresh.

Polling order each cycle (this is also the loop an Arduino would run):
  1. 0xF7 read TX status   -> are we transmitting?
  2a. if TX: 0xBD read TX meters (power / ALC / SWR / MOD)
  2b. if RX: 0xE7 read RX status (S-meter, squelch)
  3. 0x03 read frequency + mode
  4. about once a second, in RX only: EEPROM reads for VFO A/B, split and
     the DIG sub-mode (0xBB, read-only)
E7 is only valid in RX and BD only in TX, hence the branch.

Writes are limited to ALLOWED_WRITE_OPS: frequency, mode, VFO A/B, split,
clarifier, repeater shift/offset and CTCSS. PTT, power on/off, lock and
EEPROM writes are refused by _send() whatever asks for them.

Everything that touches the serial port runs on the Poller thread: the GUI,
the rig server and the band sweep queue work for it, so reads and writes
never collide.
"""

import queue
import threading
import time
from concurrent.futures import Future
from typing import Callable, Optional

from . import protocol as P
from .bands import is_tunable

ALLOWED_WRITE_OPS = {
    P.OP_SET_FREQ, P.OP_SET_MODE, P.OP_TOGGLE_VFO, P.OP_SPLIT_ON,
    P.OP_SPLIT_OFF, P.OP_CLAR_ON, P.OP_CLAR_OFF, P.OP_SET_CLAR_FREQ,
    P.OP_RPT_SHIFT, P.OP_SET_RPT_OFFSET, P.OP_SET_TONE_MODE,
    P.OP_SET_CTCSS_TONE,
}
READ_OPS = {P.OP_READ_FREQ_MODE, P.OP_READ_RX_STATUS, P.OP_READ_TX_STATUS,
            P.OP_READ_TX_METERS, P.OP_READ_EEPROM}


class Radio:
    def __init__(self, transport, use_tx_meters: bool = True):
        self.t = transport
        self.use_tx_meters = use_tx_meters
        self._lock = threading.Lock()
        self._eeprom_ok = True       # some rigs don't answer 0xBB; stop asking
        self._slow = {"vfo": None, "split": None, "dig": None, "t": 0.0}

    # -- low level -------------------------------------------------------------
    def _query(self, command: bytes, reply_len: int) -> bytes:
        if command[4] not in READ_OPS:
            raise PermissionError(f"not a read command: {command.hex(' ')}")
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

    def read_eeprom(self, addr: int) -> Optional[int]:
        if not self._eeprom_ok:
            return None
        r = self._query(P.cmd_read_eeprom(addr), 2)
        if len(r) != 2:
            self._eeprom_ok = False
            return None
        return r[addr % 2]

    def _read_slow(self, mode: str):
        """VFO / split / DIG sub-mode from EEPROM, about once a second."""
        now = time.monotonic()
        if now - self._slow["t"] < 1.0:
            return
        self._slow["t"] = now
        v = self.read_eeprom(P.EEPROM_VFO)
        if v is not None:
            self._slow["vfo"] = "B" if v & 0x01 else "A"
        s = self.read_eeprom(P.EEPROM_SPLIT)
        if s is not None:
            self._slow["split"] = bool(s & 0x80)
        if mode == "DIG":
            d = self.read_eeprom(P.EEPROM_DIG_MODE)
            if d is not None and (d >> 5) < len(P.DIG_SUBMODES):
                self._slow["dig"] = P.DIG_SUBMODES[d >> 5]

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
        if not s.tx.transmitting:
            self._read_slow(s.freq_mode.mode)
        s.vfo = self._slow["vfo"]
        s.split = s.tx.split if s.tx.transmitting else self._slow["split"]
        s.dig_submode = self._slow["dig"] if s.freq_mode.mode == "DIG" else None
        return s

    def force_slow_refresh(self):
        self._slow["t"] = 0.0

    # -- control -----------------------------------------------------------------
    def set_frequency(self, freq_hz: int) -> None:
        if not is_tunable(freq_hz):
            raise ValueError(f"{freq_hz} Hz is outside the FT-897's range")
        self._send(P.cmd_set_freq(freq_hz))

    def set_mode(self, mode: str) -> None:
        self._send(P.cmd_set_mode(mode))
        self.force_slow_refresh()

    def toggle_vfo(self) -> None:
        self._send(P.cmd_toggle_vfo())
        self.force_slow_refresh()

    def set_split(self, on: bool) -> None:
        self._send(P.cmd_split(on))
        self.force_slow_refresh()

    def set_clarifier(self, on: bool, offset_hz: Optional[int] = None) -> None:
        if offset_hz is not None:
            self._send(P.cmd_set_clar_offset(offset_hz))
        self._send(P.cmd_clar(on))

    def set_repeater(self, shift: str, offset_hz: int = 0,
                     ctcss_hz: Optional[float] = None) -> None:
        """shift: '+', '-' or 'simplex'. ctcss_hz None/0 turns tones off."""
        self._send(P.cmd_set_rpt_shift(shift))
        if shift != "simplex" and offset_hz:
            self._send(P.cmd_set_rpt_offset(offset_hz))
        if ctcss_hz:
            self._send(P.cmd_set_ctcss_tone(ctcss_hz))
            self._send(P.cmd_set_tone_mode("ctcss_enc"))
        else:
            self._send(P.cmd_set_tone_mode("off"))

    def close(self) -> None:
        self.t.close()


class Poller(threading.Thread):
    """Background thread that owns the radio. Polls it and hands each
    RadioState to a callback (on this thread, so GUIs should queue it).

    Other threads ask for things in two ways:
      request(kind, value)  - fire and forget, latest wins (tuning knob)
      submit(fn)            - run fn(radio) here, returns a Future
    """

    def __init__(self, radio: Radio, on_state: Callable[[P.RadioState], None],
                 interval: float = 0.15):
        super().__init__(daemon=True)
        self.radio = radio
        self.on_state = on_state
        self.interval = interval
        self.latest: Optional[P.RadioState] = None
        self.latest_t = 0.0
        self._stop_evt = threading.Event()
        self._wake = threading.Event()
        self._pending = {}
        self._pending_lock = threading.Lock()
        self._jobs = queue.Queue()
        self.on_error = None

    def request(self, kind: str, value) -> None:
        """Queue a change ("freq" or "mode"). Only the latest of each kind is
        sent, so spinning the mouse wheel doesn't queue up hundreds of writes."""
        with self._pending_lock:
            self._pending[kind] = value
        self._wake.set()

    def submit(self, fn) -> Future:
        fut = Future()
        self._jobs.put((fn, fut))
        self._wake.set()
        return fut

    def _send_pending(self):
        with self._pending_lock:
            todo, self._pending = self._pending, {}
        for kind in ("mode", "freq"):  # mode first: it can nudge the frequency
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

    def _run_jobs(self):
        while True:
            try:
                fn, fut = self._jobs.get_nowait()
            except queue.Empty:
                return
            if fut.set_running_or_notify_cancel():
                try:
                    fut.set_result(fn(self.radio))
                except Exception as e:
                    fut.set_exception(e)

    def run(self):
        fails = 0
        while not self._stop_evt.is_set():
            self._send_pending()
            self._run_jobs()
            try:
                state = self.radio.poll()
                fails = 0
            except Exception as e:  # timeouts, bad BCD, unplugged lead...
                fails += 1
                state = P.RadioState(connected=False, error=str(e))
                if fails > 3:
                    time.sleep(1.0)  # back off; the radio may be switched off
            self.latest, self.latest_t = state, time.monotonic()
            self.on_state(state)
            self._wake.wait(self.interval)
            self._wake.clear()

    def stop(self):
        self._stop_evt.set()
        self._wake.set()
        while True:  # fail anything still waiting so callers don't hang
            try:
                _, fut = self._jobs.get_nowait()
            except queue.Empty:
                break
            fut.cancel()
