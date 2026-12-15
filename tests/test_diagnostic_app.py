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
            "bad=[m for m in sys.modules if m.startswith(('ps3trophy','cryptography','PySide6.QtWeb',"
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
    assert w.e_ref.text() == "référence avant.db"  # nom seul affiché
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
