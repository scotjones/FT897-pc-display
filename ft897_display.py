"""
FT-897 PC Display
=================
A radio-style front panel for a Yaesu FT-897 / FT-897D over CAT: analogue
S/PO meter, frequency, mode, band plan, signal history, and (with Control
ticked) band/mode/tuning, VFO, split, clarifier, favourites and band sweep.
It also runs a rigctld-compatible server so WSJT-X and loggers can share
the radio.

    python ft897_display.py            # normal, pick port in the window
    python ft897_display.py --demo     # no radio needed
    python ft897_display.py --port COM14 --baud 9600

Needs Python 3 with Tkinter (standard on Windows), pyserial and Pillow.
"""

import argparse
import datetime as dt
import json
import os
import queue
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from ft897cat import bandplan as BP
from ft897cat import bands as B
from ft897cat import protocol as P
from ft897cat import __version__
from ft897cat.logbook import ActivityLog
from ft897cat.radio import Poller, Radio
from ft897cat.rigctld import RigServer
from ft897cat.transport import SerialTransport, SimulatedFT897, list_serial_ports
from ft897gui.analog_meter import AnalogMeter
from ft897gui.panels import BandStrip, SignalHistory
from ft897gui.widgets import (BG, BLUE, GREEN, LCD, PANEL, RED, SEG_OFF, TEXT, Chip,
                              FreqDisplay, GradientBar, PillButton, pick_font)
from ft897gui.windows import Favourites, FavouritesWindow, MiniMeter, SweepWindow

HERE = Path(__file__).resolve().parent


def data_dir():
    """Where settings, favourites and logs live.

    Running from source: next to the script, as before. Installed (frozen
    by PyInstaller): %APPDATA%\\FT897 Display, because Program Files is read-only
    and an uninstall/upgrade must not take your logs with it."""
    if getattr(sys, "frozen", False):
        base = Path(os.environ.get("APPDATA") or Path.home()) / "FT897 Display"
        base.mkdir(parents=True, exist_ok=True)
        return base
    return HERE


def resource(name):
    """A file shipped with the app (PyInstaller unpacks these to _MEIPASS)."""
    return Path(getattr(sys, "_MEIPASS", HERE)) / name


DATA = data_dir()
SETTINGS_FILE = DATA / "settings.json"
BAUDS = ("4800", "9600", "38400")
DEMO_PORT = "DEMO (simulated radio)"
MODES = ("LSB", "USB", "CW", "CWR", "AM", "FM", "FMN", "DIG", "PKT")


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


def mode_key(fm):
    """Mode name as used by the mode buttons / set command."""
    return "FMN" if fm.mode == "FM" and fm.narrow else fm.mode


