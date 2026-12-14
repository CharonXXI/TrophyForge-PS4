"""Trophy Forge — application de bureau (Qt), copie de l'interface de PS3TrophyIsGood.

Fenêtre principale identique à l'original : menus Fichier / Avancé / Actualiser,
compteurs en haut à droite, liste des trophées avec icônes, double-clic pour
débloquer/verrouiller, clic sur la colonne « Date d'obtention » pour la modifier,
glisser-déposer d'un dossier. Ajouts : dates cohérentes, compte, rareté, signature.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import posixpath
import random
import shutil
import sys

from PySide6.QtCore import QDateTime, QSettings, Qt, QTimer, QTimeZone, QUrl
from PySide6.QtGui import QAction, QBrush, QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPixmap, QFont
from PySide6.QtWidgets import (
    QMenu, QAbstractItemView, QApplication, QCheckBox, QComboBox, QProgressDialog, QDateEdit, QDateTimeEdit, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QSpinBox, QStyledItemDelegate,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget, QListWidget, QListWidgetItem, QStackedWidget, QTabWidget,
)

from .generator import PARIS, Profile, Settings, apply, copy_timeline, generate
from .pfd import PFD
from . import pfd as pfdmod
from .rarete import extract_rarity
from .theme import GRADE_COL as THEME_GRADE_COL, apply_theme, row_colors
from .trophyset import TrophyError, TrophySet

APP_NAME = "Trophy Forge"
DATE_FMT = "%d/%m/%Y %H:%M:%S"
QT_FMT = "dd/MM/yyyy HH:mm:ss"
GRADE_POINTS = {"P": 180, "G": 90, "S": 30, "B": 15}
GRADE_TXT = {"P": "Platine", "G": "Or", "S": "Argent", "B": "Bronze"}
GRADE_COL = dict(THEME_GRADE_COL)
C_GOT, C_LOCKED, C_SYNC = QColor("white"), QColor("lightgray"), QColor("lightpink")
COL_NAME, COL_DESC, COL_TYPE, COL_HIDDEN, COL_GET, COL_SYNC, COL_TIME, COL_FROM = range(8)
HERE = os.path.dirname(os.path.abspath(__file__))
from . import paths as tfp
PROFILES = tfp.PROFILES
BUNDLED_PROFILES = os.path.join(os.path.dirname(HERE), "profils")


def fmt(t: dt.datetime | None) -> str:
    return t.astimezone(PARIS).strftime(DATE_FMT) if t else ""


def to_qdt(t: dt.datetime) -> QDateTime:
    t = t.astimezone(PARIS)
    return QDateTime.fromString(t.strftime("%Y-%m-%d %H:%M:%S"), "yyyy-MM-dd HH:mm:ss")


def from_qdt(q: QDateTime) -> dt.datetime:
    return dt.datetime.strptime(q.toString("yyyy-MM-dd HH:mm:ss"), "%Y-%m-%d %H:%M:%S").replace(tzinfo=PARIS)


def grade_icon(grade: str, size: int = 50) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(GRADE_COL.get(grade, "#999")))
    p.setPen(Qt.NoPen)
    p.drawEllipse(4, 4, size - 8, size - 8)
    p.setPen(QColor("#222"))
    f = QFont()
    f.setBold(True)
    f.setPointSize(int(size / 3.2))
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, grade)
    p.end()
    return pm


# ---------------------------------------------------------------- profils
def load_profile_dict(np_id: str) -> dict:
    for d in (PROFILES, BUNDLED_PROFILES):
        p = os.path.join(d, f"{np_id}.json")
        if os.path.exists(p):
            return json.load(open(p, encoding="utf-8"))
    return {"sortie": "", "heures_platine": None, "etapes": [], "libres": [], "rarete": {},
            "online": [], "non_obtenables": {}, "fermeture_serveurs": ""}


def save_profile_dict(np_id: str, d: dict) -> str:
    os.makedirs(PROFILES, exist_ok=True)
    p = os.path.join(PROFILES, f"{np_id}.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    return p


def profile_from_dict(d: dict) -> Profile:
    return Profile.from_dict(d)


def merge_flags(prof: dict, flags: dict) -> None:
    on = set(prof.get("online", []))
    un = dict(prof.get("non_obtenables", {}))
    for tid, f in flags.items():
        if f.get("online"):
            on.add(int(tid))
        if f.get("unobtainable"):
            un[str(tid)] = f.get("note", "")
    prof["online"] = sorted(on)
    prof["non_obtenables"] = un


def parse_ids(txt: str) -> list[int]:
    out = []
    for part in txt.replace(";", ",").replace(" ", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            out += list(range(int(a), int(b) + 1))
        elif part.isdigit():
            out.append(int(part))
    return out


# ---------------------------------------------------------------- dialogues
class DateTimePickForm(QDialog):
    """Copie de DateTimePickForm : « Set the Time for Trophy Obtainment »."""

    def __init__(self, parent, start: dt.datetime, end: dt.datetime, initial: dt.datetime | None = None,
                 title="Débloquer le trophée", label="Date et heure d'obtention du trophée"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.start, self.end = start, end
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(label))
        self.dte = QDateTimeEdit(to_qdt(initial or dt.datetime.now(PARIS)))
        self.dte.setDisplayFormat(QT_FMT)
        self.dte.setCalendarPopup(True)
        lay.addWidget(self.dte)
        row = QHBoxLayout()
        b_rand = QPushButton("Aléatoire")
        b_ok = QPushButton("Confirmer")
        b_cancel = QPushButton("Annuler")
        b_ok.setDefault(True)
        row.addWidget(b_rand)
        row.addStretch()
        row.addWidget(b_ok)
        row.addWidget(b_cancel)
        lay.addLayout(row)
        b_rand.clicked.connect(self._random)
        b_ok.clicked.connect(self.accept)
        b_cancel.clicked.connect(self.reject)

    def _random(self):
        a, b = self.start.timestamp(), self.end.timestamp()
        if b <= a:
            b = a + 86400
        self.dte.setDateTime(to_qdt(dt.datetime.fromtimestamp(random.uniform(a, b), PARIS)))

    def value(self) -> dt.datetime:
        return from_qdt(self.dte.dateTime())


class AccountDialog(QDialog):
    def __init__(self, parent, account: str, user: str, current: str, created: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Adapter ce set à mon compte")
        f = QFormLayout(self)
        f.addRow(QLabel(f"Compte actuel du set : <b>{current}</b>"))
        self.acc = QLineEdit(account)
        self.acc.setPlaceholderText("16 caractères, ex. 20665677d5f51829")
        self.user = QLineEdit(user or "00000001")
        row = QHBoxLayout()
        row.addWidget(self.acc)
        b = QPushButton("Lire depuis un PARAM.SFO…")
        b.setToolTip("Prends le PARAM.SFO d'une sauvegarde de jeu faite sur ton compte\n"
                     "(dev_hdd0/home/000000XX/savedata/<jeu>/PARAM.SFO) : ton ID est lu dedans.")
        b.clicked.connect(self._from_sfo)
        row.addWidget(b)
        f.addRow("Mon ID de compte :", row)
        f.addRow("N° de profil PS3 :", self.user)
        self.idps = QLineEdit(QSettings("Obol", "TrophyForge").value("idps", ""))
        self.idps.setPlaceholderText("32 caractères — XMB : outils du CFW Evilnat → Show IDPS")
        self.idps.setToolTip("Identifiant de ta console. La PS3 refuse les listes de trophées signées sans lui.")
        f.addRow("ID console (IDPS) :", self.idps)
        self.created = QLineEdit(created)
        self.created.setPlaceholderText("AAAA-MM-JJ, ex. 2018-03-15 (vide = inconnue)")
        f.addRow("Compte PSN créé le :", self.created)
        hint = QLabel("Ton ID : bouton « Lire depuis un PARAM.SFO… » avec une sauvegarde de jeu faite sur ton compte\n"
                      "(pas besoin de Bruteforce Save Data, ce fichier n'est pas chiffré).\n"
                      "Le n° de profil = le dossier dev_hdd0/home/000000XX.\n"
                      "Date de création : aucun trophée ne sera daté avant (cherche l'e-mail de bienvenue\n"
                      "PlayStation Network dans ta boîte mail pour la retrouver).")
        hint.setObjectName("hint")
        f.addRow(hint)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _from_sfo(self):
        path, _ = QFileDialog.getOpenFileName(self, "PARAM.SFO d'une de tes sauvegardes", os.path.expanduser("~"),
                                              "PARAM.SFO (PARAM.SFO *.SFO);;Tous les fichiers (*)")
        if not path:
            return
        try:
            acc, user = TrophySet.read_sfo_account(path)
        except Exception as e:
            QMessageBox.warning(self, "PARAM.SFO", str(e))
            return
        if not acc:
            QMessageBox.warning(self, "PARAM.SFO", "Pas d'ID de compte dans ce fichier (sauvegarde faite hors ligne ou\n"
                                "sans compte PSN ?). Essaie avec la sauvegarde d'un autre jeu.")
            return
        self.acc.setText(acc)
        if user:
            self.user.setText(user)
        QMessageBox.information(self, "PARAM.SFO", f"ID de compte trouvé : {acc}" + (f"\nProfil : {user}" if user else ""))


class CoherentDialog(QDialog):
    """Remplace « Copy From » : génère des dates cohérentes (profil, rareté, sessions)."""

    def __init__(self, parent, ts: TrophySet, start: dt.datetime, only_missing: bool):
        super().__init__(parent)
        self.ts = ts
        self.setWindowTitle("Dates cohérentes")
        self.resize(520, 560)
        self.prof = load_profile_dict(ts.np_id)
        self.rarity = dict(self.prof.get("rarete", {}))
        f = QFormLayout(self)

        self.d_start = QDateEdit(start.astimezone(PARIS).date())
        self.d_start.setDisplayFormat("dd/MM/yyyy")
        self.d_start.setCalendarPopup(True)
        self.hours = QSpinBox()
        self.hours.setRange(0, 999)
        self.hours.setSpecialValueText("auto")
        self.hours.setValue(int(self.prof.get("heures_platine") or 0))
        self.per_week = QDoubleSpinBox()
        self.per_week.setRange(0.5, 14)
        self.per_week.setSingleStep(0.5)
        self.per_week.setValue(3.5)
        f.addRow("Premier jour de jeu :", self.d_start)
        f.addRow("Heures de jeu (platine) :", self.hours)
        f.addRow("Sessions par semaine :", self.per_week)

        f.addRow(QLabel("<b>Profil du jeu</b>"))
        self.release = QLineEdit(self.prof.get("sortie") or "")
        self.release.setPlaceholderText("AAAA-MM-JJ")
        f.addRow("Sortie du jeu :", self.release)
        self.stages = QPlainTextEdit("\n".join(", ".join(map(str, g)) for g in self.prof.get("etapes", [])))
        self.stages.setPlaceholderText("Une ligne = un groupe, dans l'ordre de l'histoire\n1\n2,3,4,5\n20-25")
        f.addRow("Étapes :", self.stages)
        self.closure = QLineEdit(self.prof.get("fermeture_serveurs") or "")
        self.closure.setPlaceholderText("AAAA-MM-JJ (vide = inconnue)")
        self.flags_lbl = QLabel()
        self.flags_lbl.setObjectName("hint")
        self.free = QLineEdit(", ".join(map(str, self.prof.get("libres", []))))
        self.free.setPlaceholderText("Trophées faisables à tout moment, ex. 38, 40")
        f.addRow("Libres :", self.free)
        f.addRow("Fermeture des serveurs :", self.closure)
        f.addRow("", self.flags_lbl)
        rrow = QHBoxLayout()
        self.r_lbl = QLabel()
        b_web = QPushButton("Chercher en ligne…")
        b_web.clicked.connect(self._online)
        b_imp = QPushButton("Fichier .html…")
        b_imp.clicked.connect(self._import)
        rrow.addWidget(b_web)
        rrow.addWidget(b_imp)
        rrow.addWidget(self.r_lbl, 1)
        f.addRow("Rareté :", rrow)
        self._upd_rarity()

        self.only_missing = only_missing
        bb = QDialogButtonBox()
        bb.addButton("Générer", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _upd_rarity(self):
        n = len(self.rarity)
        self.r_lbl.setText(f"{n} / {len(self.ts.trophies)} trophées" if n else "aucune donnée")
        on, un = len(self.prof.get("online", [])), len(self.prof.get("non_obtenables", {}))
        self.flags_lbl.setText(f"{on} trophée(s) online, {un} devenu(s) impossible(s) (d'après PSTHC)"
                               if on or un else "Trophées online : inconnus (« Chercher en ligne » sur PSTHC)")

    def _import(self):
        p, _ = QFileDialog.getOpenFileName(self, "Page enregistrée", tfp.downloads(),
                                           "Pages web (*.html *.htm)")
        if not p:
            return
        raw = open(p, encoding="utf-8", errors="replace").read()
        r = extract_rarity(raw, {t.id: t.name for t in self.ts.trophies if t.name})
        self.rarity.update({str(k): v for k, v in r.items()})
        self._upd_rarity()
        if len(r) < len(self.ts.trophies):
            QMessageBox.information(self, APP_NAME, f"Rareté trouvée pour {len(r)} / {len(self.ts.trophies)} trophées.\n"
                                    "Vérifie que la page est dans la même langue que ta console.")

    def _online(self):
        from .online import OnlineDialog
        dlg = OnlineDialog(self, self.ts)
        if dlg.exec() == QDialog.Accepted:
            self.rarity.update({str(k): v for k, v in dlg.result_rarity.items()})
            if dlg.result_release and not self.release.text().strip():
                self.release.setText(dlg.result_release)
            merge_flags(self.prof, dlg.result_flags)
            self._upd_rarity()

    def profile_dict(self) -> dict:
        return {
            "jeu": self.ts.title, "sortie": self.release.text().strip(),
            "heures_platine": self.hours.value() or None,
            "etapes": [g for g in (parse_ids(l) for l in self.stages.toPlainText().splitlines()) if g],
            "libres": parse_ids(self.free.text()), "rarete": self.rarity,
            "online": self.prof.get("online", []), "non_obtenables": self.prof.get("non_obtenables", {}),
            "fermeture_serveurs": self.closure.text().strip(),
        }

    def _ok(self):
        try:
            d = self.profile_dict()
            for k in ("sortie", "fermeture_serveurs"):
                if d[k]:
                    dt.date.fromisoformat(d[k])
        except ValueError:
            QMessageBox.warning(self, APP_NAME, "Date invalide (format AAAA-MM-JJ).")
            return
        save_profile_dict(self.ts.np_id, d)
        self.accept()



# ---------------------------------------------------------------- bibliothèque
DEFAULT_STOCK = tfp.STOCK
DEFAULT_OUT = tfp.OUT
INDEX = tfp.INDEX


def scan_stock(root: str, progress=None) -> list[dict]:
    """Index des sets du stock (mis en cache, rescanné seulement si un dossier a changé)."""
    try:
        cache = json.load(open(INDEX, encoding="utf-8"))
    except Exception:
        cache = {}
    if cache.get("root") != root:
        cache = {"root": root, "sets": {}}
    names = sorted(n for n in os.listdir(root) if n.upper().startswith("NPWR")
                   and os.path.isdir(os.path.join(root, n)))
    out = []
    for k, n in enumerate(names):
        p = os.path.join(root, n)
        mt = os.path.getmtime(p)
        c = cache["sets"].get(n)
        if not c or c.get("mt") != mt:
            c = {"np": n, "mt": mt}
            try:
                ts = TrophySet.load(p)
                c.update(title=ts.title, n=len(ts.trophies), got=sum(t.unlocked for t in ts.trophies),
                         plat=ts.platinum() is not None, dlc=sum(t.group is not None for t in ts.trophies))
            except Exception as e:
                c["err"] = str(e)[:80]
            cache["sets"][n] = c
        out.append(c)
        if progress and k % 50 == 0:
            progress(k, len(names))
    try:
        os.makedirs(os.path.dirname(INDEX), exist_ok=True)
        json.dump(cache, open(INDEX, "w", encoding="utf-8"), ensure_ascii=False)
    except OSError:
        pass
    return out



class BatchDialog(QDialog):
    def __init__(self, parent, n: int):
        super().__init__(parent)
        self.setWindowTitle(f"Préparer {n} jeu(x) à la suite")
        f = QFormLayout(self)
        f.addRow(QLabel("Les jeux sont joués l'un après l'autre, dans l'ordre de leur identifiant NPWR "
                        "(≈ ordre de sortie), avec une pause entre deux jeux."))
        self.start = QDateEdit(dt.date(2012, 1, 9))
        self.start.setDisplayFormat("dd/MM/yyyy")
        self.start.setCalendarPopup(True)
        self.gmin, self.gmax = QSpinBox(), QSpinBox()
        for sb, val in ((self.gmin, 2), (self.gmax, 21)):
            sb.setRange(0, 365)
            sb.setValue(val)
            sb.setSuffix(" jour(s)")
        self.per_week = QDoubleSpinBox()
        self.per_week.setRange(0.5, 14)
        self.per_week.setSingleStep(0.5)
        self.per_week.setValue(3.5)
        f.addRow("Premier jour du premier jeu :", self.start)
        f.addRow("Pause entre deux jeux, de :", self.gmin)
        f.addRow("à :", self.gmax)
        f.addRow("Sessions par semaine :", self.per_week)
        f.addRow(QLabel("Chaque jeu utilise son profil s'il existe (sortie, étapes, rareté, trophées online)."))
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

ROLE_STATE, ROLE_FLAGS = Qt.UserRole + 1, Qt.UserRole + 2


class GridDelegate(QStyledItemDelegate):
    """Vignette de jeu + pastilles (complet / x sur n, ⛔ impossible, 🌐 online, 💿 DLC)."""

    def paint(self, p, opt, idx):
        super().paint(p, opt, idx)
        r = opt.rect.adjusted(8, 8, -8, 0)
        pills = []
        st = idx.data(ROLE_STATE) or ""
        if st == "complet":
            pills.append(("✓ 100 %", "#2e9d5b"))
        elif st and st != "vierge":
            pills.append((st, "#2f6be0"))
        for f in idx.data(ROLE_FLAGS) or "":
            pills.append({"x": ("⛔", "#c0304a"), "o": ("🌐", "#1f6e8c"), "d": ("DLC", "#7a4bb5")}[f])
        if not pills:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(opt.font)
        f.setPointSizeF(max(8.0, f.pointSizeF() - 2))
        f.setBold(True)
        p.setFont(f)
        x = r.left()
        for txt, col in pills:
            w = p.fontMetrics().horizontalAdvance(txt) + 12
            box = r.adjusted(x - r.left(), 0, 0, 0)
            box.setWidth(w)
            box.setHeight(18)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(col))
            p.drawRoundedRect(box, 9, 9)
            p.setPen(QColor("white"))
            p.drawText(box, Qt.AlignCenter, txt)
            x += w + 4
        p.restore()


class LibraryDialog(QDialog):
    """Parcourir le stock de sets, en choisir un et le préparer pour la PS3."""

    def __init__(self, parent, settings: QSettings):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Bibliothèque de trophées")
        self.resize(820, 600)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.root = QLineEdit(settings.value("stock", DEFAULT_STOCK))
        b_root = QPushButton("Changer…")
        b_root.clicked.connect(self._pick_root)
        row.addWidget(QLabel("Stock :"))
        row.addWidget(self.root, 1)
        row.addWidget(b_root)
        v.addLayout(row)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Rechercher un jeu (nom ou NPWR)…")
        self.search.textChanged.connect(self._filter)
        v.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Jeu", "ID", "Trophées", "Platine", "État"])
        self.tree.setColumnWidth(0, 420)
        self.tree.setColumnWidth(1, 120)
        self.tree.setRootIsDecorated(False)
        self.tree.setSortingEnabled(True)
        self.tree.setIconSize(QPixmap(40, 22).size())
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.itemDoubleClicked.connect(lambda *_: self._use())
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QPixmap(176, 97).size())
        self.grid.setGridSize(QPixmap(200, 160).size())
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setWordWrap(True)
        self.grid.setSpacing(6)
        self.grid.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.grid.setItemDelegate(GridDelegate(self.grid))
        self.grid.itemDoubleClicked.connect(lambda *_: self._use())
        self.stack = QStackedWidget()
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.tree)
        vrow = QHBoxLayout()
        self.b_grid = QPushButton("▦ Grille")
        self.b_list = QPushButton("☰ Liste")
        for b in (self.b_grid, self.b_list):
            b.setCheckable(True)
            b.setAutoExclusive(True)
        self.b_grid.clicked.connect(lambda: self._view("grille"))
        self.b_list.clicked.connect(lambda: self._view("liste"))
        vrow.addWidget(self.b_grid)
        vrow.addWidget(self.b_list)
        vrow.addStretch(1)
        v.addLayout(vrow)
        v.addWidget(self.stack, 1)
        brow = QHBoxLayout()
        b_batch = QPushButton("Préparer la sélection en lot…")
        b_batch.clicked.connect(self._batch)
        b_rar = QPushButton("Ranger le stock (.rar, sous-dossiers)…")
        b_rar.clicked.connect(self._tidy)
        b_web = QPushButton("Infos en ligne pour la sélection…")
        b_web.clicked.connect(self._online_many)
        brow.addWidget(b_batch)
        brow.addWidget(b_web)
        brow.addWidget(b_rar)
        v.addLayout(brow)
        self.count = QLabel()
        self.count.setObjectName("hint")
        v.addWidget(self.count)
        self.b_opts = QPushButton("Options ▸")
        self.b_opts.setObjectName("flat")
        self.b_opts.clicked.connect(self._toggle_opts)
        v.addWidget(self.b_opts, 0, Qt.AlignLeft)
        self.opts = QWidget()
        ov = QVBoxLayout(self.opts)
        ov.setContentsMargins(12, 0, 0, 0)
        self.cb_lock = QCheckBox("Repartir de zéro (verrouiller tous les trophées)")
        self.cb_lock.setChecked(True)
        self.cb_acc = QCheckBox()
        acc = settings.value("account", "")
        self.cb_acc.setText(f"Adapter à mon compte ({acc})" if acc else "Adapter à mon compte (à configurer dans Avancé)")
        self.cb_acc.setChecked(bool(acc))
        self.cb_acc.setEnabled(bool(acc))
        ov.addWidget(self.cb_lock)
        ov.addWidget(self.cb_acc)
        orow = QHBoxLayout()
        self.out = QLineEdit(settings.value("out", DEFAULT_OUT))
        orow.addWidget(QLabel("Copier dans :"))
        orow.addWidget(self.out, 1)
        ov.addLayout(orow)
        self.opts.setVisible(False)
        v.addWidget(self.opts)
        bb = QDialogButtonBox()
        bb.addButton("Utiliser ce set (un seul)", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self._use)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        self.chosen: str | None = None
        self.batch_done: list[str] = []
        self.resize(980, 680)
        self._load()
        self._view(settings.value("lib_view", "grille"))

    def _view(self, mode: str):
        self.settings.setValue("lib_view", mode)
        grid = mode != "liste"
        self.stack.setCurrentWidget(self.grid if grid else self.tree)
        self.b_grid.setChecked(grid)
        self.b_list.setChecked(not grid)

    def _toggle_opts(self):
        on = not self.opts.isVisible()
        self.opts.setVisible(on)
        self.b_opts.setText("Options ▾" if on else "Options ▸")

    def _current(self):
        if self.stack.currentWidget() is self.grid:
            return self.grid.currentItem()
        return self.tree.currentItem()

    def _pick_root(self):
        p = QFileDialog.getExistingDirectory(self, "Dossier du stock", self.root.text())
        if p:
            self.root.setText(p)
            self._load()

    def _load(self):
        root = self.root.text()
        self.tree.clear()
        self.grid.clear()
        if not os.path.isdir(root):
            self.count.setText("Dossier introuvable.")
            return
        pd = QProgressDialog("Lecture du stock…", None, 0, 100, self)
        pd.setMinimumDuration(400)

        def prog(k, n):
            pd.setMaximum(n)
            pd.setValue(k)
            QApplication.processEvents()

        sets = scan_stock(root, prog)
        pd.close()
        self.settings.setValue("stock", root)
        self.tree.setSortingEnabled(False)
        for c in sets:
            if "err" in c:
                continue
            state = "vierge" if c["got"] == 0 else ("complet" if c["got"] == c["n"] else f"{c['got']}/{c['n']}")
            it = QTreeWidgetItem([c["title"], c["np"], f"{c['n']:>4}", "Oui" if c["plat"] else "Non", state])
            it.setData(0, Qt.UserRole, c["np"])
            ic = os.path.join(root, c["np"], "ICON0.PNG")
            if os.path.exists(ic):
                it.setIcon(0, QIcon(ic))
            self.tree.addTopLevelItem(it)
        self.tree.setSortingEnabled(True)
        self.tree.sortItems(0, Qt.AscendingOrder)
        for c in sorted((c for c in sets if "err" not in c), key=lambda c: (c["title"] or "").lower()):
            gi = QListWidgetItem(c["title"] or c["np"])
            gi.setData(Qt.UserRole, c["np"])
            gi.setToolTip(f"{c['title']}\n{c['np']} · {c['n']} trophées" + (f" ({c['dlc']} DLC)" if c.get("dlc") else ""))
            ic = os.path.join(root, c["np"], "ICON0.PNG")
            gi.setIcon(QIcon(ic) if os.path.exists(ic) else QIcon(grade_icon("P", 64)))
            gi.setData(ROLE_STATE, "vierge" if c["got"] == 0 else ("complet" if c["got"] == c["n"] else f"{c['got']}/{c['n']}"))
            flags = ""
            pf = os.path.join(PROFILES, f"{c['np']}.json")
            if os.path.exists(pf):
                try:
                    d = json.load(open(pf, encoding="utf-8"))
                    flags += "x" if d.get("non_obtenables") else ""
                    flags += "o" if d.get("online") else ""
                except Exception:
                    pass
            if c.get("dlc"):
                flags += "d"
            gi.setData(ROLE_FLAGS, flags)
            gi.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.grid.addItem(gi)
        self._filter()

    def _filter(self):
        q = self.search.text().strip().lower()
        shown = 0
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            hit = not q or q in it.text(0).lower() or q in it.text(1).lower()
            it.setHidden(not hit)
            shown += hit
        for i in range(self.grid.count()):
            gi = self.grid.item(i)
            gi.setHidden(bool(q) and q not in gi.text().lower() and q not in gi.data(Qt.UserRole).lower())
        self.count.setText(f"{shown} set(s) affiché(s) sur {self.tree.topLevelItemCount()}")

    def _selected(self) -> list[str]:
        if self.stack.currentWidget() is self.grid:
            return [it.data(Qt.UserRole) for it in self.grid.selectedItems() if not it.isHidden()]
        return [it.data(0, Qt.UserRole) for it in self.tree.selectedItems() if not it.isHidden()]

    def _tidy(self):
        from .library import tidy_stock
        root = self.root.text()
        pd = QProgressDialog("Rangement du stock…", None, 0, 0, self)
        pd.setMinimumDuration(0)
        pd.show()
        msgs = []

        def log(m):
            msgs.append(m)
            pd.setLabelText(m)
            QApplication.processEvents()

        try:
            r = tidy_stock(root, log)
        finally:
            pd.close()
        QMessageBox.information(self, APP_NAME,
                                f"{len(r['added'])} set(s) ajouté(s) au stock, {len(r['dup'])} déjà présent(s) "
                                "(rangés dans _doublons)."
                                + ("\n\nProblèmes :\n- " + "\n- ".join(r["errors"]) if r["errors"] else "")
                                + "\n\nLes archives traitées sont dans _archives_traitees (rien n'est supprimé).")
        self._load()

    def _online_many(self):
        from .online import OnlineDialog
        ids = self._selected()
        if not ids:
            QMessageBox.information(self, APP_NAME, f"Sélectionne un ou plusieurs jeux ({tfp.MOD}+clic).")
            return
        done = tr = 0
        for k, np_id in enumerate(ids):
            ts = TrophySet.load(os.path.join(self.root.text(), np_id))
            dlg = OnlineDialog(self, ts)
            dlg.setWindowTitle(f"Infos en ligne — {k + 1}/{len(ids)} — {ts.title}")
            r = dlg.exec()
            if r == QDialog.Accepted and dlg.mode == "translate" and dlg.result_texts:
                try:
                    if ts.set_texts(dlg.result_texts):
                        ts.save(backup=True)  # original gardé dans _sauvegardes_trophees
                        tr += 1
                except Exception as e:
                    QMessageBox.warning(self, APP_NAME, f"{ts.title} : traduction impossible ({e})")
            if r == QDialog.Accepted and dlg.mode != "timeline":
                d = load_profile_dict(np_id)
                d["jeu"] = ts.title
                d.setdefault("rarete", {}).update({str(a): b for a, b in dlg.result_rarity.items()})
                if dlg.result_release and not d.get("sortie"):
                    d["sortie"] = dlg.result_release
                merge_flags(d, dlg.result_flags)
                save_profile_dict(np_id, d)
                done += 1
            elif r != QDialog.Accepted and k + 1 < len(ids):
                if QMessageBox.question(self, APP_NAME, "Passer au jeu suivant ?\n(Non = arrêter ici)") != QMessageBox.Yes:
                    break
        QMessageBox.information(self, APP_NAME, f"Profil mis à jour pour {done} jeu(x)."
                                + (f"\n{tr} jeu(x) traduit(s) en français." if tr else ""))

    def _batch(self):
        ids = self._selected()
        if len(ids) < 1:
            QMessageBox.information(self, APP_NAME, f"Sélectionne plusieurs jeux ({tfp.MOD}+clic ou Maj+clic).")
            return
        dlg = BatchDialog(self, len(ids))
        if dlg.exec() != QDialog.Accepted:
            return
        from .library import prepare_batch
        out = self.out.text()
        if self.out.isEnabled():
            self.settings.setValue("out", out)
        acc = self.settings.value("account", "") if self.cb_acc.isChecked() else None
        pd = QProgressDialog("Préparation…", None, 0, len(ids), self)
        pd.setMinimumDuration(0)
        pd.show()
        lines = []

        def log(m):
            lines.append(m)
            pd.setValue(min(len(lines), len(ids)))
            pd.setLabelText(m)
            QApplication.processEvents()

        first = dlg.start.date().toPython()
        c = self.settings.value("account_created", "")
        if c and first < dt.date.fromisoformat(c):
            first = dt.date.fromisoformat(c)
        try:
            rep = prepare_batch(self.root.text(), out, ids, first,
                                (dlg.gmin.value(), max(dlg.gmin.value(), dlg.gmax.value())), dlg.per_week.value(),
                                acc, self.settings.value("user", "00000001"),
                                lambda n: profile_from_dict(load_profile_dict(n)), log)
        finally:
            pd.close()
        ok = [r for r in rep if "error" not in r]
        self.batch_done = [os.path.join(out, r["np"]) for r in ok]
        txt = "\n".join(
            (f"✔ {r['title'][:38]} : {r['first'].astimezone(PARIS):%d/%m/%Y} → {r['last'].astimezone(PARIS):%d/%m/%Y}"
             + ("" if r["plat"] or not TrophySet.load(os.path.join(out, r['np'])).platinum() else " (sans platine)")
             + (f" — {len(r['dropped'])} online impossible(s)" if r["dropped"] else ""))
            if "error" not in r else f"✘ {r['np']} : {r['error']}" for r in rep)
        QMessageBox.information(self, APP_NAME, f"{len(ok)}/{len(ids)} jeu(x) préparé(s) dans « {out} » :\n\n{txt}"
                                + "\n\nTu peux maintenant les envoyer : Fichier → PS3 (FTP).")
        self.accept()

    def _use(self):
        it = self._current()
        if not it:
            QMessageBox.information(self, APP_NAME, "Choisis d'abord un jeu dans la liste.")
            return
        np_id = it.data(Qt.UserRole) if isinstance(it, QListWidgetItem) else it.data(0, Qt.UserRole)
        src = os.path.join(self.root.text(), np_id)
        out = self.out.text()
        dst = os.path.join(out, np_id)
        if os.path.exists(dst):
            r = QMessageBox.question(self, APP_NAME, f"{np_id} existe déjà dans « {out} ».\n"
                                     "Oui = ouvrir celui-là, Non = le remplacer par une copie neuve du stock.",
                                     QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return
            if r == QMessageBox.No:
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                os.makedirs(os.path.join(out, "_anciens"), exist_ok=True)
                shutil.move(dst, os.path.join(out, "_anciens", f"{np_id}_{stamp}"))
        if not os.path.exists(dst):
            os.makedirs(out, exist_ok=True)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("PARAM.SFO_ORIGINAL", ".DS_Store"))
        if self.out.isEnabled():
            self.settings.setValue("out", out)
        self.chosen = dst
        self.accept()


# ---------------------------------------------------------------- PS3 (FTP)
DEFAULT_FROM_PS3 = tfp.FROM_PS3
HUB_ROOT = tfp.HUB


def hub_dirs(profile: str) -> dict:
    """Dossiers rangés automatiquement pour un profil de la PS3 (rien à choisir)."""
    base = os.path.join(HUB_ROOT, f"Profil {profile}")
    d = {"base": base, "trophees": os.path.join(base, "Trophées"),
         "saves": os.path.join(base, "Sauvegardes de jeux"), "meta": os.path.join(base, "ma_ps3.json")}
    os.makedirs(d["trophees"], exist_ok=True)
    os.makedirs(d["saves"], exist_ok=True)
    return d


def hub_meta(profile: str) -> dict:
    try:
        return json.load(open(hub_dirs(profile)["meta"], encoding="utf-8"))
    except Exception:
        return {"objectifs": [], "sync": {}}


def hub_meta_update(profile: str, **kw):
    m = hub_meta(profile)
    m.update(kw)
    json.dump(m, open(hub_dirs(profile)["meta"], "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def set_hash(folder: str) -> str:
    import hashlib
    h = hashlib.sha1()
    for f in ("TROPUSR.DAT", "TROPTRNS.DAT", "PARAM.SFO", "PARAM.PFD", "TROPCONF.SFM"):
        p = os.path.join(folder, f)
        if os.path.exists(p):
            h.update(open(p, "rb").read())
    return h.hexdigest()


def _human(n: int) -> str:
    for u in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or u == "Go":
            return f"{n:.0f} {u}" if u == "o" else f"{n:.1f} {u}"
        n /= 1024
    return str(n)


class _DropTree(QTreeWidget):
    """Liste qui accepte les fichiers/dossiers glissés depuis le Finder."""

    def __init__(self, on_drop):
        super().__init__()
        self.on_drop = on_drop
        self.setAcceptDrops(True)
        self.setDragDropMode(QAbstractItemView.DropOnly)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.on_drop(paths)


class PS3Explorer(QWidget):
    """Explorateur du disque de la PS3 par FTP : naviguer, télécharger, envoyer, créer, supprimer."""

    def __init__(self, dlg):
        super().__init__()
        self.dlg = dlg
        self.path = "/dev_hdd0"
        v = QVBoxLayout(self)
        sc = QHBoxLayout()
        from .ps3ftp import SHORTCUTS
        for label, tpl in SHORTCUTS:
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, t=tpl: self.go(t.format(home=f"/dev_hdd0/home/{self.dlg.profile_id() or '00000001'}")))
            sc.addWidget(b)
        sc.addStretch(1)
        v.addLayout(sc)
        nav = QHBoxLayout()
        b_up = QPushButton("↑")
        b_up.setToolTip("Dossier parent")
        b_up.clicked.connect(self.up)
        self.e_path = QLineEdit(self.path)
        self.e_path.returnPressed.connect(lambda: self.go(self.e_path.text()))
        b_ref = QPushButton("↻")
        b_ref.setToolTip("Actualiser")
        b_ref.clicked.connect(lambda: self.go(self.path))
        nav.addWidget(b_up)
        nav.addWidget(self.e_path, 1)
        nav.addWidget(b_ref)
        v.addLayout(nav)
        self.tree = _DropTree(self.upload_paths)
        self.tree.setHeaderLabels(["Nom", "Taille", "Droits"])
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 460)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.itemDoubleClicked.connect(self._open)
        v.addWidget(self.tree, 1)
        hint = QLabel("Double-clic pour ouvrir un dossier · glisse des fichiers ou dossiers depuis le Finder pour "
                      "les envoyer ici · /dev_flash (système) est protégé en écriture.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        br = QHBoxLayout()
        for txt, fn in (("Télécharger sur l'ordinateur", self.download), ("Envoyer des fichiers…", self.upload_files),
                        ("Envoyer un dossier…", self.upload_dir), ("Nouveau dossier…", self.new_dir),
                        ("Supprimer…", self.remove)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            br.addWidget(b)
        v.addLayout(br)

    def go(self, path: str):
        path = "/" + path.strip().strip("/")
        try:
            with self.dlg._ftp() as f:
                entries = f.listdir(path)
                try:
                    rights = f.perms(path)
                except Exception:
                    rights = {}
        except Exception as e:
            self.dlg._say(f"Impossible d'ouvrir {path} : {e}")
            return
        self.path = path
        self.e_path.setText(path)
        self.tree.clear()
        st = self.style()
        for name, is_dir, size in entries:
            it = QTreeWidgetItem([name, "" if is_dir else _human(size), rights.get(name, "")])
            it.setData(0, Qt.UserRole, (name, is_dir, size))
            it.setIcon(0, st.standardIcon(st.StandardPixmap.SP_DirIcon if is_dir else st.StandardPixmap.SP_FileIcon))
            self.tree.addTopLevelItem(it)
        self.dlg._say(f"{path} — {len(entries)} élément(s)")

    def up(self):
        if self.path != "/":
            self.go(self.path.rsplit("/", 1)[0] or "/")

    def _open(self, it, _col=0):
        name, is_dir, _ = it.data(0, Qt.UserRole)
        if is_dir:
            self.go(f"{self.path.rstrip('/')}/{name}")

    def _selected(self):
        return [it.data(0, Qt.UserRole) for it in self.tree.selectedItems()]

    def _progress(self, title: str, total: int):
        pd = QProgressDialog(title, None, 0, max(total, 1), self)
        pd.setMinimumDuration(0)
        pd.setWindowModality(Qt.WindowModal)
        pd.show()
        state = {"done": 0}

        def cb(n, name):
            state["done"] += n
            pd.setValue(min(state["done"], max(total, 1)))
            pd.setLabelText(f"{title}\n{posixpath.basename(name)} — {_human(state['done'])} / {_human(total)}")
            QApplication.processEvents()
        return pd, cb

    def download(self):
        sel = self._selected()
        if not sel:
            QMessageBox.information(self, APP_NAME, "Sélectionne des fichiers ou dossiers de la PS3.")
            return
        dest = QFileDialog.getExistingDirectory(self, "Enregistrer sur l'ordinateur dans…", DEFAULT_FROM_PS3)
        if not dest:
            return
        try:
            with self.dlg._ftp() as f:
                total = sum(f.tree_size(f"{self.path.rstrip('/')}/{n}") if d else s for n, d, s in sel)
                pd, cb = self._progress("Téléchargement depuis la PS3…", total)
                for n, d, _ in sel:
                    r = f"{self.path.rstrip('/')}/{n}"
                    (f.download_tree if d else f.download_file)(r, os.path.join(dest, n), cb)
                pd.close()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur pendant le téléchargement : {e}")
            return
        self.dlg._say(f"{len(sel)} élément(s) téléchargé(s) dans {dest}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(dest))

    def upload_paths(self, paths: list[str]):
        from .ps3ftp import is_protected
        if is_protected(self.path) and not self.path.startswith("/dev_hdd0"):
            QMessageBox.warning(self, APP_NAME, f"Envoi interdit dans {self.path} (dossier système).")
            return
        names = [os.path.basename(os.path.normpath(p)) for p in paths]
        existing = {self.tree.topLevelItem(i).text(0) for i in range(self.tree.topLevelItemCount())}
        clash = [n for n in names if n in existing]
        if clash and QMessageBox.question(self, APP_NAME, "Déjà présent sur la PS3, à remplacer :\n- "
                                          + "\n- ".join(clash[:10]) + "\n\nContinuer ?") != QMessageBox.Yes:
            return
        total = 0
        for p in paths:
            if os.path.isdir(p):
                total += sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(p) for f in fs)
            else:
                total += os.path.getsize(p)
        try:
            with self.dlg._ftp() as f:
                pd, cb = self._progress("Envoi vers la PS3…", total)
                for p in paths:
                    if os.path.isdir(p):
                        f.upload_tree(p, self.path, cb)
                    else:
                        f.upload_file(p, f"{self.path.rstrip('/')}/{os.path.basename(p)}", cb)
                pd.close()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur pendant l'envoi : {e}")
        self.go(self.path)

    def upload_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Fichiers à envoyer sur la PS3", tfp.WORK)
        if paths:
            self.upload_paths(paths)

    def upload_dir(self):
        p = QFileDialog.getExistingDirectory(self, "Dossier à envoyer sur la PS3", tfp.WORK)
        if p:
            self.upload_paths([p])

    def new_dir(self):
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, APP_NAME, f"Nouveau dossier dans {self.path} :")
        if not ok or not name.strip():
            return
        try:
            with self.dlg._ftp() as f:
                f.mkdir(f"{self.path.rstrip('/')}/{name.strip()}")
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, str(e))
        self.go(self.path)

    def remove(self):
        sel = self._selected()
        if not sel:
            return
        if QMessageBox.warning(self, APP_NAME, "Supprimer définitivement de la PS3 :\n- "
                               + "\n- ".join(n + ("/" if d else "") for n, d, _ in sel[:12])
                               + ("\n…" if len(sel) > 12 else "") + "\n\nC'est irréversible. Continuer ?",
                               QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        try:
            with self.dlg._ftp() as f:
                for n, d, _ in sel:
                    f.delete(f"{self.path.rstrip('/')}/{n}", d)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Suppression impossible : {e}\n\nRéponse de la PS3 ci-dessus. "
                                "Si le dossier est encore là, quitte le jeu en cours sur la console et réessaie.")
        self.go(self.path)


def confirm_list(parent, title: str, lines: list[str], question: str, shown: int = 8) -> bool:
    """Demande Oui/Non sur une liste. Au-delà de `shown` lignes, la fin passe dans « Afficher les détails »
    pour que la fenêtre ne dépasse jamais de l'écran (et que les boutons restent visibles)."""
    box = QMessageBox(parent)
    box.setWindowTitle(APP_NAME)
    box.setIcon(QMessageBox.Question)
    box.setText(f"<b>{title}</b>")
    head = lines[:shown]
    more = len(lines) - len(head)
    box.setInformativeText("\n".join(f"• {l}" for l in head)
                           + (f"\n… et {more} autre(s) : clique « Afficher les détails »." if more else "")
                           + f"\n\n{question}")
    if more:
        box.setDetailedText("\n".join(lines))
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
    box.setDefaultButton(QMessageBox.Yes)
    return box.exec() == QMessageBox.Yes


