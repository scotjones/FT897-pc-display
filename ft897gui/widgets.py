"""Shared look and small widgets: colours, fonts, gradient bars, pill buttons,
and the big frequency readout with click/wheel tuning."""

import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

BG = "#101418"
PANEL = "#1a2027"
LCD = "#ffb000"       # amber, as nature intended
DIM = "#4a3a10"
TEXT = "#c8d0d8"
MUTED = "#55616d"
GREEN = "#3ddc84"
AMBER = "#ffbe28"
RED = "#ff4d4d"
SEG_OFF = "#263038"
BLUE = "#4da3ff"


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def pick_font(root, *candidates):
    """First installed font family from the list (Windows names first)."""
    have = set(tkfont.families(root))
    for name in candidates:
        if name in have:
            return name
    return "TkDefaultFont"


def rounded_rect(canvas, x1, y1, x2, y2, r, left=True, right=True, **kw):
    """Pill/rounded rectangle on a Tk canvas. A square end is made by
    tripling its corner points, which stops Tk's spline smoothing them."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []
    pts += ([x1, y1 + r, x1, y1, x1 + r, y1] if left else [x1, y1] * 3)
    pts += ([x2 - r, y1, x2, y1, x2, y1 + r] if right else [x2, y1] * 3)
    pts += ([x2, y2 - r, x2, y2, x2 - r, y2] if right else [x2, y2] * 3)
    pts += ([x1 + r, y2, x1, y2, x1, y2 - r] if left else [x1, y2] * 3)
    return canvas.create_polygon(pts, smooth=True, **kw)


def gradient_colour(v, warn_at, red_at, n=15):
    """Colour along a bar at position v (0..n): green, then amber from
    warn_at, then red from red_at."""
    g, a, r = hex_rgb(GREEN), hex_rgb(AMBER), hex_rgb(RED)
    if v < warn_at:
        return g
    if v < red_at:
        t = (v - warn_at) / max(0.001, red_at - warn_at)
        return tuple(int(g[i] + (a[i] - g[i]) * t) for i in range(3))
    t = min(1.0, (v - red_at) / 1.5)
    return tuple(int(a[i] + (r[i] - a[i]) * t) for i in range(3))


class GradientBar(tk.Canvas):
    """A smooth bar that glides between readings and fades from green
    through amber to red towards the top end. value is 0..15."""

    SS = 2  # supersample for smooth rounded ends

    def __init__(self, master, label, family, width=560, height=50, bar_h=14,
                 warn_at=9, red_at=12, scale_marks=None, red_marks_from=None,
                 peak=False, solid=None):
        super().__init__(master, width=width, height=height, bg=PANEL,
                         highlightthickness=0)
        self.n = 15
        self.peak_enabled = peak
        self.peak = 0.0
        self.peak_t = 0.0
        self.shown = 0.0
        self.target = 0.0
        self.text = ""
        self.x0, self.x1 = 60, width - 76
        self.bar_h = bar_h
        self.y0 = 8
        self.bw = int(self.x1 - self.x0)
        self.create_text(10, self.y0 + bar_h / 2, text=label, anchor="w",
                         fill=TEXT, font=(family, 11, "bold"))
        # pre-render the full-length gradient and the empty track
        S = self.SS
        W, H = self.bw * S, bar_h * S
        grad = Image.new("RGB", (W, H))
        gd = ImageDraw.Draw(grad)
        for px in range(W):
            v = px / W * self.n
            col = hex_rgb(solid) if solid else gradient_colour(v, warn_at, red_at)
            gd.line([(px, 0), (px, H)], fill=col)
        self._grad = grad
        self._track = Image.new("RGB", (W, H), hex_rgb(PANEL))
        ImageDraw.Draw(self._track).rounded_rectangle([0, 0, W - 1, H - 1], H // 2,
                                                      fill=hex_rgb(SEG_OFF))
        self._photo = ImageTk.PhotoImage(self._track.resize((self.bw, bar_h)))
        self.create_image(self.x0, self.y0, image=self._photo, anchor="nw")
        for idx, txt in (scale_marks or {}).items():
            x = self._x(idx)
            red = red_marks_from is not None and idx > red_marks_from
            self.create_line(x, self.y0 + bar_h + 2, x, self.y0 + bar_h + 6, fill=MUTED)
            self.create_text(x, self.y0 + bar_h + 14, text=txt,
                             fill="#e66e6e" if red else "#8b97a3", font=(family, 8))
        self.peak_item = self.create_line(0, 0, 0, 0, fill="white", width=2,
                                          state="hidden")
        self.value_txt = self.create_text(self.x1 + 12, self.y0 + bar_h / 2,
                                          text="", anchor="w", fill=TEXT,
                                          font=(family, 10))
        self._last_px = -1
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
        rate = 0.45 if self.target > self.shown else 0.18  # fast attack, slow release
        self.shown += (self.target - self.shown) * rate
        if abs(self.target - self.shown) < 0.01:
            self.shown = self.target
        self._draw()
        self.after(30, self._animate)

    def _draw(self):
        S = self.SS
        px = int(self.bw * S * self.shown / self.n)
        if px != self._last_px:
            self._last_px = px
            img = self._track.copy()
            if px > 0:
                H = self.bar_h * S
                px = max(px, H)  # keep a pill shape even when tiny
                mask = Image.new("L", img.size, 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, px - 1, H - 1], H // 2, fill=255)
                img.paste(self._grad, (0, 0), mask)
            self._photo.paste(img.resize((self.bw, self.bar_h), Image.LANCZOS))
        if self.peak_enabled and self.peak > 0.3:
            x = self._x(self.peak)
            self.coords(self.peak_item, x, self.y0 + 2, x, self.y0 + self.bar_h - 2)
            self.itemconfigure(self.peak_item, state="normal")
        else:
            self.itemconfigure(self.peak_item, state="hidden")
        self.itemconfigure(self.value_txt, text=self.text)


class PillButton(tk.Canvas):
    """Small rounded button to match the meters."""

    def __init__(self, master, text, command, font, width=58, height=30, bg=PANEL):
        super().__init__(master, width=width, height=height, bg=bg,
                         highlightthickness=0, cursor="hand2")
        self.command = command
        self.enabled = True
        self.selected = False
        self.bgitem = rounded_rect(self, 1, 1, width - 1, height - 1, height / 2 - 1,
                                   fill=SEG_OFF, outline="")
        self.label = self.create_text(width / 2, height / 2, text=text, fill=TEXT,
                                      font=(font, 10, "bold"))
        self.bind("<Button-1>", lambda e: self.enabled and self.command())
        self.bind("<Enter>", lambda e: self._paint(hover=True))
        self.bind("<Leave>", lambda e: self._paint())

    def set_text(self, text):
        self.itemconfigure(self.label, text=text)

    def set_state(self, enabled=None, selected=None):
        changed = False
        if enabled is not None and enabled != self.enabled:
            self.enabled, changed = enabled, True
        if selected is not None and selected != self.selected:
            self.selected, changed = selected, True
        if changed:
            self._paint()

    def _paint(self, hover=False):
        if self.selected:
            bg, fg = LCD, "#1a1200"
        elif hover and self.enabled:
            bg, fg = "#34414d", "white"
        else:
            bg, fg = SEG_OFF, TEXT if self.enabled else MUTED
        self.itemconfigure(self.bgitem, fill=bg)
        self.itemconfigure(self.label, fill=fg)
        self.configure(cursor="hand2" if self.enabled else "")


class Chip(tk.Canvas):
    """A status lamp: VFO A, SPLIT, CLAR, HI SWR..."""

    def __init__(self, master, text, family, width=70, on_colour=LCD, bg=PANEL):
        super().__init__(master, width=width, height=26, bg=bg, highlightthickness=0)
        self.on_colour = on_colour
        self.bgitem = rounded_rect(self, 1, 1, width - 1, 25, 12, fill=SEG_OFF, outline="")
        self.label = self.create_text(width / 2, 13, text=text, fill=MUTED,
                                      font=(family, 10, "bold"))
        self._on = None

    def set(self, on, text=None):
        if text is not None:
            self.itemconfigure(self.label, text=text)
        if on != self._on:
            self._on = on
            self.itemconfigure(self.bgitem, fill=self.on_colour if on else SEG_OFF)
            self.itemconfigure(self.label, fill="#1a1200" if on else MUTED)


class FreqDisplay(tk.Canvas):
    """Frequency in a rounded font, with each digit in a fixed-width cell so
    the readout doesn't wobble as proportional digits change.

    When tuning is enabled: mouse wheel over a digit steps that digit, and a
    click on the top/bottom half of a digit steps it up/down."""

    PLACES = [10, 100, 1_000, 10_000, 100_000, 1_000_000, 10_000_000,
              100_000_000, 1_000_000_000]

    def __init__(self, master, family, size=56, on_tune=None):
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
        self.cells = []
        self.hover = None
        self._text = None
        self.create_text(width, self.h * 0.74, text="MHz", anchor="se",
                         fill="#b08a3a", font=self.unit_font)
        self.marker = self.create_rectangle(0, 0, 0, 0, fill=LCD, outline="",
                                            state="hidden")
        self.set_text("--.---.--")
        self.bind("<Motion>", lambda e: self._set_hover(self._cell_at(e.x)))
        self.bind("<Leave>", lambda e: self._set_hover(None))
        self.bind("<MouseWheel>", lambda e: self._step_at(e.x, 1 if e.delta > 0 else -1))
        self.bind("<Button-4>", lambda e: self._step_at(e.x, +1))
        self.bind("<Button-5>", lambda e: self._step_at(e.x, -1))
        self.bind("<Button-1>", lambda e: self._step_at(e.x, 1 if e.y < self.h / 2 else -1))

    def set_text(self, text):
        if text == self._text:
            return
        self._text = text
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
        while place < len(self.PLACES) and x - self.cw > 0:
            self.cells.append((x - self.cw, x, self.PLACES[place]))
            x -= self.cw
            place += 1
        self._draw_marker()

    def set_tuning(self, enabled):
        if enabled != self.tuning:
            self.tuning = enabled
            self.configure(cursor="sb_v_double_arrow" if enabled else "")
            self._draw_marker()

    def _cell_at(self, x):
        for cell in self.cells:
            if cell[0] <= x < cell[1]:
                return cell
        return None

    def _set_hover(self, cell):
        self.hover = cell
        self._draw_marker()

    def _draw_marker(self):
        if self.tuning and self.hover:
            x0, x1, _ = self.hover
            self.coords(self.marker, x0 + 6, self.h - 7, x1 - 6, self.h - 3)
            self.itemconfigure(self.marker, state="normal")
        else:
            self.itemconfigure(self.marker, state="hidden")

    def _step_at(self, x, direction):
        cell = self._cell_at(x)
        if self.tuning and cell and self.on_tune:
            self.on_tune(cell[2] * direction)
