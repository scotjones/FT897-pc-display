"""Display panels: signal history graph and the band plan strip."""

import time
import tkinter as tk
from collections import deque

from ft897cat import bandplan as BP
from ft897cat.bands import BANDS
from .widgets import GREEN, LCD, MUTED, PANEL, RED, SEG_OFF, TEXT, gradient_colour


class SignalHistory(tk.Canvas):
    """Scrolling S-meter trace. Keeps the last `span_s` seconds."""

    SPANS = (60, 300, 900)

    def __init__(self, master, family, width=360, height=170):
        super().__init__(master, width=width, height=height, bg=PANEL,
                         highlightthickness=0)
        self.f = family
        self.w, self.h = width, height
        self.span_s = 300
        self.data = deque()   # (t, s_raw or None during TX)
        self.l, self.r, self.t, self.b = 34, width - 8, 30, height - 20
        self.bind("<Button-1>", self._cycle_span)
        self.after(500, self._redraw)

    def add(self, s_raw, tx=False):
        now = time.monotonic()
        self.data.append((now, None if tx else s_raw))
        cutoff = now - max(self.SPANS)
        while self.data and self.data[0][0] < cutoff:
            self.data.popleft()

    def clear(self):
        self.data.clear()

    def _cycle_span(self, _e=None):
        i = self.SPANS.index(self.span_s)
        self.span_s = self.SPANS[(i + 1) % len(self.SPANS)]
        self._redraw(reschedule=False)

    def _y(self, v):
        return self.b - (self.b - self.t) * v / 15

    def _redraw(self, reschedule=True):
        self.delete("all")
        mins = self.span_s // 60
        self.create_text(8, 10, anchor="w", fill=TEXT, font=(self.f, 10, "bold"),
                         text=f"Signal history, last {mins} min")
        self.create_text(self.w - 8, 10, anchor="e", fill=MUTED, font=(self.f, 8),
                         text="click to change")
        for v, lab in ((1, "1"), (5, "5"), (9, "9"), (11, "+20"), (15, "+60")):
            y = self._y(v)
            self.create_line(self.l, y, self.r, y, fill="#222b33")
            self.create_text(self.l - 4, y, text=lab, anchor="e", font=(self.f, 8),
                             fill="#e66e6e" if v > 9 else "#8b97a3")
        now = time.monotonic()
        span = self.span_s
        # bucket into one column per pixel, keep the max (like a peak meter)
        cols = int(self.r - self.l)
        buckets = [None] * cols
        txcols = [False] * cols
        for t, v in self.data:
            age = now - t
            if age > span:
                continue
            i = int((1 - age / span) * (cols - 1))
            if v is None:
                txcols[i] = True
            elif buckets[i] is None or v > buckets[i]:
                buckets[i] = v
        for i in range(cols):
            x = self.l + i
            if txcols[i]:
                self.create_line(x, self.t, x, self.b, fill="#3a1f24")
            v = buckets[i]
            if v is not None:
                r, g, b = gradient_colour(v, 9, 11)
                self.create_line(x, self.b, x, self._y(v), fill=f"#{r:02x}{g:02x}{b:02x}")
        for sec in range(0, span + 1, span // 5):
            x = self.r - (self.r - self.l) * sec / span
            lab = "now" if sec == 0 else (f"-{sec // 60}m" if sec >= 60 else f"-{sec}s")
            anchor = "e" if sec == 0 else ("w" if sec == span else "center")
            self.create_text(x, self.b + 9, text=lab, font=(self.f, 8), fill="#8b97a3",
                             anchor=anchor)
        if reschedule:
            self.after(1000, self._redraw)


class BandStrip(tk.Canvas):
    """The current band drawn as coloured segments, with a marker where you
    are, what this bit of band is for, and whether your licence covers it."""

    def __init__(self, master, family, width=470, height=74):
        super().__init__(master, width=width, height=height, bg=PANEL,
                         highlightthickness=0)
        self.f = family
        self.w = width
        self.x0, self.x1 = 4, width - 4
        self._key = None
        self._last = None
        self.bind("<Configure>", self._resized)

    def _resized(self, e):
        if e.width < 50 or e.width == self.w:
            return
        self.w = e.width
        self.x0, self.x1 = 4, e.width - 4
        self._key = None
        if self._last:
            self.update_view(*self._last)

    def update_view(self, band, freq_hz, licence_class):
        self._last = (band, freq_hz, licence_class)
        key = (band, freq_hz // 100, licence_class)
        if key == self._key:
            return
        self._key = key
        self.delete("all")
        if band is None:
            self.create_text(4, 14, anchor="w", fill=MUTED, font=(self.f, 10),
                             text="Outside the amateur bands (general coverage)")
            return
        lo, hi = next((b[1], b[2]) for b in BANDS if b[0] == band)
        segs = BP.SEGMENTS.get(band, [])
        span = hi - lo
        xof = lambda hz: self.x0 + (self.x1 - self.x0) * (hz - lo) / span
        y0, y1 = 4, 16
        self.create_rectangle(self.x0, y0, self.x1, y1, fill=SEG_OFF, outline="")
        for s_lo, s_hi, kind in segs:
            col = BP.KINDS[kind][1]
            self.create_rectangle(xof(s_lo * 1000), y0, xof(s_hi * 1000), y1,
                                  fill=col, outline=PANEL)
        for f_khz, _label in BP.SPOTS:
            if lo <= f_khz * 1000 <= hi:
                x = xof(f_khz * 1000)
                self.create_line(x, y1, x, y1 + 3, fill="#8b97a3")
        x = max(self.x0, min(self.x1, xof(freq_hz)))
        self.create_polygon(x, y1 + 1, x - 6, y1 + 10, x + 6, y1 + 10, fill="white")
        self.create_line(x, y0 - 2, x, y1, fill="white", width=2)

        seg = BP.segment_at(band, freq_hz)
        what = BP.KINDS[seg[2]][0] if seg else "Gap: not in a UK segment"
        spot = BP.nearby_spot(freq_hz)
        line1 = what + (f"   ·   {spot[1]} {spot[0] / 1000:g}" if spot else "")
        self.create_text(4, 38, anchor="w", fill=TEXT, font=(self.f, 11, "bold"), text=line1)

        limit = BP.licence_limit(freq_hz, licence_class)
        rig = BP.rig_max_watts(freq_hz)
        if limit is None:
            txt, col = f"⚠ Not permitted on a {licence_class} licence", RED
        else:
            txt = f"{licence_class}: up to {limit} W here"
            if limit > rig:
                txt += f"  (the FT-897 tops out at {rig} W)"
            col = GREEN
        self.create_text(4, 60, anchor="w", fill=col, font=(self.f, 10), text=txt)
