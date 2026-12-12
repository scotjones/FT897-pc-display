"""Pop-up windows: favourites, band sweep, and the compact always-on-top meter."""

import json
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from ft897cat import protocol as P
from ft897cat.bands import BANDS, band_index
from .widgets import (BG, GREEN, LCD, MUTED, PANEL, SEG_OFF, TEXT, GradientBar,
                      PillButton, gradient_colour)

DEFAULT_FAVOURITES = [
    {"name": "FT8 40m", "freq": 7_074_000, "mode": "DIG"},
    {"name": "FT8 20m", "freq": 14_074_000, "mode": "DIG"},
    {"name": "FT8 15m", "freq": 21_074_000, "mode": "DIG"},
    {"name": "FT8 10m", "freq": 28_074_000, "mode": "DIG"},
    {"name": "FT8 6m", "freq": 50_313_000, "mode": "DIG"},
    {"name": "FT8 2m", "freq": 144_174_000, "mode": "DIG"},
    {"name": "2m FM calling", "freq": 145_500_000, "mode": "FM"},
    {"name": "70cm FM calling", "freq": 433_500_000, "mode": "FM"},
    {"name": "40m SSB QRP", "freq": 7_090_000, "mode": "LSB"},
]


class Favourites:
    """Stored in favourites.json next to the app. Each entry:
    {"name", "freq", "mode", optional "shift": "+"/"-", "offset": Hz,
     "ctcss": Hz}"""

    def __init__(self, path: Path):
        self.path = path
        self.items = self._load()

    def _load(self):
        try:
            return json.loads(self.path.read_text())
        except Exception:
            return list(DEFAULT_FAVOURITES)

    def save(self):
        self.path.write_text(json.dumps(self.items, indent=2))


class FavouritesWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Favourites")
        self.configure(bg=BG)
        self.f = app.ui_font
        self.list = tk.Listbox(self, width=46, height=14, bg=PANEL, fg=TEXT,
                               selectbackground=LCD, selectforeground="#1a1200",
                               font=("Consolas", 10), highlightthickness=0, bd=0)
        self.list.pack(padx=10, pady=10, fill="both", expand=True)
        self.list.bind("<Double-Button-1>", lambda e: self.go())
        row = tk.Frame(self, bg=BG)
        row.pack(fill="x", padx=10, pady=(0, 10))
        for text, cmd in (("Go", self.go), ("Add current", self.add),
                          ("Edit", self.edit), ("Delete", self.delete),
                          ("Up", lambda: self.move(-1)), ("Down", lambda: self.move(1))):
            ttk.Button(row, text=text, command=cmd).pack(side="left", padx=2)
        self.refresh()

    def refresh(self):
        self.list.delete(0, "end")
        for f in self.app.favs.items:
            extra = ""
            if f.get("shift") in ("+", "-"):
                extra = f"  rpt {f['shift']}{f.get('offset', 0) / 1e3:g}k"
            if f.get("ctcss"):
                extra += f"  T{f['ctcss']:g}"
            self.list.insert("end", f"{f['name']:<20} {P.format_freq(f['freq'])}  {f['mode']}{extra}")

    def _sel(self):
        s = self.list.curselection()
        return s[0] if s else None

    def go(self):
        i = self._sel()
        if i is not None:
            self.app.recall_favourite(self.app.favs.items[i])

    def add(self):
        st = self.app.last_state
        if not st or not st.freq_mode:
            messagebox.showinfo("Favourites", "Connect to the radio first.", parent=self)
            return
        fm = st.freq_mode
        mode = "FMN" if fm.mode == "FM" and fm.narrow else fm.mode
        entry = {"name": f"{P.format_freq(fm.freq_hz)} {mode}", "freq": fm.freq_hz, "mode": mode}
        if FavEditor(self, entry).result:
            self.app.favs.items.append(entry)
            self.app.favs.save()
            self.refresh()

    def edit(self):
        i = self._sel()
        if i is not None and FavEditor(self, self.app.favs.items[i]).result:
            self.app.favs.save()
            self.refresh()

    def delete(self):
        i = self._sel()
        if i is not None:
            del self.app.favs.items[i]
            self.app.favs.save()
            self.refresh()

    def move(self, d):
        i = self._sel()
        items = self.app.favs.items
        if i is None or not 0 <= i + d < len(items):
            return
        items[i], items[i + d] = items[i + d], items[i]
        self.app.favs.save()
        self.refresh()
        self.list.selection_set(i + d)


