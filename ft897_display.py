"""
FT-897 PC Display
=================
Shows frequency, mode, S-meter and (while transmitting) power / ALC / SWR /
MOD from a Yaesu FT-897 over its CAT port.

    python ft897_display.py            # normal, pick port in the window
    python ft897_display.py --demo     # no radio needed
    python ft897_display.py --port COM5 --baud 9600

Only uses Tkinter (bundled with Python on Windows) plus pyserial.
"""

import argparse
import json
import queue
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import ttk

from ft897cat import protocol as P
from ft897cat import bands as B
from ft897cat.radio import Poller, Radio
from ft897cat.transport import SerialTransport, SimulatedFT897, list_serial_ports

SETTINGS_FILE = Path(__file__).with_name("settings.json")
BAUDS = ("4800", "9600", "38400")
DEMO_PORT = "DEMO (simulated radio)"

BG = "#101418"
PANEL = "#1a2027"
LCD = "#ffb000"       # amber, as nature intended
DIM = "#4a3a10"
TEXT = "#c8d0d8"
GREEN = "#3ddc84"
RED = "#ff4d4d"
SEG_OFF = "#263038"


def load_settings():
    try:
        return json.loads(SETTINGS_FILE.read_text())
    except Exception:
        return {}


def save_settings(d):
    try:
        SETTINGS_FILE.write_text(json.dumps(d, indent=2))
    except Exception:
        pass


def pick_font(root, *candidates):
    """First installed font family from the list (Windows names first)."""
    have = set(tkfont.families(root))
    for name in candidates:
        if name in have:
            return name
    return "TkDefaultFont"


