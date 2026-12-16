"""Application Diagnostic autonome : fonctionne sans le moteur PS3, en lecture seule, sans fuite de chemin."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

EX = os.path.join(os.path.dirname(__file__), "..", "exemples", "A_Way_Out_NPWR13087_00", "4_export_apres_import")
ROOT = os.path.join(os.path.dirname(__file__), "..")


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def dialogue_inattendu(monkeypatch):
    """Hors écran, un dialogue modal bloquerait la suite de tests : tout dialogue non prévu fait échouer
    le test avec son texte. Les tests qui attendent un dialogue installent leur propre interception."""
    from PySide6.QtWidgets import QMessageBox

    def boom(*a, **k):
        texte = next((x for x in a if isinstance(x, str) and x not in ("Trophy Forge PS4 Diagnostic",)), "")
        raise AssertionError(f"Dialogue inattendu : {texte}")
    for name in ("warning", "critical", "information", "question"):
        monkeypatch.setattr(QMessageBox, name, staticmethod(boom))


@pytest.fixture
def two(tmp_path):
    d = tmp_path / "dossier accentué é"
    d.mkdir()
    a = str(d / "référence avant.db")
    shutil.copy(os.path.join(EX, "trophy_local.db"), a)
    b = str(d / "après.db")
    shutil.copy(a, b)
    c = sqlite3.connect(b)
    c.execute("UPDATE tbl_trophy_flag SET unlocked=0 WHERE trophyid=1")
    c.execute("UPDATE tbl_trophy_title SET id = id + 9")
    c.execute("UPDATE tbl_trophy_flag SET title_id = title_id + 9")
    c.commit()
    c.close()
    return a, b


def _sha(p):
    import hashlib
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_independant_du_moteur_ps3():
    code = ("import sys, os; os.environ['QT_QPA_PLATFORM']='offscreen'; import ps4trophy.diagnostic_app; "
            "bad=[m for m in sys.modules if m not in ('ps3trophy','ps3trophy.theme') and m.startswith(('ps3trophy','cryptography','PySide6.QtWeb',"
            "'PySide6.QtNetwork','ps4trophy.app','ps4trophy.export','ps4trophy.view'))]; print(bad); "
            "sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_comparaison_et_tableaux(app, two):
    from ps4trophy.diagnostic_app import DiagnosticWindow
    a, b = two
    h = (_sha(a), _sha(b))
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.pick("cmp", b)
    w.compare()
    levels = [w.summary.item(i).data(0x0100) for i in range(w.summary.count())]
    assert "loss" in levels
    texts = [w.summary.item(i).text() for i in range(w.summary.count())]
    assert all(t[0] in "✓ℹ⚠✗" for t in texts)  # gravité lisible sans la couleur
    assert w.t_diff.rowCount() == 1 and w.t_diff.item(0, 0).text() == "Perdu"
    assert w.card_ref.name.text() == "référence avant.db"  # nom seul affiché
    assert (_sha(a), _sha(b)) == h


def test_exports_et_copie_sans_chemin(app, two, tmp_path):
    from ps4trophy.diagnostic_app import DiagnosticWindow
    a, b = two
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.pick("cmp", b)
    w.compare()
    out = tmp_path / "sortie"
    out.mkdir()
    p1 = w.export("anonymise", str(out / "r.json"))
    p2 = w.export("anonymise", str(out / "r.json"))  # pas d'écrasement
    p3 = w.export("statistiques", str(out / "s.json"))
    assert p1 != p2 and os.path.exists(p2)
    s = json.load(open(p3, encoding="utf-8"))
    assert s["level"] == "statistics_only" and "lost" not in s
    w.copy_summary()
    clip = QApplication.clipboard().text()
    for interdit in (str(tmp_path), "NPWR", "A Way Out", "référence avant.db"):
        assert interdit not in clip and interdit not in open(p1, encoding="utf-8").read()


def test_erreurs_lisibles(app, tmp_path, monkeypatch):
    from ps4trophy import diagnostic_app as M
    msgs = []
    monkeypatch.setattr(M.QMessageBox, "warning", staticmethod(lambda *a, **k: msgs.append(a[2]) or 0))
    p = tmp_path / "secret" / "pas_une_base.db"
    p.parent.mkdir()
    p.write_bytes(b"x" * 100)
    w = M.DiagnosticWindow()
    w.pick("ref", str(p))
    w.analyse()
    assert msgs and "n'est pas une base SQLite" in msgs[0] and str(tmp_path) not in msgs[0]
    assert "Aucun fichier n'a été modifié" in msgs[0]


def test_aucun_historique(app, two):
    from PySide6.QtCore import QSettings
    from ps4trophy.diagnostic_app import APP_NAME, DiagnosticWindow
    a, b = two
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.analyse()
    st = QSettings("TrophyForge", APP_NAME)
    # macOS ajoute ses clés globales (AppleLocale…) : on vérifie seulement qu'aucune trace des fichiers n'est gardée
    stored = " ".join(f"{k}={st.value(k)}" for k in st.allKeys())
    assert os.path.basename(a) not in stored and os.path.dirname(a) not in stored and ".db" not in stored


def test_mode_test_auto(tmp_path, two):
    a, b = two
    out = tmp_path / "auto.txt"
    r = subprocess.run([sys.executable, os.path.join(ROOT, "TrophyForgeDiagnostic.py"), "--test-auto", str(out), a, b],
                       cwd=ROOT, capture_output=True, text=True, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
                       timeout=60)
    assert r.returncode == 0, r.stderr
    assert "✗" in r.stdout and out.exists()


def test_console_cp1252_ou_absente(monkeypatch):
    """Windows : console en cp1252, ou aucune console (application fenêtrée) — l'écriture ne doit jamais planter."""
    import io
    from ps4trophy import diagnostic_app as M
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    M._say("✓ ⚠ ✗ ℹ")
    sys.stdout.flush()
    assert "✓".encode() in raw.getvalue()
    monkeypatch.setattr(sys, "stdout", None)
    M._say("✓")  # ne lève rien


