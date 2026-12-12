"""Make the bits the MSI needs from the repo: app.ico, License.rtf and the
installer banner/side pictures.

    python packaging/make_installer_art.py [icon-name]

icon-name is one of make_icons.CANDIDATES (default: meter).
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_icons as MI  # noqa: E402

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "build"
DEFAULT_ICON = "meter"


def licence_rtf():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    esc = text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    paras = [p.replace("\n", " ").strip() for p in esc.split("\n\n")]
    body = "\\par\\par\n".join(paras)
    rtf = ("{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Segoe UI;}}\\fs18\n"
           "{\\b FT-897 Display}\\par\\par\n" + body + "\\par}")
    (OUT / "License.rtf").write_text(rtf, encoding="ascii", errors="replace")


def banner(icon):
    """493x58 strip across the top of most pages. Text sits on the left."""
    im = Image.new("RGB", (493, 58), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((380, 0, 493, 58), fill=MI.BG)
    d.polygon([(350, 0), (380, 0), (380, 58), (330, 58)], fill=MI.BG)
    d.line((330, 57, 493, 57), fill=MI.AMBER, width=3)
    small = icon.resize((46, 46), Image.LANCZOS)
    im.paste(small, (436, 6), small)
    im.save(OUT / "banner.bmp")


def side(icon):
    """493x312 for the welcome and finish pages. Only the left 164 px
    show the picture; text goes over the white part on the right."""
    im = Image.new("RGB", (493, 312), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 164, 312), fill=MI.BG)
    d.line((164, 0, 164, 312), fill=MI.AMBER, width=4)
    big = icon.resize((120, 120), Image.LANCZOS)
    im.paste(big, (22, 40), big)
    d.text((82, 200), "FT-897", font=MI.font(26), fill=MI.AMBER, anchor="mm")
    d.text((82, 230), "Display", font=MI.font(20, False), fill=MI.TEXT, anchor="mm")
    for i in range(9):          # little S-meter row along the bottom
        d.rounded_rectangle((22 + i * 14, 268 - i * 3, 32 + i * 14, 280),
                            radius=2, fill=MI.AMBER if i < 7 else MI.RED)
    im.save(OUT / "dialog.bmp")


def main(argv):
    name = argv[0] if argv else DEFAULT_ICON
    OUT.mkdir(exist_ok=True)
    icon = MI.CANDIDATES[name]()
    MI.save_ico(icon, HERE / "app.ico")
    banner(icon)
    side(icon)
    licence_rtf()
    print(f"icon '{name}' -> {HERE / 'app.ico'}; installer art -> {OUT}")


if __name__ == "__main__":
    main(sys.argv[1:])
