"""Contrôle de la politique de compatibilité macOS d'une application compilée (.app).

Lit, pour chaque binaire Mach-O de l'application (tranche arm64 des binaires universels), la commande
LC_BUILD_VERSION (ou LC_VERSION_MIN_MACOSX) et en extrait :
  - minos : version minimale de déploiement DÉCLARÉE (c'est elle qui compte pour la compatibilité) ;
  - sdk   : version du SDK utilisé à la compilation (n'impose rien à l'exécution).
Échoue (code 1) si un minos dépasse la politique du projet (ps4trophy/version.py : MACOS_MIN), ou si
l'Info.plist annonce autre chose que cette politique.

    python packaging/check_macos_min.py "dist/TrophyForgePS4 Diagnostic.app" [--json rapport.json]
"""
import json
import os
import plistlib
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)
from ps4trophy.version import MACOS_MIN  # noqa: E402

LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX = 0x32, 0x24
CPU = {0x0100000C: "arm64", 0x01000007: "x86_64"}


def _ver(v):
    return f"{v >> 16}.{(v >> 8) & 0xFF}"


def _key(s):
    return tuple(int(x) for x in s.split("."))


def _thin(data):
    """Tranches Mach-O 64 bits (fat ou non) → [(arch, octets)]."""
    if data[:4] == b"\xca\xfe\xba\xbe":
        n = struct.unpack(">I", data[4:8])[0]
        out = []
        for i in range(n):
            cpu, _sub, off, size, _al = struct.unpack(">iiIII", data[8 + 20 * i:28 + 20 * i])
            out.append((CPU.get(cpu, hex(cpu)), data[off:off + size]))
        return out
    if data[:4] == b"\xcf\xfa\xed\xfe":
        return [(CPU.get(struct.unpack("<i", data[4:8])[0], "?"), data)]
    return []


def versions(m):
    ncmds = struct.unpack("<I", m[16:20])[0]
    off = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack("<II", m[off:off + 8])
        if cmd == LC_BUILD_VERSION:
            minos, sdk = struct.unpack("<II", m[off + 12:off + 20])
            return _ver(minos), _ver(sdk)
        if cmd == LC_VERSION_MIN_MACOSX:
            minos, sdk = struct.unpack("<II", m[off + 8:off + 16])
            return _ver(minos), _ver(sdk)
        off += size
    return None, None


def scan(app):
    rows = []
    for root, _d, files in os.walk(app):
        for f in files:
            p = os.path.join(root, f)
            if os.path.islink(p) or os.path.getsize(p) < 32:
                continue
            with open(p, "rb") as fh:
                head = fh.read(4)
                if head not in (b"\xca\xfe\xba\xbe", b"\xcf\xfa\xed\xfe"):
                    continue
                data = head + fh.read()
            for arch, m in _thin(data):
                minos, sdk = versions(m)
                rows.append({"fichier": os.path.relpath(p, app), "arch": arch, "minos": minos, "sdk": sdk})
    return rows


def main():
    app = sys.argv[1]
    rows = scan(app)
    worst = max((r for r in rows if r["minos"]), key=lambda r: _key(r["minos"]))
    plist = plistlib.load(open(os.path.join(app, "Contents", "Info.plist"), "rb"))
    declared = plist.get("LSMinimumSystemVersion")
    archs = sorted({r["arch"] for r in rows})
    over = [r for r in rows if r["minos"] and _key(r["minos"]) > _key(MACOS_MIN)]
    print(f"Politique du projet (MACOS_MIN) : {MACOS_MIN}")
    print(f"Info.plist LSMinimumSystemVersion : {declared}")
    print(f"Binaires Mach-O : {len(rows)} tranches · architectures : {', '.join(archs)}")
    print(f"minos le plus élevé : {worst['minos']} ({worst['fichier']}, sdk {worst['sdk']})")
    for name in ("MacOS/", "QtCore", "QtWidgets", "Shiboken", "libpyside6", "Python"):
        r = next((r for r in rows if name in r["fichier"]), None)
        if r:
            print(f"  {r['fichier']} [{r['arch']}] minos {r['minos']} · sdk {r['sdk']}")
    over_any = [r for r in rows if r["minos"] and _key(r["minos"]) > _key(MACOS_MIN)]
    if "--json" in sys.argv:
        import platform
        def _ver_of(mod):
            try:
                return __import__(mod).__version__
            except Exception:
                return None
        build_py = os.path.join(ROOT, "ps4trophy", "_build.py")
        commit = None
        if os.path.isfile(build_py):
            for line in open(build_py, encoding="utf-8"):
                if line.startswith("BUILD_COMMIT"):
                    commit = line.split("=", 1)[1].strip().strip('"')
        json.dump({"policy_macos_min": MACOS_MIN, "observed_macos_min": worst["minos"],
                   "info_plist_min": declared, "conforme": not over_any and declared == MACOS_MIN,
                   "architectures": archs, "pyside6": _ver_of("PySide6"), "pyinstaller": _ver_of("PyInstaller"),
                   "python": platform.python_version(), "build_machine": f"macOS {platform.mac_ver()[0]} "
                   f"{platform.machine()}", "built_locally": os.environ.get("TF_LOCAL_BUILD") == "1",
                   "build_commit": commit, "binaries": rows},
                  open(sys.argv[sys.argv.index("--json") + 1], "w"), indent=1)
    ok = True
    if over:
        ok = False
        print(f"\nÉCHEC : {len(over)} binaire(s) exigent plus que macOS {MACOS_MIN} :")
        for r in over[:20]:
            print(f"  {r['fichier']} [{r['arch']}] minos {r['minos']}")
    if declared != MACOS_MIN:
        ok = False
        print(f"\nÉCHEC : l'Info.plist annonce {declared}, la politique est {MACOS_MIN}.")
    print("\nCONFORME à la politique." if ok else "\nDISTRIBUTION BLOQUÉE.")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