# ---------------------------------------------------------------- lot E.1 : invalidation des résultats
def _win(app, a, b):
    from ps4trophy.diagnostic_app import DiagnosticWindow
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.pick("cmp", b)
    w.compare()
    assert w.public and w.exports_enabled() and w.result_is_current()
    return w


def _assert_invalid(w):
    assert w.public is None and w.private is None and not w.exports_enabled()
    assert w.t_diff.rowCount() == 0 and w.t_fields.rowCount() == 0 and w.t_alerts.count() == 0
    assert w.export("anonymise", "/nonexistent/should_not_be_written.txt") is None


def _third(two, tmp_path, name="autre.db"):
    p = str(tmp_path / name)
    shutil.copy(two[0], p)
    return p


def test_resultat_invalide_apres_changement_reference(app, two, tmp_path):
    w = _win(app, *two)
    w.pick("ref", _third(two, tmp_path))
    _assert_invalid(w)
    assert "Relancez l'analyse" in w.summary.item(0).text()


def test_resultat_invalide_apres_changement_comparaison(app, two, tmp_path):
    w = _win(app, *two)
    w.pick("cmp", _third(two, tmp_path))
    _assert_invalid(w)


def test_resultat_invalide_apres_glisser_deposer(app, two, tmp_path):
    from PySide6.QtCore import QMimeData, QPoint, Qt, QUrl
    from PySide6.QtGui import QDropEvent
    w = _win(app, *two)
    md = QMimeData()
    md.setUrls([QUrl.fromLocalFile(_third(two, tmp_path))])
    w.dropEvent(QDropEvent(QPoint(5, 5), Qt.CopyAction, md, Qt.LeftButton, Qt.NoModifier))
    _assert_invalid(w)


def test_exports_desactives_apres_inversion(app, two):
    w = _win(app, *two)
    w.card_ref.alias.setText("Avant")
    w.card_cmp.alias.setText("Après")
    w.swap()
    _assert_invalid(w)
    assert w.paths["ref"] == two[1] and w.card_ref.label() == "Après" and "Après → Avant" in w.direction.text()
    w.compare()  # sens inversé : la perte devient un gain
    assert w.public["differences"]["gained_trophies"] == 1 and w.public["differences"]["lost_trophies"] == 0


def test_resultat_invalide_apres_retrait(app, two):
    w = _win(app, *two)
    w.clear("cmp")
    _assert_invalid(w)


def test_ancien_resultat_indisponible_apres_erreur(app, two, tmp_path, monkeypatch):
    from ps4trophy import diagnostic_app as M
    monkeypatch.setattr(M.QMessageBox, "warning", staticmethod(lambda *a, **k: 0))
    w = _win(app, *two)
    bad = tmp_path / "abime.db"
    bad.write_bytes(b"x" * 50)
    w.pick("cmp", str(bad))
    w.compare()
    _assert_invalid(w)


