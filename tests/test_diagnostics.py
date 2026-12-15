"""Diagnostic en lecture seule : retrouve les vraies pertes, ignore la renumérotation, n'écrit rien,
et le rapport anonymisé ne contient que des champs autorisés."""
import json
import os
import shutil
import sqlite3

import pytest

from ps4trophy.diagnostics import (anonymize_report, compare_databases, compute_sha256, export_report,
                                   inspect_database, inspect_files, render_text)

EX = os.path.join(os.path.dirname(__file__), "..", "exemples", "A_Way_Out_NPWR13087_00", "4_export_apres_import")


def _rebuilt_copy(src, dst, lose=None, renumber=True):
    """Simule une reconstruction : identifiants internes changés (+ éventuellement un trophée perdu), VACUUM."""
    shutil.copy(src, dst)
    c = sqlite3.connect(dst)
    if renumber:
        c.execute("UPDATE tbl_trophy_title SET id = id + 100")
        c.execute("UPDATE tbl_trophy_flag SET title_id = title_id + 100")
    if lose is not None:
        c.execute("UPDATE tbl_trophy_flag SET unlocked=0, time_unlocked='0001-01-01T00:00:00.00Z' WHERE trophyid=?",
                  (lose,))
    c.commit()
    c.execute("VACUUM")
    c.close()


@pytest.fixture
def bases(tmp_path):
    a = str(tmp_path / "avant.db")
    shutil.copy(os.path.join(EX, "trophy_local.db"), a)
    return a, tmp_path


def test_renumerotation_seule_pas_de_faux_positif(bases):
    a, tmp = bases
    b = str(tmp / "apres.db")
    _rebuilt_copy(a, b)
    r = compare_databases(a, b)
    assert len(r["jeux_renumerotes"]) == 1
    assert r["trophees_perdus"] == r["trophees_gagnes"] == r["dates_modifiees"] == []
    assert r["trophees_ajoutes"] == r["trophees_retires"] == []
    assert "DATA_LOSS_DETECTED" not in r["alertes"] and "INTERNAL_IDS_CHANGED" in r["alertes"]


def test_perte_detectee_malgre_renumerotation(bases):
    a, tmp = bases
    b = str(tmp / "apres.db")
    _rebuilt_copy(a, b, lose=1)
    r = compare_databases(a, b)
    assert r["trophees_perdus"] == [("NPWR13087_00", 1)]
    assert "DATA_LOSS_DETECTED" in r["alertes"]
    pub = anonymize_report(r)
    assert pub["differences"]["lost_trophies"] == 1 and pub["lost"] == {"jeu 1": [{"trophee": 1, "type": "argent"}]}


def test_lecture_seule_rien_ne_change(bases):
    a, tmp = bases
    b = str(tmp / "apres.db")
    _rebuilt_copy(a, b, lose=1)
    h = {p: (compute_sha256(p), os.path.getmtime(p)) for p in (a, b)}
    compare_databases(a, b)
    inspect_files([a, b])
    assert {p: (compute_sha256(p), os.path.getmtime(p)) for p in (a, b)} == h
    assert not [f for f in os.listdir(tmp) if f.endswith(("-journal", "-wal", "-shm"))]


def test_anonymise_par_liste_blanche(bases):
    a, tmp = bases
    b = str(tmp / "apres.db")
    _rebuilt_copy(a, b, lose=1)
    for rep in (anonymize_report(compare_databases(a, b)), anonymize_report(inspect_database(a))):
        txt = json.dumps(rep) + render_text(rep)
        for interdit in ("NPWR", "A Way Out", "2026-", str(tmp), "avant.db", "sha256", "revision", "0123456789abcdef"):
            assert interdit not in txt, interdit
        assert rep["anonymized"] is True and rep["source_files_modified"] is False


def test_base_seule(bases):
    a, _ = bases
    info = inspect_database(a)
    assert info["pragmas"]["integrity_check"] == "ok" and len(info["jeux"]) == 1 and info["ecarts_compteurs"] == []


def test_fichiers_inspectes(bases, tmp_path):
    a, _ = bases
    vide = tmp_path / "TRPTITLE.DAT"
    vide.write_bytes(b"")
    r = {x["nom"]: x for x in inspect_files([a, os.path.join(EX, "TRPTITLE.DAT"), str(vide), str(tmp_path / "absent")])}
    assert r["avant.db"]["type"] == "sqlite"
    assert r["absent"]["present"] is False
    assert r["TRPTITLE.DAT"]["erreur"]  # le fichier vide est signalé, pas ignoré


def test_pas_une_base(tmp_path):
    p = tmp_path / "x.db"
    p.write_bytes(b"pas une base")
    with pytest.raises(ValueError):
        inspect_database(str(p))


def test_base_tronquee_signalee(bases, tmp_path):
    a, _ = bases
    t = tmp_path / "tronquee.db"
    t.write_bytes(open(a, "rb").read()[:6000])
    with pytest.raises(sqlite3.DatabaseError):
        inspect_database(str(t))


def test_export_refuse_ecrasement(bases, tmp_path):
    a, _ = bases
    rep = anonymize_report(inspect_database(a))
    out = str(tmp_path / "rapport.txt")
    export_report(rep, out)
    with pytest.raises(FileExistsError):
        export_report(rep, out)
    j = str(tmp_path / "rapport.json")
    export_report(rep, j)
    assert json.load(open(j))["anonymized"] is True
