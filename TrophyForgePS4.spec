# -*- mode: python ; coding: utf-8 -*-
# Compilation de Trophy Forge PS4 avec PyInstaller :  pyinstaller TrophyForgePS4.spec
# Donne dist/Trophy Forge PS4.app (macOS) ou dist/TrophyForgePS4/TrophyForgePS4.exe (Windows).
import sys

block_cipher = None
hidden = ["PySide6.QtWebView", "PySide6.QtQuick", "PySide6.QtQml", "cryptography"]

a = Analysis(
    ["TrophyForgePS4.py"],
    pathex=["."],
    datas=[("ps3trophy/icon.png", "ps3trophy"), ("ps4trophy/icon.png", "ps4trophy")],
    hiddenimports=hidden,
    excludes=["tkinter"],
    cipher=block_cipher,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
icon = "packaging/windows/TrophyForgePS4.ico" if sys.platform.startswith("win") else "packaging/macos/AppIconPS4.icns"
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="TrophyForgePS4",
    console=False,
    icon=icon,
)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, name="TrophyForgePS4")
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="Trophy Forge PS4.app",
        icon="packaging/macos/AppIconPS4.icns",
        bundle_identifier="com.trophyforge.ps4",
        info_plist={"CFBundleShortVersionString": "1.0", "CFBundleVersion": "1.0",
                    "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "11.0"},
    )