def test_annulation_selection_conserve_resultat(app, two, monkeypatch):
    from ps4trophy import diagnostic_app as M
    w = _win(app, *two)
    monkeypatch.setattr(M.QFileDialog, "getOpenFileName", staticmethod(lambda *a, **k: ("", "")))
    w.pick("ref")  # l'utilisateur annule le sélecteur
    assert w.public is not None and w.exports_enabled() and w.result_is_current()


def test_fichier_modifie_apres_analyse(app, two):
    w = _win(app, *two)
    with open(two[1], "ab") as f:  # un autre programme modifie la base APRÈS l'analyse
        f.write(b"\0" * 10)
    assert w.export("anonymise", "/nonexistent/x.txt") is None
    _assert_invalid(w)


def test_fichier_modifie_pendant_analyse(app, two, monkeypatch):
    from ps4trophy import diagnostic_app as M
    real = M.D.compare_databases

    def touche_pendant(a, b, *rest):
        r = real(a, b, *rest)
        with open(b, "ab") as f:
            f.write(b"\0")
        return r
    monkeypatch.setattr(M.D, "compare_databases", touche_pendant)
    w = M.DiagnosticWindow()
    w.pick("ref", two[0])
    w.pick("cmp", two[1])
    w.compare()
    assert w.public is None and not w.exports_enabled()
    assert "pendant l'analyse" in w.summary.item(0).text()


def test_meme_fichier_et_fichiers_identiques(app, two, tmp_path):
    from ps4trophy.diagnostic_app import DiagnosticWindow
    w = DiagnosticWindow()
    w.pick("ref", two[0])
    w.pick("cmp", two[0])
    assert "même fichier" in w.direction.text()
    w.pick("cmp", _third(two, tmp_path, "copie.db"))
    assert "identiques octet par octet" in w.direction.text()
    w.compare()  # autorisé : comparaison d'identité
    assert w.public["differences"]["lost_trophies"] == 0


def test_alias_jamais_exportes(app, two, tmp_path):
    w = _win(app, *two)
    w.card_ref.alias.setText("Console de Jean Dupont")
    w.compare()
    p = w.export("prive", str(tmp_path / "prive.json"))
    w.copy_summary()
    for txt in (open(p, encoding="utf-8").read(), QApplication.clipboard().text()):
        assert "Jean Dupont" not in txt


def test_fiche_de_base(app, two):
    w = _win(app, *two)
    assert "1 jeux" in w.card_ref.facts.text() and "trophées" in w.card_ref.facts.text()


def test_provenance_dans_les_rapports(app, two, tmp_path):
    from ps4trophy.version import DIAGNOSTIC_VERSION, REPORT_FORMAT_VERSION
    w = _win(app, *two)
    rep = json.load(open(w.export("anonymise", str(tmp_path / "r.json")), encoding="utf-8"))
    assert rep["application"] == "TrophyForge Diagnostic" and rep["application_version"] == DIAGNOSTIC_VERSION
    assert rep["format_version"] == REPORT_FORMAT_VERSION and rep["build_commit"]


# ---------------------------------------------------------------- relecture Codex (message 001, §2) : WAL
def _wal_mode(p):
    c = sqlite3.connect(p)
    c.execute("PRAGMA journal_mode=WAL")
    c.close()  # dernière connexion : le WAL est vidé et supprimé, l'en-tête reste en mode WAL


@pytest.mark.parametrize("cote", ["ref", "cmp"])
def test_export_refuse_apres_transaction_wal(app, two, cote):
    """Analyse, puis transaction validée dans le WAL (fichier principal inchangé) : le rapport est périmé."""
    a, b = two
    _wal_mode(a), _wal_mode(b)
    w = _win(app, a, b)
    p = {"ref": a, "cmp": b}[cote]
    main = _sha(p)
    c = sqlite3.connect(p)
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("UPDATE tbl_trophy_title SET title='MARQUEUR_FICTIF'")
    c.commit()
    try:
        assert _sha(p) == main and os.path.exists(p + "-wal")
        assert not w.result_is_current()
        assert w.export("anonymise", "/nonexistent/x.txt") is None
        _assert_invalid(w)
    finally:
        c.close()


