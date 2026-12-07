# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for building standalone OutReach (one-file GUI).

Windows: dist/OutReach.exe · Linux: dist/OutReach · macOS: dist/OutReach.app

Only safe starter files are bundled — private user data (.env, .outlook_token.json,
template_pdfs.json, recruiters.csv, sent_log.csv, scheduled_send.json, *.pdf) is NEVER included.
"""

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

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
icns_path = root / "assets" / "outreach.icns"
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
        *collect_submodules("gui"),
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

if sys.platform == "darwin":
    # macOS: a one-folder build wrapped in an .app bundle (one-file .app bundles
    # are deprecated by PyInstaller and start slowly).
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="OutReach",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        icon=str(icns_path) if icns_path.is_file() else None,
    )
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="OutReach")
    sys.path.insert(0, SPECPATH)
    from version import __version__ as app_version
    app = BUNDLE(
        coll,
        name="OutReach.app",
        icon=str(icns_path) if icns_path.is_file() else None,
        bundle_identifier="io.github.gabrieliusuosis.outreach",
        info_plist={
            "CFBundleName": "OutReach",
            "CFBundleDisplayName": "OutReach",
            "CFBundleShortVersionString": app_version,
            "CFBundleVersion": app_version,
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "LSMinimumSystemVersion": "11.0",
        },
    )
else:
    # Windows (.exe) and Linux: a single self-contained executable.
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
        icon=str(ico_path) if (ico_path.is_file() and sys.platform == "win32") else None,
    )
