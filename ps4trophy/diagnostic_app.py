"""TrophyForge PS4 Diagnostic — application autonome, en LECTURE SEULE.

Analyse une base trophy_local.db ou compare deux bases, et exporte des rapports. Ne modifie aucun fichier
source, n'écrit rien vers la console, n'utilise aucun service réseau, ne garde aucun historique des fichiers
ouverts. Dépend uniquement de PySide6 (QtCore / QtGui / QtWidgets) et de ps4trophy.diagnostics.
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import diagnostics as D

APP_NAME = "TrophyForge PS4 Diagnostic"
DIAG_VERSION = "1.0.0-alpha.1"
HERE = os.path.dirname(os.path.abspath(__file__))
LEVEL_COLOR = {"ok": "#2e9e5b", "info": "#5b8def", "warn": "#d08a17", "loss": "#d0453a"}
ALERT_TEXT = {
    "DATA_LOSS_DETECTED": "Des trophées obtenus dans la base de référence ne le sont plus, ou n'existent plus.",
    "INTERNAL_IDS_CHANGED": "Les identifiants internes des jeux ont changé (renumérotation). Ce n'est pas une "
                            "perte en soi : les jeux sont appariés par leur identifiant stable.",
    "RECREATION_PROBABLE": "Indice d'une base recréée (schema_version en baisse et renumérotation). "
                           "Ce n'est qu'un indice.",
    "COUNTERS_INCONSISTENT": "Dans la base comparée, des compteurs ne correspondent pas aux trophées marqués obtenus.",
    "SQLITE_INTEGRITY_ERROR": "SQLite signale un défaut de structure dans la base comparée.",
    "SCHEMA_CHANGED": "Des tables ou des colonnes diffèrent entre les deux bases.",
}


class DiagnosticWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {DIAG_VERSION}")
        self.resize(940, 720)
        self.paths = {"ref": None, "cmp": None}
        self.private: dict | None = None
        self.public: dict | None = None
        self._menu()
        self._body()
        self.setAcceptDrops(True)
        self._set_enabled_exports(False)

    # ------------------------------------------------------------ interface
    def _menu(self):
        m = self.menuBar().addMenu("&Fichier")
        for text, slot, key in (("Base de référence…", lambda: self.pick("ref"), "Ctrl+O"),
                                ("Base à comparer…", lambda: self.pick("cmp"), "Ctrl+Shift+O"),
                                ("Quitter", self.close, "Ctrl+Q")):
            a = QAction(text, self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(slot)
            m.addAction(a)
        h = self.menuBar().addMenu("&Aide")
        a = QAction("À propos", self)
        a.triggered.connect(self.about)
        h.addAction(a)

    def _file_row(self, grid, row, key, label):
        grid.addWidget(QLabel(label), row, 0)
        e = QLineEdit()
        e.setReadOnly(True)
        e.setPlaceholderText("Sélectionner un fichier .db (ou le glisser ici)")
        b = QPushButton("Parcourir…")
        b.clicked.connect(lambda: self.pick(key))
        grid.addWidget(e, row, 1)
        grid.addWidget(b, row, 2)
        return e

    def _body(self):
        w = QWidget()
        v = QVBoxLayout(w)
        title = QLabel(f"<b style='font-size:16px'>TROPHY FORGE PS4</b> &nbsp; Diagnostic {DIAG_VERSION}")
        v.addWidget(title)

        box = QGroupBox("Bases")
        g = QGridLayout(box)
        self.e_ref = self._file_row(g, 0, "ref", "Base de référence")
        self.e_cmp = self._file_row(g, 1, "cmp", "Base à comparer")
        hb = QHBoxLayout()
        self.b_one = QPushButton("Analyser la base de référence")
        self.b_two = QPushButton("Comparer les deux bases")
        self.b_one.clicked.connect(self.analyse)
        self.b_two.clicked.connect(self.compare)
        hb.addWidget(self.b_one)
        hb.addWidget(self.b_two)
        hb.addStretch()
        g.addLayout(hb, 2, 1, 1, 2)
        v.addWidget(box)

        self.summary = QListWidget()
        self.summary.setMaximumHeight(170)
        self.summary.setSelectionMode(QAbstractItemView.NoSelection)
        v.addWidget(QLabel("<b>Résultats</b>"))
        v.addWidget(self.summary)

        self.tabs = QTabWidget()
        self.t_text = QPlainTextEdit()
        self.t_text.setReadOnly(True)
        mono = QFont("Consolas" if sys.platform == "win32" else ("Menlo" if sys.platform == "darwin" else "Monospace"))
        mono.setStyleHint(QFont.Monospace)
        self.t_text.setFont(mono)
        self.t_diff = self._table(["Catégorie", "Jeu (alias)", "Trophée", "Type"])
        self.t_fields = self._table(["Champ de jeu", "Jeux", "↑ augmenté", "↓ diminué", "Non comparable"])
        self.t_sql = self._table(["Paramètre SQLite", "Référence", "Comparée"])
        self.t_alerts = QListWidget()
        self.t_alerts.setWordWrap(True)
        for t, name in ((self.t_text, "Résumé"), (self.t_diff, "Différences"), (self.t_fields, "Champs"),
                        (self.t_sql, "SQLite"), (self.t_alerts, "Alertes")):
            self.tabs.addTab(t, name)
        v.addWidget(self.tabs, 1)

        he = QHBoxLayout()
        self.b_anon = QPushButton("Export anonymisé…")
        self.b_stats = QPushButton("Export statistiques seules…")
        self.b_priv = QPushButton("Export privé…")
        self.b_copy = QPushButton("Copier le résumé anonymisé")
        self.b_anon.setDefault(True)
        self.b_anon.clicked.connect(lambda: self.export("anonymise"))
        self.b_stats.clicked.connect(lambda: self.export("statistiques"))
        self.b_priv.clicked.connect(lambda: self.export("prive"))
        self.b_copy.clicked.connect(self.copy_summary)
        for b in (self.b_anon, self.b_stats, self.b_copy):
            he.addWidget(b)
        he.addStretch()
        he.addWidget(self.b_priv)
        v.addLayout(he)
        foot = QLabel("Lecture seule — aucun fichier source n'est modifié. Aucune connexion réseau.")
        foot.setStyleSheet("color: gray")
        v.addWidget(foot)
        self.setCentralWidget(w)

    @staticmethod
    def _table(headers):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSortingEnabled(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        return t

    def _set_enabled_exports(self, on: bool):
        for b in (self.b_anon, self.b_stats, self.b_priv, self.b_copy):
            b.setEnabled(on)

    # ------------------------------------------------------------ fichiers
    def pick(self, key: str, path: str | None = None):
        path = path or QFileDialog.getOpenFileName(self, "Choisir une base trophy_local.db", "",
                                                   "Base SQLite (*.db);;Tous les fichiers (*)")[0]
        if not path:
            return
        self.paths[key] = path
        (self.e_ref if key == "ref" else self.e_cmp).setText(os.path.basename(path))
        (self.e_ref if key == "ref" else self.e_cmp).setToolTip(path)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        for f in files[:2]:
            self.pick("ref" if not self.paths["ref"] or (len(files) == 2 and f == files[0]) else "cmp", f)

    # ------------------------------------------------------------ analyse
    def _error(self, what: str, e: Exception):
        msg = str(e)
        for p in filter(None, self.paths.values()):  # pas de chemin complet dans les messages
            msg = msg.replace(p, os.path.basename(p))
        if isinstance(e, D.IncompleteSchema):
            hint = "Ce fichier n'a pas la structure d'une base trophy_local.db de PS4."
        elif isinstance(e, ValueError):
            hint = "Ce fichier n'est pas une base SQLite."
        elif isinstance(e, FileNotFoundError):
            hint = "Le fichier est introuvable (déplacé ou supprimé ?)."
        elif e.__class__.__name__ == "DatabaseError":
            hint = "Le fichier est endommagé ou incomplet (copie interrompue ?)."
        else:
            hint = "Erreur inattendue."
        QMessageBox.warning(self, APP_NAME, f"{what} impossible.\n\n{hint}\n\nDétail : {msg}\n\n"
                            "Aucun fichier n'a été modifié.")

    def analyse(self):
        if not self.paths["ref"]:
            self.pick("ref")
            if not self.paths["ref"]:
                return
        try:
            info = D.inspect_database(self.paths["ref"])
        except Exception as e:
            self._error("Analyse", e)
            return
        self._show(info, D.anonymize_report(info))

    def compare(self):
        for k in ("ref", "cmp"):
            if not self.paths[k]:
                self.pick(k)
                if not self.paths[k]:
                    return
        try:
            rep = D.compare_databases(self.paths["ref"], self.paths["cmp"])
        except Exception as e:
            self._error("Comparaison", e)
            return
        self._show(rep, D.anonymize_report(rep))

    # ------------------------------------------------------------ affichage
    def _show(self, private: dict, public: dict):
        self.private, self.public = private, public
        self.summary.clear()
        for level, text in D.summary(public):
            it = QListWidgetItem(text)
            it.setForeground(QColor(LEVEL_COLOR[level]))
            it.setData(Qt.UserRole, level)
            self.summary.addItem(it)
        self.t_text.setPlainText(D.render_text(public))
        for t in (self.t_diff, self.t_fields, self.t_sql):
            t.setSortingEnabled(False)
            t.setRowCount(0)
        rows = []
        for cat, key in (("Perdu", "lost"), ("Gagné", "gained"), ("Redaté", "redated"),
                         ("Retiré alors qu'obtenu", "removed_unlocked")):
            for g, items in public.get(key, {}).items():
                rows += [(cat, g, i["trophee"], i["type"]) for i in items]
        self._fill(self.t_diff, rows)
        d = public.get("differences", {})
        self._fill(self.t_fields, [(k, n, d["game_fields_direction"].get(k, {}).get("increased", 0),
                                    d["game_fields_direction"].get(k, {}).get("decreased", 0),
                                    d["game_fields_direction"].get(k, {}).get("not_comparable", 0))
                                   for k, n in d.get("game_fields_changed", {}).items()])
        sq = public.get("sqlite", {})
        self._fill(self.t_sql, [(k, *(v if isinstance(v, list) else (v, "—"))) for k, v in sq.items()])
        self.t_alerts.clear()
        for w in public.get("warnings", []) or []:
            self.t_alerts.addItem(f"⚠ {w} — {ALERT_TEXT.get(w, '')}")
        if not public.get("warnings"):
            self.t_alerts.addItem("✓ Aucune alerte parmi les contrôles effectués.")
        self._set_enabled_exports(True)

    @staticmethod
    def _fill(t, rows):
        t.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, v in enumerate(row):
                it = QTableWidgetItem()
                it.setData(Qt.DisplayRole, v if isinstance(v, (int, float)) else str(v))
                t.setItem(r, c, it)
        t.setSortingEnabled(True)

    # ------------------------------------------------------------ export
    def copy_summary(self):
        if self.public:
            text = "\n".join(t for _, t in D.summary(self.public)) + "\n\n" + D.render_text(self.public)
            QGuiApplication.clipboard().setText(text)

    def report_for(self, level: str) -> dict:
        return {"anonymise": self.public, "statistiques": D.stats_only(self.public), "prive": self.private}[level]

    def export(self, level: str, dest: str | None = None) -> str | None:
        if not self.public:
            return None
        if level == "prive" and dest is None and QMessageBox.warning(
                self, APP_NAME, "Le rapport PRIVÉ contient les identifiants de jeux, les titres et les dates.\n\n"
                "Ne le publie pas et ne l'envoie à personne. Pour demander de l'aide, utilise l'export anonymisé.\n\n"
                "Continuer ?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return None
        name = {"anonymise": "rapport_anonymise", "statistiques": "rapport_statistiques",
                "prive": "rapport_PRIVE"}[level]
        dest = dest or QFileDialog.getSaveFileName(self, "Enregistrer le rapport", f"{name}.txt",
                                                   "Texte (*.txt);;JSON (*.json)")[0]
        if not dest:
            return None
        if os.path.exists(dest):  # jamais d'écrasement
            root, ext = os.path.splitext(dest)
            k = 2
            while os.path.exists(f"{root}_{k}{ext}"):
                k += 1
            dest = f"{root}_{k}{ext}"
        rep = dict(self.report_for(level))
        rep["diagnostic_app_version"] = DIAG_VERSION
        try:
            D.export_report(rep, dest)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Enregistrement impossible : {e.strerror or e}")
            return None
        return dest

    def about(self):
        QMessageBox.about(self, APP_NAME, f"{APP_NAME}\nVersion {DIAG_VERSION} (moteur {D.__version__}, "
                          f"format de rapport {D.FORMAT_VERSION})\n\nLecture seule : aucune modification de fichier, "
                          "aucune connexion réseau, aucune télémétrie, aucun historique des fichiers ouverts.\n\n"
                          "Licence MIT.")


def _say(text: str, err: bool = False):
    """Écrit sur la console si elle existe (une application fenêtrée Windows n'en a pas : sys.stdout est None),
    en UTF-8 quel que soit l'encodage de la console (cp1252 sous Windows ne connaît pas ✓ ⚠ ✗)."""
    stream = sys.stderr if err else sys.stdout
    if stream is None:
        return
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        stream.write(text + "\n")
        stream.flush()
    except (OSError, UnicodeError):
        pass


def _auto_test(argv) -> int:
    """--test-auto RAPPORT.txt BASE1 [BASE2] : ouvre la fenêtre, analyse ou compare, exporte le rapport
    anonymisé puis quitte. Sert à vérifier une compilation sur une machine sans Python (aucune action manuelle)."""
    i = argv.index("--test-auto")
    out, dbs = argv[i + 1], [a for a in argv[i + 2:] if not a.startswith("-")]
    app = QApplication.instance() or QApplication(sys.argv[:1])
    w = DiagnosticWindow()
    w.show()
    QMessageBox.warning = staticmethod(lambda *a, **k: _say("ERREUR : " + a[2], err=True) or 0)
    w.pick("ref", dbs[0])
    if len(dbs) > 1:
        w.pick("cmp", dbs[1])
        w.compare()
    else:
        w.analyse()
    app.processEvents()
    if not w.public:
        return 2
    _say(w.export("anonymise", out) or "")
    for _, t in D.summary(w.public):
        _say(t)
    w.close()
    return 0


def main():
    if "--test-auto" in sys.argv:
        sys.exit(_auto_test(sys.argv))
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")  # suit le thème clair / sombre du système (Qt 6.5+)
    icon = os.path.join(HERE, "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    w = DiagnosticWindow()
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if args:
        w.pick("ref", args[0])
    if len(args) > 1:
        w.pick("cmp", args[1])
    w.show()
    if len(args) == 1:
        w.analyse()
    elif len(args) > 1:
        w.compare()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
