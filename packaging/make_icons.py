"""Draw the app icon candidates and write .ico / .png files.

    python packaging/make_icons.py            # all candidates + preview sheet
    python packaging/make_icons.py meter      # just one, as packaging/app.ico

Everything is drawn at 1024 px and scaled down, so edges stay smooth.
Needs Pillow only.
"""

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
S = 1024
AMBER = (255, 176, 0)
AMBER_DIM = (110, 76, 10)
BG = (16, 20, 24)
PANEL = (26, 32, 39)
TEXT = (200, 208, 216)
RED = (255, 77, 77)
GREEN = (61, 220, 132)
ICO_SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def font(size, bold=True):
    names = (["DejaVuSans-Bold.ttf", "arialbd.ttf", "segoeuib.ttf"] if bold
             else ["DejaVuSans.ttf", "arial.ttf", "segoeui.ttf"])
    for n in names:
        for base in ("", "/usr/share/fonts/truetype/dejavu/", "C:/Windows/Fonts/"):
            try:
                return ImageFont.truetype(base + n, size)
            except OSError:
                pass
    return ImageFont.load_default()


def tile(fill=BG, outline=(60, 70, 80)):
    """Rounded-square base that every candidate sits on."""
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((24, 24, S - 24, S - 24), radius=190, fill=fill,
                        outline=outline, width=14)
    return im, d


def glow(im, d_fn, radius=18):
    """Draw something twice: blurred underneath for an LCD-ish glow."""
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d_fn(ImageDraw.Draw(layer))
    im.alpha_composite(layer.filter(ImageFilter.GaussianBlur(radius)))
    im.alpha_composite(layer)


# ---------------------------------------------------------------- candidates