class MyGamesTab(QWidget):
    """« Mes jeux » : tous les jeux du profil de la PS3 (trophées + sauvegardes) au même endroit."""

    COLS = ["Jeu", "Trophées", "Platine", "Sauvegarde", "État", "Objectif platine"]

    def __init__(self, dlg):
        super().__init__()
        self.dlg = dlg
        v = QVBoxLayout(self)
        self.info = QLabel("Connecte-toi à la PS3 pour voir tes jeux.")
        self.info.setObjectName("hint")
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(self.COLS)
        self.tree.setRootIsDecorated(False)
        self.tree.setSortingEnabled(True)
        self.tree.setIconSize(QPixmap(88, 48).size())
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for c, wdt in enumerate((330, 90, 70, 190, 210, 110)):
            self.tree.setColumnWidth(c, wdt)
        self.tree.itemDoubleClicked.connect(lambda *_: self.open_selected())
        self.tree.itemChanged.connect(self._goal_changed)
        v.addWidget(self.tree, 1)
        r1 = QHBoxLayout()
        for txt, fn, tip in (
                ("↻ Actualiser depuis la PS3", self.refresh, "Récupère les listes de trophées et les sauvegardes du profil"),
                ("✎ Ouvrir / dater", self.open_selected, "Ouvre le jeu dans l'éditeur (double-clic aussi)"),
                ("⬆ Envoyer sur la PS3", self.send_selected, "Envoie les jeux sélectionnés (re-signés pour ta console)"),
                ("⏻ Redémarrer la PS3", lambda: self.dlg._restart(), "Redémarre la console (webMAN) pour afficher les trophées envoyés")):
            b = QPushButton(txt)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            r1.addWidget(b)
        v.addLayout(r1)
        r2 = QHBoxLayout()
        for txt, fn in (("✔ Re-signer pour ma PS3", self.resign_selected),
                        ("＋ Ajouter un jeu du stock…", self.add_from_stock),
                        ("Copier sur clé USB…", self.to_usb),
                        ("Sauvegarder les saves du jeu", self.backup_saves),
                        ("Restaurer une save…", self.restore_save),
                        ("Ouvrir le dossier", self.open_folder)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            r2.addWidget(b)
        v.addLayout(r2)
        self.saves: list[str] = []

    # -- données --------------------------------------------------------------
    def dirs(self) -> dict | None:
        prof = self.dlg.profile_id()
        return hub_dirs(prof) if prof else None

    def _meta(self) -> dict:
        d = self.dirs()
        try:
            return json.load(open(d["meta"], encoding="utf-8"))
        except Exception:
            return {"objectifs": [], "sync": {}}

    def _save_meta(self, m: dict):
        d = self.dirs()
        json.dump(m, open(d["meta"], "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    def _online(self, what: str) -> bool:
        if self.dlg.connected:
            return True
        QMessageBox.information(self, APP_NAME, f"Hors ligne : {what} demande la PS3 allumée et connectée.\n\n"
                                "Tu peux continuer à préparer tes jeux (Ouvrir / dater, Ajouter du stock, Re-signer) : "
                                "ils te seront proposés à l'envoi à la prochaine connexion.")
        return False

    def pending(self) -> list[str]:
        """Jeux préparés sur l'ordinateur et pas encore sur la PS3 (modifiés ou nouveaux)."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if it.data(0, Qt.UserRole) and it.text(4)[:1] in ("✎", "⬆"):
                out.append(it.data(0, Qt.UserRole))
        return out

    def offer_pending_then_refresh(self):
        todo = self.pending()
        if todo and self.dlg.connected:
            self.tree.clearSelection()
            for i in range(self.tree.topLevelItemCount()):
                it = self.tree.topLevelItem(i)
                it.setSelected(it.data(0, Qt.UserRole) in todo)
            self.send_selected(title=f"{len(todo)} jeu(x) préparé(s) attendent d'être envoyés. Les envoyer maintenant ?")
        self.refresh()

    def resign_selected(self):
        """Adapte et re-signe les jeux choisis pour le compte, le profil et la console (IDPS), sans la PS3."""
        sel = self._sel()
        if not sel:
            QMessageBox.information(self, APP_NAME, "Sélectionne les jeux à re-signer.")
            return
        prof, acc = self.dlg.profile_id(), self.dlg.known_account()
        if not acc:
            QMessageBox.information(self, APP_NAME, "Compte PSN inconnu pour ce profil : connecte-toi une fois à la PS3, "
                                    "ou renseigne-le dans l'éditeur (Avancé → Adapter ce set à mon compte…).")
            return
        if not pfdmod.CONSOLE_ID and QMessageBox.question(
                self, APP_NAME, "L'ID console (IDPS) n'est pas renseigné : la signature sera incomplète. Continuer ?") \
                != QMessageBox.Yes:
            return
        done, err = 0, []
        for p in sel:
            try:
                ts = TrophySet.load(p)
                ts.adopt(acc, prof)
                ts.save(backup=True)
                done += 1
            except Exception as e:
                err.append(f"{os.path.basename(p)} : {e}")
        self.fill()
        QMessageBox.information(self, APP_NAME, f"{done} jeu(x) re-signé(s) pour le compte {acc}, profil {prof}"
                                + (" et ta console" if pfdmod.CONSOLE_ID else "") + "."
                                + ("\n\nErreurs :\n" + "\n".join(err) if err else "")
                                + ("" if self.dlg.connected else "\n\nIls seront proposés à l'envoi à la prochaine connexion."))

    def refresh(self):
        if not self._online("l'actualisation"):
            return
        prof, d, m = self.dlg.profile_id(), self.dirs(), self._meta()
        pd = QProgressDialog("Lecture de la PS3…", None, 0, max(len(self.dlg.remote_sets), 1), self)
        pd.setMinimumDuration(0)
        pd.setWindowModality(Qt.WindowModal)
        pd.show()
        kept = []
        try:
            with self.dlg._ftp() as f:
                self.saves = f.savedata_dirs(prof)
                for k, n in enumerate(sorted(self.dlg.remote_sets)):
                    pd.setValue(k)
                    pd.setLabelText(f"Lecture de la PS3…\n{n}")
                    QApplication.processEvents()
                    local = os.path.join(d["trophees"], n)
                    modified = os.path.isdir(local) and m["sync"].get(n) not in (None, set_hash(local))
                    if modified:
                        try:  # copie locale abîmée (ex. téléchargement coupé) : on la remplace par celle de la PS3
                            TrophySet.load(local)
                            if os.path.getsize(os.path.join(local, "PARAM.SFO")) < 20:
                                raise ValueError("PARAM.SFO vide")
                        except Exception:
                            modified = False
                    if modified:
                        kept.append(n)  # modifié sur le Mac et pas encore envoyé : on ne l'écrase pas
                        continue
                    f.sync_set(prof, n, d["trophees"])
                    m["sync"][n] = set_hash(local)
        except Exception as e:
            pd.close()
            QMessageBox.critical(self, APP_NAME, f"Erreur pendant la lecture de la PS3 : {e}")
            return
        pd.close()
        self._save_meta(m)
        self.fill()
        self.info.setText(f"Profil {prof} : {len(self.dlg.remote_sets)} liste(s) de trophées, {len(self.saves)} "
                          f"sauvegarde(s) de jeux. Dossier : {d['base']}"
                          + (f"\nNon écrasés (modifiés sur l'ordinateur, pas encore envoyés) : {', '.join(kept)}" if kept else ""))

    def fill(self):
        d = self.dirs()
        if not d:
            return
        m = self._meta()
        self.tree.blockSignals(True)
        self.tree.setSortingEnabled(False)
        self.tree.clear()
        names = set(self.dlg.remote_sets) | {n for n in os.listdir(d["trophees"])
                                              if os.path.isfile(os.path.join(d["trophees"], n, "TROPUSR.DAT"))}
        for n in sorted(names):
            p = os.path.join(d["trophees"], n)
            if not os.path.isdir(p):
                it = QTreeWidgetItem([n, "", "", "", "sur la PS3 — clique Actualiser", ""])
                it.setData(0, Qt.UserRole, None)
                self.tree.addTopLevelItem(it)
                continue
            try:
                ts = TrophySet.load(p)
            except Exception as e:
                it = QTreeWidgetItem([n, "", "", "", f"illisible : {e}"[:60], ""])
                it.setData(0, Qt.UserRole, None)
                self.tree.addTopLevelItem(it)
                continue
            got = sum(t.unlocked for t in ts.trophies)
            plat = ts.platinum()
            tid = ""
            try:
                raw = open(os.path.join(p, "PARAM.SFO"), "rb").read()
                i = raw.find(b"BL")
                for pref in (b"BLES", b"BLUS", b"BCES", b"BCUS", b"NPEB", b"NPUB", b"BLJM", b"BCJS", b"NPEA", b"NPUA"):
                    j = raw.find(pref)
                    if j >= 0:
                        tid = raw[j:j + 9].decode(errors="ignore")
                        break
            except Exception:
                pass
            sv = [s_ for s_ in self.saves if tid and s_.startswith(tid)]
            if n not in self.dlg.remote_sets:
                state = "⬆ pas encore sur la PS3"
            elif m["sync"].get(n) != set_hash(p):
                state = "✎ modifié — à envoyer"
            else:
                state = "✓ identique à la PS3"
            if pfdmod.CONSOLE_ID and not PFD(p).matches_console(pfdmod.CONSOLE_ID) and state != "✓ identique à la PS3":
                state += " (sera re-signé)"
            it = QTreeWidgetItem([ts.title or n, f"{got}/{len(ts.trophies)}",
                                  ("🏆 oui" if plat and plat.unlocked else "non") if plat else "—",
                                  (sv[0] + (f" (+{len(sv) - 1})" if len(sv) > 1 else "")) if sv else "—", state, ""])
            it.setData(0, Qt.UserRole, p)
            it.setToolTip(0, f"{n}" + (f" · {tid}" if tid else ""))
            ic = os.path.join(p, "ICON0.PNG")
            if os.path.exists(ic):
                it.setIcon(0, QIcon(ic))
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(5, Qt.Checked if n in m.get("objectifs", []) else Qt.Unchecked)
            if state.startswith("✎") or state.startswith("⬆"):
                it.setForeground(4, QBrush(QColor("#e2b93b")))
            self.tree.addTopLevelItem(it)
        self.tree.setSortingEnabled(True)
        self.tree.blockSignals(False)

    def _goal_changed(self, it, col):
        if col != 5 or not it.data(0, Qt.UserRole):
            return
        m = self._meta()
        n = os.path.basename(it.data(0, Qt.UserRole))
        goals = set(m.get("objectifs", []))
        (goals.add if it.checkState(5) == Qt.Checked else goals.discard)(n)
        m["objectifs"] = sorted(goals)
        self._save_meta(m)

    def _sel(self) -> list[str]:
        return [it.data(0, Qt.UserRole) for it in self.tree.selectedItems() if it.data(0, Qt.UserRole)]

    # -- actions --------------------------------------------------------------
    def open_selected(self):
        sel = self._sel()
        if not sel:
            QMessageBox.information(self, APP_NAME, "Sélectionne un jeu (clique Actualiser si la liste est vide).")
            return
        win = self.dlg.parent()
        win.open_file(sel[0])
        win.raise_()
        win.activateWindow()

    def send_selected(self, title: str = ""):
        if not self._online("l'envoi"):
            return
        sel = self._sel()
        if not sel:
            QMessageBox.information(self, APP_NAME, "Sélectionne les jeux à envoyer.")
            return
        lines = [f"{self._title_of(p)} — {self._dates_of(p)}" for p in sel]
        if not confirm_list(self, title or f"Envoyer {len(sel)} jeu(x) sur la PS3 ?", lines,
                            "Vérifie les dates : c'est bien la bonne version ?"):
            return
        win = self.dlg.parent()
        if win.ts and win.edited and win.ts.folder in sel:
            if QMessageBox.question(self, APP_NAME, "Le jeu ouvert dans l'éditeur a des modifications non "
                                    "enregistrées. Les enregistrer d'abord ?") == QMessageBox.Yes:
                win.save_file()
        if self.dlg._send(sel):
            m = self._meta()
            for p in sel:
                m["sync"][os.path.basename(p)] = set_hash(p)
            self._save_meta(m)
            self.fill()

    def add_from_stock(self):
        d = self.dirs()
        if not d:
            QMessageBox.information(self, APP_NAME, "Choisis d'abord un profil (connecte-toi une fois à la PS3).")
            return
        win = self.dlg.parent()
        win.open_library(out_dir=d["trophees"])
        self.fill()

    def _save_for(self) -> list[str]:
        out = []
        for it in self.tree.selectedItems():
            txt = it.text(3)
            if txt and txt != "—":
                tid = txt.split("-")[0]
                out += [s_ for s_ in self.saves if s_.startswith(tid)]
        return sorted(set(out))

    def backup_saves(self):
        if not self._online("la copie des saves"):
            return
        saves = self._save_for()
        if not saves:
            QMessageBox.information(self, APP_NAME, "Sélectionne un jeu qui a une sauvegarde (colonne Sauvegarde).")
            return
        prof, d = self.dlg.profile_id(), self.dirs()
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
        try:
            with self.dlg._ftp() as f:
                for sv in saves:
                    f.download_tree(f"/dev_hdd0/home/{prof}/savedata/{sv}", os.path.join(d["saves"], sv, stamp))
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur : {e}")
            return
        QMessageBox.information(self, APP_NAME, f"{len(saves)} sauvegarde(s) copiée(s) dans :\n{d['saves']}")

    def restore_save(self):
        d = self.dirs()
        if not d or not self._online("la restauration d'une save"):
            return
        src = QFileDialog.getExistingDirectory(self, "Sauvegarde à remettre sur la PS3 (dossier daté)", d["saves"])
        if not src:
            return
        sv = os.path.basename(os.path.dirname(src)) if re.fullmatch(r"\d{4}-\d\d-\d\d_\d{4}", os.path.basename(src)) \
            else os.path.basename(src)
        prof = self.dlg.profile_id()
        if QMessageBox.question(self, APP_NAME, f"Remplacer la sauvegarde {sv} du profil {prof} sur la PS3 par :\n{src} ?"
                                ) != QMessageBox.Yes:
            return
        try:
            with self.dlg._ftp() as f:
                dst = f"/dev_hdd0/home/{prof}/savedata/{sv}"
                f._mkdirs(dst)
                for n in os.listdir(src):
                    p = os.path.join(src, n)
                    if os.path.isfile(p) and not n.startswith("."):
                        f.upload_file(p, f"{dst}/{n}")
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur : {e}")
            return
        QMessageBox.information(self, APP_NAME, f"Sauvegarde {sv} remise sur la PS3.")

    @staticmethod
    def _title_of(p: str) -> str:
        try:
            return TrophySet.load(p).title or os.path.basename(p)
        except Exception:
            return os.path.basename(p)

    @staticmethod
    def _dates_of(p: str) -> str:
        try:
            ts = TrophySet.load(p)
            tt = sorted(t.time for t in ts.trophies if t.time)
            return f"{tt[0]:%d/%m/%Y} → {tt[-1]:%d/%m/%Y}" if tt else "aucun trophée"
        except Exception:
            return "?"

    def to_usb(self):
        sel = self._sel()
        if not sel:
            QMessageBox.information(self, APP_NAME, "Sélectionne les jeux à copier.")
            return
        vol = QFileDialog.getExistingDirectory(self, "Choisis la clé USB (formatée en FAT32)", tfp.usb_root())
        if not vol:
            return
        dst_root = os.path.join(vol, "TROPHEES")
        done = []
        try:
            os.makedirs(dst_root, exist_ok=True)
            for p in sel:
                n = os.path.basename(p)
                dst = os.path.join(dst_root, n)
                os.makedirs(dst, exist_ok=True)
                for f in sorted(os.listdir(p)):
                    src = os.path.join(p, f)
                    if f.startswith(".") or f == "PARAM.SFO_ORIGINAL" or not os.path.isfile(src):
                        continue
                    # contenu seulement : une clé FAT32 refuse les droits / attributs du Mac
                    shutil.copyfile(src, os.path.join(dst, f))
                done.append(f"{n} ({self._dates_of(p)})")
        except OSError as e:
            hint = ""
            if e.errno in (30, 13, 1):
                hint = ("\n\nLa clé est en lecture seule ou mal formatée (NTFS, exFAT…). Formate-la en "
                        "FAT32 (Mac : Utilitaire de disque, MS-DOS FAT ; Windows : clic droit → Formater). Ça efface la clé.")
            elif e.errno == 28:
                hint = "\n\nLa clé est pleine."
            QMessageBox.critical(self, APP_NAME, f"Copie impossible : {e}{hint}")
            return
        QMessageBox.information(
            self, APP_NAME, "Copié sur la clé dans TROPHEES/ :\n- " + "\n- ".join(done) + "\n\nSur la PS3 avec multiMAN :\n"
            "1. Gestionnaire de fichiers → /dev_usb000/TROPHEES → sélectionne le dossier → Copier\n"
            f"2. Va dans /dev_hdd0/home/{self.dlg.profile_id() or '00000001'}/trophy → Coller (remplacer)\n"
            "3. Recovery Mode → 4. Reconstruire la base de données")

    def open_folder(self):
        d = self.dirs()
        QDesktopServices.openUrl(QUrl.fromLocalFile(d["base"] if d else HUB_ROOT))


class FTPDialog(QDialog):
    """Envoyer des sets sur la PS3 ou en récupérer, par le FTP de webMAN / multiMAN / IRISMAN."""

    def __init__(self, parent, settings: QSettings, preselect: list[str] | None = None):
        super().__init__(parent)
        self.settings = settings
        self.opened: str | None = None
        self.setWindowTitle("Ma PS3")
        self.resize(980, 700)
        outer = QVBoxLayout(self)
        row = QHBoxLayout()
        self.ip = QLineEdit(settings.value("ps3_ip", ""))
        self.ip.setPlaceholderText("Adresse IP de la PS3, ex. 192.168.1.20")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(int(settings.value("ps3_port", 21)))
        b_con = QPushButton("Se connecter")
        b_con.setDefault(True)
        b_con.clicked.connect(self._connect)
        b_find = QPushButton("Chercher ma PS3")
        b_find.setToolTip("Cherche la console sur ton réseau Wi-Fi / box")
        b_find.clicked.connect(self._find)
        self.led = QLabel("●")
        self.led.setToolTip("Non connecté")
        self.led.setStyleSheet("color:#c0304a; font-size:16px")
        row.addWidget(self.led)
        row.addWidget(QLabel("PS3 :"))
        row.addWidget(self.ip, 1)
        row.addWidget(QLabel("port"))
        row.addWidget(self.port)
        row.addWidget(b_find)
        row.addWidget(b_con)
        outer.addLayout(row)
        v = outer
        hint = QLabel("Active le serveur FTP sur la PS3 (webMAN MOD : actif par défaut ; multiMAN / IRISMAN : "
                      "dans les réglages). L'adresse IP s'affiche dans Paramètres → Paramètres réseau.")
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        v.addWidget(hint)
        prow = QHBoxLayout()
        prow.addWidget(QLabel("Profil :"))
        self.profile = QComboBox()
        self.profile.currentTextChanged.connect(self._load_remote)
        prow.addWidget(self.profile, 1)
        self.b_idps = QPushButton("ID console (IDPS)…")
        self.b_idps.setToolTip("Indispensable : la PS3 n'affiche que les listes signées avec son IDPS")
        self.b_idps.clicked.connect(self._set_idps)
        prow.addWidget(self.b_idps)
        b_bk = QPushButton("Sauvegarde complète du profil")
        b_bk.setToolTip("Copie trophées, sauvegardes de jeux, licences (exdata) et xRegistry.sys sur l'ordinateur")
        b_bk.clicked.connect(self._backup_profile)
        prow.addWidget(b_bk)
        v.addLayout(prow)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.games = MyGamesTab(self)
        self.tabs.addTab(self.games, "Mes jeux")
        tw = QWidget()
        v = QVBoxLayout(tw)
        self.tabs.addTab(tw, "Envoyer un dossier")
        self.explorer = PS3Explorer(self)
        self.tabs.addTab(self.explorer, "Explorateur PS3")
        self.tabs.currentChanged.connect(lambda i: self.explorer.go(self.explorer.path)
                                         if self.tabs.widget(i) is self.explorer and self.connected else None)

        v.addWidget(QLabel("<b>Envoyer sur la PS3</b> (sets préparés sur l'ordinateur)"))
        orow = QHBoxLayout()
        self.local_root = QLineEdit(settings.value("out", DEFAULT_OUT))
        b_lr = QPushButton("Changer…")
        b_lr.clicked.connect(self._pick_local)
        orow.addWidget(self.local_root, 1)
        orow.addWidget(b_lr)
        v.addLayout(orow)
        self.local = QTreeWidget()
        self.local.setHeaderLabels(["Jeu", "ID", "Sur la PS3"])
        self.local.setRootIsDecorated(False)
        self.local.setColumnWidth(0, 380)
        v.addWidget(self.local, 1)
        self.preselect = set(preselect or [])
        srow = QHBoxLayout()
        b_send = QPushButton("Envoyer les jeux cochés")
        b_send.clicked.connect(self._send)
        b_db = QPushButton("Reconstruire la base de données + redémarrer")
        b_db.setToolTip("Indispensable pour qu'un jeu jamais lancé sur ce profil apparaisse dans la collection "
                        "de trophées (comme l'option 4 du Recovery Mode).")
        b_db.clicked.connect(self._rebuild_db)
        srow.addWidget(b_send, 1)
        srow.addWidget(b_db)
        v.addLayout(srow)

        v.addWidget(QLabel("<b>Récupérer depuis la PS3</b>"))
        self.remote = QTreeWidget()
        self.remote.setHeaderLabels(["ID", "Jeu"])
        self.remote.setRootIsDecorated(False)
        self.remote.setColumnWidth(0, 140)
        self.remote.itemDoubleClicked.connect(lambda *_: self._fetch())
        v.addWidget(self.remote, 1)
        b_fetch = QPushButton("Récupérer et ouvrir le set sélectionné")
        b_fetch.clicked.connect(self._fetch)
        v.addWidget(b_fetch)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setObjectName("hint")
        outer.addWidget(self.status)
        self.connected = False
        self.idps_ok = None
        self.ps3_acc: dict = {}
        self.remote_sets: set = set()
        self._fill_local()
        if self.ip.text():
            QTimer.singleShot(100, self._connect)
        else:
            QTimer.singleShot(100, self._go_offline)

    def _ftp(self):
        from .ps3ftp import PS3FTP
        return PS3FTP(self.ip.text(), self.port.value())

    def _say(self, msg):
        self.status.setText(msg)
        QApplication.processEvents()

    def _pick_local(self):
        p = QFileDialog.getExistingDirectory(self, "Dossier des sets préparés", self.local_root.text())
        if p:
            self.local_root.setText(p)
            self._fill_local()

    def _fill_local(self):
        self.local.clear()
        root = self.local_root.text()
        if not os.path.isdir(root):
            return
        for n in sorted(os.listdir(root)):
            p = os.path.join(root, n)
            if not (n.upper().startswith("NP") and os.path.isfile(os.path.join(p, "TROPUSR.DAT"))):
                continue
            try:
                title = TrophySet.load(p).title
            except Exception:
                title = "?"
            it = QTreeWidgetItem([title, n, "✓ déjà sur la PS3" if n in self.remote_sets else ("⚠ absent : lance le jeu une fois" if getattr(self, "connected", False) else "")])
            it.setData(0, Qt.UserRole, p)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(0, Qt.Checked if (p in self.preselect or n in self.preselect) else Qt.Unchecked)
            self.local.addTopLevelItem(it)

    def _connect(self):
        self._say("Connexion…")
        try:
            with self._ftp() as f:
                names = f.profile_names()
                try:
                    self.ps3_acc = f.account_ids()
                except Exception:
                    self.ps3_acc = None  # xRegistry illisible (PS3 en train de redémarrer…) : on ne conclut rien
        except Exception as e:
            self._set_led(False)
            self._go_offline(f"Connexion impossible : {e}\nVérifie l'IP (ou « Chercher ma PS3 ») et que le FTP est actif.")
            return
        self._set_led(True)
        for p, nm in names.items():  # mémorisé pour le mode hors ligne
            hub_meta_update(p, nom=nm or "", **({"compte": self.ps3_acc[p]} if self.ps3_acc and self.ps3_acc.get(p) else {}))
        self.settings.setValue("ps3_ip", self.ip.text().strip())
        self.settings.setValue("ps3_port", self.port.value())
        self.profile.blockSignals(True)
        self.profile.clear()
        for p, nm in sorted(names.items()):
            if self.ps3_acc is None:
                extra = "  (compte PSN non lu, reconnecte-toi)"
            else:
                acc = self.ps3_acc.get(p)
                extra = f"  (compte {acc})" if acc else "  (aucun compte PSN enregistré sur ce profil)"
            self.profile.addItem((f"{p} — {nm}" if nm else p) + extra, p)
        want = self.settings.value("user", "00000001")
        i = self.profile.findData(want)
        if i >= 0:
            self.profile.setCurrentIndex(i)
        self.profile.blockSignals(False)
        self._load_remote()
        self._check_idps()
        self.games.fill()
        if self.tabs.currentWidget() is self.games and self.remote_sets:
            QTimer.singleShot(50, self.games.offer_pending_then_refresh)
        if self.tabs.currentWidget() is self.explorer:
            self.explorer.go(self.explorer.path)

    def _console_set(self):
        """Télécharge PARAM.SFO + PARAM.PFD d'une liste créée par la console (modèle pour vérifier l'IDPS)."""
        import tempfile
        prof = self.profile_id()
        tmp = tempfile.mkdtemp(prefix="tf_idps_")
        with self._ftp() as f:
            for n in sorted(self.remote_sets):
                base = f"/dev_hdd0/home/{prof}/trophy/{n}"
                try:
                    for fn in ("PARAM.SFO", "PARAM.PFD"):
                        f.download_file(f"{base}/{fn}", os.path.join(tmp, fn))
                    if PFD(tmp).console_signed():
                        return tmp, n
                except Exception:
                    continue
        return None, None

    def _check_idps(self, quiet=True) -> bool | None:
        try:
            folder, name = self._console_set()
        except Exception:
            folder = name = None
        cid = pfdmod.CONSOLE_ID
        if not folder:
            self.idps_ok = None
            msg = ("IDPS : pas encore vérifiable (lance un jeu une fois sur ce profil pour que la console crée "
                   "une liste modèle).")
        elif not cid:
            self.idps_ok = False
            msg = "⚠ IDPS de la console non réglé : la PS3 n'affichera pas les sets envoyés. Clique « ID console (IDPS)… »."
        else:
            self.idps_ok = PFD(folder).matches_console(cid)
            msg = (f"✓ IDPS vérifié sur la liste {name} créée par la console." if self.idps_ok else
                   f"⚠ L'IDPS réglé ne correspond pas à cette console (vérifié sur {name}).")
        self.b_idps.setText(("✓ " if self.idps_ok else "⚠ ") + "ID console (IDPS)…" if self.idps_ok is not None
                            else "ID console (IDPS)…")
        self._say(self.status.text() + "\n" + msg)
        if not quiet:
            QMessageBox.information(self, APP_NAME, msg)
        return self.idps_ok

    def _set_idps(self):
        from PySide6.QtWidgets import QInputDialog
        txt, ok = QInputDialog.getText(self, APP_NAME, "IDPS de la console (32 caractères hexadécimaux).\n"
                                       "Sur la PS3 : outils du CFW Evilnat → Basic Tools → Show IDPS.",
                                       text=self.settings.value("idps", ""))
        if not ok:
            return
        try:
            cid = pfdmod.parse_idps(txt)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        old = pfdmod.CONSOLE_ID
        pfdmod.CONSOLE_ID = cid
        res = self._check_idps(quiet=True) if self.connected else None
        if res is False:
            pfdmod.CONSOLE_ID = old
            QMessageBox.warning(self, APP_NAME, "Cet IDPS ne correspond pas à ta console (vérifié sur une liste "
                                "créée par elle). Vérifie les 32 caractères. Il n'a pas été enregistré.")
            return
        self.settings.setValue("idps", cid.hex())
        QMessageBox.information(self, APP_NAME, "IDPS enregistré" + (" et vérifié ✓." if res else
                                " (pas encore vérifiable : lance un jeu une fois sur ce profil)."))

    def _go_offline(self, why: str = ""):
        """Pas de PS3 : on travaille sur les copies de « Ma PS3 ». Tout ce qui est préparé sera proposé à
        l'envoi à la prochaine connexion."""
        profs = sorted(n[7:] for n in os.listdir(HUB_ROOT) if n.startswith("Profil ")
                       and os.path.isdir(os.path.join(HUB_ROOT, n))) if os.path.isdir(HUB_ROOT) else []
        self.profile.blockSignals(True)
        self.profile.clear()
        for p in profs:
            m = hub_meta(p)
            label = f"{p} — {m['nom']}" if m.get("nom") else p
            label += f"  (compte {m['compte']})" if m.get("compte") else ""
            self.profile.addItem(label + "  · hors ligne", p)
        i = self.profile.findData(self.settings.value("user", "00000001"))
        if i >= 0:
            self.profile.setCurrentIndex(i)
        self.profile.blockSignals(False)
        self._load_remote()
        if self.profile_id():
            self.games.info.setText(f"⚡ Hors ligne · profil {self.profile_id()} : copies de ta dernière connexion "
                                    f"({hub_dirs(self.profile_id())['base']}). Modifie, ajoute, re-signe : "
                                    "l'envoi te sera proposé dès que la PS3 sera connectée.")
        if profs:
            self._say((why + "\n" if why else "") + "Mode hors ligne : prépare et re-signe tes jeux dans « Mes jeux ». "
                      "Ils te seront proposés à l'envoi dès que la PS3 sera connectée.")
        else:
            self._say(why or "PS3 non connectée.")

    def known_account(self) -> str:
        """Compte PSN du profil choisi : lu sur la PS3, sinon celui mémorisé à la dernière connexion."""
        prof = self.profile_id()
        if getattr(self, "ps3_acc", None) and self.ps3_acc.get(prof):
            return self.ps3_acc[prof]
        return hub_meta(prof).get("compte") or self.settings.value("account", "") or ""

    def profile_id(self) -> str:
        return self.profile.currentData() or self.profile.currentText().split(" ")[0]

    def _set_led(self, on: bool):
        self.connected = on
        self.led.setStyleSheet(f"color:{'#2e9d5b' if on else '#c0304a'}; font-size:16px")
        self.led.setToolTip("Connecté" if on else "Non connecté")

    def _find(self):
        from .ps3ftp import find_ps3
        self._say("Recherche de la PS3 sur le réseau (quelques secondes)…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QApplication.processEvents()
        try:
            found = find_ps3(self.port.value())
        finally:
            QApplication.restoreOverrideCursor()
        if not found:
            self._say("Aucune PS3 trouvée. Vérifie qu'elle est allumée, sur le même réseau que l'ordinateur, "
                      "et que webMAN (ou le FTP de multiMAN) est lancé.")
            return
        ip, banner = found[0]
        self.ip.setText(ip)
        self._say(f"Trouvé : {ip} ({banner[:60]})" + (f" — {len(found) - 1} autre(s) serveur(s) FTP sur le réseau"
                                                      if len(found) > 1 else ""))
        self._connect()

    def _backup_profile(self):
        prof = self.profile_id()
        if not prof:
            QMessageBox.information(self, APP_NAME, "Connecte-toi d'abord à la PS3.")
            return
        stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
        dest = os.path.join(tfp.BACKUPS, f"profil_{prof}_{stamp}")
        pd = QProgressDialog("Sauvegarde du profil…", None, 0, 0, self)
        pd.setMinimumDuration(0)
        pd.show()
        n = {"o": 0}

        def cb(k, name):
            n["o"] += k
            pd.setLabelText(f"Sauvegarde du profil {prof}…\n{posixpath.basename(name)} — {_human(n['o'])}")
            QApplication.processEvents()
        try:
            with self._ftp() as f:
                done = f.backup_profile(prof, dest, cb)
        except Exception as e:
            pd.close()
            QMessageBox.critical(self, APP_NAME, f"Erreur pendant la sauvegarde : {e}")
            return
        pd.close()
        if f.errors:
            done.append("\n⚠ incomplet : " + " ; ".join(f.errors))
        QMessageBox.information(self, APP_NAME, f"Profil {prof} sauvegardé ({_human(n['o'])}) :\n" + ", ".join(done)
                                + f"\n\nDans : {dest}")
        QDesktopServices.openUrl(QUrl.fromLocalFile(dest))

    def _load_remote(self):
        prof = self.profile_id()
        if not prof:
            return
        if not self.connected:  # hors ligne : dernière liste connue de la PS3
            m = hub_meta(prof)
            self.remote_sets = set(m.get("sur_ps3") or m.get("sync", {}).keys())
            self.remote.clear()
            self._fill_local()
            self.games.fill()
            return
        try:
            with self._ftp() as f:
                sets = f.trophy_sets(prof)
        except Exception as e:
            self._say(f"Erreur : {e}")
            return
        self.remote_sets = set(sets)
        hub_meta_update(prof, sur_ps3=sorted(sets))
        self.remote.clear()
        cache = {}
        try:
            cache = json.load(open(INDEX, encoding="utf-8")).get("sets", {})
        except Exception:
            pass
        for n in sets:
            it = QTreeWidgetItem([n, (cache.get(n) or {}).get("title", "")])
            self.remote.addTopLevelItem(it)
        self._fill_local()
        self._say(f"Connecté. Profil {prof} : {len(sets)} set(s) de trophées sur la PS3.")

    def _send(self, todo: list[str] | None = None) -> bool:
        prof = self.profile_id()
        if todo is None:
            items = [self.local.topLevelItem(i) for i in range(self.local.topLevelItemCount())]
            todo = [it.data(0, Qt.UserRole) for it in items if it.checkState(0) == Qt.Checked]
        if not prof or not todo:
            QMessageBox.information(self, APP_NAME, "Connecte-toi et coche au moins un jeu.")
            return False
        bad = []
        for p in todo:
            if not all(PFD(p).verify().values()):
                bad.append(os.path.basename(p))
        if bad and QMessageBox.question(self, APP_NAME, "Signature invalide pour : " + ", ".join(bad)
                                        + f"\nOuvre-les et enregistre-les ({tfp.MOD}+S) avant l'envoi. Envoyer quand même ?"
                                        ) != QMessageBox.Yes:
            return
        acc = (getattr(self, "ps3_acc", None) or {}).get(prof)
        if not pfdmod.CONSOLE_ID and QMessageBox.question(
                self, APP_NAME, "L'IDPS de la console n'est pas réglé : la PS3 refusera d'afficher ces sets "
                "(signature incomplète). Envoyer quand même ?") != QMessageBox.Yes:
            return
        if pfdmod.CONSOLE_ID:  # re-signe PARAM.SFO pour cette console si besoin
            try:
                for p in todo:
                    if not PFD(p).matches_console(pfdmod.CONSOLE_ID):
                        ts = TrophySet.load(p)
                        ts.adopt(acc or ts.account_id, prof)
                        ts.save(backup=True)
            except Exception as e:
                QMessageBox.critical(self, APP_NAME, f"Re-signature pour la console impossible : {e}")
                return
        if acc:
            wrong = []
            for p in todo:
                try:
                    a, _ = TrophySet.read_sfo_account(os.path.join(p, "PARAM.SFO"))
                except Exception:
                    a = None
                if a != acc:
                    wrong.append((p, a))
            if wrong:
                r = QMessageBox.question(
                    self, APP_NAME,
                    f"Le profil {prof} de la PS3 est lié au compte {acc}, mais ces sets sont à un autre compte "
                    "(la PS3 ne les afficherait pas) :\n- "
                    + "\n- ".join(f"{os.path.basename(p)} ({a or '?'})" for p, a in wrong[:12])
                    + "\n\nLes adapter automatiquement à ce compte avant l'envoi (re-signature, original sauvegardé) ?",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
                if r == QMessageBox.Cancel:
                    return
                if r == QMessageBox.Yes:
                    try:
                        for p, _ in wrong:
                            ts = TrophySet.load(p)
                            ts.adopt(acc, prof)
                            ts.save(backup=True)
                    except Exception as e:
                        QMessageBox.critical(self, APP_NAME, f"Adaptation impossible : {e}")
                        return
                    if self.settings.value("account", "") != acc:
                        self.settings.setValue("account", acc)
                        self.settings.setValue("user", prof)
        stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        backup_root = os.path.join(os.path.dirname(self.local_root.text()), "_sauvegardes_ps3", stamp)
        try:
            with self._ftp() as f:
                for k, p in enumerate(todo):
                    n = os.path.basename(p)
                    if n in self.remote_sets:  # copie de sécurité de ce qui est sur la console
                        self._say(f"[{k + 1}/{len(todo)}] Sauvegarde de {n} depuis la PS3…")
                        f.download_set(prof, n, backup_root)
                    self._say(f"[{k + 1}/{len(todo)}] Envoi de {n}…")
                    f.upload_set(p, prof)
                self._say("Inscription des listes dans l'index de la console (_TROPSYS_)…")
                added = self._register_sets(f, prof, [os.path.basename(p) for p in todo], backup_root)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur pendant l'envoi : {e}")
            return
        self._load_remote()
        msg = (f"{len(todo)} jeu(x) envoyé(s) sur le profil {prof}.\n"
               + (f"Inscrit(s) dans l'index de la console : {', '.join(added)}\n" if added else "")
               + (f"Copies de sécurité (anciens sets, ancien index) :\n{backup_root}\n" if os.path.isdir(backup_root) else ""))
        if added:
            # un jeu jamais lancé sur ce profil n'entre dans le menu des trophées qu'après reconstruction de la base
            if QMessageBox.question(self, APP_NAME, msg + "\nNouveau(x) jeu(x) sur ce profil : il faut reconstruire la base "
                                    "de données de la PS3 pour qu'il(s) apparaisse(nt). Le faire maintenant "
                                    "(redémarrage + reconstruction, quelques minutes) ?") == QMessageBox.Yes:
                self._rebuild_db(confirm=False)
        else:
            QMessageBox.information(self, APP_NAME, msg + "\nRedémarre la PS3 (« Redémarrer la PS3 ») pour voir les trophées.")
        return True

    def _register_sets(self, f, prof: str, names: list[str], backup_root: str) -> list[str]:
        """Inscrit les listes envoyées dans _TROPSYS_/TROPSYS.DAT (sinon la PS3 ne les affiche pas)."""
        import tempfile
        from .tropsys import register
        remote = f"/dev_hdd0/home/{prof}/trophy/_TROPSYS_"
        tmp = tempfile.mkdtemp(prefix="tf_tropsys_")
        for fn in ("TROPSYS.DAT", "PARAM.PFD"):
            f.download_file(f"{remote}/{fn}", os.path.join(tmp, fn))
        orig = os.path.join(backup_root, "_TROPSYS_")
        os.makedirs(orig, exist_ok=True)
        for fn in ("TROPSYS.DAT", "PARAM.PFD"):
            shutil.copy2(os.path.join(tmp, fn), orig)
        added = register(tmp, names)
        if added:
            f.upload_file(os.path.join(tmp, "TROPSYS.DAT"), f"{remote}/TROPSYS.DAT")
            f.upload_file(os.path.join(tmp, "PARAM.PFD"), f"{remote}/PARAM.PFD")
        return added

    def _restart(self):
        if not self.connected:
            QMessageBox.information(self, APP_NAME, "Connecte-toi d'abord à la PS3.")
            return
        if QMessageBox.question(self, APP_NAME, "Redémarrer la PS3 maintenant ? (quitte d'abord tout jeu en cours)"
                                ) != QMessageBox.Yes:
            return
        from .ps3ftp import webman_restart
        if webman_restart(self.ip.text()):
            self._set_led(False)
            QMessageBox.information(self, APP_NAME, "La PS3 redémarre. Ensuite, regarde la collection de trophées.")
        else:
            QMessageBox.information(self, APP_NAME, "webMAN n'a pas répondu : redémarre la PS3 toi-même.")

    def _rebuild_db(self, confirm: bool = True):
        if not self.connected:
            QMessageBox.information(self, APP_NAME, "Connecte-toi d'abord à la PS3.")
            return
        if confirm and QMessageBox.question(
                self, APP_NAME, "La PS3 va redémarrer et reconstruire sa base de données (quelques minutes).\n"
                "Tes jeux, sauvegardes et trophées sont conservés ; l'ordre des icônes et l'historique du XMB "
                "peuvent être réinitialisés.\n\nQuitte d'abord tout jeu en cours. Continuer ?") != QMessageBox.Yes:
            return
        from .ps3ftp import webman_restart
        try:
            with self._ftp() as f:
                f.request_db_rebuild()
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Impossible de préparer la reconstruction : {e}")
            return
        if webman_restart(self.ip.text()):
            self._set_led(False)
            QMessageBox.information(self, APP_NAME, "La PS3 redémarre et va reconstruire sa base de données.\n"
                                    "Ensuite, regarde la collection de trophées.")
        else:
            QMessageBox.information(self, APP_NAME, "Reconstruction programmée. Redémarre la PS3 toi-même "
                                    "(webMAN n'a pas répondu) : elle reconstruira sa base au démarrage.")

    def _fetch(self):
        it = self.remote.currentItem()
        prof = self.profile_id()
        if not it or not prof:
            return
        n = it.text(0)
        dest_parent = DEFAULT_FROM_PS3
        if os.path.exists(os.path.join(dest_parent, n)):
            stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
            os.makedirs(os.path.join(dest_parent, "_anciens"), exist_ok=True)
            shutil.move(os.path.join(dest_parent, n), os.path.join(dest_parent, "_anciens", f"{n}_{stamp}"))
        try:
            with self._ftp() as f:
                self._say(f"Récupération de {n}…")
                path = f.download_set(prof, n, dest_parent)
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur : {e}")
            return
        self.opened = path
        self.parent().open_file(path)
        self.parent().raise_()

class DateDelegate(QStyledItemDelegate):
    """Éditeur de date sur la colonne « Date d'obtention » (comme le ListViewEx original)."""

    def __init__(self, win):
        super().__init__(win.list)
        self.win = win

    def createEditor(self, parent, option, index):
        if index.column() != COL_TIME:
            return None
        e = QDateTimeEdit(parent)
        e.setDisplayFormat(QT_FMT)
        e.setCalendarPopup(True)
        return e

    def setEditorData(self, editor, index):
        t = self.win.ts.get(self.win.list.topLevelItem(index.row()).data(0, Qt.UserRole)).time
        editor.setDateTime(to_qdt(t or dt.datetime.now(PARIS)))

    def setModelData(self, editor, model, index):
        item = self.win.list.topLevelItem(index.row())
        self.win.set_trophy_time(item.data(0, Qt.UserRole), from_qdt(editor.dateTime()))


# ---------------------------------------------------------------- fenêtre
class MainAPP(QMainWindow):
    def __init__(self):
        super().__init__()
        self.ts: TrophySet | None = None
        self.edited = False
        self.settings = QSettings("Obol", "TrophyForge")
        try:
            pfdmod.CONSOLE_ID = pfdmod.parse_idps(self.settings.value("idps", ""))
        except ValueError:
            pfdmod.CONSOLE_ID = None
        now = dt.datetime.now(PARIS)
        self.rand_start = now - dt.timedelta(days=30)
        self.rand_end = now
        self.setWindowTitle(APP_NAME)
        self.resize(1000, 560)
        self.setAcceptDrops(True)
        self._build_menu()
        self._build_body()
        self._set_enabled(False)

    # -- construction ----------------------------------------------------
    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        menu.addAction(a)
        return a

    def _build_menu(self):
        mb = self.menuBar()
        mb.setNativeMenuBar(False)  # menus dans la fenêtre, comme l'original
        m = mb.addMenu("&Fichier")
        self._act(m, "&Ouvrir…", self.open_dialog, "Ctrl+O")
        self._act(m, "&Bibliothèque (Trophées Stock)…", self.open_library, "Ctrl+B")
        self._act(m, "Ma PS3 (jeux, trophées, sauvegardes)…", lambda: self.ftp_dialog(), "Ctrl+P")
        self.a_send = self._act(m, "Envoyer ce jeu sur la PS3", self.ftp_send_current, "Ctrl+Shift+P")
        self.a_save = self._act(m, "&Enregistrer", self.save_file, "Ctrl+S")
        self.a_close = self._act(m, "&Fermer le fichier", self.close_file, "Ctrl+W")
        m.addSeparator()
        self.a_theme = QAction("Thème sombre (XMB)", self, checkable=True)
        self.a_theme.setChecked(self.settings.value("theme", "xmb") == "xmb")
        self.a_theme.toggled.connect(self._toggle_theme)
        m.addAction(self.a_theme)
        m.addSeparator()
        self._act(m, "&Quitter", self.close, "Ctrl+Q")

        self.m_adv = mb.addMenu("&Avancé")
        self._act(self.m_adv, "Platine instantané", self.instant_platinum)
        self._act(self.m_adv, "Effacer les trophées non synchronisés", self.clear_unsync)
        self._act(self.m_adv, "Dates cohérentes…", self.coherent_all)
        self._act(self.m_adv, "Dates cohérentes (trophées sélectionnés)…", self.coherent_selected)
        self._act(self.m_adv, "Infos en ligne (PSTHC / PSNProfiles)…", self.online_info)
        self._act(self.m_adv, "Traduire en français (PSTHC)…", self.translate_fr)
        self.m_adv.addSeparator()
        self._act(self.m_adv, "Définir la date de début aléatoire", self.set_rand_start)
        self._act(self.m_adv, "Définir la date de fin aléatoire", self.set_rand_end)
        self.m_adv.addSeparator()
        self._act(self.m_adv, "Adapter ce set à mon compte…", self.adopt_account)
        self._act(self.m_adv, "Date de création de la liste…", self.set_created)
        self._act(self.m_adv, "Infos du set / vérifier la signature", self.show_info)
        self._act(m, "Vérifier tout mon profil…", self.check_all, "Ctrl+Shift+V")

        self.a_refresh = QAction("&Actualiser", self)
        self.a_refresh.triggered.connect(self.refresh)
        mb.addAction(self.a_refresh)


    def theme(self) -> str:
        return self.settings.value("theme", "xmb")

    def _toggle_theme(self, on: bool):
        self.settings.setValue("theme", "xmb" if on else "classique")
        apply_theme(QApplication.instance(), self.theme())
        self.refresh()
        self._update_header()

    def _build_header(self) -> QWidget:
        hd = QWidget()
        hd.setObjectName("header")
        hd.setAttribute(Qt.WA_StyledBackground, True)
        h = QHBoxLayout(hd)
        h.setContentsMargins(14, 10, 14, 10)
        h.setSpacing(14)
        self.h_icon = QLabel()
        self.h_icon.setFixedSize(176, 97)
        self.h_icon.setAlignment(Qt.AlignCenter)
        h.addWidget(self.h_icon)
        col = QVBoxLayout()
        col.setSpacing(4)
        self.h_title = QLabel("Aucun jeu ouvert")
        self.h_title.setObjectName("title")
        self.h_sub = QLabel(f"Glisse un dossier de trophées ici, ou Fichier → Bibliothèque ({tfp.MOD}+B)")
        self.h_sub.setObjectName("sub")
        col.addWidget(self.h_title)
        col.addWidget(self.h_sub)
        grades = QHBoxLayout()
        grades.setSpacing(16)
        self.h_grades = {}
        for g in "PGSB":
            lab = QLabel()
            lab.setObjectName("gcount")
            lab.setToolTip(GRADE_TXT[g])
            grades.addWidget(lab)
            self.h_grades[g] = lab
        grades.addStretch(1)
        col.addLayout(grades)
        bar = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setFormat("%p %")
        self.progress.setFixedHeight(16)
        bar.addWidget(self.progress, 1)
        self.l_count = QLabel("0/0")
        self.l_count.setToolTip("Nombre de trophées")
        self.l_exp = QLabel("0/0 pts")
        self.l_exp.setToolTip("Points")
        bar.addWidget(self.l_count)
        bar.addSpacing(8)
        bar.addWidget(self.l_exp)
        col.addLayout(bar)
        h.addLayout(col, 1)
        return hd

    def _update_header(self):
        if not hasattr(self, "h_title"):
            return
        if not self.ts:
            self.h_title.setText("Aucun jeu ouvert")
            self.h_sub.setText(f"Glisse un dossier de trophées ici, ou Fichier → Bibliothèque ({tfp.MOD}+B)")
            self.h_icon.setPixmap(QPixmap())
            for g, lab in self.h_grades.items():
                lab.setText("")
            self.progress.setValue(0)
            self.l_count.setText("")
            self.l_exp.setText("")
            return
        tr = self.ts.trophies
        self.h_title.setText(self.ts.title or self.ts.np_id)
        dlc = sum(t.group is not None for t in tr)
        self.h_sub.setText(f"{self.ts.np_id} · {len(tr)} trophées" + (f" dont {dlc} DLC" if dlc else "")
                           + f" · compte {self.ts.account_id or '?'}")
        ic = os.path.join(self.ts.folder, "ICON0.PNG")
        pm = QPixmap(ic) if os.path.exists(ic) else QPixmap()
        self.h_icon.setPixmap(pm.scaled(self.h_icon.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
                              if not pm.isNull() else QPixmap())
        for g, lab in self.h_grades.items():
            tot = sum(t.grade == g for t in tr)
            got = sum(t.grade == g and t.unlocked for t in tr)
            lab.setVisible(tot > 0)
            lab.setText(f'<span style="color:{GRADE_COL[g]}">●</span> {GRADE_TXT[g]} {got}/{tot}')

    def _build_body(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._build_header())
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Nom du trophée", "Description", "Type", "Caché", "Obtenu",
                                   "Synchro", "Date d'obtention", "Origine"])
        for c, wdt in zip(range(8), (200, 300, 70, 60, 70, 75, 160, 90)):
            self.list.setColumnWidth(c, wdt)
        self.list.setRootIsDecorated(False)
        self.list.setIconSize(QPixmap(50, 50).size())
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.list.setItemDelegate(DateDelegate(self))
        self.list.setWordWrap(True)
        self.list.itemDoubleClicked.connect(self._double_click)
        self.list.itemClicked.connect(self._click)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        v.addWidget(self.list)
        link = QLabel('Original : <a href="https://github.com/darkautism/PS3TrophyIsGood">'
                      'github.com/darkautism/PS3TrophyIsGood</a> · version Mac / Windows + dates cohérentes')
        link.setOpenExternalLinks(True)
        link.setObjectName("hint")
        link.setStyleSheet("padding:3px 8px; font-size:11px")
        v.addWidget(link)
        self.setCentralWidget(w)

    def _set_enabled(self, on: bool):
        for a in (self.a_save, self.a_close, self.a_refresh, self.a_send):
            a.setEnabled(on)
        self.m_adv.setEnabled(on)

    # -- glisser-déposer ---------------------------------------------------
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and os.path.isdir(e.mimeData().urls()[0].toLocalFile()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.open_file(e.mimeData().urls()[0].toLocalFile())

    # -- fichiers ------------------------------------------------------------
    def open_dialog(self):
        start = self.settings.value("last_dir", tfp.WORK)
        p = QFileDialog.getExistingDirectory(self, "Dossier de trophées (NPWRxxxxx_00)", start)
        if p:
            self.open_file(p)

    def check_all(self):
        from .library import check_profile
        root = QFileDialog.getExistingDirectory(self, "Dossier contenant tous tes jeux (ex. Pour PS3)",
                                                self.settings.value("out", DEFAULT_OUT))
        if not root:
            return
        folders = [os.path.join(root, n) for n in sorted(os.listdir(root))
                   if n.upper().startswith("NP") and os.path.isfile(os.path.join(root, n, "TROPUSR.DAT"))]
        if not folders:
            QMessageBox.information(self, APP_NAME, "Aucun dossier NPWR… dans ce dossier.")
            return
        rep = check_profile(folders, lambda n: profile_from_dict(load_profile_dict(n)), self.account_floor())
        box = QMessageBox(self)
        box.setWindowTitle("Vérification du profil")
        box.setText(f"{len(folders)} jeu(x) vérifié(s).")
        box.setDetailedText("\n".join(rep))
        box.setInformativeText("\n".join("• " + r for r in rep[:12]) + ("\n…" if len(rep) > 12 else ""))
        box.exec()

    def ftp_dialog(self, preselect=None):
        """Fenêtre « Ma PS3 » : reste ouverte à côté de l'éditeur."""
        w = getattr(self, "_ps3win", None)
        if w is None or not w.isVisible():
            w = self._ps3win = FTPDialog(self, self.settings, preselect)
            w.setModal(False)
            w.accepted.connect(lambda: w.opened and self.open_file(w.opened))
            w.show()
        else:
            if preselect:
                w.preselect = set(preselect)
                w._fill_local()
                if w.connected:
                    w.games.fill()
            w.raise_()
            w.activateWindow()

    def ftp_send_current(self):
        if not self.ts:
            return
        if self.edited:
            if QMessageBox.question(self, APP_NAME, "Enregistrer d'abord les modifications ?") != QMessageBox.Yes:
                return
            self.save_file()
        self.ftp_dialog([self.ts.folder])
        w = self._ps3win
        if w.connected and os.path.abspath(self.ts.folder).startswith(HUB_ROOT):
            w.tabs.setCurrentWidget(w.games)
            if w._send([self.ts.folder]):
                w.games.fill()

    def open_library(self, out_dir: str | None = None):
        dlg = LibraryDialog(self, self.settings)
        if out_dir:
            dlg.out.setText(out_dir)
            dlg.out.setEnabled(False)
        if dlg.exec() != QDialog.Accepted:
            return
        if dlg.batch_done:
            if QMessageBox.question(self, APP_NAME, "Envoyer maintenant ces jeux sur la PS3 (FTP) ?") == QMessageBox.Yes:
                self.ftp_dialog(dlg.batch_done)
            return
        if not dlg.chosen:
            return
        self.open_file(dlg.chosen)
        if not self.ts or self.ts.folder != dlg.chosen:
            return
        if dlg.cb_lock.isChecked():
            for t in self.ts.trophies:
                if not t.synced:
                    t.time = None
            self.edited = True
        if dlg.cb_acc.isChecked():
            try:
                self.ts.adopt(self.settings.value("account", ""), self.settings.value("user", "00000001"))
                self.edited = True
            except TrophyError as e:
                QMessageBox.warning(self, APP_NAME, str(e))
        self.refresh()

    def open_file(self, path: str):
        if self.ts and not self.close_file():
            return
        try:
            self.ts = TrophySet.load(path)
        except FileNotFoundError as e:
            QMessageBox.warning(self, APP_NAME, f"Fichier introuvable : {os.path.basename(e.filename or '')}")
            return
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Impossible d'ouvrir ce dossier :\n{e}")
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        synced = [t.time for t in self.ts.trophies if t.synced and t.time]
        if synced:
            self.rand_start = max(synced)
        self.edited = False
        self._set_enabled(True)
        self.refresh()

    def save_file(self):
        if not self.ts:
            return
        from .generator import check_rules
        probs = self.ts.problems() + check_rules(self.ts, profile_from_dict(load_profile_dict(self.ts.np_id)))
        if probs and QMessageBox.question(
                self, APP_NAME, "Incohérences détectées :\n- " + "\n- ".join(probs) + "\n\nEnregistrer quand même ?"
        ) != QMessageBox.Yes:
            return
        try:
            backup = self.ts.save(backup=True)
            self.ts = TrophySet.load(self.ts.folder)
            ok = all(PFD(self.ts.folder).verify().values())
        except Exception as e:
            QMessageBox.critical(self, APP_NAME, f"Erreur à l'enregistrement :\n{e}")
            return
        self.edited = False
        self.refresh()
        QMessageBox.information(self, APP_NAME, ("Enregistré et re-signé." if ok else
                                                 "Enregistré, mais la vérification de signature a échoué !")
                                + f"\n\nAnciens fichiers sauvegardés dans :\n{backup}")

    def close_file(self) -> bool:
        if self.ts and self.edited:
            r = QMessageBox.question(self, "Fermer", "Le fichier a été modifié. Enregistrer avant de fermer ?",
                                     QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if r == QMessageBox.Cancel:
                return False
            if r == QMessageBox.Yes:
                self.save_file()
        self.ts = None
        self.edited = False
        self.list.clear()
        self._update_header()
        self.setWindowTitle(APP_NAME)
        self._set_enabled(False)
        return True

    def closeEvent(self, e):
        if self.ts and not self.close_file():
            e.ignore()

    # -- affichage -----------------------------------------------------------
    def refresh(self):
        if not self.ts:
            return
        sel = {i.data(0, Qt.UserRole) for i in self.list.selectedItems()}
        self.list.clear()
        prof = load_profile_dict(self.ts.np_id)
        online = set(prof.get("online", []))
        unob = {int(k): v for k, v in prof.get("non_obtenables", {}).items()}
        for t in self.ts.trophies:
            mark = ("⛔ " if t.id in unob else "") + ("🌐 " if t.id in online else "")
            it = QTreeWidgetItem([
                mark + (t.name or f"Trophée {t.id:03d}"), t.detail, GRADE_TXT[t.grade],
                "Oui" if t.hidden else "Non", "Oui" if t.unlocked else "Non",
                "Oui" if t.synced else "Non", fmt(t.time),
                "Jeu de base" if t.group is None else f"DLC{int(t.group)}",
            ])
            it.setData(0, Qt.UserRole, t.id)
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            png = os.path.join(self.ts.folder, f"TROP{t.id:03d}.PNG")
            it.setIcon(0, QIcon(png) if os.path.exists(png) else QIcon(grade_icon(t.grade)))
            bg, fg = row_colors(self.theme(), "sync" if t.synced else ("got" if t.unlocked else "locked"))
            for c in range(8):
                it.setBackground(c, QBrush(bg))
                it.setForeground(c, QBrush(fg))
            if self.theme() == "xmb":
                it.setForeground(COL_TYPE, QBrush(QColor(GRADE_COL[t.grade])))
            it.setToolTip(COL_TIME, "Clique pour modifier la date")
            if t.group is not None:
                it.setToolTip(COL_FROM, getattr(self.ts, "groups", {}).get(t.group, ""))
            if t.id in unob:
                it.setForeground(COL_NAME, QBrush(QColor("#ff6b7d" if self.theme() == "xmb" else "#b00020")))
                day = prof.get("fermetures", {}).get(str(t.id)) or prof.get("fermeture_serveurs")
                it.setToolTip(COL_NAME, "Plus réalisable aujourd'hui : " + (unob[t.id] or "serveurs fermés")
                              + (f"\nPossible avant le {dt.date.fromisoformat(day):%d/%m/%Y}" if day else
                                 "\nClic droit → date de fermeture pour l'autoriser avant cette date"))
            elif t.id in online:
                it.setToolTip(COL_NAME, "Trophée online (dépend des serveurs du jeu)")
            self.list.addTopLevelItem(it)
            if t.id in sel:
                it.setSelected(True)
        self._rates()

    def _rates(self):
        tr = self.ts.trophies
        total = sum(GRADE_POINTS[t.grade] for t in tr)
        got = sum(GRADE_POINTS[t.grade] for t in tr if t.unlocked)
        n = sum(t.unlocked for t in tr)
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(got)
        self.l_count.setText(f"{n}/{len(tr)} trophées")
        self.l_exp.setText(f"{got}/{total} pts")
        self._update_header()
        star = " *" if self.edited else ""
        self.setWindowTitle(f"{APP_NAME}-[{self.ts.title or self.ts.np_id}]{star}")

    # -- règles (identiques à l'original) ------------------------------------
    def _base_missing(self) -> int:
        return sum(1 for i in self.ts.base_ids() if not self.ts.get(i).unlocked)

    def _can_unlock(self, tid: int) -> bool:
        t = self.ts.get(tid)
        if t.grade == "P" and self._base_missing() > 0:
            QMessageBox.warning(self, APP_NAME, "Impossible de débloquer le platine avant les autres trophées.")
            return False
        return True

    def _check_date(self, when: dt.datetime) -> bool:
        synced = [t.time for t in self.ts.trophies if t.synced and t.time]
        if synced and when < max(synced):
            QMessageBox.warning(self, APP_NAME, "Le dernier trophée synchronisé avec le PSN date du "
                                f"{fmt(max(synced))}. Choisis une date postérieure.")
            return False
        return True

    def set_trophy_time(self, tid: int, when: dt.datetime):
        t = self.ts.get(tid)
        if t.synced:
            QMessageBox.warning(self, APP_NAME, "Un trophée synchronisé ne peut pas être modifié.")
            return
        if not t.unlocked and not self._can_unlock(tid):
            return
        if not self._check_date(when):
            return
        self.ts.set_time(tid, when)
        self.edited = True
        self.refresh()

    def _context_menu(self, pos):
        item = self.list.itemAt(pos)
        if not item or not self.ts:
            return
        tid = item.data(0, Qt.UserRole)
        prof = load_profile_dict(self.ts.np_id)
        menu = QMenu(self)
        a1 = menu.addAction("Date de fermeture des serveurs pour ce trophée…")
        a2 = menu.addAction("Date de fermeture pour tous les trophées online…")
        a3 = menu.addAction("Marquer ce trophée comme online / non online")
        a4 = menu.addAction("Effacer la date de fermeture de ce trophée")
        act = menu.exec(self.list.viewport().mapToGlobal(pos))
        if act is None:
            return
        cl = dict(prof.get("fermetures", {}))
        if act in (a1, a2):
            cur = cl.get(str(tid)) or prof.get("fermeture_serveurs") or "2015-01-01"
            dlg = QDialog(self)
            dlg.setWindowTitle("Fermeture des serveurs")
            f = QFormLayout(dlg)
            f.addRow(QLabel("Après cette date, le trophée ne peut plus tomber. Avant, il reste possible\n"
                            "(et le platine aussi, s'il ne manque rien d'autre)."))
            de = QDateEdit(dt.date.fromisoformat(cur))
            de.setDisplayFormat("dd/MM/yyyy")
            de.setCalendarPopup(True)
            f.addRow("Date de fermeture :", de)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.accepted.connect(dlg.accept)
            bb.rejected.connect(dlg.reject)
            f.addRow(bb)
            if dlg.exec() != QDialog.Accepted:
                return
            day = de.date().toPython().isoformat()
            targets = [tid] if act == a1 else [int(x) for x in prof.get("online", [])] or [tid]
            for t in targets:
                cl[str(t)] = day
            un = dict(prof.get("non_obtenables", {}))
            for t in targets:
                un.setdefault(str(t), "serveurs fermés")
            prof["non_obtenables"] = un
        elif act == a3:
            on = set(prof.get("online", []))
            on.symmetric_difference_update({tid})
            prof["online"] = sorted(on)
        elif act == a4:
            cl.pop(str(tid), None)
        prof["fermetures"] = cl
        save_profile_dict(self.ts.np_id, prof)
        self.refresh()

    def _click(self, item, col):
        if col == COL_TIME and self.ts and not self.ts.get(item.data(0, Qt.UserRole)).synced:
            self.list.editItem(item, COL_TIME)

    def _double_click(self, item, col):
        if col == COL_TIME:
            return
        tid = item.data(0, Qt.UserRole)
        t = self.ts.get(tid)
        if t.synced:
            QMessageBox.warning(self, APP_NAME, "Un trophée synchronisé ne peut pas être modifié.")
        elif t.unlocked:
            plat = self.ts.platinum()
            if t.id in self.ts.base_ids() and plat and plat.unlocked:
                QMessageBox.warning(self, APP_NAME, "Impossible de verrouiller ce trophée tant que le platine est débloqué.")
                return
            if QMessageBox.question(self, "Supprimer", "Verrouiller ce trophée ?") == QMessageBox.Yes:
                self.ts.set_time(tid, None)
                self.edited = True
                self.refresh()
        elif self._can_unlock(tid):
            init = None
            if t.grade == "P":
                last = max(self.ts.get(i).time for i in self.ts.base_ids())
                init = last + dt.timedelta(seconds=random.uniform(2, 9))
            dlg = DateTimePickForm(self, self.rand_start, self.rand_end, init)
            if dlg.exec() == QDialog.Accepted:
                self.set_trophy_time(tid, dlg.value())

    # -- menu Avancé -----------------------------------------------------------
    def account_floor(self) -> dt.date | None:
        c = self.settings.value("account_created", "")
        try:
            return dt.date.fromisoformat(c) if c else None
        except ValueError:
            return None

    def _run_generator(self, ids: list[int] | None, start: dt.date, hours=None, per_week=3.5, prof=None):
        floor = self.account_floor()
        if floor and start < floor:
            QMessageBox.information(self, APP_NAME, f"Ton compte a été créé le {floor:%d/%m/%Y} : "
                                    "la partie commencera à cette date au plus tôt.")
            start = floor
        try:
            dates = generate(self.ts, Settings(start=start, hours=hours, sessions_per_week=per_week,
                                               not_after=self.rand_end.astimezone(dt.timezone.utc)
                                               if self.rand_end < dt.datetime.now(PARIS) else None),
                             prof or profile_from_dict(load_profile_dict(self.ts.np_id)), ids)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return False
        apply(self.ts, dates)
        self.edited = True
        self.refresh()
        from .generator import generate as _g
        dropped = getattr(_g, "dropped", [])
        if dropped:
            QMessageBox.information(self, APP_NAME, "Laissés verrouillés (serveurs déjà fermés à ces dates) :\n- "
                                    + "\n- ".join(self.ts.get(i).name for i in dropped))
        return True

    def instant_platinum(self):
        missing = [t.id for t in self.ts.trophies if not t.unlocked and not t.synced]
        if not missing:
            return
        got = [t.time for t in self.ts.trophies if t.unlocked]
        start = self.rand_start
        if got:
            start = max(start, max(got) + dt.timedelta(days=1))
        self._run_generator(missing, start.astimezone(PARIS).date())

    def clear_unsync(self):
        for t in self.ts.trophies:
            if not t.synced:
                t.time = None
        self.edited = True
        self.refresh()

    def _coherent(self, ids):
        dlg = CoherentDialog(self, self.ts, self.rand_start, ids is not None)
        if dlg.exec() != QDialog.Accepted:
            return
        d = dlg.profile_dict()
        self._run_generator(ids, dlg.d_start.date().toPython(), dlg.hours.value() or None,
                            dlg.per_week.value(), profile_from_dict(d))

    def coherent_all(self):
        self._coherent(None)

    def coherent_selected(self):
        ids = [i.data(0, Qt.UserRole) for i in self.list.selectedItems()]
        if not ids:
            QMessageBox.information(self, APP_NAME, f"Sélectionne d'abord des trophées ({tfp.MOD}+clic).")
            return
        self._coherent(ids)

    def translate_fr(self):
        self.online_info(site="psthc")

    def _apply_translation(self, texts: dict):
        rows = [(t, texts[t.id]) for t in self.ts.trophies if t.id in texts
                and (texts[t.id][0].strip(), texts[t.id][1].strip()) != (t.name, t.detail)]
        if not rows:
            QMessageBox.information(self, APP_NAME, "Le set est déjà dans ces textes : rien à changer.")
            return
        d = QDialog(self)
        d.setWindowTitle("Traduire en français — aperçu")
        d.resize(1000, 600)
        v = QVBoxLayout(d)
        v.addWidget(QLabel(f"{len(rows)} trophée(s) vont changer de nom et de description "
                           f"(sur {len(self.ts.trophies)}). Vérifie que chaque ligne correspond bien :"))
        tree = QTreeWidget()
        tree.setHeaderLabels(["ID", "Actuel", "Français (PSTHC)"])
        tree.setRootIsDecorated(False)
        tree.setWordWrap(True)
        for t, (n, de) in rows:
            it = QTreeWidgetItem([f"{t.id:03d}", f"{t.name}\n{t.detail}", f"{n}\n{de}"])
            tree.addTopLevelItem(it)
        tree.setColumnWidth(0, 50)
        tree.setColumnWidth(1, 450)
        v.addWidget(tree, 1)
        miss = [t for t in self.ts.trophies if t.id not in texts]
        if miss:
            lab = QLabel("Pas trouvés sur PSTHC (gardent leur texte) : " + ", ".join(t.name for t in miss[:8])
                         + ("…" if len(miss) > 8 else ""))
            lab.setWordWrap(True)
            v.addWidget(lab)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("Traduire")
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        v.addWidget(bb)
        if d.exec() != QDialog.Accepted:
            return
        n = self.ts.set_texts(texts)
        self.edited = True
        self.refresh()
        QMessageBox.information(self, APP_NAME, f"{n} trophée(s) traduits. Enregistre ({tfp.MOD}+S) : TROPCONF.SFM sera "
                                "réécrit et le set re-signé. L'original est gardé dans _sauvegardes_trophees.")

    def online_info(self, site: str | None = None):
        from .online import OnlineDialog
        dlg = OnlineDialog(self, self.ts)
        if site:
            i = dlg.site.findData(site)
            if i >= 0:
                dlg.site.setCurrentIndex(i)
        if dlg.exec() != QDialog.Accepted:
            return
        if dlg.mode == "translate":
            self._apply_translation(dlg.result_texts)
            return
        if dlg.mode == "timeline":
            try:
                dates = copy_timeline(self.ts, dlg.result_timeline, dlg.shift.value(), dlg.jit.value(),
                                      prof=profile_from_dict(load_profile_dict(self.ts.np_id)))
            except ValueError as e:
                QMessageBox.warning(self, APP_NAME, str(e))
                return
            floor = self.account_floor()
            if floor and min(dates.values()).astimezone(PARIS).date() < floor:
                need = (floor - min(dates.values()).astimezone(PARIS).date()).days + 1
                QMessageBox.warning(self, APP_NAME, f"Avec ce décalage, des trophées tomberaient avant la création "
                                    f"de ton compte ({floor:%d/%m/%Y}). Décale d'au moins {need} jour(s) de plus.")
                return
            for t in self.ts.trophies:  # on repart de zéro pour ne pas mélanger deux progressions
                if not t.synced and t.id not in dates:
                    t.time = None
            apply(self.ts, dates)
            self.edited = True
            self.refresh()
            filled = getattr(copy_timeline, "filled", [])
            dropped = getattr(copy_timeline, "dropped", [])
            missing = [t for t in self.ts.trophies if not t.unlocked]
            msg = (f"{len(dates)} trophées datés d'après la progression du joueur "
                   f"(décalage {dlg.shift.value()} j, ±{dlg.jit.value()} min).")
            if filled:
                msg += ("\n\nIntrouvables sur la page, datés automatiquement pendant ses sessions "
                        "(pour que le platine tombe) :\n- " + "\n- ".join(self.ts.get(i).name for i in filled))
            if dropped:
                msg += ("\n\nNon débloqués car les serveurs étaient déjà fermés à ces dates :\n- "
                        + "\n- ".join(self.ts.get(i).name for i in dropped))
            if missing:
                msg += ("\n\nRestent verrouillés (le joueur ne les a pas, DLC) :\n- "
                        + "\n- ".join(t.name for t in missing[:12]) + ("\n…" if len(missing) > 12 else "")
                        + "\nUtilise « Dates cohérentes (trophées sélectionnés) » pour les ajouter.")
            QMessageBox.information(self, APP_NAME, msg + f"\n\nVérifie la liste puis enregistre ({tfp.MOD}+S).")
            return
        d = load_profile_dict(self.ts.np_id)
        d.setdefault("rarete", {}).update({str(k): v for k, v in dlg.result_rarity.items()})
        if dlg.result_release and not d.get("sortie"):
            d["sortie"] = dlg.result_release
        merge_flags(d, dlg.result_flags)
        d["jeu"] = self.ts.title
        save_profile_dict(self.ts.np_id, d)
        QMessageBox.information(self, APP_NAME, f"Profil mis à jour : rareté de {len(dlg.result_rarity)} trophée(s)"
                                + (f", sortie le {d['sortie']}" if d.get("sortie") else "")
                                + f", {len(d.get('online', []))} online, {len(d.get('non_obtenables', {}))} impossible(s)."
                                + ("\n\nPense à renseigner la date de fermeture des serveurs (Dates cohérentes…)"
                                   if d.get("non_obtenables") and not d.get("fermeture_serveurs") else ""))
        self.refresh()

    def set_rand_start(self):
        dlg = DateTimePickForm(self, self.rand_start, self.rand_end, self.rand_start,
                               "Date de début aléatoire", "Début de la période aléatoire")
        if dlg.exec() == QDialog.Accepted:
            self.rand_start = dlg.value()

    def set_rand_end(self):
        dlg = DateTimePickForm(self, self.rand_start, self.rand_end, self.rand_end,
                               "Date de fin aléatoire", "Fin de la période aléatoire")
        if dlg.exec() == QDialog.Accepted:
            self.rand_end = dlg.value()

    def adopt_account(self):
        dlg = AccountDialog(self, self.settings.value("account", ""), self.settings.value("user", "00000001"),
                            self.ts.account_id, self.settings.value("account_created", ""))
        if dlg.exec() != QDialog.Accepted:
            return
        c = dlg.created.text().strip()
        try:
            if c:
                dt.date.fromisoformat(c)
        except ValueError:
            QMessageBox.warning(self, APP_NAME, "Date de création invalide (format AAAA-MM-JJ).")
            return
        self.settings.setValue("account_created", c)
        if dlg.idps.text().strip():
            try:
                pfdmod.CONSOLE_ID = pfdmod.parse_idps(dlg.idps.text())
            except ValueError as e:
                QMessageBox.warning(self, APP_NAME, str(e))
                return
            self.settings.setValue("idps", pfdmod.CONSOLE_ID.hex())
        try:
            self.ts.adopt(dlg.acc.text(), dlg.user.text().strip())
        except TrophyError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.settings.setValue("account", dlg.acc.text().strip().lower())
        self.settings.setValue("user", dlg.user.text().strip())
        self.edited = True
        self._rates()
        QMessageBox.information(self, APP_NAME, "Compte remplacé. Il sera écrit (et PARAM.SFO re-signé) "
                                               "à l'enregistrement.")

    def set_created(self):
        dlg = DateTimePickForm(self, self.rand_start, self.rand_end, self.ts.created,
                               "Création de la liste", "Date de première ouverture du jeu")
        if dlg.exec() == QDialog.Accepted:
            self.ts.created = dlg.value()
            self.edited = True
            self._rates()

    def show_info(self):
        sig = PFD(self.ts.folder).verify()
        ok = all(sig.values())
        probs = self.ts.problems()
        QMessageBox.information(self, "Infos du set", (
            f"Jeu : {self.ts.title}\nID : {self.ts.np_id}\nCompte : {self.ts.account_id}\n"
            f"Liste créée le : {fmt(self.ts.created) or '—'}\nDossier : {self.ts.folder}\n\n"
            f"Signature du fichier sur le disque : {'valide' if ok else 'INVALIDE'}\n"
            + ("Incohérences :\n- " + "\n- ".join(probs) if probs else "Aucune incohérence.")
            + ("\n\n(modifications non enregistrées)" if self.edited else "")))


def main():
    import faulthandler
    log = os.environ.get("TROPHYFORGE_LOG")
    if log:
        faulthandler.enable(open(log, "a", encoding="utf-8"))
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    tr = QTranslator(app)  # boutons standard en français (Oui, Non, Annuler, Afficher les détails…)
    if tr.load(QLocale(QLocale.French), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    apply_theme(app, QSettings("Obol", "TrophyForge").value("theme", "xmb"))
    icon = os.path.join(HERE, "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    w = MainAPP()
    w.show()
    if len(sys.argv) > 1 and os.path.isdir(sys.argv[1]):
        w.open_file(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