def test_disparition_du_wal_invalide(app, two):
    """Le -wal existait à l'analyse puis disparaît (checkpoint) : l'état a changé, le résultat aussi."""
    a, b = two
    _wal_mode(b)
    c = sqlite3.connect(b)
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("UPDATE tbl_trophy_title SET title='X'")
    c.commit()
    w = _win(app, a, b)
    c.close()  # checkpoint + suppression du -wal
    assert not os.path.exists(b + "-wal") and not w.result_is_current()


def test_compteurs_meme_instantane_que_donnees(tmp_path):
    """Les compteurs sont lus dans la même transaction que les données (plus de seconde connexion)."""
    from ps4trophy import diagnostics as D
    p = str(tmp_path / "x.db")
    shutil.copy(os.path.join(EX, "trophy_local.db"), p)
    calls = []
    real = D.check_counts

    def spy(path, conn=None):
        calls.append(conn)
        return real(path, conn=conn)
    D.check_counts = spy
    try:
        D.inspect_database(p)
    finally:
        D.check_counts = real
    assert calls and all(c is not None for c in calls)


# ---------------------------------------------------------------- relecture Codex (message 003) : lot E.4
def _companions(p):
    return sorted(s for s in ("-wal", "-shm", "-journal") if os.path.exists(p + s))


def test_selection_ne_cree_pas_de_compagnons(app, two):
    """Base en mode WAL fermée proprement : choisir le fichier puis l'analyser ne crée ni -wal ni -shm."""
    from ps4trophy.diagnostic_app import DiagnosticWindow
    a, b = two
    _wal_mode(a), _wal_mode(b)
    assert _companions(a) == [] and _companions(b) == []
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.pick("cmp", b)
    assert _companions(a) == [] and _companions(b) == []  # quick_facts compris
    w.compare()
    assert w.public is not None and _companions(a) == [] and _companions(b) == []
    assert w.reception["ref"]["completude"] == "indeterminee"
    assert "WAL_COMPLETENESS_UNKNOWN" in w.public["warnings"]


def test_copie_du_seul_fichier_principal_completude_indeterminee(app, two, tmp_path):
    """Copie du fichier principal prise pendant qu'une transaction validée est dans le WAL : la donnée manque,
    et le fichier seul ne permet pas de le savoir. Le rapport le dit au lieu de conclure."""
    from ps4trophy import diagnostics as D
    a, _b = two
    _wal_mode(a)
    c = sqlite3.connect(a)
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("UPDATE tbl_trophy_title SET title='MARQUEUR_FICTIF'")
    c.commit()
    copie = str(tmp_path / "copie_principal_seul.db")
    shutil.copy(a, copie)  # sans le -wal
    c.close()
    info = D.inspect_database(copie)
    assert info["reception"]["completude"] == "indeterminee"
    assert "MARQUEUR_FICTIF" not in [g["titre"] for g in info["jeux"].values()]
    pub = D.anonymize_report(info)
    assert pub["wal_at_reception"] == {"header_wal": True, "wal_present": False, "journal_present": False,
                                       "completeness": "undetermined"}
    assert any("complétude indéterminée" in t for _l, t in D.summary(pub))
    assert _companions(copie) == []


def test_base_classique_complete(app, two):
    from ps4trophy import diagnostics as D
    assert D.inspect_database(two[0])["reception"]["completude"] == "complete"


