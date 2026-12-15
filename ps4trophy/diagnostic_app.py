"""TrophyForge PS4 Diagnostic — application autonome, en LECTURE SEULE.

Analyse une base trophy_local.db ou compare deux bases, et exporte des rapports. Ne modifie aucun fichier
source, n'écrit rien vers la console, n'utilise aucun service réseau, ne garde aucun historique des fichiers
ouverts. Dépend uniquement de PySide6 (QtCore / QtGui / QtWidgets) et de ps4trophy.diagnostics.

Règle centrale : un résultat n'est affiché et exportable que tant qu'il correspond EXACTEMENT aux fichiers
sélectionnés (chemins + empreintes). Tout changement de sélection appelle invalidate_results().
"""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from . import diagnostics as D
from .db import connect_ro
from .version import BUILD_COMMIT, DIAGNOSTIC_VERSION, MACOS_MIN, PROJECT_VERSION, REPORT_FORMAT_VERSION

APP_NAME = "TrophyForge PS4 Diagnostic"
DIAG_VERSION = DIAGNOSTIC_VERSION
HERE = os.path.dirname(os.path.abspath(__file__))
LEVEL_COLOR = {"ok": "#2e9e5b", "info": "#5b8def", "warn": "#d08a17", "loss": "#d0453a"}
STALE_MSG = "Les fichiers sélectionnés ont changé. Relancez l'analyse pour obtenir des résultats actualisés."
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


def file_state(path: str | None):
    """Empreinte d'un fichier sélectionné (chemin réel, taille, date, SHA-256) ; None si absent."""
    if not path or not os.path.isfile(path):
        return None
    st = os.stat(path)
    return (os.path.realpath(path), st.st_size, st.st_mtime_ns, D.compute_sha256(path))


def quick_facts(path: str) -> str:
    """« 512 Kio · 40 jeux · 1661 trophées », lu en lecture seule ; message court si illisible."""
    try:
        size = os.path.getsize(path)
        c = connect_ro(path)
        try:
            games = c.execute("SELECT COUNT(*) FROM tbl_trophy_title").fetchone()[0]
            troph = c.execute("SELECT COUNT(*) FROM tbl_trophy_flag").fetchone()[0]
        finally:
            c.close()
        return f"{size // 1024} Kio · {games} jeux · {troph} trophées"
    except Exception:
        try:
            return f"{os.path.getsize(path) // 1024} Kio · structure non reconnue"
        except OSError:
            return "fichier introuvable"


class BaseCard(QFrame):
    """Encadré d'une base : nom du fichier, taille / jeux / trophées, alias temporaire, effacement."""

    def __init__(self, title: str, default_alias: str, on_browse, on_clear, on_alias):
        super().__init__()
        self.setFrameShape(QFrame.StyledPanel)
        g = QGridLayout(self)
        self.title = QLabel(f"<b>{title}</b>")
        self.name = QLineEdit()
        self.name.setReadOnly(True)
        self.name.setPlaceholderText("Sélectionner un fichier .db (ou le glisser ici)")
        self.facts = QLabel("—")
        self.facts.setStyleSheet("color: gray")
        self.alias = QLineEdit()
        self.alias.setPlaceholderText(default_alias)
        self.alias.setToolTip("Nom temporaire, affiché seulement ici. Jamais enregistré ni exporté.")
        self.alias.textChanged.connect(on_alias)
        b = QPushButton("Parcourir…")
        b.clicked.connect(on_browse)
        x = QPushButton("✕")
        x.setToolTip("Retirer ce fichier")
        x.setFixedWidth(32)
        x.clicked.connect(on_clear)
        g.addWidget(self.title, 0, 0, 1, 3)
        g.addWidget(self.name, 1, 0)
        g.addWidget(b, 1, 1)
        g.addWidget(x, 1, 2)
        g.addWidget(self.facts, 2, 0, 1, 3)
        g.addWidget(QLabel("Alias :"), 3, 0, 1, 1, Qt.AlignRight)
        g.addWidget(self.alias, 3, 1, 1, 2)
        self.default_alias = default_alias

    def label(self) -> str:
        return self.alias.text().strip() or self.default_alias


class DiagnosticWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {DIAG_VERSION}")
        self.resize(980, 860)
        self.paths: dict[str, str | None] = {"ref": None, "cmp": None}
        self.private: dict | None = None
        self.public: dict | None = None
        self.result_key = None   # (clés, états des fichiers) pour lesquels le résultat affiché a été calculé
        self.busy = False
        self._menu()
        self._body()
        self.setAcceptDrops(True)
        self.invalidate_results(message=None)

    # ------------------------------------------------------------ interface
    def _menu(self):
        m = self.menuBar().addMenu("&Fichier")
        for text, slot, key in (("Base de référence…", lambda: self.pick("ref"), "Ctrl+O"),
                                ("Base à comparer…", lambda: self.pick("cmp"), "Ctrl+Shift+O"),
                                ("Inverser les deux bases", self.swap, "Ctrl+I"),
                                ("Quitter", self.close, "Ctrl+Q")):
            a = QAction(text, self)
            a.setShortcut(QKeySequence(key))
            a.triggered.connect(slot)
            m.addAction(a)
        h = self.menuBar().addMenu("&Aide")
        a = QAction("À propos", self)
        a.triggered.connect(self.about)
        h.addAction(a)

    def _body(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel(f"<b style='font-size:16px'>TROPHY FORGE DIAGNOSTIC</b> &nbsp; {DIAG_VERSION}"))

        self.card_ref = BaseCard("BASE A — RÉFÉRENCE", "Avant", lambda: self.pick("ref"), lambda: self.clear("ref"),
                                 self._update_direction)
        self.card_cmp = BaseCard("BASE B — COMPARAISON", "Après", lambda: self.pick("cmp"),
                                 lambda: self.clear("cmp"), self._update_direction)
        v.addWidget(self.card_ref)
        mid = QHBoxLayout()
        mid.addStretch()
        self.b_swap = QPushButton("⇅ Inverser")
        self.b_swap.clicked.connect(self.swap)
        mid.addWidget(self.b_swap)
        mid.addStretch()
        v.addLayout(mid)
        v.addWidget(self.card_cmp)
        self.direction = QLabel()
        self.direction.setWordWrap(True)
        v.addWidget(self.direction)

        hb = QHBoxLayout()
        self.b_one = QPushButton("Analyser la base A")
        self.b_two = QPushButton("Comparer A → B")
        self.b_one.clicked.connect(self.analyse)
        self.b_two.clicked.connect(self.compare)
        hb.addWidget(self.b_one)
        hb.addWidget(self.b_two)
        hb.addStretch()
        v.addLayout(hb)

        self.summary = QListWidget()
        self.summary.setMaximumHeight(160)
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
        self._update_direction()

    @staticmethod
    def _table(headers):
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSortingEnabled(True)
        t.verticalHeader().setVisible(False)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        return t

    def _card(self, key) -> BaseCard:
        return self.card_ref if key == "ref" else self.card_cmp

    def exports_enabled(self) -> bool:
        return self.b_anon.isEnabled()

    def _set_enabled_exports(self, on: bool):
        for b in (self.b_anon, self.b_stats, self.b_priv, self.b_copy):
            b.setEnabled(on)

    # ------------------------------------------------------------ invalidation
    def invalidate_results(self, message: str | None = STALE_MSG):
        """Point UNIQUE d'effacement : tableaux, alertes, synthèse, rapports en mémoire, exports, copie."""
        self.private = self.public = None
        self.result_key = None
        self.summary.clear()
        if message:
            it = QListWidgetItem("ℹ " + message)
            it.setForeground(QColor(LEVEL_COLOR["info"]))
            self.summary.addItem(it)
        self.t_text.setPlainText(message or "")
        for t in (self.t_diff, self.t_fields, self.t_sql):
            t.setSortingEnabled(False)
            t.setRowCount(0)
            t.setSortingEnabled(True)
        self.t_alerts.clear()
        self._set_enabled_exports(False)

    def _current_key(self, keys):
        return tuple(file_state(self.paths[k]) for k in keys)

    def result_is_current(self) -> bool:
        if self.result_key is None or self.public is None:
            return False
        keys, states = self.result_key
        return self._current_key(keys) == states

    # ------------------------------------------------------------ sélection des fichiers
    def pick(self, key: str, path: str | None = None):
        if path is None:
            path = QFileDialog.getOpenFileName(self, "Choisir une base trophy_local.db", "",
                                               "Base SQLite (*.db);;Tous les fichiers (*)")[0]
        if not path:
            return  # sélecteur annulé : rien ne change, le résultat est conservé
        if self.paths[key] and os.path.realpath(self.paths[key]) == os.path.realpath(path):
            self._refresh_card(key)  # même fichier : les empreintes disent si le résultat reste valable
            if self.result_key is not None and not self.result_is_current():
                self.invalidate_results()
            return
        self.paths[key] = path
        self._refresh_card(key)
        self.invalidate_results()
        self._update_direction()

    def clear(self, key: str):
        if self.paths[key] is None:
            return
        self.paths[key] = None
        self._refresh_card(key)
        self.invalidate_results()
        self._update_direction()

    def swap(self):
        self.paths["ref"], self.paths["cmp"] = self.paths["cmp"], self.paths["ref"]
        a, b = self.card_ref.alias.text(), self.card_cmp.alias.text()
        for card, txt in ((self.card_ref, b), (self.card_cmp, a)):
            card.alias.blockSignals(True)
            card.alias.setText(txt)
            card.alias.blockSignals(False)
        self._refresh_card("ref")
        self._refresh_card("cmp")
        self.invalidate_results()
        self._update_direction()

    def _refresh_card(self, key):
        c, p = self._card(key), self.paths[key]
        c.name.setText(os.path.basename(p) if p else "")
        c.name.setToolTip(p or "")
        c.facts.setText(quick_facts(p) if p else "—")

    def _update_direction(self, *_):
        a, b = self.paths["ref"], self.paths["cmp"]
        txt = f"<b>Sens de comparaison :</b> {self.card_ref.label()} → {self.card_cmp.label()}"
        if a and b:
            try:
                if os.path.samefile(a, b):
                    txt += "<br>ℹ Le même fichier est sélectionné deux fois."
                elif os.path.getsize(a) == os.path.getsize(b) and D.compute_sha256(a) == D.compute_sha256(b):
                    txt += "<br>ℹ Les deux fichiers sont identiques octet par octet."
            except OSError:
                pass
        self.direction.setText(txt)
        self.b_two.setText(f"Comparer {self.card_ref.label()} → {self.card_cmp.label()}")
        self.b_one.setText(f"Analyser {self.card_ref.label()}")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if len(files) >= 2:
            self.pick("ref", files[0])
            self.pick("cmp", files[1])
        elif files:
            self.pick("cmp" if self.paths["ref"] else "ref", files[0])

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
        elif e.__class__.__name__ in ("DatabaseError", "OperationalError"):
            hint = "Le fichier est endommagé, incomplet ou verrouillé (copie interrompue ?)."
        else:
            hint = "Erreur inattendue."
        QMessageBox.warning(self, APP_NAME, f"{what} impossible.\n\n{hint}\n\nDétail : {msg}\n\n"
                            "Aucun fichier n'a été modifié.")

    def _run(self, keys, func, what):
        """Calcule un résultat lié à l'état exact des fichiers ; l'écarte si les fichiers changent entretemps."""
        for k in keys:
            if not self.paths[k]:
                self.pick(k)
                if not self.paths[k]:
                    return
        self.invalidate_results(message="Analyse en cours…")
        self.busy = True
        try:
            before = self._current_key(keys)
            if None in before:
                raise FileNotFoundError(next(self.paths[k] for k, s in zip(keys, before) if s is None))
            private = func(*[self.paths[k] for k in keys])
            after = self._current_key(keys)
        except Exception as e:
            self.invalidate_results(message=f"{what} impossible : aucun résultat disponible.")
            self._error(what, e)
            return
        finally:
            self.busy = False
        if after != before:
            self.invalidate_results(message="Un fichier a été modifié ou remplacé pendant l'analyse : résultat "
                                            "écarté. Relancez l'analyse.")
            return
        self._show(private, D.anonymize_report(private))
        self.result_key = (tuple(keys), after)

    def analyse(self):
        self._run(("ref",), D.inspect_database, "Analyse")

    def compare(self):
        self._run(("ref", "cmp"), D.compare_databases, "Comparaison")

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
    def _guard(self) -> bool:
        """Dernier contrôle avant toute sortie : le résultat correspond-il toujours aux fichiers ?"""
        if self.busy or not self.result_is_current():
            self.invalidate_results()
            return False
        return True

    def copy_summary(self):
        if self._guard():
            text = "\n".join(t for _, t in D.summary(self.public)) + "\n\n" + D.render_text(self.public)
            QGuiApplication.clipboard().setText(text)

    def report_for(self, level: str) -> dict:
        return {"anonymise": self.public, "statistiques": D.stats_only(self.public), "prive": self.private}[level]

    def export(self, level: str, dest: str | None = None) -> str | None:
        if not self._guard():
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
        if not self._guard():  # les fichiers ont pu changer pendant que la boîte de dialogue était ouverte
            return None
        rep = dict(self.report_for(level))
        try:
            D.export_report(rep, dest)
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Enregistrement impossible : {e.strerror or e}")
            return None
        return dest

    def about(self):
        QMessageBox.about(self, APP_NAME, f"{APP_NAME}\nVersion {DIAG_VERSION}\nProjet {PROJECT_VERSION} · format de "
                          f"rapport {REPORT_FORMAT_VERSION} · compilation {BUILD_COMMIT}\nmacOS minimal visé : "
                          f"{MACOS_MIN}\n\nLecture seule : aucune modification de fichier, aucune connexion réseau, "
                          "aucune télémétrie, aucun historique des fichiers ouverts.\n\nLicence MIT.")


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
    _say(f"version {DIAG_VERSION} · compilation {BUILD_COMMIT}")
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
