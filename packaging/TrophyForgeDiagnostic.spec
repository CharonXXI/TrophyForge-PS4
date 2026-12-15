# PyInstaller — TrophyForge PS4 Diagnostic (lecture seule), mode dossier (onedir).
#   pyinstaller packaging/TrophyForgeDiagnostic.spec --noconfirm
# Résultat : dist/TrophyForgePS4-Diagnostic/ (Windows, Linux) ou dist/TrophyForgePS4 Diagnostic.app (macOS).
# N'embarque ni le moteur PS3 (seul son thème XMB, autonome), ni les modules de modification, ni QtWebView / QtNetwork, ni cryptography.
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, ROOT)

# identifiant de compilation injecté dans le programme (fichier généré, non versionné)
import subprocess
commit = (os.environ.get("GITHUB_SHA") or "")[:7]
if not commit:
    try:
        commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"], capture_output=True,
                                text=True).stdout.strip()
    except OSError:
        commit = ""
if not commit and os.path.isfile(os.path.join(SPECPATH, "SOURCE_COMMIT")):  # archive des sources (sans .git)
    commit = open(os.path.join(SPECPATH, "SOURCE_COMMIT"), encoding="utf-8").read().strip()
note = os.environ.get("TF_BUILD_NOTE", "").replace('"', "'")
with open(os.path.join(ROOT, "ps4trophy", "_build.py"), "w", encoding="utf-8") as f:
    f.write(f'BUILD_COMMIT = "{commit or "local"}"\nBUILD_NOTE = "{note}"\n')

from ps4trophy.version import DIAGNOSTIC_BUNDLE_VERSION, DIAGNOSTIC_VERSION, MACOS_MIN
NAME = "TrophyForgePS4-Diagnostic"
EXCLUDES = [
    # moteur PS3 exclu, SAUF ps3trophy.theme (thème XMB commun, module autonome)
    "ps3trophy.gui", "ps3trophy.generator", "ps3trophy.online", "ps3trophy.webgrab", "ps3trophy.library",
    "ps3trophy.paths", "ps3trophy.pfd", "ps3trophy.ps3ftp", "ps3trophy.rarete", "ps3trophy.trophyset",
    "ps3trophy.tropsys", "ps3trophy.__main__", "ps4trophy.app", "ps4trophy.export", "ps4trophy.view", "ps4trophy.trpfile", "cryptography",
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
                 info_plist={"CFBundleShortVersionString": DIAGNOSTIC_BUNDLE_VERSION,
                             "CFBundleVersion": f"{DIAGNOSTIC_BUNDLE_VERSION}.{commit or '0'}",
                             "CFBundleGetInfoString": f"TrophyForge PS4 Diagnostic {DIAGNOSTIC_VERSION}",
                             "NSHighResolutionCapable": True,
                             "LSMinimumSystemVersion": MACOS_MIN})  # politique du projet, contrôlée après coup
