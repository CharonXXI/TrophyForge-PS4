# PyInstaller — TrophyForge PS4 Diagnostic (lecture seule), mode dossier (onedir).
#   pyinstaller packaging/TrophyForgeDiagnostic.spec --noconfirm
# Résultat : dist/TrophyForgePS4-Diagnostic/ (Windows, Linux) ou dist/TrophyForgePS4 Diagnostic.app (macOS).
# N'embarque ni le moteur PS3, ni les modules de modification, ni QtWebView / QtNetwork, ni cryptography.
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
NAME = "TrophyForgePS4-Diagnostic"
EXCLUDES = [
    "ps3trophy", "ps4trophy.app", "ps4trophy.export", "ps4trophy.view", "ps4trophy.trpfile", "cryptography",
    "PySide6.QtNetwork", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebView",
    "PySide6.QtWebChannel", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtPdf",
    "PySide6.QtMultimedia", "PySide6.Qt3DCore", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtSql", "PySide6.QtSvg", "PySide6.QtXml",
    "PySide6.QtDBus", "PySide6.QtBluetooth", "PySide6.QtPositioning", "PySide6.QtSerialPort",
    "tkinter", "unittest", "pydoc", "email", "http", "xmlrpc", "urllib3", "requests",
]

a = Analysis(
    [os.path.join(ROOT, "TrophyForgeDiagnostic.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "ps4trophy", "icon.png"), "ps4trophy")],
    hiddenimports=[],
    excludes=EXCLUDES,
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = (os.path.join(ROOT, "packaging", "windows", "TrophyForgePS4.ico") if sys.platform == "win32" else
        os.path.join(ROOT, "packaging", "macos", "AppIconPS4.icns") if sys.platform == "darwin" else None)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=NAME, console=False, icon=icon,
          upx=False, argv_emulation=False)
coll = COLLECT(exe, a.binaries, a.datas, name=NAME, upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="TrophyForgePS4 Diagnostic.app", icon=icon,
                 bundle_identifier="io.github.charonxxi.trophyforge-ps4-diagnostic",
                 info_plist={"CFBundleShortVersionString": "1.0.0", "CFBundleVersion": "1.0.0-alpha.1",
                             "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "11.0"})
