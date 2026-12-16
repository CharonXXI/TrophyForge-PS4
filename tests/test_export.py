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


def _dump(p):
    c = sqlite3.connect(p)
    try:
        return list(c.iterdump())
    finally:
        c.close()


def _unchanged(h):
    return all(sha256(p) == s for p, s in h.items())


@pytest.mark.parametrize("where", ["parent_et_dossier_de_la_base", "ailleurs"])
def test_originaux_intacts(tmp_path, where):
    v, root, h = _setup(tmp_path)
    out = {"parent_et_dossier_de_la_base": root, "ailleurs": tmp_path}[where]
    r = export(v, str(out), with_db=True)
    assert _unchanged(h) and r["statut"] == "ok" and r["originaux_intacts"]
    assert os.path.isdir(r["dossier"]) and r["dossier"].endswith("_PRIVE")
    names = zipfile.ZipFile(r["zip"]).namelist()
    base = os.path.basename(r["dossier"])
    for f in ("a_importer/NPWR13087_00/TRPTITLE.DAT", "a_importer/trophy_local.db",
              "sauvegarde/NPWR13087_00/TRPTITLE.DAT", "sauvegarde/trophy_local.db",
              "manifest.json", "LISEZMOI.txt", "ARCHIVE_PRIVEE.txt"):
        assert f"{base}/{f}" in names, f
    # instantané SQLite : même contenu logique (l'empreinte du fichier peut différer)
    assert _dump(os.path.join(r["dossier"], "sauvegarde", "trophy_local.db")) == _dump(str(root / "trophy_local.db"))
    c = sqlite3.connect(os.path.join(r["dossier"], "a_importer", "trophy_local.db"))
    assert c.execute("SELECT unlocked FROM tbl_trophy_flag WHERE trophyid=3").fetchone()[0] == 1
    c.close()
    assert r["base"]["ecarts_autres_jeux"] == []
    assert not [f for f in os.listdir(out) if f.endswith(".en_cours")]


def test_deux_generations_ne_secrasent_pas(tmp_path):
    v, root, h = _setup(tmp_path)
    t = dt.datetime(2026, 12, 14, 10, 0)
    a = export(v, str(tmp_path), now=t)
    b = export(v, str(tmp_path), now=t)
    assert a["dossier"] != b["dossier"] and a["zip"] != b["zip"] and _unchanged(h)
    assert b["dossier"].endswith("_PRIVE_2")


def test_base_modifiee_exclue_par_defaut(tmp_path):
    import json
    v, root, h = _setup(tmp_path)
    r = export(v, str(tmp_path))
    assert not r["base_modifiee_incluse"]
    assert not os.path.exists(os.path.join(r["dossier"], "a_importer", "trophy_local.db"))
    assert os.path.exists(os.path.join(r["dossier"], "sauvegarde", "trophy_local.db"))
    m = json.load(open(os.path.join(r["dossier"], "manifest.json"), encoding="utf-8"))
    assert m["type"] == "archive_privee" and m["base_modifiee_incluse"] is False and m["sauvegarde_base_incluse"]
    lis = open(os.path.join(r["dossier"], "LISEZMOI.txt"), encoding="utf-8").read()
    assert "a_importer/trophy_local.db" not in lis and "sauvegarde/trophy_local.db" in lis


def test_avertissement_archive_privee(tmp_path):
    v, root, h = _setup(tmp_path)
    r = export(v, str(tmp_path))
    txt = open(os.path.join(r["dossier"], "ARCHIVE_PRIVEE.txt"), encoding="utf-8").read()
    assert "ARCHIVE PRIVÉE" in txt and "Ne pas publier" in txt and "RAPPORT ANONYMISÉ" in txt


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


def test_refuse_sortie_dans_le_set(tmp_path):
    v, root, h = _setup(tmp_path)
    sub = root / "NPWR13087_00" / "sortie"
    sub.mkdir()
    with pytest.raises(ExportError, match="intérieur du dossier du jeu"):
        export(v, str(sub))
    assert _unchanged(h)


def test_refuse_lien_symbolique_vers_le_set(tmp_path):
    v, root, h = _setup(tmp_path)
    link = tmp_path / "raccourci"
    os.symlink(v.set_dir, link)
    with pytest.raises(ExportError, match="intérieur du dossier du jeu"):
        export(v, str(link))
    try:
        rel = os.path.relpath(v.set_dir)  # chemin relatif vers le même dossier
    except ValueError:  # Windows : dossier temporaire et dossier courant sur deux lecteurs différents
        rel = None
    if rel:
        with pytest.raises(ExportError):
            export(v, rel)
    assert _unchanged(h)