class FavEditor(tk.Toplevel):
    """Name, frequency, mode, and optional repeater shift / offset / CTCSS."""

    MODES = ["LSB", "USB", "CW", "CWR", "AM", "FM", "FMN", "DIG", "PKT"]

    def __init__(self, parent, entry):
        super().__init__(parent)
        self.title("Favourite")
        self.entry = entry
        self.result = False
        self.transient(parent)
        g = dict(padx=6, pady=4, sticky="w")
        self.v_name = tk.StringVar(value=entry.get("name", ""))
        self.v_freq = tk.StringVar(value=f"{entry['freq'] / 1e6:.5f}")
        self.v_mode = tk.StringVar(value=entry.get("mode", "USB"))
        self.v_shift = tk.StringVar(value=entry.get("shift", "none"))
        self.v_off = tk.StringVar(value=f"{entry.get('offset', 600_000) / 1e3:g}")
        tone = entry.get("ctcss")
        self.v_tone = tk.StringVar(value=f"{tone:g}" if tone else "off")
        rows = [("Name", ttk.Entry(self, textvariable=self.v_name, width=24)),
                ("Frequency MHz", ttk.Entry(self, textvariable=self.v_freq, width=12)),
                ("Mode", ttk.Combobox(self, textvariable=self.v_mode, values=self.MODES,
                                      state="readonly", width=8)),
                ("Repeater shift", ttk.Combobox(self, textvariable=self.v_shift,
                                                values=["none", "+", "-"], state="readonly", width=8)),
                ("Offset kHz", ttk.Entry(self, textvariable=self.v_off, width=8)),
                ("CTCSS tone", ttk.Combobox(self, textvariable=self.v_tone, state="readonly", width=8,
                                            values=["off"] + [f"{t:g}" for t in P.CTCSS_TONES]))]
        for r, (lab, w) in enumerate(rows):
            ttk.Label(self, text=lab).grid(row=r, column=0, **g)
            w.grid(row=r, column=1, **g)
        ttk.Label(self, text="UK 2m repeaters: -600 kHz.  UK 70cm: usually +1.6 MHz or -7.6 MHz.",
                  foreground="#666").grid(row=len(rows), column=0, columnspan=2, **g)
        b = ttk.Frame(self)
        b.grid(row=len(rows) + 1, column=0, columnspan=2, pady=8)
        ttk.Button(b, text="Save", command=self.ok).pack(side="left", padx=4)
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        self.grab_set()
        self.wait_window(self)

    def ok(self):
        try:
            freq = int(round(float(self.v_freq.get().replace(",", ".")) * 1e6))
            off = int(round(float(self.v_off.get() or 0) * 1e3))
        except ValueError:
            messagebox.showerror("Favourite", "Frequency and offset need to be numbers.", parent=self)
            return
        e = self.entry
        e.update(name=self.v_name.get().strip() or P.format_freq(freq), freq=freq,
                 mode=self.v_mode.get())
        for k in ("shift", "offset", "ctcss"):
            e.pop(k, None)
        if self.v_shift.get() in ("+", "-"):
            e["shift"], e["offset"] = self.v_shift.get(), off
        if self.v_tone.get() != "off":
            e["ctcss"] = float(self.v_tone.get())
        self.result = True
        self.destroy()


