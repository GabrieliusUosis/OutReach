# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone OutReach.exe (Windows, one-file GUI).

Only safe starter files are bundled — private user data (.env, .outlook_token.json,
template_pdfs.json, recruiters.csv, sent_log.csv, *.pdf) is NEVER included.
"""

from pathlib import Path

root = Path(SPECPATH).resolve()

datas = [
    (str(root / "email_template.txt"), "."),
    (str(root / "recruiters.example.csv"), "."),
    (str(root / ".env.example"), "."),
]
tpl_dir = root / "templates"
if tpl_dir.is_dir():
    for tpl_file in sorted(tpl_dir.glob("*.txt")):
        datas.append((str(tpl_file), "templates"))

ico_path = root / "assets" / "outreach.ico"
if ico_path.is_file():
    datas.append((str(ico_path), "assets"))
png_icon_path = root / "assets" / "outreach.png"
if png_icon_path.is_file():
    datas.append((str(png_icon_path), "assets"))
assets_dir = root / "assets"
if assets_dir.is_dir():
    for hdr_logo in sorted(assets_dir.glob("logo_hdr_*.png")):
        datas.append((str(hdr_logo), "assets"))

a = Analysis(
    [str(root / "app.py")],
    pathex=[str(root)],
    binaries=[],
    datas=datas,
    hiddenimports=[
        "mail_providers",
        "send_emails",
        "welcome_wizard",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "numpy",
        "pandas",
        "scipy",
        "pytest",
    ],
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="OutReach",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ico_path) if ico_path.is_file() else None,
)