def meter():
    """Amber analogue S-meter with a needle, like the app's main meter."""
    im, d = tile()
    d.rounded_rectangle((110, 170, S - 110, S - 230), radius=70, fill=AMBER,
                        outline=(255, 214, 120), width=10)
    cx, cy, r = S // 2, 820, 520
    a0, a1 = 215, 325
    d.arc((cx - r, cy - r, cx + r, cy + r), a0, 290, fill=(40, 30, 10), width=16)
    d.arc((cx - r, cy - r, cx + r, cy + r), 290, a1, fill=(200, 30, 30), width=26)
    for i in range(10):
        a = math.radians(a0 + (a1 - a0) * i / 9)
        ln = 56 if i % 2 == 0 else 34
        x1, y1 = cx + r * math.cos(a), cy + r * math.sin(a)
        x2, y2 = cx + (r - ln) * math.cos(a), cy + (r - ln) * math.sin(a)
        d.line((x1, y1, x2, y2), fill=(40, 30, 10) if i < 7 else (200, 30, 30), width=12)
    a = math.radians(285)
    d.line((cx, cy, cx + (r + 20) * math.cos(a), cy + (r + 20) * math.sin(a)),
           fill=(20, 20, 20), width=22)
    d.ellipse((cx - 70, 700, cx + 70, 840), fill=(30, 30, 30))
    d.text((S // 2, 900), "FT-897", font=font(120), fill=TEXT, anchor="mm")
    return im


def lcd():
    """Glowing amber frequency digits on a dark LCD."""
    im, d = tile()
    d.rounded_rectangle((90, 250, S - 90, S - 250), radius=60, fill=(30, 22, 6),
                        outline=(80, 60, 20), width=10)
    glow(im, lambda g: g.text((S // 2, S // 2 + 10), "14.2", font=font(330),
                              fill=AMBER, anchor="mm"))
    d.text((150, 300), "USB", font=font(70), fill=AMBER)
    for i in range(9):
        x = 150 + i * 80
        d.rounded_rectangle((x, 680, x + 60, 720), radius=12,
                            fill=AMBER if i < 6 else AMBER_DIM)
    return im


def mast():
    """Antenna mast sending out waves, with an amber signal."""
    im, d = tile(fill=(18, 30, 46), outline=(50, 80, 110))
    cx = S // 2
    d.polygon([(cx, 300), (cx - 140, 860), (cx + 140, 860)], outline=TEXT, width=0)
    for t in range(5):
        y = 360 + t * 100
        w = 20 + (y - 300) * 140 / 560
        d.line((cx - w, y, cx + w + 28, y + 100), fill=TEXT, width=14)
        d.line((cx + w, y, cx - w - 28, y + 100), fill=TEXT, width=14)
    d.line((cx, 300, cx - 140, 860), fill=TEXT, width=22)
    d.line((cx, 300, cx + 140, 860), fill=TEXT, width=22)
    d.line((cx, 250, cx, 330), fill=TEXT, width=24)
    d.ellipse((cx - 44, 206, cx + 44, 294), fill=AMBER)

    def waves(g):
        for i, rr in enumerate((120, 200, 280)):
            g.arc((cx - rr, 250 - rr, cx + rr, 250 + rr), 200, 250, fill=AMBER, width=40 - i * 6)
            g.arc((cx - rr, 250 - rr, cx + rr, 250 + rr), 290, 340, fill=AMBER, width=40 - i * 6)
    glow(im, waves, 14)
    return im


def bars():
    """Rising S-meter bars with "897" on top."""
    im, d = tile()
    d.text((S // 2, 280), "897", font=font(290), fill=TEXT, anchor="mm")
    n = 7
    for i in range(n):
        x0 = 120 + i * 112
        h = 90 + i * 60
        col = AMBER if i < 5 else RED
        d.rounded_rectangle((x0, 880 - h, x0 + 84, 880), radius=22, fill=col)
    return im


def dial():
    """Big VFO tuning knob with an amber index mark."""
    im, d = tile(fill=PANEL)
    cx, cy = S // 2, S // 2
    for rr, col in ((380, (12, 14, 16)), (360, (52, 58, 66)), (300, (36, 40, 46))):
        d.ellipse((cx - rr, cy - rr, cx + rr, cy + rr), fill=col)
    for i in range(60):
        a = math.radians(i * 6)
        d.line((cx + 310 * math.cos(a), cy + 310 * math.sin(a),
                cx + 355 * math.cos(a), cy + 355 * math.sin(a)), fill=(24, 26, 30), width=8)
    d.ellipse((cx - 110, cy - 110, cx + 110, cy + 110), fill=(28, 30, 34))
    a = math.radians(-60)
    glow(im, lambda g: g.ellipse((cx + 220 * math.cos(a) - 42, cy + 220 * math.sin(a) - 42,
                                  cx + 220 * math.cos(a) + 42, cy + 220 * math.sin(a) + 42),
                                 fill=AMBER), 12)
    return im


def clipped(fn):
    """Keep anything that spills over the rounded tile inside it."""
    def wrap():
        im = fn()
        mask = Image.new("L", (S, S), 0)
        ImageDraw.Draw(mask).rounded_rectangle((24, 24, S - 24, S - 24), radius=190, fill=255)
        out = Image.new("RGBA", (S, S), (0, 0, 0, 0))
        out.paste(im, (0, 0), mask)
        return out
    return wrap


CANDIDATES = {n: clipped(f) for n, f in
              {"meter": meter, "lcd": lcd, "mast": mast, "bars": bars, "dial": dial}.items()}


def save_ico(im, path):
    im.save(path, sizes=ICO_SIZES)


def preview_sheet(images, path):
    """Each candidate at 256, 48 and 16 px on light and dark strips."""
    names = list(images)
    cw, ch = 340, 470
    sheet = Image.new("RGB", (cw * len(names), ch), (236, 238, 240))
    d = ImageDraw.Draw(sheet)
    for i, name in enumerate(names):
        x = i * cw
        big = images[name].resize((256, 256), Image.LANCZOS)
        sheet.paste(big, (x + 42, 50), big)
        d.text((x + cw // 2, 24), f"{i + 1}. {name}", font=font(26), fill=(30, 30, 30), anchor="mm")
        d.rectangle((x + 20, 330, x + cw - 20, 400), fill=(32, 32, 32))
        for j, sz in enumerate((48, 32, 16)):
            sm = images[name].resize((sz, sz), Image.LANCZOS)
            sheet.paste(sm, (x + 50 + j * 90, 365 - sz // 2), sm)
        d.text((x + cw // 2, 430), "taskbar sizes 48 / 32 / 16", font=font(17, False),
               fill=(90, 90, 90), anchor="mm")
    sheet.save(path)


def main(argv):
    if argv:
        im = CANDIDATES[argv[0]]()
        save_ico(im, HERE / "app.ico")
        im.resize((256, 256), Image.LANCZOS).save(HERE / "app.png")
        print("wrote", HERE / "app.ico")
        return
    out = HERE / "icon_candidates"
    out.mkdir(exist_ok=True)
    images = {n: f() for n, f in CANDIDATES.items()}
    for n, im in images.items():
        im.resize((256, 256), Image.LANCZOS).save(out / f"{n}.png")
    preview_sheet(images, out / "preview.png")
    print("wrote", out)


if __name__ == "__main__":
    main(sys.argv[1:])
