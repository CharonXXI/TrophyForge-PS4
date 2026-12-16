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


# ---------------------------------------------------------------- lot D
def _variant(src, dst, sql):
    shutil.copy(src, dst)
    c = sqlite3.connect(dst)
    for q in sql:
        c.execute(q)
    c.commit()
    c.execute("VACUUM")
    c.close()
    return dst


def test_identite(bases):
    a, _ = bases
    r = compare_databases(a, a)
    for k in ("trophees_perdus", "trophees_gagnes", "dates_modifiees", "attributs_modifies", "trophees_ajoutes",
              "trophees_retires", "jeux_renumerotes", "jeux_changements_tous", "revision_modifiee"):
        assert r[k] == [], k
    assert r["champs_jeux_modifies"] == {} and r["alertes"] == []
    assert all(v[0] == v[1] for v in r["pragmas"].values())


def test_identite_conserve_les_incoherences(bases, tmp_path):
    a, _ = bases
    bad = _variant(a, str(tmp_path / "incoherente.db"), ["UPDATE tbl_trophy_title SET progress = progress + 7"])
    r = compare_databases(bad, bad)
    assert r["incoherences"]["persistantes"] == ["NPWR13087_00"] and r["trophees_perdus"] == []
    assert "DATA_LOSS_DETECTED" not in r["alertes"] and "COUNTERS_INCONSISTENT" in r["alertes"]


def test_symetrie(bases, tmp_path):
    a, _ = bases
    b = _variant(a, str(tmp_path / "b.db"), [
        "UPDATE tbl_trophy_flag SET unlocked=0 WHERE trophyid=1",                       # perte
        "UPDATE tbl_trophy_flag SET unlocked=1, time_unlocked='2026-01-01T00:00:00.00Z' WHERE trophyid=5",  # gain
        "UPDATE tbl_trophy_title SET id = id + 50", "UPDATE tbl_trophy_flag SET title_id = title_id + 50"])
    ab, ba = compare_databases(a, b), compare_databases(b, a)
    assert ab["trophees_perdus"] == ba["trophees_gagnes"] == [("NPWR13087_00", 1)]
    assert ab["trophees_gagnes"] == ba["trophees_perdus"] == [("NPWR13087_00", 5)]
    assert len(ab["jeux_renumerotes"]) == len(ba["jeux_renumerotes"]) == 1


def test_ligne_de_trophee_obtenu_supprimee(bases, tmp_path):
    a, _ = bases
    b = _variant(a, str(tmp_path / "b.db"), ["DELETE FROM tbl_trophy_flag WHERE trophyid=1"])  # trophée 1 obtenu
    r = compare_databases(a, b)
    assert r["trophees_retires_obtenus"] == [("NPWR13087_00", 1)] and r["trophees_perdus"] == []
    assert "DATA_LOSS_DETECTED" in r["alertes"]
    c = _variant(a, str(tmp_path / "c.db"), ["DELETE FROM tbl_trophy_flag WHERE trophyid=9"])  # non obtenu
    r2 = compare_databases(a, c)
    assert r2["trophees_retires"] == [("NPWR13087_00", 9)] and "DATA_LOSS_DETECTED" not in r2["alertes"]


def test_jeu_disparu(bases, tmp_path):
    a, _ = bases
    b = _variant(a, str(tmp_path / "b.db"), ["DELETE FROM tbl_trophy_flag", "DELETE FROM tbl_trophy_title"])
    r = compare_databases(a, b)
    n = sqlite3.connect(a).execute("SELECT COUNT(*) FROM tbl_trophy_flag WHERE unlocked=1").fetchone()[0]
    assert r["jeux_retires"] == ["NPWR13087_00"] and len(r["trophees_retires_obtenus"]) == n >= 1
    pub = anonymize_report(r)
    assert pub["differences"]["games_removed"] == 1 and "DATA_LOSS_DETECTED" in pub["warnings"]


@pytest.mark.parametrize("sql,attendu", [
    ("DROP TABLE tbl_trophy_flag", "table tbl_trophy_flag"),
    ("ALTER TABLE tbl_trophy_flag DROP COLUMN time_unlocked", "colonne tbl_trophy_flag.time_unlocked")])
def test_schema_incomplet(bases, tmp_path, sql, attendu):
    from ps4trophy.diagnostics import IncompleteSchema
    a, _ = bases
    b = _variant(a, str(tmp_path / "b.db"), [sql])
    with pytest.raises(IncompleteSchema, match=attendu):
        compare_databases(a, b)