def test_ligne_de_commande_ne_cree_pas_de_compagnons(two):
    a, b = two
    _wal_mode(a)
    r = subprocess.run([sys.executable, "-m", "ps4trophy.diagnostics", a, b], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8")
    assert r.returncode in (0, 1, 2), r.stderr
    assert _companions(a) == []


# ---------------------------------------------------------------- relecture Codex (message 005)
def _marker_title(info):
    return sorted(g["titre"] for g in info["jeux"].values())


def test_lien_symbolique_meme_resultat_que_la_cible(app, two, tmp_path):
    """Lien symbolique vers une base en WAL actif : mêmes lectures, mêmes instantanés et empreinte qui change,
    par le chemin direct comme par le lien."""
    from ps4trophy import diagnostics as D
    from ps4trophy.db import snapshot
    from ps4trophy.diagnostic_app import file_state
    d = tmp_path / "liens"
    d.mkdir()
    main = str(d / "main.db")
    shutil.copy(two[0], main)
    alias = str(d / "alias.db")
    os.symlink(main, alias)
    c = sqlite3.connect(main)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    avant = file_state(alias)
    c.execute("UPDATE tbl_trophy_title SET title='MARQUEUR'")
    c.commit()
    try:
        assert file_state(alias) != avant  # le -wal de la cible compte dans l'empreinte du lien
        assert D.reception_state(alias) == D.reception_state(main)
        ia, im = D.inspect_database(alias), D.inspect_database(main)
        assert _marker_title(ia) == _marker_title(im) == ["MARQUEUR"]
        for src, dst in ((main, str(tmp_path / "s1.db")), (alias, str(tmp_path / "s2.db"))):
            assert snapshot(src, dst) == "ok"
            k = sqlite3.connect(dst)
            assert k.execute("SELECT title FROM tbl_trophy_title").fetchone()[0] == "MARQUEUR"
            k.close()
        r = D.compare_databases(main, alias)  # aucun faux écart entre les deux chemins
        assert not r["trophees_perdus"] and not r["trophees_gagnes"] and not r["champs_jeux_modifies"]
    finally:
        c.close()


def test_lien_symbolique_sauvegarde_editeur(tmp_path):
    """Même cas côté éditeur : la sauvegarde générée par le lien contient la transaction du WAL."""
    from ps4trophy.export import export
    from ps4trophy.view import PS4View
    src = os.path.join(os.path.dirname(__file__), "..", "exemples", "A_Way_Out_NPWR13087_00", "4_export_apres_import")
    root = tmp_path / "jeu"
    shutil.copytree(src, root / "NPWR13087_00")
    real_db = str(tmp_path / "vraie_base.db")
    shutil.move(str(root / "NPWR13087_00" / "trophy_local.db"), real_db)
    os.symlink(real_db, str(root / "trophy_local.db"))
    c = sqlite3.connect(real_db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("UPDATE tbl_trophy_title SET title='MARQUEUR'")
    c.commit()
    try:
        v = PS4View(str(root / "NPWR13087_00"), str(root / "trophy_local.db"))
        r = export(v, str(tmp_path), with_db=True)
        assert r["statut"] == "ok" and r["originaux_intacts"]
        for part in ("sauvegarde", "a_importer"):
            k = sqlite3.connect(os.path.join(r["dossier"], part, "trophy_local.db"))
            assert k.execute("SELECT title FROM tbl_trophy_title").fetchone()[0] == "MARQUEUR"
            k.close()
        m = json.load(open(os.path.join(r["dossier"], "manifest.json"), encoding="utf-8"))
        assert "trophy_local.db-wal" in m["originaux_sha256"]
    finally:
        c.close()


def test_reselection_releve_le_nouvel_etat(app, two):
    """WAL présent à la 1re sélection, disparu avant la 2e sélection explicite du même chemin : l'analyse
    utilise l'état relevé à la 2e sélection."""
    from ps4trophy.diagnostic_app import DiagnosticWindow
    a, b = two
    _wal_mode(b)
    c = sqlite3.connect(b)
    c.execute("PRAGMA wal_autocheckpoint=0")
    c.execute("UPDATE tbl_trophy_title SET title='X'")
    c.commit()
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.pick("cmp", b)
    assert w.reception["cmp"]["completude"] == "wal_fourni"
    c.close()  # checkpoint : le -wal disparaît
    assert not os.path.exists(b + "-wal")
    w.pick("cmp", b)  # nouvelle sélection explicite du même chemin
    assert w.reception["cmp"]["completude"] == "indeterminee"
    w.compare()
    assert w.public["wal_at_reception"]["after"]["completeness"] == "undetermined"


def test_base_verrouillee_message_clair_puis_reprise(app, two, monkeypatch):
    """Base verrouillée par un autre programme : message clair, aucun ancien résultat conservé, puis
    nouvelle analyse réussie après libération du verrou."""
    from ps4trophy import diagnostic_app as M
    a, b = two
    w = _win(app, a, b)  # un résultat valide existe
    seen = []
    monkeypatch.setattr(M.QMessageBox, "warning", staticmethod(lambda *x, **k: seen.append(x[2]) or 0))
    lock = sqlite3.connect(b, timeout=0)
    lock.execute("BEGIN EXCLUSIVE")  # verrou exclusif (mode journal classique) : toute lecture est refusée
    try:
        w.compare()
        assert seen and "verrouillée par un autre programme" in seen[-1]
        _assert_invalid(w)
    finally:
        lock.rollback()
        lock.close()
    w.compare()
    assert w.public is not None and w.exports_enabled() and w.result_is_current()


# ---------------------------------------------------------------- relecture Codex (message 009) : rendus
import re  # noqa: E402

_PRIVE = re.compile(r"NPWR\d{5}_\d{2}|CUSA\d{5}|/Users/|/home/|[0-9a-f]{64}")


@pytest.mark.parametrize("ext", ["json", "txt"])
def test_base_seule_wal_indetermine_dans_les_deux_exports(app, two, tmp_path, ext):
    from ps4trophy.diagnostic_app import DiagnosticWindow
    a, _b = two
    _wal_mode(a)
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.analyse()
    assert "WAL_COMPLETENESS_UNKNOWN" in w.public["warnings"]
    out = w.export("anonymise", str(tmp_path / f"r.{ext}"))
    txt = open(out, encoding="utf-8").read()
    if ext == "json":
        rep = json.loads(txt)
        assert "WAL_COMPLETENESS_UNKNOWN" in rep["warnings"]
        assert rep["wal_at_reception"]["completeness"] == "undetermined"
    else:
        assert "WAL_COMPLETENESS_UNKNOWN" in txt and "INDÉTERMINÉE" in txt and "Complétude indéterminée" in txt
    assert not _PRIVE.search(txt)


def test_base_seule_alertes_affichees(app, two):
    """Base seule : les alertes vont aussi dans l'onglet Alertes (plus « aucune alerte » par défaut)."""
    from ps4trophy.diagnostic_app import DiagnosticWindow
    a, _b = two
    _wal_mode(a)
    w = DiagnosticWindow()
    w.pick("ref", a)
    w.analyse()
    assert any("WAL_COMPLETENESS_UNKNOWN" in w.t_alerts.item(i).text() for i in range(w.t_alerts.count()))


@pytest.mark.parametrize("perte", [True, False])
@pytest.mark.parametrize("ext", ["json", "txt"])
def test_export_statistiques(app, two, tmp_path, perte, ext):
    """Niveau « statistiques uniquement » : totaux présents, aucun alias ni numéro individuel, avec ou sans perte."""
    a, b = two
    if not perte:
        b = _third(two, tmp_path, "identique.db")
    w = _win(app, a, b)
    out = w.export("statistiques", str(tmp_path / f"stats.{ext}"))
    assert out and os.path.isfile(out)
    txt = open(out, encoding="utf-8").read()
    assert not _PRIVE.search(txt) and "jeu 1" not in txt and "n° " not in txt
    if ext == "json":
        rep = json.loads(txt)
        assert rep["level"] == "statistics_only" and rep["differences"]["lost_trophies"] == (1 if perte else 0)
        assert not {"lost", "gained", "redated", "removed_unlocked"} & set(rep)
        assert "before_detail" not in rep["counter_mismatches"]
    else:
        assert "statistiques uniquement" in txt
        assert re.search(r"Perdus \(obtenu → non obtenu\)\s+" + ("1" if perte else "0"), txt)


def test_base_seule_cles_ambigues_dans_le_rendu(tmp_path):
    from ps4trophy import diagnostics as D
    p = str(tmp_path / "dup.db")
    shutil.copy(os.path.join(EX, "trophy_local.db"), p)
    c = sqlite3.connect(p)
    cols = [r[1] for r in c.execute("PRAGMA table_info(tbl_trophy_flag)")]
    sel = ", ".join("(SELECT MAX(id)+1 FROM tbl_trophy_flag)" if x == "id" else x for x in cols)
    c.execute(f"INSERT INTO tbl_trophy_flag ({', '.join(cols)}) SELECT {sel} FROM tbl_trophy_flag WHERE trophyid=3")
    c.commit()
    c.close()
    pub = D.anonymize_report(D.inspect_database(p))
    assert "AMBIGUOUS_KEYS" in pub["warnings"] and pub["ambiguous_keys"]["trophies"] == 1
    txt = D.render_text(pub)
    assert "Clés en double : 1 trophée(s)" in txt and "AMBIGUOUS_KEYS" in txt
    assert "Clés en double" in D.render_text(D.stats_only(pub))


def test_mode_auto_statistiques(two, tmp_path):
    out = str(tmp_path / "auto_stats.txt")
    r = subprocess.run([sys.executable, "-m", "ps4trophy.diagnostic_app", "--test-auto", out, *two, "--statistiques"],
                       cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    txt = open(out, encoding="utf-8").read()
    assert "statistiques uniquement" in txt and "jeu 1" not in txt