def test_droits_refuses(tmp_path, monkeypatch):
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    real = os.makedirs
    monkeypatch.setattr(os, "makedirs", lambda *a, **k: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    with pytest.raises(ExportError, match="Droits insuffisants"):
        export(v, str(out))
    monkeypatch.setattr(os, "makedirs", real)
    assert list(out.iterdir()) == [] and _unchanged(h)


def test_disque_plein_avant_ecriture(tmp_path, monkeypatch):
    v, root, h = _setup(tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 10, 10))
    with pytest.raises(ExportError, match="Espace disque insuffisant"):
        export(v, str(tmp_path))
    assert _unchanged(h)


@pytest.mark.parametrize("cut", [0, 20, 400, 5000])
def test_fichier_tronque_refuse(tmp_path, cut):
    from ps4trophy.trp import PS4TrophySet
    d = tmp_path / "NPWR13087_00"
    shutil.copytree(SRC, d)
    data = open(d / "TRPTITLE.DAT", "rb").read()
    open(d / "TRPTITLE.DAT", "wb").write(data[:cut])
    with pytest.raises(ValueError, match="tronqué|vide|invalide"):
        PS4TrophySet(str(d))


def test_fichiers_inverses_refuses(tmp_path):
    from ps4trophy.trp import PS4TrophySet
    d = tmp_path / "NPWR13087_00"
    shutil.copytree(SRC, d)
    os.rename(d / "TRPTITLE.DAT", d / "x")
    os.rename(d / "TRPTRANS.DAT", d / "TRPTITLE.DAT")
    os.rename(d / "x", d / "TRPTRANS.DAT")
    with pytest.raises(ValueError, match="blocs manquants"):
        PS4TrophySet(str(d))


# ---------------------------------------------------------------- lot C
def test_echec_compression_reussite_partielle(tmp_path, monkeypatch):
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    monkeypatch.setattr(zipfile.ZipFile, "write", lambda *a, **k: (_ for _ in ()).throw(OSError(28, "plein")))
    r = export(v, str(out))
    assert r["statut"] == "partiel" and r["zip"] is None and r["zip_erreur"]
    assert os.path.isfile(os.path.join(r["dossier"], "a_importer", "NPWR13087_00", "TRPTITLE.DAT"))
    assert sorted(os.listdir(out)) == [os.path.basename(r["dossier"])]  # aucun zip ni temporaire restant
    assert _unchanged(h)


def test_echec_verification_zip(tmp_path, monkeypatch):
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    monkeypatch.setattr(zipfile.ZipFile, "testzip", lambda self: "a_importer/x")
    r = export(v, str(out))
    assert r["statut"] == "partiel" and "vérification" in r["zip_erreur"]
    assert sorted(os.listdir(out)) == [os.path.basename(r["dossier"])]


