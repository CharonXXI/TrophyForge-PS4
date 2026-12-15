"""Trophy Forge PS4 — application à part : édite un export Apollo (TRPTITLE.DAT / TRPTRANS.DAT)
avec la même logique que Trophy Forge PS3 (dates cohérentes, rareté et vérifs PSTHC / PSNProfiles,
copie de la progression d'un joueur), puis prépare le dossier à réimporter avec Apollo."""
from __future__ import annotations

import datetime as dt
import os
import random
import sys

from PySide6.QtCore import QSettings, QSize, Qt
from PySide6.QtGui import QAction, QBrush, QColor, QIcon, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QMainWindow,
    QMessageBox, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ps3trophy.generator import PARIS, Settings, apply, copy_timeline, generate
from ps3trophy.gui import (CoherentDialog, DateTimePickForm, load_profile_dict, profile_from_dict)
from ps3trophy.theme import GRADE_COL, apply_theme, row_colors
from ps3trophy import paths as tfp

from .db import check_counts
from .export import ExportError, export
from .view import PS4View

APP_NAME = "Trophy Forge PS4"
GRADE_FR = {"P": "Platine", "G": "Or", "S": "Argent", "B": "Bronze"}
HERE = os.path.dirname(os.path.abspath(__file__))


def fmt(d: dt.datetime | None) -> str:
    return d.astimezone(PARIS).strftime("%d/%m/%Y %H:%M:%S") if d else ""


def find_set(folder: str) -> str | None:
    """Accepte le dossier du set, ou un dossier parent qui en contient un seul."""
    if os.path.isfile(os.path.join(folder, "TRPTITLE.DAT")):
        return folder
    subs = [os.path.join(folder, d) for d in sorted(os.listdir(folder))
            if os.path.isfile(os.path.join(folder, d, "TRPTITLE.DAT"))]
    return subs[0] if len(subs) == 1 else None