def test_categories_de_jeux_et_incoherences(bases, tmp_path):
    a, _ = bases
    # métadonnée seule (horodatage) : pas de changement de trophée
    b = _variant(a, str(tmp_path / "b.db"), ["UPDATE tbl_trophy_title SET time_last_update='2030-01-01T00:00:00.00Z'"])
    pub = anonymize_report(compare_databases(a, b))
    d = pub["differences"]
    assert (d["games_with_trophy_changes"], d["games_with_metadata_changes"], d["games_with_any_changes"]) == (0, 1, 1)
    # incohérence qui change de nature : progression → compteur
    x = _variant(a, str(tmp_path / "x.db"), ["UPDATE tbl_trophy_title SET progress = progress + 7"])
    y = _variant(a, str(tmp_path / "y.db"), ["UPDATE tbl_trophy_title SET unlocked_gold_num = unlocked_gold_num + 1"])
    inc = compare_databases(x, y)["incoherences"]
    assert inc["nature_changee"] == ["NPWR13087_00"] and inc["persistantes"] == inc["nouvelles"] == []


def test_sections_vides_et_version(bases):
    a, _ = bases
    txt = render_text(anonymize_report(compare_databases(a, a)))
    assert "Aucun changement parmi les éléments analysés." in txt and "format de rapport 3" in txt
    assert "Diagnostic " in txt and "compilation " in txt and "ALERTES : aucune" in txt


# ---------------------------------------------------------------- format 3
def test_sens_des_changements_et_categories(bases, tmp_path):
    a, _ = bases
    b = _variant(a, str(tmp_path / "b.db"), ["UPDATE tbl_trophy_title SET data_file_revision = data_file_revision - 2",
                                            "UPDATE tbl_trophy_title SET time_last_update='2031-01-01T00:00:00.00Z'"])
    d = anonymize_report(compare_databases(a, b))["differences"]
    assert d["game_fields_direction"]["data_file_revision"] == {"increased": 0, "decreased": 1, "not_comparable": 0}
    assert d["game_fields_direction"]["time_last_update"]["not_comparable"] == 1
    assert (d["games_with_both_changes"], d["games_with_metadata_only"], d["games_with_trophy_changes_only"],
            d["games_unchanged"]) == (0, 1, 0, 0)
    txt = render_text(anonymize_report(compare_databases(a, b)))
    assert "(1 ↓)" in txt and "n'est pas forcément une anomalie" in txt


def test_statistiques_seules_et_synthese(bases, tmp_path):
    from ps4trophy.diagnostics import stats_only, summary
    a, _ = bases
    b = str(tmp_path / "b.db")
    _rebuilt_copy(a, b, lose=1)
    pub = anonymize_report(compare_databases(a, b))
    st = stats_only(pub)
    txt = json.dumps(st)
    assert "trophee" not in txt and "jeu 1" not in txt and st["differences"]["lost_trophies"] == 1
    lines = [t for _, t in summary(pub)]
    assert any(t.startswith("✗") for t in lines)
    assert not any("sans risque" in t or "entièrement valide" in t for t in lines)
    ok = [t for _, t in summary(anonymize_report(compare_databases(a, a)))]
    assert any("parmi les contrôles effectués" in t for t in ok)


def test_invariants_format_3(bases, tmp_path):
    """Pour chaque champ : ↑ + ↓ + non comparable = nombre de jeux annoncé ; catégories de jeux = bibliothèque."""
    a, _ = bases
    variants = [
        ["UPDATE tbl_trophy_title SET data_file_revision = data_file_revision - 2"],
        ["UPDATE tbl_trophy_title SET progress = progress + 3, time_last_update='2031-01-01T00:00:00.00Z'"],
        ["UPDATE tbl_trophy_flag SET unlocked=0 WHERE trophyid=1", "UPDATE tbl_trophy_title SET id = id + 4",
         "UPDATE tbl_trophy_flag SET title_id = title_id + 4"],
    ]
    for i, sql in enumerate(variants):
        b = _variant(a, str(tmp_path / f"v{i}.db"), sql)
        for x, y in ((a, b), (b, a), (a, a)):
            d = anonymize_report(compare_databases(x, y))["differences"]
            for k, n in d["game_fields_changed"].items():
                s = d["game_fields_direction"][k]
                assert s["increased"] + s["decreased"] + s["not_comparable"] == n, k
            lib = compare_databases(x, y)
            assert (d["games_with_both_changes"] + d["games_with_metadata_only"] + d["games_with_trophy_changes_only"]
                    + d["games_unchanged"]) == len(set(lib["details"]["titres"]))
            assert d["games_with_any_changes"] == (d["games_with_both_changes"] + d["games_with_metadata_only"]
                                                    + d["games_with_trophy_changes_only"])


