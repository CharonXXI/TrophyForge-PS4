"""Outils de distribution : empreinte de dossier reproductible, LISEZMOI, version."""
import os
import shutil
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "packaging"))


def test_empreinte_de_dossier_reproductible(tmp_path):
    from tree_hash import tree_hash
    a = tmp_path / "A.app"
    (a / "Contents" / "MacOS").mkdir(parents=True)
    (a / "Contents" / "MacOS" / "x").write_bytes(b"binaire")
    (a / "Contents" / "Info.plist").write_text("plist")
    os.symlink("MacOS/x", a / "Contents" / "lien")
    b = tmp_path / "B.app"
    shutil.copytree(a, b, symlinks=True)
    os.utime(b / "Contents" / "Info.plist", (0, 0))  # dates différentes : même empreinte
    assert tree_hash(str(a)) == tree_hash(str(b))
    (b / "Contents" / "Info.plist").write_text("plist modifiée")
    assert tree_hash(str(a)) != tree_hash(str(b))


def test_lisezmoi_et_version():
    from ps4trophy.version import DIAGNOSTIC_VERSION, MACOS_MIN
    assert DIAGNOSTIC_VERSION == "1.0.0-alpha.3"
    txt = open(os.path.join(ROOT, "packaging", "LISEZMOI-diagnostic.txt"), encoding="utf-8").read()
    for attendu in ("__VERSION__", f"macOS {MACOS_MIN}", "Apple Silicon", "PAS signée", "PAS un outil de réparation",
                    "restauration", "EXPÉRIMENTAL"):
        assert attendu in txt, attendu
    assert "1.0.0-alpha.3" in open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8").read()


def test_note_de_build_non_conforme(monkeypatch):
    import importlib
    import types
    fake = types.ModuleType("ps4trophy._build")
    fake.BUILD_COMMIT, fake.BUILD_NOTE = "abc1234", "Build locale NON CONFORME (Python 3.14.3) — ne pas distribuer"
    monkeypatch.setitem(sys.modules, "ps4trophy._build", fake)
    import ps4trophy.version as v
    importlib.reload(v)
    try:
        assert v.provenance()["build_note"].startswith("Build locale NON CONFORME")
    finally:
        monkeypatch.delitem(sys.modules, "ps4trophy._build")
        importlib.reload(v)
    assert "build_note" not in v.provenance()