def test_interruption_apres_publication(tmp_path, monkeypatch):
    """Arrêt brutal juste après la publication : le dossier publié est complet et cohérent."""
    import json
    from ps4trophy import export as E
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    monkeypatch.setattr(E, "make_zip", lambda folder: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        export(v, str(out))
    [d] = os.listdir(out)
    m = json.load(open(out / d / "manifest.json", encoding="utf-8"))
    for rel, digest in m["fichiers_sha256"].items():
        assert sha256(str(out / d / rel)) == digest
    assert _unchanged(h)


def _gen(args):
    src, out, i = args
    import ps4trophy.export as E
    from ps4trophy.view import PS4View
    v = PS4View(os.path.join(src, "NPWR13087_00"), os.path.join(src, "trophy_local.db"))
    v.set_time(3, WHEN + dt.timedelta(minutes=i))
    return E.export(v, out, now=dt.datetime(2026, 12, 15, 3, 0))["dossier"]


def test_generations_simultanees(tmp_path):
    import json
    import multiprocessing as mp
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    with mp.get_context("spawn").Pool(4) as pool:
        dirs = pool.map(_gen, [(str(root), str(out), i) for i in range(8)])
    assert len(set(dirs)) == 8  # 8 dossiers distincts malgré le même horodatage
    for d in dirs:
        m = json.load(open(os.path.join(d, "manifest.json"), encoding="utf-8"))
        for rel, digest in m["fichiers_sha256"].items():
            assert sha256(os.path.join(d, rel)) == digest
    assert not [f for f in os.listdir(out) if f.startswith(".")]
    assert _unchanged(h)


def test_lien_physique_vers_la_base(tmp_path):
    """Lien physique de la base d'origine dans le dossier de sortie : jamais écrit, jamais modifié."""
    v, root, h = _setup(tmp_path)
    out = tmp_path / "sortie"
    out.mkdir()
    os.link(root / "trophy_local.db", out / "trophy_local.db")
    r = export(v, str(out), with_db=True)
    assert os.path.samefile(out / "trophy_local.db", root / "trophy_local.db") and _unchanged(h)
    assert r["dossier"].startswith(str(out))


def test_dossier_identique_au_set_par_identite(tmp_path, monkeypatch):
    """Si le système voit le dossier de sortie comme le même dossier que le set alors que les chemins
    diffèrent (montage, lien physique de dossier), l'identité de fichier le détecte."""
    from ps4trophy import export as E
    v, root, h = _setup(tmp_path)
    alias = tmp_path / "alias"
    alias.mkdir()
    real_same = os.path.samefile
    monkeypatch.setattr(E.os.path, "samefile",
                        lambda a, b: True if os.path.realpath(a) == str(alias) else real_same(a, b))
    with pytest.raises(ExportError, match="intérieur du dossier du jeu"):
        export(v, str(alias))


class _Conn(sqlite3.Connection):
    main_before = None


def _wal_commit(db, title="MARQUEUR_FICTIF"):
    """Transaction validée qui reste dans le WAL : le fichier principal ne change pas."""
    c = _Conn(db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.main_before = sha256(db)  # après le passage en WAL (qui réécrit l'en-tête)
    c.execute("UPDATE tbl_trophy_title SET title=? WHERE trophy_title_id='NPWR13087_00'", (title,))
    c.commit()
    return c  # garder ouverte : le WAL n'est pas reversé dans la base


@pytest.mark.parametrize("with_db", [False, True])
def test_sauvegarde_inclut_transactions_wal(tmp_path, with_db):
    """Cas de Codex (message 001, §1) : la sauvegarde doit contenir une transaction validée restée dans le WAL."""
    v, root, _ = _setup(tmp_path)
    db = str(root / "trophy_local.db")
    c = _wal_commit(db)
    try:
        assert sha256(db) == c.main_before and os.path.exists(db + "-wal")
        v = PS4View(str(root / "NPWR13087_00"), db)
        v.set_time(3, WHEN)
        assert v.title == "MARQUEUR_FICTIF"
        r = export(v, str(tmp_path), with_db=with_db)
        assert r["statut"] == "ok" and r["originaux_intacts"]
        for part in ["sauvegarde"] + (["a_importer"] if with_db else []):
            out = os.path.join(r["dossier"], part, "trophy_local.db")
            assert not [f for f in os.listdir(os.path.dirname(out)) if f.startswith("trophy_local.db-")]
            k = sqlite3.connect(out)
            assert k.execute("SELECT title FROM tbl_trophy_title WHERE trophy_title_id='NPWR13087_00'"
                             ).fetchone()[0] == "MARQUEUR_FICTIF"
            assert k.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            k.close()
        import json
        m = json.load(open(os.path.join(r["dossier"], "manifest.json"), encoding="utf-8"))
        assert "trophy_local.db-wal" in m["originaux_sha256"]
    finally:
        c.close()


def test_wal_modifie_pendant_generation_detecte(tmp_path):
    """Une transaction validée dans le WAL pendant la génération change les originaux : détectée."""
    import ps4trophy.export as E
    v, root, _ = _setup(tmp_path)
    db = str(root / "trophy_local.db")
    c = _wal_commit(db, "AVANT")
    orig = E.readme

    def sneaky(*a, **k):
        c.execute("UPDATE tbl_trophy_title SET title='PENDANT' WHERE trophy_title_id='NPWR13087_00'")
        c.commit()
        return orig(*a, **k)
    try:
        E.readme = sneaky
        with pytest.raises(ExportError):
            export(v, str(tmp_path))
    finally:
        E.readme = orig
        c.close()
