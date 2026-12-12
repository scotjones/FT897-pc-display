"""Backlit analogue meter with a needle: S scale outer, PO scale inner.

Drawn with Pillow at twice the size and scaled down, so the arcs and needle
are anti-aliased. The face is rendered once (and again if the PO scale
changes with the band); each frame only adds the needle.
The needle has a little spring-and-damper physics so it swings and settles
like a real movement rather than jumping.
"""

import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageFont, ImageTk

from .widgets import PANEL

SS = 2
INK = (28, 28, 28)
RED_INK = (200, 30, 30)


def _font(bold, size):
    names = (["arialbd.ttf", "seguisb.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["arial.ttf", "segoeui.ttf", "DejaVuSans.ttf"])
    for n in names:
        try:
            return ImageFont.truetype(n, size)
        except OSError:
            continue
    return ImageFont.load_default()


class AnalogMeter(tk.Label):
    A0, A1 = -45, 45  # scale sweep in degrees either side of vertical

    def __init__(self, master, width=440, height=262):
        super().__init__(master, bg=PANEL, bd=0)
        self.w, self.h = width, height
        self.po_max = None
        self.pos = 0.0       # needle position, 0..15
        self.vel = 0.0
        self.target = 0.0
        self.peak = 0.0
        self.tx = False
        self._face = None
        self._overlay = None
        self.set_po_max(100)
        self._photo = ImageTk.PhotoImage(self._compose())
        self.configure(image=self._photo)
        self._tick()

    # -- geometry ----------------------------------------------------------------
    def _geom(self):
        fw, fh = (self.w - 24) * SS, (self.h - 24) * SS
        cx, cy = fw / 2, fh + 70 * SS
        r1, r2 = 222 * SS, 182 * SS
        return fw, fh, cx, cy, r1, r2

    def _deg(self, v):
        return self.A0 + (self.A1 - self.A0) * v / 15

    @staticmethod
    def _pt(cx, cy, r, deg):
        a = math.radians(deg - 90)
        return (cx + r * math.cos(a), cy + r * math.sin(a))

    # -- static face ---------------------------------------------------------------
    def set_po_max(self, watts):
        if watts == self.po_max:
            return
        self.po_max = watts
        self._render_face()
        self._dirty = True

    def _render_face(self):
        fw, fh, cx, cy, r1, r2 = self._geom()
        face = Image.new("RGB", (fw, fh))
        d = ImageDraw.Draw(face)
        for y in range(fh):  # warm backlight
            t = y / fh
            d.line([(0, y), (fw, y)], fill=(int(250 - 30 * t), int(222 - 50 * t), int(150 - 70 * t)))
        pt = lambda r, deg: self._pt(cx, cy, r, deg)

        def arc(r, d0, d1, col, w):
            d.arc([cx - r, cy - r, cx + r, cy + r], d0 - 90, d1 - 90, fill=col, width=int(w * SS))

        big, small, tiny = _font(True, 15 * SS), _font(True, 11 * SS), _font(False, 10 * SS)
        # S scale
        arc(r1, self._deg(0), self._deg(9), INK, 2.5)
        arc(r1 - 4 * SS, self._deg(9), self._deg(15), RED_INK, 7)
        for v in range(16):
            deg, red = self._deg(v), v > 9
            long = v % 2 == 1
            d.line([pt(r1, deg), pt(r1 + (14 if long else 8) * SS, deg)],
                   fill=RED_INK if red else INK, width=int(2.5 * SS))
            if long:
                lab = str(v) if v <= 9 else f"+{(v - 9) * 10}"
                d.text(pt(r1 + 30 * SS, deg), lab, font=big if v <= 9 else small,
                       fill=RED_INK if red else INK, anchor="mm")
        d.text(pt(r1 + 30 * SS, self.A0), "S", font=big, fill=INK, anchor="mm")
        # PO scale, 0..po_max watts (approximate: the radio's meter has 15 steps)
        arc(r2, self.A0, self.A1, (40, 40, 40), 1.5)
        steps = 10
        for i in range(steps + 1):
            deg = self.A0 + (self.A1 - self.A0) * i / steps
            d.line([pt(r2, deg), pt(r2 - (10 if i % 5 == 0 else 6) * SS, deg)],
                   fill=(40, 40, 40), width=int(2 * SS))
            if i % (steps // 4 if self.po_max % 4 == 0 else steps // 2) == 0 or i in (0, steps):
                w = self.po_max * i / steps
                d.text(pt(r2 - 24 * SS, deg), f"{w:g}", font=small, fill=(50, 50, 50), anchor="mm")
        d.text(pt(r2 - 24 * SS, self.A0 - 7), "PO", font=small, fill=(50, 50, 50), anchor="mm")
        d.text((fw / 2, fh - 46 * SS), "S-METER", font=tiny, fill=(90, 70, 40), anchor="mm")
        self._face = face.convert("RGBA")

        # overlay drawn over the needle: pivot cover + glass reflection
        ov = Image.new("RGBA", (fw, fh), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.pieslice([cx - 70 * SS, fh - 30 * SS, cx + 70 * SS, fh + 110 * SS], 180, 360,
                    fill=(20, 20, 20, 255))
        od.ellipse([-fw * 0.2, -fh * 0.9, fw * 1.2, fh * 0.45], fill=(255, 255, 255, 34))
        self._overlay = ov

        bezel = Image.new("RGBA", (self.w * SS, self.h * SS), (0, 0, 0, 0))
        ImageDraw.Draw(bezel).rounded_rectangle([0, 0, self.w * SS - 1, self.h * SS - 1],
                                                16 * SS, fill=(12, 12, 12, 255))
        self._bezel = bezel
        self._mask = Image.new("L", (fw, fh), 0)
        ImageDraw.Draw(self._mask).rounded_rectangle([0, 0, fw - 1, fh - 1], 10 * SS, fill=255)

    def _compose(self):
        fw, fh, cx, cy, r1, r2 = self._geom()
        face = self._face.copy()
        d = ImageDraw.Draw(face)
        pt = lambda r, deg: self._pt(cx, cy, r, deg)
        if self.peak > 0.3 and not self.tx:
            pdeg = self._deg(self.peak)
            d.polygon([pt(r1 + 2 * SS, pdeg), pt(r1 - 10 * SS, pdeg - 1.2),
                       pt(r1 - 10 * SS, pdeg + 1.2)], fill=RED_INK)
        deg = self._deg(self.pos)
        tip, base = pt(r1 + 10 * SS, deg), pt(60 * SS, deg)
        d.line([(base[0] + 5 * SS, base[1] + 4 * SS), (tip[0] + 5 * SS, tip[1] + 4 * SS)],
               fill=(196, 150, 80, 255), width=int(3 * SS))         # soft shadow
        d.line([base, tip], fill=(20, 20, 20), width=int(3 * SS))
        d.line([pt(r1 - 20 * SS, deg), tip], fill=RED_INK, width=int(3 * SS))
        face = Image.alpha_composite(face, self._overlay)
        out = self._bezel.copy()
        out.paste(face, (12 * SS, 12 * SS), self._mask)
        return out.resize((self.w, self.h), Image.LANCZOS)

    # -- dynamics ----------------------------------------------------------------
    def set(self, value, tx=False, peak=None):
        self.target = max(0.0, min(15.0, float(value)))
        if tx != self.tx:
            self._dirty = True
        self.tx = tx
        if peak is not None and abs(peak - self.peak) > 0.05:
            self.peak = peak
            self._dirty = True

    def _tick(self):
        # damped spring: a touch of overshoot, settles in about half a second
        k, c, dt = 90.0, 13.0, 0.033
        acc = k * (self.target - self.pos) - c * self.vel
        self.vel += acc * dt
        self.pos += self.vel * dt
        self.pos = max(-0.3, min(15.4, self.pos))
        if abs(self.target - self.pos) > 0.005 or abs(self.vel) > 0.01 or self._dirty:
            self._dirty = False
            self._photo.paste(self._compose())
        self.after(33, self._tick)

    _dirty = True

    def refresh(self):
        self._dirty = True
