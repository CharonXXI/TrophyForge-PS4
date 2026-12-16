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

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAction, QColor, QFont, QGuiApplication, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QSplitter, QTableWidget,
    QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ps3trophy.theme import GRADE_COL, apply_theme  # thème XMB commun à Trophy Forge (module autonome, sans le moteur PS3)

from . import diagnostics as D
from .db import connect_ro
from .version import BUILD_COMMIT, BUILD_NOTE, DIAGNOSTIC_VERSION, MACOS_MIN, PROJECT_VERSION, REPORT_FORMAT_VERSION

APP_NAME = "TrophyForge PS4 Diagnostic"
DIAG_VERSION = DIAGNOSTIC_VERSION
HERE = os.path.dirname(os.path.abspath(__file__))
LEVEL_COLORS = {  # couleurs lisibles sur chaque thème ; le symbole reste la vraie information
    "xmb": {"ok": "#5fd38d", "info": "#8fb3ff", "warn": "#f0b44c", "loss": "#ff6b5e"},
    "classique": {"ok": "#2e9e5b", "info": "#3d6fd6", "warn": "#b8740c", "loss": "#c8362b"},
}
LEVEL_COLOR = LEVEL_COLORS["xmb"]
# Compléments au thème XMB de Trophy Forge (ps3trophy/theme.py) pour les éléments propres au Diagnostic
DIAG_QSS = """
QFrame#card { background: rgba(6,14,32,0.55); border: 1px solid #23385f; border-radius: 10px; }
QLabel#cardtitle { color: #9fc3ef; font-weight: 700; letter-spacing: 1px; }
QLabel#facts { color: #9fb0cc; }
QLabel#direction { color: #cfe0ff; padding: 2px 4px; }
QLabel#section { color: #9fb7e0; font-weight: 700; letter-spacing: 1px; }
QLabel#foot { color: #7f8aa0; }
QTabWidget::pane { border: 1px solid #23385f; border-radius: 8px; background: rgba(6,14,32,0.72); top: -1px; }
QTabBar::tab { background: #0f1f40; color: #9fb7e0; border: 1px solid #23385f; border-bottom: 0;
    padding: 6px 14px; border-top-left-radius: 7px; border-top-right-radius: 7px; margin-right: 2px; }
QTabBar::tab:selected { background: #1c3566; color: white; }
QTabBar::tab:hover { background: #24468a; }
QTableWidget { background: rgba(6,14,32,0.72); border: 0; gridline-color: #1d2f52; outline: 0;
    alternate-background-color: rgba(255,255,255,0.03); }
QTableWidget::item:selected { background: rgba(70,140,255,0.45); }
QTableCornerButton::section { background: #0f1f40; border: 0; }
QPlainTextEdit { background: rgba(6,14,32,0.72); border: 0; }
QPushButton#danger { background: #3a1e2c; border-color: #7a3550; }
QPushButton#danger:hover { background: #4d2639; }
QPushButton#danger:disabled { background: #20202c; border-color: #3a3a4a; color: #6b6b7b; }
QSplitter::handle { background: transparent; height: 6px; }
"""
NO_FILE = "Aucun fichier sélectionné"
WELCOME = ("Choisis une base A (et une base B pour comparer), par « Parcourir… » ou en les glissant dans la "
           "fenêtre, puis clique sur « Comparer ».")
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
    "WAL_COMPLETENESS_UNKNOWN": "Une base en mode WAL a été reçue sans son fichier -wal : des transactions "
                                "validées ont pu ne pas être transmises. Demandez aussi le fichier -wal s'il existe.",
    "AMBIGUOUS_KEYS": "Certaines clés stables (jeu, ou jeu + trophée) apparaissent plusieurs fois : ces éléments "
                      "sont exclus des conclusions de gain ou de perte.",
}


def _one_state(path: str):
    st = os.stat(path)
    return (st.st_size, st.st_mtime_ns, D.compute_sha256(path))