class App:
    def __init__(self, root, args):
        self.root = root
        self.q = queue.Queue()
        self.poller = None
        self.radio = None
        self.mini = None
        self.settings = load_settings()
        self.favs = Favourites(DATA / "favourites.json")
        self.band_mem = dict(self.settings.get("band_memory", {}))
        self.last_state = None
        self.err_until = 0.0
        self.tune_target = None
        self.mode_target = None
        self.clar_on = False
        self.connected_text = "Not connected"
        self.log = ActivityLog(str(DATA / "logs"))

        root.title("FT-897 Display")
        icon = resource("packaging/app.ico")
        if icon.exists():
            try:
                root.iconbitmap(default=str(icon))   # also used by pop-up windows
            except tk.TclError:
                pass
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.ui_font = f = pick_font(root, "Segoe UI Variable Display", "Segoe UI",
                                     "Nunito", "Ubuntu", "DejaVu Sans")
        self.big_font = pick_font(root, "Arial Rounded MT Bold", "Nunito",
                                  "Segoe UI Variable Display", "Segoe UI",
                                  "Ubuntu", "DejaVu Sans")
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        self._build_topbar(args)
        self._build_display()
        self._build_meters()
        self._build_controls()

        self.raw_lbl = tk.Label(root, text="", bg=BG, fg="#7f8c99",
                                font=("Consolas", 9), anchor="w", justify="left")
        self.status = tk.Label(root, text="Not connected", bg=BG, fg=TEXT,
                               anchor="w", font=(f, 9))
        self.status.pack(fill="x", padx=10, pady=(0, 8), side="bottom")
        self.toggle_raw()

        self.rig_server = None
        self.toggle_server()

        self.refresh_ports()
        if args.demo:
            self.port_var.set(DEMO_PORT)
        elif args.port:
            self.port_var.set(args.port)
        if args.demo or args.port:
            root.after(200, self.connect)
        self.update_controls()
        root.after(50, self.drain)
        self.tick_clock()

    # ======================================================================
    # layout
    # ======================================================================
    def _build_topbar(self, args):
        f = self.ui_font
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(bar, text="Port", bg=BG, fg=TEXT).pack(side="left")
        self.port_var = tk.StringVar()
        self.port_box = ttk.Combobox(bar, textvariable=self.port_var, width=26)
        self.port_box.pack(side="left", padx=4)
        ttk.Button(bar, text="↻", width=3, command=self.refresh_ports).pack(side="left")
        tk.Label(bar, text="Baud", bg=BG, fg=TEXT).pack(side="left", padx=(8, 0))
        self.baud_var = tk.StringVar(value=str(args.baud or self.settings.get("baud", "9600")))
        ttk.Combobox(bar, textvariable=self.baud_var, values=BAUDS, width=6,
                     state="readonly").pack(side="left", padx=4)
        self.conn_btn = ttk.Button(bar, text="Connect", command=self.toggle)
        self.conn_btn.pack(side="left", padx=8)

        self.clock = tk.Label(bar, text="", bg=BG, fg=LCD, font=(self.big_font, 13, "bold"))
        self.clock.pack(side="right")
        opts = dict(bg=BG, fg=TEXT, selectcolor=PANEL, activebackground=BG,
                    activeforeground=TEXT, font=(f, 9))
        self.raw_var = tk.BooleanVar(value=self.settings.get("show_raw", False))
        tk.Checkbutton(bar, text="Raw", variable=self.raw_var,
                       command=self.toggle_raw, **opts).pack(side="right", padx=4)
        self.log_var = tk.BooleanVar(value=self.settings.get("auto_log", False))
        tk.Checkbutton(bar, text="Auto-log", variable=self.log_var,
                       command=self.save_opts, **opts).pack(side="right", padx=4)
        self.srv_var = tk.BooleanVar(value=self.settings.get("rig_server", True))
        self.srv_chk = tk.Checkbutton(bar, text="Rig server", variable=self.srv_var,
                                      command=self.toggle_server, **opts)
        self.srv_chk.pack(side="right", padx=4)
        self.lic_var = tk.StringVar(value=self.settings.get("licence", "Full"))
        lic = ttk.Combobox(bar, textvariable=self.lic_var, values=BP.CLASSES,
                           width=11, state="readonly")
        lic.pack(side="right", padx=4)
        lic.bind("<<ComboboxSelected>>", lambda e: self.save_opts())
        tk.Label(bar, text="Licence", bg=BG, fg=TEXT, font=(f, 9)).pack(side="right")

    def _build_display(self):
        f = self.ui_font
        disp = tk.Frame(self.root, bg=PANEL)
        disp.pack(fill="x", padx=10, pady=6)
        disp.columnconfigure(1, weight=1)
        self.meter = AnalogMeter(disp)
        self.meter.grid(row=0, column=0, rowspan=3, padx=(10, 14), pady=10)

        chips = tk.Frame(disp, bg=PANEL)
        chips.grid(row=0, column=1, sticky="ew", pady=(12, 0))
        self.txrx = tk.Label(chips, text=" -- ", bg=SEG_OFF, fg="white",
                             font=(f, 13, "bold"), width=4)
        self.txrx.pack(side="left")
        self.busy = Chip(chips, "BUSY", f, width=58, on_colour=GREEN)
        self.busy.pack(side="left", padx=(8, 3))
        self.vfo_chip = Chip(chips, "VFO A", f, width=60, on_colour=BLUE)
        self.vfo_chip.pack(side="left", padx=3)
        self.split_chip = Chip(chips, "SPLIT", f, width=58)
        self.split_chip.pack(side="left", padx=3)
        self.clar_chip = Chip(chips, "CLAR", f, width=54)
        self.clar_chip.pack(side="left", padx=3)
        self.swr_chip = Chip(chips, "HI SWR", f, width=64, on_colour=RED)
        self.swr_chip.pack(side="left", padx=3)
        self.mode = tk.Label(chips, text="---", bg=PANEL, fg=LCD,
                             font=(self.big_font, 18, "bold"))
        self.mode.pack(side="right", padx=(0, 10))

        self.freq = FreqDisplay(disp, self.big_font, size=52, on_tune=self.tune_by)
        self.freq.grid(row=1, column=1, sticky="e", padx=(0, 10))

        brow = tk.Frame(disp, bg=PANEL)
        brow.grid(row=2, column=1, sticky="ew")
        self.band_lbl = tk.Label(brow, text="--", bg=PANEL, fg=LCD, width=5, anchor="w",
                                 font=(self.big_font, 18, "bold"))
        self.band_lbl.pack(side="left")
        self.strip = BandStrip(brow, f, width=440)
        self.strip.pack(side="left", fill="x", expand=True, padx=(4, 10))

    def _build_meters(self):
        f = self.ui_font
        mp = tk.Frame(self.root, bg=PANEL)
        mp.pack(fill="x", padx=10, pady=(0, 6))
        left = tk.Frame(mp, bg=PANEL)
        left.pack(side="left", padx=(4, 0), pady=6)
        self.sbar = GradientBar(left, "S", f, width=800, warn_at=7, red_at=9.5, peak=True,
                                scale_marks={1: "1", 3: "3", 5: "5", 7: "7", 9: "9",
                                             11: "+20", 13: "+40", 15: "+60"},
                                red_marks_from=9)
        self.sbar.pack()
        self.po = GradientBar(left, "PO", f, width=800, height=30, warn_at=10, red_at=13)
        self.po.pack()
        self.alc = GradientBar(left, "ALC", f, width=800, height=26, bar_h=10,
                               warn_at=6, red_at=9)
        self.alc.pack()
        self.swr = GradientBar(left, "SWR", f, width=800, height=26, bar_h=10,
                               warn_at=3, red_at=5)
        self.swr.pack()
        self.mod = GradientBar(left, "MOD", f, width=800, height=26, bar_h=10,
                               warn_at=9, red_at=12)
        self.mod.pack(pady=(0, 4))
        self.history = SignalHistory(mp, f, width=372, height=168)
        self.history.pack(side="right", padx=8, pady=6)

    def _build_controls(self):
        f = self.ui_font
        ctl = tk.Frame(self.root, bg=PANEL)
        ctl.pack(fill="x", padx=10, pady=(0, 6))
        row1 = tk.Frame(ctl, bg=PANEL)
        row1.pack(fill="x", padx=12, pady=(10, 4))
        self.ctl_var = tk.BooleanVar(value=False)   # always starts OFF
        tk.Checkbutton(row1, text="Control", variable=self.ctl_var, bg=PANEL,
                       fg=TEXT, selectcolor=BG, activebackground=PANEL,
                       activeforeground=TEXT, font=(f, 11, "bold"),
                       command=self.update_controls).pack(side="left")
        self.vfo_btn = PillButton(row1, "A/B", self.toggle_vfo, f, width=56)
        self.vfo_btn.pack(side="left", padx=(14, 4))
        self.split_btn = PillButton(row1, "SPLIT", self.toggle_split, f, width=64)
        self.split_btn.pack(side="left", padx=4)
        self.clar_btn = PillButton(row1, "CLAR", self.toggle_clar, f, width=60)
        self.clar_btn.pack(side="left", padx=4)
        self.clar_var = tk.StringVar(value=str(self.settings.get("clar_offset", 0)))
        self.clar_spin = ttk.Spinbox(row1, from_=-9990, to=9990, increment=10,
                                     textvariable=self.clar_var, width=6,
                                     command=self.clar_changed)
        self.clar_spin.pack(side="left")
        self.clar_spin.bind("<Return>", lambda e: self.clar_changed())
        tk.Label(row1, text="Hz", bg=PANEL, fg=TEXT, font=(f, 9)).pack(side="left", padx=(2, 12))
        self.fav_btn = PillButton(row1, "Favourites", self.open_favourites, f, width=96)
        self.fav_btn.pack(side="left", padx=4)
        self.sweep_btn = PillButton(row1, "Sweep", self.open_sweep, f, width=70)
        self.sweep_btn.pack(side="left", padx=4)
        self.mini_btn = PillButton(row1, "Mini", self.toggle_mini, f, width=56)
        self.mini_btn.pack(side="left", padx=4)
        self.goto_var = tk.StringVar()
        self.goto = ttk.Entry(row1, textvariable=self.goto_var, width=10, font=(f, 11))
        self.goto.pack(side="right")
        self.goto.bind("<Return>", lambda e: self.goto_freq())
        tk.Label(row1, text="Go to MHz", bg=PANEL, fg=TEXT, font=(f, 10)).pack(side="right", padx=6)

        row2 = tk.Frame(ctl, bg=PANEL)
        row2.pack(fill="x", padx=12, pady=4)
        self.band_btns = {}
        for name, *_ in B.BANDS:
            b = PillButton(row2, name, lambda n=name: self.go_band(n), f, width=68)
            b.pack(side="left", padx=(0, 6))
            self.band_btns[name] = b
        row3 = tk.Frame(ctl, bg=PANEL)
        row3.pack(fill="x", padx=12, pady=(4, 10))
        self.mode_btns = {}
        for m in MODES:
            b = PillButton(row3, "FM-N" if m == "FMN" else m,
                           lambda m=m: self.set_mode(m), f, width=68)
            b.pack(side="left", padx=(0, 6))
            self.mode_btns[m] = b

    # ======================================================================
    # connection
    # ======================================================================
    def refresh_ports(self):
        ports = list_serial_ports()
        values = [DEMO_PORT] + [f"{dev} - {desc}" for dev, desc in ports]
        self.port_box["values"] = values
        saved = self.settings.get("port")
        if not self.port_var.get():
            match = [v for v in values if saved and v.split(" - ")[0] == saved]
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
                transport = SimulatedFT897(auto_tx=not getattr(self, "demo_no_tx", False))
                where = "demo mode (no radio harmed)"
            else:
                port = choice.split(" - ")[0]
                baud = int(self.baud_var.get())
                transport = SerialTransport(port, baud)
                where = f"{port} @ {baud} 8N2"
                self.settings.update(port=port, baud=baud)
                save_settings(self.settings)
        except Exception as e:
            self.flash(f"Couldn't open port: {e}")
            return
        self.radio = Radio(transport)
        self.poller = Poller(self.radio, self.q.put)
        self.poller.on_error = lambda msg: self.q.put(("error", msg))
        self.poller.start()
        self.conn_btn.configure(text="Disconnect")
        self.connected_text = f"Connected: {where}"
        self.status.configure(text=self.connected_text, fg=TEXT)
        self.history.clear()

    def disconnect(self):
        if self.poller:
            self.poller.stop()
            self.poller.join(timeout=2)
            self.poller = None
        if self.radio:
            self.radio.close()
            self.radio = None
        self.conn_btn.configure(text="Connect")
        self.connected_text = "Not connected"
        self.status.configure(text="Not connected", fg=TEXT)
        self.txrx.configure(text=" -- ", bg=SEG_OFF)
        self.last_state = None
        self.update_controls()

    def toggle_server(self):
        if self.rig_server:
            self.rig_server.stop()
            self.rig_server = None
        port = int(self.settings.get("rig_server_port", 4532))
        if self.srv_var.get():
            self.rig_server = RigServer(lambda: self.poller, port=port,
                                        on_change=lambda n: self.q.put(("clients", n)))
            try:
                self.rig_server.start()
            except OSError as e:
                self.rig_server = None
                self.srv_var.set(False)
                self.flash(f"Rig server couldn't use port {port}: {e}")
        self.srv_chk.configure(text=f"Rig server :{port}" if self.rig_server else "Rig server")
        self.save_opts()

    def save_opts(self):
        self.settings.update(licence=self.lic_var.get(), rig_server=self.srv_var.get(),
                             auto_log=self.log_var.get())
        save_settings(self.settings)
        self.strip._key = None  # redraw with the new licence class

    def on_close(self):
        self.settings["show_raw"] = self.raw_var.get()
        self.settings["band_memory"] = self.band_mem
        self.settings["clar_offset"] = self.clar_offset()
        if self.mini:
            self.settings["mini_geometry"] = self.mini.geometry()
        save_settings(self.settings)
        if self.rig_server:
            self.rig_server.stop()
        self.disconnect()
        self.root.destroy()

    def toggle_raw(self):
        if self.raw_var.get():
            self.raw_lbl.pack(fill="x", padx=10, before=self.status, side="bottom")
        else:
            self.raw_lbl.pack_forget()
        self.settings["show_raw"] = self.raw_var.get()

    def flash(self, text, secs=4):
        self.status.configure(text=text, fg=RED)
        self.err_until = time.monotonic() + secs

    def tick_clock(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.clock.configure(text=now.strftime("%H:%M:%S UTC"))
        self.root.after(1000 - now.microsecond // 1000, self.tick_clock)

    # ======================================================================
    # control
    # ======================================================================
    def can_control(self):
        s = self.last_state
        return (self.ctl_var.get() and self.poller is not None and s is not None
                and s.connected and s.freq_mode is not None
                and not (s.tx and s.tx.transmitting))   # never fiddle mid-over

    def update_controls(self):
        ok = self.can_control()
        for b in (self.vfo_btn, self.split_btn, self.clar_btn, self.sweep_btn,
                  *self.band_btns.values(), *self.mode_btns.values()):
            b.set_state(enabled=ok)
        self.goto.configure(state="normal" if ok else "disabled")
        self.clar_spin.configure(state="normal" if ok else "disabled")
        self.freq.set_tuning(ok)

    def current_freq(self):
        if self.tune_target and time.monotonic() - self.tune_target[1] < 0.8:
            return self.tune_target[0]
        return self.last_state.freq_mode.freq_hz

    def request_freq(self, hz):
        if not self.can_control():
            return
        hz = int(round(hz / 10) * 10)
        if not B.is_tunable(hz):
            self.flash(f"{hz / 1e6:.5f} MHz is outside the FT-897's range")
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

    def go_band(self, name):
        if not self.can_control():
            return
        _, lo, hi, dfreq, dmode = next(b for b in B.BANDS if b[0] == name)
        freq, mode = self.band_mem.get(name, (dfreq, dmode))
        if not lo <= freq <= hi:
            freq, mode = dfreq, dmode
        if mode in P.MODE_BY_NAME:
            self.set_mode(mode)
        self.request_freq(freq)
        for n, b in self.band_btns.items():
            b.set_state(selected=(n == name))

    def goto_freq(self):
        if not self.can_control():
            return
        try:
            mhz = float(self.goto_var.get().replace(",", "."))
        except ValueError:
            self.flash("Type a frequency in MHz, e.g. 14.2 or 145.5")
            return
        self.request_freq(mhz * 1e6)
        self.goto_var.set("")

    def _job(self, fn, what):
        def run(radio):
            try:
                fn(radio)
            except Exception as e:
                self.q.put(("error", f"{what} failed: {e}"))
        self.poller.submit(run)

    def toggle_vfo(self):
        if self.can_control():
            self._job(lambda r: r.toggle_vfo(), "VFO A/B")

    def toggle_split(self):
        if self.can_control():
            on = not bool(self.last_state.split)
            self._job(lambda r: r.set_split(on), "Split")

    def clar_offset(self):
        try:
            return max(-9990, min(9990, int(float(self.clar_var.get()))))
        except ValueError:
            return 0

    def toggle_clar(self):
        if self.can_control():
            self.clar_on = not self.clar_on
            on, off = self.clar_on, self.clar_offset()
            self._job(lambda r: r.set_clarifier(on, off), "Clarifier")
            self.clar_btn.set_state(selected=self.clar_on)

    def clar_changed(self):
        if self.can_control() and self.clar_on:
            off = self.clar_offset()
            self._job(lambda r: r.set_clarifier(True, off), "Clarifier")

    def recall_favourite(self, fav):
        if not self.can_control():
            self.flash("Tick Control to use favourites")
            return
        self.set_mode(fav["mode"])
        self.request_freq(fav["freq"])
        if fav["mode"] in ("FM", "FMN", "PKT"):
            shift = fav.get("shift", "simplex")
            offset, tone = fav.get("offset", 0), fav.get("ctcss")
            self._job(lambda r: r.set_repeater(shift, offset, tone), "Repeater settings")

    def open_favourites(self):
        FavouritesWindow(self)

    def open_sweep(self):
        if self.can_control():
            SweepWindow(self)

    def toggle_mini(self):
        if self.mini:
            self.mini.close()
        else:
            self.mini = MiniMeter(self)

    # ======================================================================
    # display
    # ======================================================================
    def drain(self):
        latest = None
        try:
            while True:
                item = self.q.get_nowait()
                if isinstance(item, tuple):
                    self.handle_msg(item)
                else:
                    latest = item
        except queue.Empty:
            pass
        if latest is not None and self.poller:
            self.show(latest)
        self.root.after(50, self.drain)

    def handle_msg(self, item):
        kind = item[0]
        if kind == "error":
            self.flash(item[1])
        elif kind == "clients":
            n = item[1]
            port = self.settings.get("rig_server_port", 4532)
            self.srv_chk.configure(text=f"Rig server :{port}" + (
                f" ({n} app{'s' if n != 1 else ''})" if n else ""))
        elif kind in ("sweep", "sweep_done", "sweep_msg"):
            win = item[1]
            if not win.winfo_exists():
                return
            if kind == "sweep":
                win.on_point(item[2])
            elif kind == "sweep_done":
                win.on_done()
            else:
                win.status.configure(text=item[2])

    def show(self, s: P.RadioState):
        self.last_state = s
        if not s.connected:
            self.flash(f"No answer from radio ({s.error}). Check it's on, the lead, and "
                       f"that the baud matches the radio's CAT RATE menu.", secs=1)
            self.txrx.configure(text=" ?? ", bg=SEG_OFF)
            self.update_controls()
            return
        if time.monotonic() > self.err_until:
            self.status.configure(text=self.connected_text + (
                f"   ·   auto-log: {self.log.count} entries today" if self.log_var.get() else ""),
                fg=TEXT)

        fm = s.freq_mode
        now = time.monotonic()
        freq = fm.freq_hz
        if self.tune_target and now - self.tune_target[1] < 0.8:
            freq = self.tune_target[0]
        mode_name = mode_key(fm)
        if self.mode_target and now - self.mode_target[1] < 0.8:
            mode_name = self.mode_target[0]
        freq_text = P.format_freq(freq)
        self.freq.set_text(freq_text)
        mode_text = "FM-N" if mode_name == "FMN" else (
            mode_name + ("-N" if fm.narrow and mode_name == fm.mode else ""))
        if mode_name == "DIG" and s.dig_submode:
            mode_text = f"DIG {s.dig_submode}"
        self.mode.configure(text=mode_text)
        for m, b in self.mode_btns.items():
            b.set_state(selected=(m == mode_name))

        bi = B.band_index(freq)
        band = B.BANDS[bi][0] if bi is not None else None
        self.band_lbl.configure(text=band or "GEN")
        for n, b in self.band_btns.items():
            b.set_state(selected=(n == band))
        rbi = B.band_index(fm.freq_hz)
        if rbi is not None:
            self.band_mem[B.BANDS[rbi][0]] = [fm.freq_hz, mode_key(fm)]
        self.strip.update_view(band, freq, self.lic_var.get())
        self.meter.set_po_max(BP.rig_max_watts(freq))

        tx = bool(s.tx and s.tx.transmitting)
        self.txrx.configure(text=" TX " if tx else " RX ", bg=RED if tx else "#1f7a4a")
        self.vfo_chip.set(s.vfo is not None, f"VFO {s.vfo or '?'}")
        self.split_chip.set(bool(s.split))
        self.split_btn.set_state(selected=bool(s.split))
        self.clar_chip.set(self.clar_on)

        if tx:
            m = s.meters
            po = m.power if m else s.tx.po_raw
            self.meter.set(po, tx=True)
            self.sbar.clear()
            self.busy.set(False)
            self.po.set(po, f"{po}/15")
            self.alc.set(m.alc if m else 0, f"{m.alc}/15" if m else "")
            self.swr.set(m.swr if m else 0, f"{m.swr}/15" if m else "")
            self.mod.set(m.mod if m else 0, f"{m.mod}/15" if m else "")
            self.swr_chip.set(s.tx.high_swr)
        else:
            rx = s.rx
            self.sbar.set(rx.s_raw, rx.s_text)
            self.meter.set(rx.s_raw, tx=False, peak=self.sbar.peak)
            self.busy.set(rx.squelch_open)
            for bar in (self.po, self.alc, self.swr, self.mod):
                bar.clear()
            self.swr_chip.set(False)
        self.history.add(s.rx.s_raw if s.rx else 0, tx=tx)

        if self.log_var.get():
            try:
                self.log.update(s)
            except OSError as e:
                self.flash(f"Couldn't write the log: {e}")
        if self.mini:
            self.mini.show(s, freq_text, mode_text)
        self.update_controls()
        if self.raw_var.get():
            self.raw_lbl.configure(text="   ".join(
                f"{k}: {v.hex(' ').upper()}" for k, v in s.raw_log.items()))


def main(argv=None):
    ap = argparse.ArgumentParser(description="FT-897 PC display")
    ap.add_argument("--version", action="version", version=f"FT-897 Display {__version__}")
    ap.add_argument("--demo", action="store_true", help="use a simulated radio")
    ap.add_argument("--port", help="serial port, e.g. COM14")
    ap.add_argument("--baud", type=int, choices=(4800, 9600, 38400))
    ap.add_argument("--demo-no-tx", action="store_true",
                    help="demo radio never keys up (handy for trying the controls)")
    args = ap.parse_args(argv)
    root = tk.Tk()
    App.demo_no_tx = args.demo_no_tx
    App(root, args)
    root.mainloop()


if __name__ == "__main__":
    sys.exit(main())