class MainPS4(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("TrophyForge", "TrophyForgePS4")
        self.ts: PS4View | None = None
        now = dt.datetime.now(PARIS)
        self.rand_start = now - dt.timedelta(days=30)
        self.rand_end = now
        self.setWindowTitle(APP_NAME)
        self.resize(1060, 640)
        self._build_menu()
        self._build_body()
        self._enable(False)

    # ------------------------------------------------------------ construction
    def _act(self, menu, text, slot, shortcut=None):
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        menu.addAction(a)
        return a

    def _build_menu(self):
        mb = self.menuBar()
        mb.setNativeMenuBar(False)
        m = mb.addMenu("&Fichier")
        self._act(m, "&Ouvrir un export Apollo…", lambda: self.open_set(), "Ctrl+O")
        self._act(m, "Base trophy_local.db…", lambda: self.open_db(), "Ctrl+D")
        self._act(m, "Images du jeu (dossier conf)…", lambda: self.open_images(), "Ctrl+J")
        self.a_gen = self._act(m, "&Générer le dossier à importer…", lambda: self.generate_out(), "Ctrl+S")

        m.addSeparator()
        self.a_theme = QAction("Thème sombre", self, checkable=True)
        self.a_theme.setChecked(self.theme() == "xmb")
        self.a_theme.toggled.connect(self._toggle_theme)
        m.addAction(self.a_theme)
        m.addSeparator()
        self._act(m, "&Quitter", self.close, "Ctrl+Q")

        self.m_dates = mb.addMenu("&Dates")
        self._act(self.m_dates, "Débloquer avec une date…", self.date_selected, "Ctrl+E")
        self._act(self.m_dates, "Dates aléatoires (sélectionnés)", self.random_selected, "Ctrl+R")
        self._act(self.m_dates, "Verrouiller (sélectionnés)", self.lock_selected, "Ctrl+L")
        self.m_dates.addSeparator()
        self._act(self.m_dates, "Dates cohérentes…", lambda: self._coherent(None))
        self._act(self.m_dates, "Dates cohérentes (trophées sélectionnés)…", self.coherent_selected)
        self._act(self.m_dates, "Platine instantané", self.instant_platinum)
        self._act(self.m_dates, "Effacer les dates ajoutées", self.clear_added)
        self.m_dates.addSeparator()
        self._act(self.m_dates, "Définir la date de début aléatoire…", self.set_rand_start)
        self._act(self.m_dates, "Définir la date de fin aléatoire…", self.set_rand_end)

        self.m_online = mb.addMenu("&En ligne")
        self._act(self.m_online, "Infos en ligne (PSTHC / PSNProfiles)…", lambda: self.online_info(), "Ctrl+I")
        self._act(self.m_online, "Copier la progression d'un joueur (PSNProfiles)…",
                  lambda: self.online_info("psnprofiles"))
        self._act(self.m_online, "Traduire en français (PSTHC)…", lambda: self.online_info("psthc"))

        md = mb.addMenu("Dia&gnostic")
        self._act(md, "Analyser une base (lecture seule)…", self.diag_one)
        self._act(md, "Comparer deux bases (avant → après)…", self.diag_two)

        self.m_adv = mb.addMenu("&Avancé")
        self.a_withdb = QAction("Expérimental : inclure la base trophy_local.db modifiée", self, checkable=True)
        self.a_withdb.setChecked(self.settings.value("with_db_exp", "0") == "1")  # décochée par défaut
        self.a_withdb.toggled.connect(self._toggle_withdb)
        self.m_adv.addAction(self.a_withdb)
        self.m_adv.addSeparator()
        self._act(self.m_adv, "Vérifier la base (compteurs)…", self.check_db)
        self._act(self.m_adv, "Infos du set…", self.show_info)
        self._act(self.m_adv, "Passer le set sur un autre compte…", self.change_account)

    def _build_body(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.cover = QLabel()
        self.cover.setFixedSize(160, 88)
        self.cover.setScaledContents(True)
        self.cover.setVisible(False)
        top.addWidget(self.cover)
        self.head = QLabel("Ouvre le dossier exporté par Apollo (Fichier → Ouvrir, ou glisse-le ici).")
        self.head.setTextFormat(Qt.RichText)
        top.addWidget(self.head, 1)
        v.addLayout(top)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["#", "Type", "Trophée", "Description", "Date"])
        self.list.setRootIsDecorated(False)
        self.list.setIconSize(QSize(40, 40))
        self.list.setSelectionMode(QTreeWidget.ExtendedSelection)
        self.list.setAlternatingRowColors(False)
        h = self.list.header()
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        for c, wd in ((0, 80), (1, 70), (2, 240), (4, 160)):
            self.list.setColumnWidth(c, wd)
        self.list.itemDoubleClicked.connect(lambda it, _c: self.date_selected([it]))
        v.addWidget(self.list, 1)
        self.foot = QLabel("⚠ Ne synchronise jamais un set modifié avec le PSN : le compte peut être banni.")
        self.foot.setStyleSheet("color:#e0a040")
        v.addWidget(self.foot)
        self.setCentralWidget(w)
        self.setAcceptDrops(True)

    def theme(self) -> str:
        return self.settings.value("theme", "xmb")

    def _toggle_theme(self, on):
        self.settings.setValue("theme", "xmb" if on else "classique")
        apply_theme(QApplication.instance(), self.theme())
        self.refresh()

    def _enable(self, on: bool):
        for m in (self.m_dates, self.m_online, self.m_adv):
            m.setEnabled(on)
        self.a_gen.setEnabled(on)

    # ------------------------------------------------------------ chargement
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            p = u.toLocalFile()
            if p.endswith(".db"):
                self.open_db(p)
            elif os.path.isdir(p):
                self.open_set(p)

    def open_set(self, folder: str | None = None):
        folder = folder or QFileDialog.getExistingDirectory(self, "Dossier exporté par Apollo",
                                                            self.settings.value("last_dir", ""))
        if not folder:
            return
        path = find_set(folder)
        if not path and any(f.upper() == "TROPHY.TRP" for f in os.listdir(folder)):
            QMessageBox.information(self, APP_NAME, "Ce dossier contient les images du jeu (TROPHY.TRP), pas "
                                    "l'export Apollo. Ouvre d'abord l'export, puis Fichier → Images du jeu.")
            return
        if not path:
            QMessageBox.warning(self, APP_NAME, "Aucun TRPTITLE.DAT dans ce dossier.\n\nIl faut l'export "
                                "déchiffré d'Apollo (pas trophy.img).")
            return
        try:
            ts = PS4View(path)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Impossible de lire ce set : {e}")
            return
        self.settings.setValue("last_dir", os.path.dirname(path))
        self.ts = ts
        for cand in (os.path.join(path, "trophy_local.db"), os.path.join(os.path.dirname(path), "trophy_local.db"),
                     self.settings.value("last_db", "")):
            if cand and os.path.isfile(cand):
                try:
                    ts.load_db(cand)
                    break
                except Exception:
                    pass
        self._enable(True)
        self.refresh()
        if not ts.db_path:
            QMessageBox.information(self, APP_NAME, "Ajoute la base trophy_local.db du profil (Fichier → Base…) : "
                                    "elle donne les noms des trophées, nécessaires pour PSTHC / PSNProfiles, "
                                    "et c'est elle que la PS4 affiche.")

    def open_db(self, path: str | None = None):
        if not self.ts:
            QMessageBox.information(self, APP_NAME, "Ouvre d'abord l'export Apollo du jeu.")
            return
        path = path or QFileDialog.getOpenFileName(self, "trophy_local.db", "", "Base SQLite (*.db)")[0]
        if not path:
            return
        try:
            self.ts.load_db(path)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        self.settings.setValue("last_db", path)
        self.refresh()

    def open_images(self, folder: str | None = None):
        if not self.ts:
            return
        folder = folder or QFileDialog.getExistingDirectory(self, f"Dossier des images ({self.ts.np_id})")
        if not folder:
            return
        n = self.ts.find_images(folder)
        self.refresh()
        if not n and self.ts.mismatch:
            QMessageBox.warning(self, APP_NAME, "Ce dossier d'images est celui d'un autre jeu "
                                f"(pas {self.ts.np_id}).")
        elif not n:
            QMessageBox.information(self, APP_NAME, "Aucune image dans ce dossier.\n\nSur la PS4, elles sont dans "
                                    f"/user/trophy/conf/{self.ts.np_id}/TROPHY.TRP : récupère ce dossier en FTP.")

    # ------------------------------------------------------------ affichage
    def refresh(self):
        ts = self.ts
        if not ts:
            return
        sel = {i.data(0, Qt.UserRole) for i in self.list.selectedItems()}
        self.list.clear()
        theme = self.theme()
        for t in ts.trophies:
            it = QTreeWidgetItem([str(t.id), GRADE_FR[t.grade], t.name or f"Trophée {t.id}",
                                  ("(caché) " if t.hidden else "") + (f"[DLC {t.group}] " if t.group else "")
                                  + t.detail, fmt(t.time) + ("  ✓ console" if t.synced else "")])
            it.setData(0, Qt.UserRole, t.id)
            ic = ts.icon(t.id)
            if ic:
                it.setIcon(0, QIcon(ic))
            state = "sync" if t.synced else ("got" if t.time else "locked")
            bg, fg = row_colors(theme, state)
            for c in range(5):
                it.setBackground(c, QBrush(bg))
                it.setForeground(c, QBrush(fg))
            it.setForeground(1, QBrush(QColor(GRADE_COL[t.grade])))
            self.list.addTopLevelItem(it)
            if t.id in sel:
                it.setSelected(True)
        cov = ts.images.get("ICON0")
        self.cover.setVisible(bool(cov))
        if cov:
            self.cover.setPixmap(QPixmap(cov))
        got = [t for t in ts.trophies if t.time]
        pts = {"P": 0, "G": 90, "S": 30, "B": 15}
        tot = sum(pts[t.grade] for t in ts.trophies)
        prog = sum(pts[t.grade] for t in got) * 100 // tot if tot else 0
        added = len(ts.plan())
        db = os.path.basename(ts.db_path) if ts.db_path else "<span style='color:#e0a040'>aucune base</span>"
        cnt = {g: sum(t.grade == g for t in got) for g in "PGSB"}
        self.head.setText(f"<b style='font-size:15px'>{ts.title}</b><br>{ts.np_id} · {ts.title_id} · "
                          f"{len(got)}/{len(ts.trophies)} · {prog} % · 🏆 {cnt['P']} · 🥇 {cnt['G']} · "
                          f"🥈 {cnt['S']} · 🥉 {cnt['B']} · <b>{added} ajouté(s)</b> · base : {db}")
        self.setWindowTitle(f"{APP_NAME} — {ts.title}" + (" *" if added or ts.texts_changed else ""))

    def _selected_ids(self, editable=True) -> list[int]:
        ids = [i.data(0, Qt.UserRole) for i in self.list.selectedItems()]
        return [i for i in ids if not (editable and self.ts.get(i).synced)]

    # ------------------------------------------------------------ dates
    def date_selected(self, items=None):
        ids = [i.data(0, Qt.UserRole) for i in items] if items else self._selected_ids()
        ids = [i for i in ids if not self.ts.get(i).synced]
        if not ids:
            return
        cur = self.ts.get(ids[0]).time
        f = DateTimePickForm(self, self.rand_start, self.rand_end, cur)
        if f.exec():
            for i in ids:
                self.ts.set_time(i, f.value())
            self.refresh()

    def _rand(self) -> dt.datetime:
        a, b = self.rand_start.timestamp(), self.rand_end.timestamp()
        if b <= a:
            b = a + 86400
        return dt.datetime.fromtimestamp(random.uniform(a, b), PARIS)

    def random_selected(self):
        for i in self._selected_ids():
            self.ts.set_time(i, self._rand())
        self.refresh()

    def lock_selected(self):
        for i in self._selected_ids():
            self.ts.set_time(i, None)
        self.refresh()

    def clear_added(self):
        for t in self.ts.trophies:
            if not t.synced:
                t.time = None
        self.refresh()

    def _pick(self, title, cur):
        f = DateTimePickForm(self, cur, cur, cur, title=title, label=title)
        return f.value() if f.exec() else None

    def set_rand_start(self):
        d = self._pick("Date de début aléatoire", self.rand_start)
        if d:
            self.rand_start = d

    def set_rand_end(self):
        d = self._pick("Date de fin aléatoire", self.rand_end)
        if d:
            self.rand_end = d

    def _run_generator(self, ids, start: dt.date, hours=None, per_week=3.5, prof=None):
        try:
            dates = generate(self.ts, Settings(start=start, hours=hours, sessions_per_week=per_week,
                                               not_after=self.rand_end.astimezone(dt.timezone.utc)
                                               if self.rand_end < dt.datetime.now(PARIS) else None),
                             prof or profile_from_dict(load_profile_dict(self.ts.np_id)), ids)
        except ValueError as e:
            QMessageBox.warning(self, APP_NAME, str(e))
            return
        apply(self.ts, dates)
        self.refresh()
        dropped = getattr(generate, "dropped", [])
        if dropped:
            QMessageBox.information(self, APP_NAME, "Laissés verrouillés (serveurs déjà fermés à ces dates) :\n- "
                                    + "\n- ".join(self.ts.get(i).name for i in dropped))

    def _coherent(self, ids):
        dlg = CoherentDialog(self, self.ts, self.rand_start, ids is not None)
        if dlg.exec() != QDialog.Accepted:
            return
        self._run_generator(ids, dlg.d_start.date().toPython(), dlg.hours.value() or None,
                            dlg.per_week.value(), profile_from_dict(dlg.profile_dict()))

    def coherent_selected(self):
        ids = self._selected_ids()
        if not ids:
            QMessageBox.information(self, APP_NAME, f"Sélectionne d'abord des trophées ({tfp.MOD}+clic).")
            return
        self._coherent(ids)

    def instant_platinum(self):
        missing = [t.id for t in self.ts.trophies if not t.time]
        if not missing:
            return
        got = [t.time for t in self.ts.trophies if t.time]
        start = max(self.rand_start, max(got) + dt.timedelta(days=1)) if got else self.rand_start
        self._run_generator(missing, start.astimezone(PARIS).date())

    # ------------------------------------------------------------ en ligne
    def online_info(self, site: str | None = None):
        if not any(t.name for t in self.ts.trophies):
            QMessageBox.information(self, APP_NAME, "Il faut d'abord la base trophy_local.db (noms des trophées) "
                                    "pour reconnaître les trophées sur PSTHC / PSNProfiles.")
            return
        from ps3trophy.online import OnlineDialog
        dlg = OnlineDialog(self, self.ts)
        if site:
            i = dlg.site.findData(site)
            if i >= 0:
                dlg.site.setCurrentIndex(i)
        if dlg.exec() != QDialog.Accepted:
            return
        if dlg.mode == "translate":
            n = self.ts.set_texts(dlg.result_texts)
            self.refresh()
            QMessageBox.information(self, APP_NAME, f"{n} trophée(s) traduits. Les textes seront écrits dans "
                                    "trophy_local.db à la génération.")
            return
        if dlg.mode == "timeline":
            try:
                dates = copy_timeline(self.ts, dlg.result_timeline, dlg.shift.value(), dlg.jit.value(),
                                      prof=profile_from_dict(load_profile_dict(self.ts.np_id)))
            except ValueError as e:
                QMessageBox.warning(self, APP_NAME, str(e))
                return
            if not dates:
                QMessageBox.information(self, APP_NAME, "Aucun trophée à dater d'après cette page.")
                return
            for t in self.ts.trophies:  # on repart de zéro pour ne pas mélanger deux progressions
                if not t.synced and t.id not in dates:
                    t.time = None
            apply(self.ts, dates)
            self.refresh()
            filled = getattr(copy_timeline, "filled", [])
            missing = [t for t in self.ts.trophies if not t.time]
            msg = (f"{len(dates)} trophées datés d'après la progression du joueur "
                   f"(décalage {dlg.shift.value()} j, ±{dlg.jit.value()} min).")
            if filled:
                msg += ("\n\nIntrouvables sur la page, placés pendant ses sessions :\n- "
                        + "\n- ".join(self.ts.get(i).name for i in filled))
            if missing:
                msg += ("\n\nRestent verrouillés :\n- " + "\n- ".join(t.name for t in missing[:12])
                        + ("\n…" if len(missing) > 12 else ""))
            QMessageBox.information(self, APP_NAME, msg + "\n\nVérifie la liste puis génère le dossier "
                                    f"({tfp.MOD}+S).")

    # ------------------------------------------------------------ avancé
    def check_db(self):
        if not self.ts.db_path:
            QMessageBox.information(self, APP_NAME, "Aucune base ouverte.")
            return
        bad = check_counts(self.ts.db_path)
        if not bad:
            QMessageBox.information(self, APP_NAME, "Tous les compteurs de la base sont cohérents.")
            return
        QMessageBox.warning(self, APP_NAME, f"{len(bad)} incohérence(s) :\n- " + "\n- ".join(
            f"{b['jeu']} : " + ", ".join(f"{k} {v}" for k, v in b["ecarts"].items()) for b in bad[:15]))

    def show_info(self):
        s = self.ts.src
        QMessageBox.information(self, APP_NAME, f"{self.ts.title}\n{s.np_id} · {s.title_id}\n"
                                f"Compte du set : {s.account_id:016x}\n{s.count} trophées · "
                                f"journal : {s.trans.u32(s.trans.entry(0x100) + 0x34)} entrée(s)\n"
                                f"Dossier : {self.ts.set_dir}")

    def change_account(self):
        cur = f"{self.ts.src.account_id:016x}"
        txt, ok = QInputDialog.getText(self, APP_NAME, "ID du compte (16 caractères hexadécimaux, tel qu'il "
                                       "apparaît dans un set de ce profil).\nExpérimental : pas encore testé "
                                       "sur console.", text=cur)
        if not ok or txt.strip().lower() == cur:
            return
        try:
            v = int(txt.strip(), 16)
            assert len(txt.strip()) == 16
        except (ValueError, AssertionError):
            QMessageBox.warning(self, APP_NAME, "ID invalide.")
            return
        self.ts.new_account = v
        QMessageBox.information(self, APP_NAME, "Le compte sera changé à la génération.")

    def _toggle_withdb(self, on):
        if on and QMessageBox.warning(
                self, APP_NAME, "Option expérimentale.\n\nRemplacer trophy_local.db sur la console a déjà été suivi "
                "d'une reconstruction de la base par la console, pendant laquelle 3 trophées d'autres jeux ont "
                "disparu. La cause n'est pas établie et la restauration complète n'a pas été validée.\n\n"
                "Inclure quand même la base modifiée dans les prochaines archives ?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            self.a_withdb.blockSignals(True)
            self.a_withdb.setChecked(False)
            self.a_withdb.blockSignals(False)
            on = False
        self.settings.setValue("with_db_exp", "1" if on else "0")

    # ------------------------------------------------------------ diagnostic
    def _pick_db(self, title):
        return QFileDialog.getOpenFileName(self, title, self.settings.value("diag_dir", ""),
                                           "Base SQLite (*.db);;Tous les fichiers (*)")[0]

    def _show_report(self, private: dict):
        from .diagnostics import anonymize_report
        ReportDialog(self, private, anonymize_report(private)).exec()

    def diag_one(self):
        from .diagnostics import inspect_database
        p = self._pick_db("Base à analyser (elle ne sera pas modifiée)")
        if not p:
            return
        self.settings.setValue("diag_dir", os.path.dirname(p))
        try:
            self._show_report(inspect_database(p))
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Analyse impossible : {e}\n\nAucun fichier n'a été modifié.")

    def diag_two(self):
        from .diagnostics import compare_databases
        a = self._pick_db("Base AVANT (état de référence)")
        if not a:
            return
        self.settings.setValue("diag_dir", os.path.dirname(a))
        b = self._pick_db("Base APRÈS (état à comparer)")
        if not b:
            return
        try:
            self._show_report(compare_databases(a, b))
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Comparaison impossible : {e}\n\nAucun fichier n'a été modifié.")

    # ------------------------------------------------------------ génération
    def generate_out(self, out_dir: str | None = None, quiet: bool = False) -> str | None:
        ts = self.ts
        plan = ts.plan()
        acc = getattr(ts, "new_account", None)
        if not plan and not ts.texts_changed and acc is None:
            QMessageBox.information(self, APP_NAME, "Rien à générer : débloque au moins un trophée.")
            return None
        real = [t.time for t in ts.trophies if t.synced and t.time]
        if plan and real and plan[0][1] < max(real) and not quiet:
            if QMessageBox.question(self, APP_NAME, "Certains trophées ajoutés sont datés avant le dernier trophée "
                                    f"obtenu sur la console ({fmt(max(real))}). La liste restera cohérente, mais "
                                    "le journal de la console n'aura pas un ordre naturel. Continuer ?") \
                    != QMessageBox.Yes:
                return None
        out_dir = out_dir or QFileDialog.getExistingDirectory(self, "Où créer le dossier à importer ?",
                                                              self.settings.value("out_dir", ""))
        if not out_dir:
            return None
        self.settings.setValue("out_dir", out_dir)
        with_db = bool(ts.db_path) and self.a_withdb.isChecked()
        try:
            r = export(ts, out_dir, with_db=with_db, account=acc)
        except ExportError as e:
            QMessageBox.warning(self, APP_NAME, f"Génération annulée, rien n'a été écrit.\n\n{e}")
            return None
        report = ""
        if r["base"]:
            b = r["base"]
            bad = b["ecarts_autres_jeux"]
            report = (f"\nBase modifiée (expérimental) : {b['progression']} %, {b['obtenus']} obtenus, "
                      f"intégrité {b['integrite']}" + (f", {b['textes']} texte(s) traduits" if b["textes"] else "")
                      + (f", {len(bad)} incohérence(s) ailleurs dans la base" if bad else ", compteurs OK"))
        else:
            report = "\nBase modifiée : non incluse (option expérimentale désactivée)."
        head = (f"{r['ajoutes']} trophée(s) ajouté(s), progression {r['progression']} %.{report}\n\n"
                f"Dossier : {r['dossier']}\n")
        tail = ("\nCette archive est PRIVÉE (données personnelles) : ne la publie pas et ne l'envoie à personne. "
                "Pour demander de l'aide, utilise le rapport anonymisé (menu Diagnostic).\n\n"
                "Tes fichiers d'origine n'ont pas été modifiés ; une copie est dans « sauvegarde/ ». "
                "Mode d'emploi : LISEZMOI.txt.")
        if not quiet:
            if r["statut"] == "ok":
                QMessageBox.information(self, APP_NAME, "Génération réussie.\n\n" + head + f"Zip : {r['zip']}\n" + tail)
            else:
                QMessageBox.warning(self, APP_NAME, "Réussite PARTIELLE : le dossier est complet et utilisable, "
                                    f"mais le zip n'a pas pu être créé ({r['zip_erreur']}).\n\n" + head + tail)
        return r["zip"] or r["dossier"]


class ReportDialog(QDialog):
    """Affiche le rapport anonymisé ; deux exports distincts (partageable par défaut, privé)."""

    def __init__(self, parent, private: dict, public: dict):
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QPlainTextEdit, QPushButton
        from .diagnostics import render_text
        super().__init__(parent)
        self.setWindowTitle("Diagnostic (lecture seule)")
        self.resize(720, 640)
        self.private, self.public = private, public
        v = QVBoxLayout(self)
        t = QPlainTextEdit(render_text(public))
        t.setReadOnly(True)
        t.setFont(QFont("Menlo" if sys.platform == "darwin" else "Consolas", 11))
        v.addWidget(t)
        h = QHBoxLayout()
        b1 = QPushButton("Exporter le rapport anonymisé (partageable)…")
        b2 = QPushButton("Exporter le rapport complet privé…")
        b3 = QPushButton("Fermer")
        b1.setDefault(True)
        b1.clicked.connect(lambda: self._export(self.public, "rapport_anonymise"))
        b2.clicked.connect(lambda: self._export(self.private, "rapport_PRIVE"))
        b3.clicked.connect(self.accept)
        for b in (b1, b2):
            h.addWidget(b)
        h.addStretch()
        h.addWidget(b3)
        v.addLayout(h)

    def _export(self, rep, base):
        from .diagnostics import export_report
        p, _ = QFileDialog.getSaveFileName(self, "Enregistrer le rapport", f"{base}.txt", "Texte (*.txt);;JSON (*.json)")
        if not p:
            return
        if os.path.exists(p):  # la boîte a déjà demandé confirmation : on écrit à côté plutôt que d'écraser
            root, ext = os.path.splitext(p)
            p = f"{root}_{dt.datetime.now():%Y%m%d_%H%M%S}{ext}"
        try:
            export_report(rep, p)
            QMessageBox.information(self, APP_NAME, f"Rapport enregistré :\n{p}")
        except OSError as e:
            QMessageBox.warning(self, APP_NAME, f"Enregistrement impossible : {e}")


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
    tr = QTranslator(app)
    if tr.load(QLocale(QLocale.French), "qtbase", "_", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    apply_theme(app, QSettings("TrophyForge", "TrophyForgePS4").value("theme", "xmb"))
    icon = os.path.join(HERE, "icon.png")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    w = MainPS4()
    w.show()
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    if args and os.path.isdir(args[0]):
        w.open_set(args[0])
    if len(args) > 1 and args[1].endswith(".db"):
        w.open_db(args[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