def file_state(path: str | None):
    """Empreinte d'une base sélectionnée : chemin réel, taille, date, SHA-256 du fichier principal, plus
    l'état de ses compagnons -wal et -journal (création, modification, disparition). Une transaction validée
    dans le WAL change le contenu de la base sans toucher au fichier principal. None si absente.
    (-shm est exclu : il change à la simple lecture, sans changer les données.)"""
    if not path or not os.path.isfile(path):
        return None
    real = os.path.realpath(path)  # lien symbolique : les compagnons sont à côté de la cible
    side = tuple((suf, _one_state(real + suf) if os.path.isfile(real + suf) else None)
                 for suf in ("-wal", "-journal"))
    return (real,) + _one_state(real) + (side,)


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
        self.setObjectName("card")
        g = QGridLayout(self)
        g.setContentsMargins(14, 8, 14, 10)
        self.title = QLabel(title)
        self.title.setObjectName("cardtitle")
        self.name = QLineEdit()
        self.name.setReadOnly(True)
        self.name.setPlaceholderText("Sélectionner un fichier .db (ou le glisser ici)")
        self.facts = QLabel(NO_FILE)
        self.facts.setObjectName("facts")
        self.alias = QLineEdit()
        self.alias.setPlaceholderText(default_alias)
        self.alias.setToolTip("Nom temporaire, affiché seulement ici. Jamais enregistré ni exporté.")
        self.alias.textChanged.connect(on_alias)
        b = QPushButton("Parcourir…")
        b.clicked.connect(on_browse)
        x = QPushButton("✕")
        x.setToolTip("Retirer ce fichier")
        x.setFixedWidth(36)
        x.clicked.connect(on_clear)
        g.setVerticalSpacing(6)
        g.addWidget(self.title, 0, 0)
        g.addWidget(self.facts, 0, 1, 1, 5, Qt.AlignRight)
        g.addWidget(self.name, 1, 0)
        g.addWidget(b, 1, 1)
        g.addWidget(x, 1, 2)
        g.addWidget(QLabel("Alias :"), 1, 3)
        self.alias.setFixedWidth(150)
        g.addWidget(self.alias, 1, 4)
        g.setColumnStretch(0, 1)
        self.default_alias = default_alias

    def label(self) -> str:
        return self.alias.text().strip() or self.default_alias


class DiagnosticWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} {DIAG_VERSION}" + (f" — ⚠ {BUILD_NOTE}" if BUILD_NOTE else ""))
        scr = QGuiApplication.primaryScreen()
        av = scr.availableGeometry() if scr else None
        self.resize(min(1200, int(av.width() * 0.8)) if av else 1100, min(1000, int(av.height() * 0.9)) if av else 900)
        self.paths: dict[str, str | None] = {"ref": None, "cmp": None}
        self.reception: dict[str, dict | None] = {"ref": None, "cmp": None}  # état à réception (avant SQLite)
        self.private: dict | None = None
        self.public: dict | None = None
        self.result_key = None   # (clés, états des fichiers) pour lesquels le résultat affiché a été calculé
        self.busy = False
        self._menu()
        self._body()
        self.setAcceptDrops(True)
        self.invalidate_results(message=WELCOME)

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
        v = self.menuBar().addMenu("&Affichage")
        self.a_theme = QAction("Thème sombre (XMB)", self, checkable=True)
        self.a_theme.setChecked(self.theme() == "xmb")
        self.a_theme.toggled.connect(self._toggle_theme)
        v.addAction(self.a_theme)
        h = self.menuBar().addMenu("&Aide")
        a = QAction("À propos", self)
        a.triggered.connect(self.about)
        h.addAction(a)

    def _body(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        head = QWidget()
        head.setObjectName("header")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(18, 12, 18, 12)
        icon = QLabel()
        pm = QPixmap(os.path.join(HERE, "icon.png"))
        if not pm.isNull():
            icon.setPixmap(pm.scaled(54, 54, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        hh.addWidget(icon)
        tt = QVBoxLayout()
        t1 = QLabel("Trophy Forge PS4 — Diagnostic")
        t1.setObjectName("title")
        t2 = QLabel(f"Version {DIAG_VERSION} · lecture seule · aucune connexion réseau")
        t2.setObjectName("sub")
        tt.addWidget(t1)
        tt.addWidget(t2)
        hh.addLayout(tt, 1)
        outer.addWidget(head)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(8)
        outer.addWidget(body, 1)

        self.card_ref = BaseCard("BASE A — RÉFÉRENCE", "Avant", lambda: self.pick("ref"), lambda: self.clear("ref"),
                                 self._update_direction)
        self.card_cmp = BaseCard("BASE B — COMPARAISON", "Après", lambda: self.pick("cmp"),
                                 lambda: self.clear("cmp"), self._update_direction)
        v.addWidget(self.card_ref)
        v.addWidget(self.card_cmp)
        self.direction = QLabel()
        self.direction.setObjectName("direction")
        self.direction.setWordWrap(True)
        hb = QHBoxLayout()
        self.b_swap = QPushButton("⇅ Inverser")
        self.b_swap.setToolTip("Échanger la base A et la base B (Ctrl+I)")
        self.b_swap.clicked.connect(self.swap)
        self.b_one = QPushButton("Analyser la base A")
        self.b_two = QPushButton("Comparer A → B")
        self.b_one.clicked.connect(self.analyse)
        self.b_two.clicked.connect(self.compare)
        self.b_two.setDefault(True)
        hb.addWidget(self.b_swap)
        hb.addWidget(self.direction, 1)
        hb.addWidget(self.b_one)
        hb.addWidget(self.b_two)
        v.addLayout(hb)

        self.summary = QListWidget()
        self.summary.setMinimumHeight(70)
        self.summary.setSelectionMode(QAbstractItemView.NoSelection)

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
        res = QLabel("RÉSULTATS")
        res.setObjectName("section")
        v.addWidget(res)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.summary)
        split.addWidget(self.tabs)
        split.setChildrenCollapsible(False)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 3)
        split.setSizes([190, 520])
        v.addWidget(split, 1)

        he = QHBoxLayout()
        self.b_anon = QPushButton("Export anonymisé…")
        self.b_stats = QPushButton("Export statistiques seules…")
        self.b_priv = QPushButton("Export privé…")
        self.b_copy = QPushButton("Copier le résumé anonymisé")
        self.b_priv.setObjectName("danger")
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
        foot.setObjectName("foot")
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

    # ------------------------------------------------------------ thème
    @staticmethod
    def theme() -> str:
        return QSettings("TrophyForge", APP_NAME).value("theme", "xmb")  # seule préférence enregistrée

    def colors(self) -> dict:
        return LEVEL_COLORS.get(self.theme(), LEVEL_COLORS["xmb"])

    def _toggle_theme(self, on: bool):
        QSettings("TrophyForge", APP_NAME).setValue("theme", "xmb" if on else "classique")
        set_theme(QApplication.instance(), self.theme())
        if self.public is not None and self.result_is_current():
            self._show(self.private, self.public)
        elif self.summary.count():
            self.summary.item(0).setForeground(QColor(self.colors()["info"]))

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
            it.setForeground(QColor(self.colors()["info"]))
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
            # sélection explicite du même fichier : nouvel état à réception, relevé AVANT la carte (quick_facts)
            self.reception[key] = D.reception_state(path)
            self._refresh_card(key)  # même fichier : les empreintes disent si le résultat reste valable
            if self.result_key is not None and not self.result_is_current():
                self.invalidate_results()
            return
        self.paths[key] = path
        self.reception[key] = D.reception_state(path)  # AVANT quick_facts : aucune connexion SQLite encore
        self._refresh_card(key)
        self.invalidate_results()
        self._update_direction()

    def clear(self, key: str):
        if self.paths[key] is None:
            return
        self.paths[key] = None
        self.reception[key] = None
        self._refresh_card(key)
        self.invalidate_results()
        self._update_direction()

    def swap(self):
        self.paths["ref"], self.paths["cmp"] = self.paths["cmp"], self.paths["ref"]
        self.reception["ref"], self.reception["cmp"] = self.reception["cmp"], self.reception["ref"]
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
        c.facts.setText(quick_facts(p) if p else NO_FILE)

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
        elif e.__class__.__name__ == "OperationalError" and "locked" in str(e).lower():
            hint = ("La base est verrouillée par un autre programme qui est en train d'y écrire. Fermez ce "
                    "programme (ou attendez la fin de son écriture), puis relancez l'analyse.")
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
        self._run(("ref",), lambda a: D.inspect_database(a, self.reception.get("ref")), "Analyse")

    def compare(self):
        self._run(("ref", "cmp"), lambda a, b: D.compare_databases(
            a, b, (self.reception.get("ref"), self.reception.get("cmp"))), "Comparaison")

    # ------------------------------------------------------------ affichage
    def _show(self, private: dict, public: dict):
        self.private, self.public = private, public
        self.summary.clear()
        for level, text in D.summary(public):
            it = QListWidgetItem(text)
            it.setForeground(QColor(self.colors()[level]))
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
                g = {"platine": "P", "or": "G", "argent": "S", "bronze": "B"}.get(str(v))
                if g:  # mêmes couleurs de grade que Trophy Forge
                    it.setForeground(QColor(GRADE_COL[g]))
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
                          f"{MACOS_MIN}" + (f"\n\n⚠ {BUILD_NOTE}" if BUILD_NOTE else "") + "\n\nLecture seule : aucune modification de fichier, aucune connexion réseau, "
                          "aucune télémétrie, aucun historique des fichiers ouverts.\n\nLicence MIT.")


def set_theme(app, name: str):
    apply_theme(app, name)
    if name == "xmb":
        app.setStyleSheet(app.styleSheet() + DIAG_QSS)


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
    out, dbs = argv[i + 1], [a for a in argv[i + 2:] if not a.startswith("-")]  # option : --statistiques
    app = QApplication.instance() or QApplication(sys.argv[:1])
    set_theme(app, "xmb")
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
    level = "statistiques" if "--statistiques" in argv else "anonymise"
    _say(w.export(level, out) or "")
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
    set_theme(app, DiagnosticWindow.theme())  # thème XMB de Trophy Forge par défaut ; « classique » au choix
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