class SweepWindow(tk.Toplevel):
    """Steps across a range in RX, reads the S-meter at each step, plots it,
    then puts the radio back where it was. Click the plot to tune there."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("Band sweep")
        self.configure(bg=BG)
        self.f = app.ui_font
        self.results = []
        self._stop = threading.Event()
        self._running = False
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=10, pady=8)
        st = app.last_state
        bi = band_index(st.freq_mode.freq_hz) if st and st.freq_mode else None
        here = st.freq_mode.freq_hz if st and st.freq_mode else 7_100_000
        lo, hi = (BANDS[bi][1], BANDS[bi][2]) if bi is not None else (here - 100_000, here + 100_000)
        if hi - lo > 500_000:   # big VHF/UHF bands: sweep 200 kHz around here
            lo, hi = max(lo, here - 100_000), min(hi, here + 100_000)
        self.v_lo = tk.StringVar(value=f"{lo / 1e6:.3f}")
        self.v_hi = tk.StringVar(value=f"{hi / 1e6:.3f}")
        self.v_step = tk.StringVar(value="1")
        for lab, var, w in (("From MHz", self.v_lo, 10), ("To MHz", self.v_hi, 10),
                            ("Step kHz", self.v_step, 6)):
            tk.Label(top, text=lab, bg=BG, fg=TEXT).pack(side="left", padx=(8, 2))
            ttk.Entry(top, textvariable=var, width=w).pack(side="left")
        self.btn = ttk.Button(top, text="Start", command=self.toggle)
        self.btn.pack(side="left", padx=10)
        self.status = tk.Label(top, text="", bg=BG, fg=TEXT)
        self.status.pack(side="left")
        self.cv = tk.Canvas(self, width=820, height=300, bg=PANEL, highlightthickness=0)
        self.cv.pack(padx=10, pady=(0, 10))
        self.cv.bind("<Button-1>", self.click_tune)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.draw()

    def toggle(self):
        if self._running:
            self._stop.set()
            return
        if not self.app.can_control():
            self.status.configure(text="Tick Control first (and be in receive).")
            return
        try:
            lo = int(float(self.v_lo.get()) * 1e6)
            hi = int(float(self.v_hi.get()) * 1e6)
            step = int(float(self.v_step.get()) * 1e3)
            assert lo < hi and step >= 100 and (hi - lo) / step <= 2000
        except Exception:
            self.status.configure(text="Check the range (max 2000 steps).")
            return
        self.lo, self.hi = lo, hi
        self.results = []
        self._stop.clear()
        self._running = True
        self.btn.configure(text="Stop")
        self.app.poller.submit(lambda r: self._sweep(r, lo, hi, step))

    def _sweep(self, radio, lo, hi, step):
        """Runs on the poller thread, so normal polling pauses meanwhile."""
        orig = radio.read_freq_mode()
        try:
            f, n = lo, 0
            while f <= hi and not self._stop.is_set():
                if n % 10 == 0 and radio.read_tx_status().transmitting:
                    self.app.q.put(("sweep_msg", self, "Stopped: radio went into TX"))
                    break
                radio.set_frequency(f)
                time.sleep(0.03)  # let the AGC/S-meter settle a touch
                s = radio.read_rx_status().s_raw
                self.app.q.put(("sweep", self, (f, s)))
                f += step
                n += 1
        finally:
            radio.set_frequency(orig.freq_hz)  # put it back where it was
            self.app.q.put(("sweep_done", self, None))

    # called on the GUI thread via the app's queue
    def on_point(self, point):
        self.results.append(point)
        done = len(self.results)
        self.status.configure(text=f"{P.format_freq(point[0])}  ({done} steps)")
        if done % 5 == 0:
            self.draw()

    def on_done(self):
        self._running = False
        self.btn.configure(text="Start")
        self.status.configure(text=f"Done: {len(self.results)} steps. Click a peak to tune to it.")
        self.draw()

    def draw(self):
        c = self.cv
        c.delete("all")
        W, H = 820, 300
        l, r, t, b = 40, W - 10, 10, H - 28
        for v, lab in ((1, "1"), (5, "5"), (9, "9"), (11, "+20"), (15, "+60")):
            y = b - (b - t) * v / 15
            c.create_line(l, y, r, y, fill="#222b33")
            c.create_text(l - 4, y, text=lab, anchor="e", fill="#8b97a3", font=(self.f, 8))
        if not self.results:
            c.create_text(W / 2, H / 2, text="Press Start to sweep. The radio goes back to "
                          "its frequency afterwards.", fill=MUTED, font=(self.f, 11))
            return
        lo, hi = self.lo, self.hi
        xof = lambda f: l + (r - l) * (f - lo) / (hi - lo)
        bw = max(1, (r - l) / max(1, (hi - lo) / max(1, self.results[1][0] - self.results[0][0]
                                                      if len(self.results) > 1 else 1)))
        for f, s in self.results:
            x = xof(f)
            col = gradient_colour(s, 9, 11)
            c.create_rectangle(x, b - (b - t) * s / 15, x + bw, b, outline="",
                               fill="#%02x%02x%02x" % col)
        for i in range(6):
            f = lo + (hi - lo) * i / 5
            c.create_text(xof(f), b + 14, text=f"{f / 1e6:.3f}", fill="#8b97a3", font=(self.f, 8))

    def click_tune(self, e):
        if not self.results or self._running:
            return
        l, r = 40, 810
        f = self.lo + (self.hi - self.lo) * (e.x - l) / (r - l)
        self.app.request_freq(round(f / 100) * 100)

    def close(self):
        self._stop.set()
        self.destroy()


class MiniMeter(tk.Toplevel):
    """Compact always-on-top strip: frequency, mode and the S/PO bar."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title("FT-897")
        self.configure(bg=PANEL)
        self.attributes("-topmost", True)
        self.resizable(False, False)
        f = app.ui_font
        row = tk.Frame(self, bg=PANEL)
        row.pack(fill="x", padx=8, pady=(6, 0))
        self.txrx = tk.Label(row, text="RX", bg="#1f7a4a", fg="white",
                             font=(f, 10, "bold"), width=3)
        self.txrx.pack(side="left")
        self.freq = tk.Label(row, text="--.---.--", bg=PANEL, fg=LCD,
                             font=(app.big_font, 20, "bold"))
        self.freq.pack(side="left", padx=8)
        self.mode = tk.Label(row, text="", bg=PANEL, fg=LCD, font=(app.big_font, 12, "bold"))
        self.mode.pack(side="left")
        self.bar = GradientBar(self, "S", f, width=340, height=26, bar_h=10,
                               warn_at=9, red_at=11)
        self.bar.pack(padx=4, pady=(2, 6))
        geo = app.settings.get("mini_geometry")
        if geo:
            self.geometry(geo)
        self.protocol("WM_DELETE_WINDOW", self.close)

    def show(self, st, freq_text, mode_text):
        tx = st.tx and st.tx.transmitting
        self.txrx.configure(text="TX" if tx else "RX", bg="#c0392b" if tx else "#1f7a4a")
        self.freq.configure(text=freq_text)
        self.mode.configure(text=mode_text)
        if tx:
            po = st.meters.power if st.meters else st.tx.po_raw
            self.bar.set(po, f"PO {po}")
        elif st.rx:
            self.bar.set(st.rx.s_raw, st.rx.s_text)

    def close(self):
        self.app.settings["mini_geometry"] = self.geometry()
        self.app.mini = None
        self.destroy()
