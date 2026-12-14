"""La génération ne doit JAMAIS modifier les fichiers d'origine, quel que soit le dossier choisi."""
import datetime as dt
import os
import shutil
import sqlite3
import zipfile

import pytest

from ps4trophy.export import ExportError, export, sha256
from ps4trophy.view import PS4View

SRC = os.path.join(os.path.dirname(__file__), "..", "exemples", "A_Way_Out_NPWR13087_00", "4_export_apres_import")
WHEN = dt.datetime(2026, 12, 13, 20, 0, tzinfo=dt.timezone.utc)


def _setup(tmp_path, folder="mes trophées"):
    root = tmp_path / folder
    d = root / "NPWR13087_00"
    shutil.copytree(SRC, d)
    shutil.move(str(d / "trophy_local.db"), str(root / "trophy_local.db"))  # base à côté du set
    v = PS4View(str(d), str(root / "trophy_local.db"))
    v.set_time(3, WHEN)
    files = [d / "TRPTITLE.DAT", d / "TRPTRANS.DAT", root / "trophy_local.db"]
    return v, root, {str(f): sha256(str(f)) for f in files}


def _unchanged(h):
    return all(sha256(p) == s for p, s in h.items())


@pytest.mark.parametrize("where", ["parent", "set", "ailleurs"])
def test_originaux_intacts(tmp_path, where):
    v, root, h = _setup(tmp_path)
    out = {"parent": root, "set": root / "NPWR13087_00", "ailleurs": tmp_path}[where]
    r = export(v, str(out))
    assert _unchanged(h)
    assert os.path.isdir(r["dossier"]) and r["dossier"] != v.set_dir
    names = zipfile.ZipFile(r["zip"]).namelist()
    base = os.path.basename(r["dossier"])
    for f in ("NPWR13087_00/TRPTITLE.DAT", "original/NPWR13087_00/TRPTITLE.DAT", "original/trophy_local.db",
              "trophy_local.db", "manifest.json", "LISEZMOI.txt"):
        assert f"{base}/{f}" in names
    # l'original joint est bien l'original, le set généré contient le trophée
    assert sha256(os.path.join(r["dossier"], "original", "trophy_local.db")) == h[str(root / "trophy_local.db")]
    c = sqlite3.connect(os.path.join(r["dossier"], "trophy_local.db"))
    assert c.execute("SELECT unlocked FROM tbl_trophy_flag WHERE trophyid=3").fetchone()[0] == 1
    assert r["base"]["ecarts_autres_jeux"] == []


def test_deux_generations_ne_secrasent_pas(tmp_path):
    v, root, h = _setup(tmp_path)
    t = dt.datetime(2026, 12, 14, 10, 0)
    a = export(v, str(tmp_path), now=t)
    b = export(v, str(tmp_path), now=t)
    assert a["dossier"] != b["dossier"] and a["zip"] != b["zip"] and _unchanged(h)


def test_sans_base(tmp_path):
    v, root, h = _setup(tmp_path)
    r = export(v, str(tmp_path), with_db=False)
    assert not os.path.exists(os.path.join(r["dossier"], "trophy_local.db"))
    assert os.path.exists(os.path.join(r["dossier"], "original", "trophy_local.db"))


def test_erreur_ne_laisse_rien(tmp_path, monkeypatch):
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    monkeypatch.setattr(v, "build", lambda: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    with pytest.raises(ExportError, match="espace disque"):
        export(v, str(out))
    assert list(out.iterdir()) == [] and _unchanged(h)


def test_original_vide_refuse(tmp_path):
    v, root, h = _setup(tmp_path)
    open(os.path.join(v.set_dir, "TRPTRANS.DAT"), "wb").close()
    with pytest.raises(ExportError, match="vide"):
        export(v, str(tmp_path))


def test_lecture_base_sans_ecriture(tmp_path):
    v, root, h = _setup(tmp_path)
    mtime = os.path.getmtime(root / "trophy_local.db")
    v.load_db(str(root / "trophy_local.db"))
    from ps4trophy.db import check_counts
    check_counts(str(root / "trophy_local.db"))
    assert _unchanged(h) and os.path.getmtime(root / "trophy_local.db") == mtime
    assert not os.path.exists(str(root / "trophy_local.db") + "-journal")