def rounded_rect(canvas, x1, y1, x2, y2, r, left=True, right=True, **kw):
    """Pill/rounded rectangle. A square end is made by tripling its corner
    points, which stops Tk's spline from smoothing them."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []
    # top-left, top-right, bottom-right, bottom-left (clockwise)
    pts += ([x1, y1 + r, x1, y1, x1 + r, y1] if left else [x1, y1] * 3)
    pts += ([x2 - r, y1, x2, y1, x2, y1 + r] if right else [x2, y1] * 3)
    pts += ([x2, y2 - r, x2, y2, x2 - r, y2] if right else [x2, y2] * 3)
    pts += ([x1 + r, y2, x1, y2, x1, y2 - r] if left else [x1, y2] * 3)
    return canvas.create_polygon(pts, smooth=True, **kw)


class BarMeter(tk.Canvas):
    """A smooth, rounded bar meter that glides between readings.

    value is 0..15 (the radio's meter resolution). Readings above split_at
    are drawn in hi_colour (e.g. S9+ or high SWR).
    """

    def __init__(self, master, label, fonts, scale_marks=None, width=560,
                 height=50, colour=None, hi_colour=None, split_at=None, peak=False):
        super().__init__(master, width=width, height=height, bg=PANEL,
                         highlightthickness=0)
        self.f = fonts
        self.n = 15
        self.colour = colour or GREEN
        self.hi_colour = hi_colour or self.colour
        self.split_at = split_at
        self.peak_enabled = peak
        self.peak = 0.0
        self.peak_t = 0.0
        self.shown = 0.0       # what's drawn now (animated)
        self.target = 0.0      # latest reading
        self.text = ""
        self.x0, self.x1 = 64, width - 76
        self.bar_h = 14 if height >= 46 else 10
        self.y0 = 10
        self.y1 = self.y0 + self.bar_h
        self.create_text(10, self.y0 + self.bar_h / 2, text=label, anchor="w",
                         fill=TEXT, font=(self.f, 11, "bold"))
        rounded_rect(self, self.x0, self.y0, self.x1, self.y1, self.bar_h / 2,
                     fill=SEG_OFF, outline="")
        for idx, text in (scale_marks or {}).items():
            x = self._x(idx)
            self.create_line(x, self.y1 + 2, x, self.y1 + 6, fill="#55616d")
            self.create_text(x, self.y1 + 14, text=text, fill="#8b97a3",
                             font=(self.f, 8))
        self.fill_items = []
        self.peak_item = self.create_line(0, 0, 0, 0, fill="white", width=2,
                                          state="hidden", capstyle="round")
        self.value_txt = self.create_text(self.x1 + 12, self.y0 + self.bar_h / 2,
                                          text="", anchor="w", fill=TEXT,
                                          font=(self.f, 10))
        self._animate()

    def _x(self, v):
        return self.x0 + (self.x1 - self.x0) * v / self.n

    def clear(self):
        self.peak = 0.0
        self.set(0, "")

    def set(self, value, text=""):
        self.target = max(0.0, min(float(self.n), float(value)))
        self.text = text
        now = time.monotonic()
        if self.peak_enabled:
            if self.target >= self.peak:
                self.peak, self.peak_t = self.target, now
            elif now - self.peak_t > 1.2:
                self.peak = max(self.target, self.peak - 0.15)

    def _animate(self):
        # Ease towards the target: quick attack, gentler release, like a real meter
        rate = 0.45 if self.target > self.shown else 0.18
        self.shown += (self.target - self.shown) * rate
        if abs(self.target - self.shown) < 0.01:
            self.shown = self.target
        self._draw()
        self.after(30, self._animate)

    def _draw(self):
        for it in self.fill_items:
            self.delete(it)
        self.fill_items = []
        r = self.bar_h / 2
        end = self._x(self.shown)
        if self.shown > 0.05:
            end = max(end, self.x0 + 2 * r)
            if self.split_at is not None and end > self._x(self.split_at):
                sx = self._x(self.split_at)
                self.fill_items.append(rounded_rect(
                    self, self.x0, self.y0, sx, self.y1, r, right=False,
                    fill=self.colour, outline=""))
                self.fill_items.append(rounded_rect(
                    self, sx, self.y0, end, self.y1, r, left=False,
                    fill=self.hi_colour, outline=""))
            else:
                self.fill_items.append(rounded_rect(
                    self, self.x0, self.y0, end, self.y1, r,
                    fill=self.colour, outline=""))
            for it in self.fill_items:
                self.tag_lower(it, self.peak_item)
        if self.peak_enabled and self.peak > 0.3:
            px = self._x(self.peak)
            self.coords(self.peak_item, px, self.y0 + 2, px, self.y1 - 2)
            self.itemconfigure(self.peak_item, state="normal")
        else:
            self.itemconfigure(self.peak_item, state="hidden")
        self.itemconfigure(self.value_txt, text=self.text)


class FreqDisplay(tk.Canvas):
    """Frequency in a rounded font, with each digit in a fixed-width cell so
    the readout doesn't wobble as proportional digits change.

    When tuning is enabled: mouse wheel over a digit steps that digit, and a
    click on the top/bottom half of a digit steps it up/down."""

    PLACES = [10, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000, 100_000_000, 1_000_000_000]

    def __init__(self, master, family, size=60, on_tune=None):
        self.font = tkfont.Font(family=family, size=size, weight="bold")
        self.unit_font = tkfont.Font(family=family, size=size // 3, weight="bold")
        self.cw = max(self.font.measure(d) for d in "0123456789")
        self.dw = int(self.font.measure(".") * 1.1)
        self.uw = self.unit_font.measure(" MHz") + 6
        self.h = self.font.metrics("linespace") + 8
        width = 9 * self.cw + 2 * self.dw + self.uw
        super().__init__(master, width=width, height=self.h, bg=PANEL,
                         highlightthickness=0)
        self.on_tune = on_tune
        self.tuning = False
        self.items = []
        self.cells = []          # (x_left, x_right, place_value)
        self.hover = None
        self.create_text(width, self.h * 0.74, text="MHz", anchor="se",
                         fill=DIM, font=self.unit_font)
        self.marker = rounded_rect(self, 0, 0, 1, 1, 2, fill=LCD, outline="",
                                   state="hidden")
        self.set_text("--.---.--")
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<MouseWheel>", self._wheel)                     # Windows
        self.bind("<Button-4>", lambda e: self._step_at(e.x, +1))  # Linux
        self.bind("<Button-5>", lambda e: self._step_at(e.x, -1))
        self.bind("<Button-1>", self._click)

    def set_text(self, text):
        for it in self.items:
            self.delete(it)
        self.items, self.cells = [], []
        x = self.winfo_reqwidth() - self.uw
        place = 0
        for ch in reversed(text):  # right aligned, like the radio
            w = self.dw if ch == "." else self.cw
            self.items.append(self.create_text(x - w / 2, (self.h - 8) / 2, text=ch,
                                               fill=LCD, font=self.font))
            if ch.isdigit() and place < len(self.PLACES):
                self.cells.append((x - w, x, self.PLACES[place]))
                place += 1
            x -= w
        # unused leading cells are tunable too (e.g. 7 MHz -> 17 MHz)
        while place < len(self.PLACES) and x - self.cw > 0:
            self.cells.append((x - self.cw, x, self.PLACES[place]))
            x -= self.cw
            place += 1
        self._draw_marker()

    def set_tuning(self, enabled):
        self.tuning = enabled
        self.configure(cursor="sb_v_double_arrow" if enabled else "")
        self._draw_marker()

    def _cell_at(self, x):
        for x0, x1, place in self.cells:
            if x0 <= x < x1:
                return (x0, x1, place)
        return None

    def _set_hover(self, cell):
        self.hover = cell
        self._draw_marker()

    def _draw_marker(self):
        if self.tuning and self.hover:
            x0, x1, _ = self.hover
            self.coords(self.marker, *self._rr(x0 + 6, self.h - 7, x1 - 6, self.h - 3))
            self.itemconfigure(self.marker, state="normal")
        else:
            self.itemconfigure(self.marker, state="hidden")

    def _rr(self, x1, y1, x2, y2, r=2):
        return [x1, y1 + r, x1, y1, x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
                x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r]

    def _motion(self, e):
        self._set_hover(self._cell_at(e.x))

    def _step_at(self, x, direction):
        cell = self._cell_at(x)
        if self.tuning and cell and self.on_tune:
            self.on_tune(cell[2] * direction)

    def _wheel(self, e):
        self._step_at(e.x, 1 if e.delta > 0 else -1)

    def _click(self, e):
        self._step_at(e.x, 1 if e.y < self.h / 2 else -1)


class PillButton(tk.Canvas):
    """Small rounded button to match the meters."""

    def __init__(self, master, text, command, font, width=58, height=30):
        super().__init__(master, width=width, height=height, bg=PANEL,
                         highlightthickness=0, cursor="hand2")
        self.command = command
        self.enabled = True
        self.selected = False
        self.bg = rounded_rect(self, 1, 1, width - 1, height - 1, height / 2 - 1,
                               fill=SEG_OFF, outline="")
        self.label = self.create_text(width / 2, height / 2, text=text, fill=TEXT,
                                      font=(font, 10, "bold"))
        self.bind("<Button-1>", lambda e: self.enabled and self.command())
        self.bind("<Enter>", lambda e: self._paint(hover=True))
        self.bind("<Leave>", lambda e: self._paint())

    def set_text(self, text):
        self.itemconfigure(self.label, text=text)

    def set_state(self, enabled=None, selected=None):
        if enabled is not None:
            self.enabled = enabled
        if selected is not None:
            self.selected = selected
        self._paint()

    def _paint(self, hover=False):
        if self.selected:
            bg, fg = LCD, "#1a1200"
        elif hover and self.enabled:
            bg, fg = "#34414d", "white"
        else:
            bg, fg = SEG_OFF, TEXT if self.enabled else "#55616d"
        self.itemconfigure(self.bg, fill=bg)
        self.itemconfigure(self.label, fill=fg)
        self.configure(cursor="hand2" if self.enabled else "")


class App:
    def __init__(self, root, args):
        self.root = root
        self.q = queue.Queue()
        self.poller = None
        self.radio = None
        self.settings = load_settings()

        root.title("FT-897 Display")
        # Rounded first; Arial Rounded comes with Office, Segoe UI with Windows
        self.ui_font = pick_font(root, "Segoe UI Variable Display", "Segoe UI",
                                 "Nunito", "Ubuntu", "DejaVu Sans")
        self.big_font = pick_font(root, "Arial Rounded MT Bold", "Nunito",
                                  "Segoe UI Variable Display", "Segoe UI",
                                  "Ubuntu", "DejaVu Sans")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        # --- connection bar -------------------------------------------------
        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(bar, text="Port", bg=BG, fg=TEXT).pack(side="left")
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(bar, textvariable=self.port_var, width=28)
        self.port_box.pack(side="left", padx=4)
        ttk.Button(bar, text="↻", width=3, command=self.refresh_ports).pack(side="left")
        tk.Label(bar, text="Baud", bg=BG, fg=TEXT).pack(side="left", padx=(10, 0))
        self.baud_var = tk.StringVar(value=str(args.baud or self.settings.get("baud", "9600")))
        ttk.Combobox(bar, textvariable=self.baud_var, values=BAUDS, width=7,
                     state="readonly").pack(side="left", padx=4)
        self.conn_btn = ttk.Button(bar, text="Connect", command=self.toggle)
        self.conn_btn.pack(side="left", padx=10)
        self.raw_var = tk.BooleanVar(value=self.settings.get("show_raw", False))
        tk.Checkbutton(bar, text="Raw bytes", variable=self.raw_var, bg=BG, fg=TEXT,
                       selectcolor=PANEL, activebackground=BG,
                       command=self.toggle_raw).pack(side="right")

        # --- main display ---------------------------------------------------
        disp = tk.Frame(root, bg=PANEL)
        disp.pack(fill="x", padx=10, pady=6)
        top = tk.Frame(disp, bg=PANEL)
        top.pack(fill="x", padx=12, pady=(10, 0))
        self.txrx = tk.Label(top, text=" -- ", bg=SEG_OFF, fg="white",
                             font=(self.ui_font, 14, "bold"), width=4)
        self.txrx.pack(side="left")
        self.busy = tk.Label(top, text="BUSY", bg=PANEL, fg=SEG_OFF,
                             font=(self.ui_font, 11, "bold"))
        self.busy.pack(side="left", padx=10)
        self.flags = tk.Label(top, text="", bg=PANEL, fg=RED, font=(self.ui_font, 11, "bold"))
        self.flags.pack(side="left", padx=4)
        self.mode = tk.Label(top, text="---", bg=PANEL, fg=LCD,
                             font=(self.big_font, 22, "bold"))
        self.mode.pack(side="right")

        self.freq = FreqDisplay(disp, self.big_font, on_tune=self.tune_by)
        self.freq.pack(padx=12, pady=(0, 6))

        f = self.ui_font
        self.smeter = BarMeter(disp, "S", f, peak=True, colour=GREEN, hi_colour=RED,
                               split_at=9, scale_marks={
            1: "1", 3: "3", 5: "5", 7: "7", 9: "9", 11: "+20", 13: "+40", 15: "+60"})
        self.smeter.pack(padx=8, pady=(4, 0))
        self.po = BarMeter(disp, "PO", f, colour=LCD)
        self.po.pack(padx=8)
        self.alc = BarMeter(disp, "ALC", f, height=32, colour="#4da3ff")
        self.alc.pack(padx=8)
        self.swr = BarMeter(disp, "SWR", f, height=32, colour=GREEN, hi_colour=RED,
                            split_at=5)
        self.swr.pack(padx=8)
        self.mod = BarMeter(disp, "MOD", f, height=32, colour="#c58cff")
        self.mod.pack(padx=8, pady=(0, 10))

        # --- control panel ----------------------------------------------------
        ctl = tk.Frame(root, bg=PANEL)
        ctl.pack(fill="x", padx=10, pady=(0, 6))
        row1 = tk.Frame(ctl, bg=PANEL)
        row1.pack(fill="x", padx=12, pady=(10, 4))
        self.ctl_var = tk.BooleanVar(value=False)   # always starts OFF
        tk.Checkbutton(row1, text="Control", variable=self.ctl_var, bg=PANEL,
                       fg=TEXT, selectcolor=BG, activebackground=PANEL,
                       activeforeground=TEXT, font=(f, 11, "bold"),
                       command=self.update_controls).pack(side="left")
        self.band_dn = PillButton(row1, "\u25C0", lambda: self.band_step(-1), f, width=40)
        self.band_dn.pack(side="left", padx=(16, 4))
        self.band_lbl = tk.Label(row1, text="--", bg=PANEL, fg=LCD, width=5,
                                 font=(self.big_font, 16, "bold"))
        self.band_lbl.pack(side="left")
        self.band_up = PillButton(row1, "\u25B6", lambda: self.band_step(+1), f, width=40)
        self.band_up.pack(side="left", padx=4)
        self.goto_var = tk.StringVar()
        self.goto = ttk.Entry(row1, textvariable=self.goto_var, width=11,
                              font=(f, 11))
        self.goto.pack(side="right")
        self.goto.bind("<Return>", lambda e: self.goto_freq())
        tk.Label(row1, text="Go to MHz", bg=PANEL, fg=TEXT, font=(f, 10)
                 ).pack(side="right", padx=6)
        row2 = tk.Frame(ctl, bg=PANEL)
        row2.pack(fill="x", padx=12, pady=(4, 10))
        self.mode_btns = {}
        for m in ("LSB", "USB", "CW", "CWR", "AM", "FM", "FMN", "DIG", "PKT"):
            b = PillButton(row2, "FM-N" if m == "FMN" else m,
                           lambda m=m: self.set_mode(m), f)
            b.pack(side="left", padx=(0, 6))
            self.mode_btns[m] = b
        self.band_mem = dict(self.settings.get("band_memory", {}))
        self.last_state = None
        self.err_until = 0.0
        self.tune_target = None    # (freq_hz, time) shown until the radio catches up
        self.mode_target = None
        self.update_controls()

        self.raw_lbl = tk.Label(root, text="", bg=BG, fg="#7f8c99",
                                font=("Consolas", 9), anchor="w", justify="left")
        self.status = tk.Label(root, text="Not connected", bg=BG, fg=TEXT,
                               anchor="w", font=(self.ui_font, 9))
        self.status.pack(fill="x", padx=10, pady=(0, 8), side="bottom")
        self.toggle_raw()

        self.refresh_ports()
        if args.demo:
            self.port_var.set(DEMO_PORT)
        elif args.port:
            self.port_var.set(args.port)
        if args.demo or args.port:
            root.after(200, self.connect)

        root.after(50, self.drain)

    # -- connection ------------------------------------------------------------
    def refresh_ports(self):
        ports = list_serial_ports()
        values = [DEMO_PORT] + [f"{dev} - {desc}" for dev, desc in ports]
        self.port_box["values"] = values
        saved = self.settings.get("port")
        if not self.port_var.get():
            match = [v for v in values if saved and v.split(" - ")[0] == saved]
            # Otherwise prefer a USB serial lead over Bluetooth virtual ports
            usb = [v for v in values[1:] if "bluetooth" not in v.lower()]
            self.port_var.set(match[0] if match else (usb[0] if usb else DEMO_PORT))

    def toggle(self):
        if self.poller:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        choice = self.port_var.get().strip()
        try:
            if choice == DEMO_PORT:
                transport = SimulatedFT897()
                where = "demo mode (no radio harmed)"
            else:
                port = choice.split(" - ")[0]
                baud = int(self.baud_var.get())
                transport = SerialTransport(port, baud)
                where = f"{port} @ {baud} 8N2"
                self.settings.update(port=port, baud=baud)
                save_settings(self.settings)
        except Exception as e:
            self.status.configure(text=f"Couldn't open port: {e}", fg=RED)
            return
        self.radio = Radio(transport)
        self.poller = Poller(self.radio, self.q.put)
        self.poller.on_error = lambda msg: self.q.put(("error", msg))
        self.poller.start()
        self.conn_btn.configure(text="Disconnect")
        self.status.configure(text=f"Connected: {where}", fg=TEXT)

    def disconnect(self):
        if self.poller:
            self.poller.stop()
            self.poller.join(timeout=1.5)
            self.poller = None
        if self.radio:
            self.radio.close()
            self.radio = None
        self.conn_btn.configure(text="Connect")
        self.status.configure(text="Not connected", fg=TEXT)
        self.txrx.configure(text=" -- ", bg=SEG_OFF)
        self.last_state = None
        self.update_controls()

    def on_close(self):
        self.settings["show_raw"] = self.raw_var.get()
        self.settings["band_memory"] = self.band_mem
        save_settings(self.settings)
        self.disconnect()
        self.root.destroy()

    def toggle_raw(self):
        if self.raw_var.get():
            self.raw_lbl.pack(fill="x", padx=10, before=self.status, side="bottom")
        else:
            self.raw_lbl.pack_forget()

    # -- control ---------------------------------------------------------------
    def can_control(self):
        s = self.last_state
        return (self.ctl_var.get() and self.poller is not None and s is not None
                and s.connected and s.freq_mode is not None
                and not (s.tx and s.tx.transmitting))   # never fiddle mid-over

    def update_controls(self):
        ok = self.can_control()
        for b in (self.band_dn, self.band_up, *self.mode_btns.values()):
            b.set_state(enabled=ok)
        self.goto.configure(state="normal" if ok else "disabled")
        self.freq.set_tuning(ok)

    def current_freq(self):
        if self.tune_target and time.monotonic() - self.tune_target[1] < 0.8:
            return self.tune_target[0]
        return self.last_state.freq_mode.freq_hz

    def request_freq(self, hz):
        hz = int(round(hz / 10) * 10)
        if not B.is_tunable(hz):
            self.status.configure(text=f"{hz / 1e6:.5f} MHz is outside the FT-897's range", fg=RED)
            self.err_until = time.monotonic() + 4
            return
        self.tune_target = (hz, time.monotonic())
        self.freq.set_text(P.format_freq(hz))
        self.poller.request("freq", hz)

    def tune_by(self, step_hz):
        if self.can_control():
            self.request_freq(self.current_freq() + step_hz)

    def set_mode(self, mode):
        if not self.can_control():
            return
        self.mode_target = (mode, time.monotonic())
        for m, b in self.mode_btns.items():
            b.set_state(selected=(m == mode))
        self.poller.request("mode", mode)

    def band_step(self, direction):
        if not self.can_control():
            return
        j = B.step_band(self.current_freq(), direction)
        name, lo, hi, dfreq, dmode = B.BANDS[j]
        freq, mode = self.band_mem.get(name, (dfreq, dmode))
        if not lo <= freq <= hi:
            freq, mode = dfreq, dmode
        if mode in P.MODE_BY_NAME:
            self.set_mode(mode)
        self.request_freq(freq)
        self.band_lbl.configure(text=name)

    def goto_freq(self):
        if not self.can_control():
            return
        try:
            mhz = float(self.goto_var.get().replace(",", "."))
        except ValueError:
            self.status.configure(text="Type a frequency in MHz, e.g. 14.2 or 145.5", fg=RED)
            self.err_until = time.monotonic() + 4
            return
        self.request_freq(mhz * 1e6)
        self.goto_var.set("")

    # -- display ---------------------------------------------------------------
    def drain(self):
        latest = None
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple):
                    self.status.configure(text=item[1], fg=RED)
                    self.err_until = time.monotonic() + 4
                else:
                    latest = item
        except queue.Empty:
            pass
        if latest is not None and self.poller:
            self.show(latest)
        self.root.after(50, self.drain)

    def show(self, s: P.RadioState):
        self.last_state = s
        if not s.connected:
            self.update_controls()
            self.status.configure(
                text=f"No answer from radio ({s.error}). Check it's on, the lead, "
                     f"and the baud rate matches the radio's CAT RATE menu.", fg=RED)
            self.txrx.configure(text=" ?? ", bg=SEG_OFF)
            return
        if time.monotonic() > self.err_until:
            self.status.configure(text=self.status.cget("text") if "Connected" in
                                  self.status.cget("text") else "Connected", fg=TEXT)

        self.last_state = s
        fm = s.freq_mode
        if fm:
            now = time.monotonic()
            freq = fm.freq_hz
            if self.tune_target and now - self.tune_target[1] < 0.8:
                freq = self.tune_target[0]     # radio hasn't caught up yet
            mode_name = mode_key(fm)
            if self.mode_target and now - self.mode_target[1] < 0.8:
                mode_name = self.mode_target[0]
            self.freq.set_text(P.format_freq(freq))
            self.mode.configure(text="FM-N" if mode_name == "FMN" else
                                mode_name + ("-N" if fm.narrow and mode_name == fm.mode else ""))
            bi = B.band_index(fm.freq_hz)
            self.band_lbl.configure(text=B.BANDS[bi][0] if bi is not None else "GEN")
            if bi is not None:
                self.band_mem[B.BANDS[bi][0]] = [fm.freq_hz, mode_key(fm)]
            for m, b in self.mode_btns.items():
                b.set_state(selected=(m == mode_name))
        self.update_controls()

        tx = s.tx and s.tx.transmitting
        self.txrx.configure(text=" TX " if tx else " RX ", bg=RED if tx else "#1f7a4a")

        if tx:
            self.smeter.clear()
            self.busy.configure(fg=SEG_OFF)
            m = s.meters
            po = m.power if m else s.tx.po_raw
            self.po.set(po, f"{po}/15")
            self.alc.set(m.alc if m else 0, f"{m.alc}/15" if m else "")
            self.swr.set(m.swr if m else 0, f"{m.swr}/15" if m else "")
            self.mod.set(m.mod if m else 0, f"{m.mod}/15" if m else "")
            flags = []
            if s.tx.high_swr:
                flags.append("HI SWR")
            if s.tx.split:
                flags.append("SPLIT")
            self.flags.configure(text="  ".join(flags))
        else:
            rx = s.rx
            self.smeter.set(rx.s_raw, rx.s_text)
            self.busy.configure(fg=GREEN if rx.squelch_open else SEG_OFF)
            for bar in (self.po, self.alc, self.swr, self.mod):
                bar.clear()
            self.flags.configure(text="")

        if self.raw_var.get():
            self.raw_lbl.configure(text="   ".join(
                f"{k}: {v.hex(' ').upper()}" for k, v in s.raw_log.items()))


def mode_key(fm):
    """Mode name as used by the mode buttons / set command."""
    if fm.mode == "FM" and fm.narrow:
        return "FMN"
    return fm.mode


def main(argv=None):
    ap = argparse.ArgumentParser(description="FT-897 PC display")
    ap.add_argument("--demo", action="store_true", help="use a simulated radio")
    ap.add_argument("--port", help="serial port, e.g. COM5")
    ap.add_argument("--baud", type=int, choices=(4800, 9600, 38400))
    args = ap.parse_args(argv)
    root = tk.Tk()
    App(root, args)
    root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
