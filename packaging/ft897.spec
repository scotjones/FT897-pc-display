# PyInstaller spec: builds dist/FT897Display/ (one folder, no console window).
# Run from the repo root:  pyinstaller packaging/ft897.spec --noconfirm
from pathlib import Path

ROOT = Path(SPECPATH).parent

a = Analysis(
    [str(ROOT / "ft897_display.py")],
    pathex=[str(ROOT)],
    datas=[(str(ROOT / "packaging" / "app.ico"), "packaging")],
    hiddenimports=["serial.tools.list_ports"],
    excludes=["pytest", "unittest", "pydoc_data"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="FT897Display",
    icon=str(ROOT / "packaging" / "app.ico"),
    console=False,
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="FT897Display", upx=False)