# ---------------------------------------------------------------- relecture Codex (message 001, §3) : doublons
def _dup(src, dst, trophyid=3, unlocked=0):
    """Ajoute une seconde ligne pour le même couple (jeu, trophée) : la base réelle n'a pas de contrainte
    d'unicité sur ce couple (seulement sur id)."""
    shutil.copy(src, dst)
    c = sqlite3.connect(dst)
    cols = [r[1] for r in c.execute("PRAGMA table_info(tbl_trophy_flag)")]
    sel = ", ".join("(SELECT MAX(id)+1 FROM tbl_trophy_flag)" if x == "id" else (str(unlocked) if x == "unlocked" else x)
                    for x in cols)
    c.execute(f"INSERT INTO tbl_trophy_flag ({', '.join(cols)}) SELECT {sel} FROM tbl_trophy_flag WHERE trophyid=?",
              (trophyid,))
    c.commit()
    c.close()


def test_doublon_signale_et_exclu_des_conclusions(bases):
    a, tmp = bases
    b = str(tmp / "doublon.db")
    _dup(a, b)  # la ligne en double dit « non obtenu » : sans protection, ce serait une fausse perte
    info = inspect_database(b)
    assert info["cles_ambigues"]["trophees"] == [("NPWR13087_00", 3)]
    r = compare_databases(a, b)
    assert ("NPWR13087_00", 3) not in r["trophees_perdus"] and ("NPWR13087_00", 3) not in r["trophees_gagnes"]
    assert "AMBIGUOUS_KEYS" in r["alertes"] and "DATA_LOSS_DETECTED" not in r["alertes"]
    pub = anonymize_report(r)
    assert pub["ambiguous_keys"] == {"trophies": 1, "games": 0}
    from ps4trophy.diagnostics import summary
    assert any("clé ambiguë" in t for _lvl, t in summary(pub))
    r2 = compare_databases(b, a)  # dans l'autre sens aussi
    assert "AMBIGUOUS_KEYS" in r2["alertes"] and not r2["trophees_gagnes"]


def test_doublon_de_jeu_signale(bases):
    a, tmp = bases
    b = str(tmp / "jeu_double.db")
    shutil.copy(a, b)
    c = sqlite3.connect(b)
    cols = [r[1] for r in c.execute("PRAGMA table_info(tbl_trophy_title)")]
    sel = ", ".join("(SELECT MAX(id)+1 FROM tbl_trophy_title)" if x == "id" else x for x in cols)
    c.execute(f"INSERT INTO tbl_trophy_title ({', '.join(cols)}) SELECT {sel} FROM tbl_trophy_title LIMIT 1")
    c.commit()
    c.close()
    r = compare_databases(a, b)
    assert r["cles_ambigues"]["jeux"] and "AMBIGUOUS_KEYS" in r["alertes"]
    assert not set(r["cles_ambigues"]["jeux"]) & set(r["jeux_renumerotes"])


def test_jeu_ambigu_en_comparaison_partielle(bases):
    """Relecture Codex 003 : un jeu dont la seule différence porte sur une clé ambiguë n'est pas « inchangé »."""
    a, tmp = bases
    b = str(tmp / "doublon.db")
    _dup(a, b, unlocked=1)
    for r in (compare_databases(a, b), compare_databases(b, a)):
        assert r["jeux_categories"]["comparaison_partielle"] == 1 and r["jeux_categories"]["inchanges"] == 0
        assert r["jeux_comparaison_partielle"] == ["NPWR13087_00"]
        assert anonymize_report(r)["differences"]["games_partial_comparison"] == 1
    # une différence certaine ailleurs dans le jeu : il reste classé avec ses changements (et l'alerte)
    c = sqlite3.connect(b)
    c.execute("UPDATE tbl_trophy_flag SET unlocked=0 WHERE trophyid=1")
    c.commit()
    c.close()
    r = compare_databases(a, b)
    assert r["jeux_categories"]["comparaison_partielle"] == 0 and "AMBIGUOUS_KEYS" in r["alertes"]
    assert ("NPWR13087_00", 1) in r["trophees_perdus"]
