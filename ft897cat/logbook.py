"""
Activity log: writes where you've been listening and when you transmitted,
to CSV (for spreadsheets) and ADIF (for loggers), one file per day in UTC.

A "dwell" entry is written once you've stayed on a frequency/mode for
DWELL_S seconds. A "TX" entry is written when a transmission ends, with its
length. There's no callsign (the radio doesn't know who you worked), so the
ADIF records carry the details in COMMENT; loggers will usually ask you to
fill in CALL when importing.
"""

import csv
import datetime as dt
import os
import time

from .bands import BANDS, band_index

DWELL_S = 10

ADIF_MODE = {"LSB": ("SSB", "LSB"), "USB": ("SSB", "USB"), "CW": ("CW", None),
             "CWR": ("CW", None), "AM": ("AM", None), "FM": ("FM", None),
             "FMN": ("FM", None), "WFM": ("FM", None), "DIG": ("DATA", None),
             "PKT": ("PKT", None)}


def _band_name(freq_hz):
    i = band_index(freq_hz)
    return BANDS[i][0] if i is not None else ""


def adif_field(name, value):
    value = str(value)
    return f"<{name}:{len(value)}>{value} "


class ActivityLog:
    def __init__(self, folder):
        self.folder = folder
        self._cur = None          # (freq, mode)
        self._since = 0.0
        self._logged = False
        self._s_peak = 0
        self._tx_start = None
        self._tx_freq_mode = None
        self.count = 0

    def _paths(self, when):
        os.makedirs(self.folder, exist_ok=True)
        day = when.strftime("%Y-%m-%d")
        return (os.path.join(self.folder, f"activity-{day}.csv"),
                os.path.join(self.folder, f"activity-{day}.adi"))

    def _write(self, kind, freq_hz, mode, extra, when=None):
        when = when or dt.datetime.now(dt.timezone.utc)
        csv_path, adi_path = self._paths(when)
        new_csv = not os.path.exists(csv_path)
        with open(csv_path, "a", newline="") as f:
            w = csv.writer(f)
            if new_csv:
                w.writerow(["utc_date", "utc_time", "type", "freq_mhz", "band", "mode", "detail"])
            w.writerow([when.strftime("%Y-%m-%d"), when.strftime("%H:%M:%S"), kind,
                        f"{freq_hz / 1e6:.5f}", _band_name(freq_hz), mode, extra])
        new_adi = not os.path.exists(adi_path)
        with open(adi_path, "a") as f:
            if new_adi:
                f.write("FT-897 PC Display activity log\n"
                        + adif_field("ADIF_VER", "3.1.4")
                        + adif_field("PROGRAMID", "FT897-PC-Display") + "<EOH>\n")
            amode, sub = ADIF_MODE.get(mode, (mode, None))
            rec = (adif_field("QSO_DATE", when.strftime("%Y%m%d"))
                   + adif_field("TIME_ON", when.strftime("%H%M%S"))
                   + adif_field("FREQ", f"{freq_hz / 1e6:.6f}")
                   + adif_field("BAND", _band_name(freq_hz).upper() or "")
                   + adif_field("MODE", amode))
            if sub:
                rec += adif_field("SUBMODE", sub)
            rec += adif_field("COMMENT", f"{kind}: {extra}") + "<EOR>\n"
            f.write(rec)
        self.count += 1

    def update(self, state):
        """Feed every RadioState here."""
        if not state.connected or not state.freq_mode:
            return
        fm = state.freq_mode
        mode = "FMN" if fm.mode == "FM" and fm.narrow else fm.mode
        key = (fm.freq_hz, mode)
        now = time.monotonic()
        tx = bool(state.tx and state.tx.transmitting)

        if tx and self._tx_start is None:
            self._tx_start, self._tx_freq_mode = now, key
        elif not tx and self._tx_start is not None:
            secs = now - self._tx_start
            if secs >= 1:
                self._write("TX", self._tx_freq_mode[0], self._tx_freq_mode[1],
                            f"transmitted for {secs:.0f} s")
            self._tx_start = None

        if key != self._cur:
            self._cur, self._since, self._logged, self._s_peak = key, now, False, 0
        if state.rx:
            self._s_peak = max(self._s_peak, state.rx.s_raw)
        if not self._logged and now - self._since >= DWELL_S:
            self._logged = True
            self._write("Listening", key[0], key[1], f"peak {_s_text(self._s_peak)}")


def _s_text(raw):
    return f"S{raw}" if raw <= 9 else f"S9+{(raw - 9) * 10}"
