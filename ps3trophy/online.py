"""Récupération de la rareté / date de sortie sur PSNProfiles et PSTHC.

Les deux sites sont protégés par Cloudflare : une requête « robot » est bloquée.
On passe donc par un vrai navigateur, celui de macOS (WebKit, via QtWebView),
affiché dans l'appli : tu cliques sur le bon jeu, le tool lit la page tout seul.
Si la vérification Cloudflare s'affiche, tu la passes toi-même, comme dans Safari.
Solution de secours : ouvrir la page dans ton navigateur, Cmd+A / Cmd+C (Ctrl sous Windows), puis « Coller ».
"""
from __future__ import annotations

import os
import re
from urllib.parse import quote_plus

import sys

from PySide6.QtCore import QFileSystemWatcher, QProcess, QProcessEnvironment, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QDialog, QSpinBox, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .rarete import (_norm, extract_flags, extract_rarity, extract_release, extract_texts, extract_timeline,
                     list_entries, map_by_position)

TROPHY_PAGE = re.compile(r"psnprofiles\.com/trophies/\d+|psthc\.fr/unjeu/.+/liste-trophees", re.I)
from . import paths as tfp
SUP = tfp.DATA


def clean_title(t: str) -> str:
    t = re.sub(r"(?i)\btroph(y|ies|ées?)\b", "", t)
    t = re.sub(r"[™®©]", "", t)
    return re.sub(r"\s+", " ", t).strip(" -:")


def search_url(site: str, title: str, external: bool, console: str = "PS3") -> str:
    if site == "psnprofiles":
        return "https://psnprofiles.com/search/games?q=" + quote_plus(title)
    if external:  # la recherche PSTHC est un formulaire POST : en externe on passe par Google
        return "https://www.google.com/search?q=" + quote_plus(f"site:psthc.fr {title} liste des trophées {console}")
    return "https://www.psthc.fr/"


class OnlineDialog(QDialog):
    def __init__(self, parent, ts):
        super().__init__(parent)
        self.ts = ts
        self.console = getattr(ts, "console", "PS3")
        self.names = {t.id: t.name for t in ts.trophies if t.name}
        self.result_rarity: dict[int, float] = {}
        self.result_release: str | None = None
        self.result_timeline: dict = {}
        self.result_flags: dict = {}
        self.result_texts: dict = {}
        self.slug_map: dict = {}
        self.rarity_src: dict = {}
        self.game_notice = ""
        self.guide_seen = False  # {"psthc": {...}, "psnprofiles": {...}}
        self.mode = "rarity"
        self.pending_search: str | None = None
        self.setWindowTitle("Infos en ligne — PSTHC / PSNProfiles")
        self.resize(1100, 760)
        v = QVBoxLayout(self)

        top = QHBoxLayout()
        self.site = QComboBox()
        self.site.addItem("Auto : PSTHC (trophées réalisables ?) puis PSNProfiles (rareté)", "auto")
        self.site.addItem("PSTHC seulement (noms français)", "psthc")
        self.site.addItem("PSNProfiles seulement (noms anglais)", "psnprofiles")
        details = " ".join(t.detail for t in ts.trophies).lower()
        fr = len(re.findall(r"\b(le|la|les|des|une|dans|obtenez|terminez|tous|toutes|avec)\b", details))
        en = len(re.findall(r"\b(the|all|complete|unlock|with|in|of|on)\b", details))
        self.console_en = en > fr
        self.q = QLineEdit(clean_title(ts.title))
        b_go = QPushButton("Rechercher")
        b_go.clicked.connect(self.search)
        self.q.returnPressed.connect(self.search)
        top.addWidget(self.site)
        top.addWidget(self.q, 1)
        top.addWidget(b_go)
        v.addLayout(top)

        self.proc: QProcess | None = None
        os.makedirs(SUP, exist_ok=True)
        self.out = os.path.join(SUP, "page_trophees.html")
        if os.path.exists(self.out):
            os.remove(self.out)
        open(self.out, "w").close()
        self.watch = QFileSystemWatcher([self.out], self)
        self.watch.fileChanged.connect(self._file_changed)
        self.browser_ok = True  # WebKit sur macOS, WebView2/WebEngine ailleurs ; repli copier-coller s'il échoue
        hint = ("1) « Rechercher » ouvre le navigateur du tool dans une fenêtre à part.\n"
                f"2) Clique sur le bon jeu (version {self.console}) : la liste des trophées est lue automatiquement ici.\n"
                "   Sur PSTHC, le guide est ouvert ensuite tout seul pour repérer les trophées online / impossibles.\n"
                f"Secours : « Ouvrir dans mon navigateur », puis sur la page des trophées {tfp.MOD}+A, {tfp.MOD}+C "
                "et « Coller la page copiée ».")
        b_help = QPushButton("ⓘ Comment ça marche ?")
        b_help.setObjectName("flat")
        v.addWidget(b_help, 0, Qt.AlignLeft)
        self.hint = QLabel(hint)
        self.hint.setObjectName("hint")
        self.hint.setWordWrap(True)
        self.hint.setVisible(False)
        b_help.clicked.connect(lambda: (self.hint.setVisible(not self.hint.isVisible()), self.adjustSize()))
        v.addWidget(self.hint)
        v.addStretch(1)
        self.status = QLabel("—")
        self.status.setStyleSheet("font-weight:bold")
        v.addWidget(self.status)

        trow = QHBoxLayout()
        trow.addWidget(QLabel("Progression d'un joueur — décaler de"))
        self.shift = QSpinBox()
        self.shift.setRange(-3650, 3650)
        self.shift.setSuffix(" jour(s)")
        trow.addWidget(self.shift)
        trow.addWidget(QLabel("et varier les heures de ±"))
        self.jit = QSpinBox()
        self.jit.setRange(0, 600)
        self.jit.setValue(45)
        self.jit.setSuffix(" min")
        trow.addWidget(self.jit)
        self.b_copy = QPushButton("Copier la progression de ce joueur")
        self.b_copy.setEnabled(False)
        self.b_copy.clicked.connect(self._use_timeline)
        trow.addWidget(self.b_copy)
        self.b_fr = QPushButton("Traduire le set en français")
        self.b_fr.setToolTip("Remplace les noms et descriptions des trophées par ceux de PSTHC")
        self.b_fr.setEnabled(False)
        self.b_fr.clicked.connect(self._use_texts)
        trow.addWidget(self.b_fr)
        trow.addStretch(1)
        v.addLayout(trow)

        row = QHBoxLayout()
        b_ext = QPushButton("Ouvrir dans mon navigateur")
        b_ext.clicked.connect(self.open_external)
        b_paste = QPushButton("Coller la page copiée")
        b_paste.clicked.connect(self.paste)
        row.addWidget(b_ext)
        row.addWidget(b_paste)
        row.addStretch(1)
        self.bb = QDialogButtonBox()
        self.b_use = self.bb.addButton("Utiliser ces données", QDialogButtonBox.AcceptRole)
        self.b_use.setEnabled(False)
        self.bb.addButton(QDialogButtonBox.Cancel)
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        row.addWidget(self.bb)
        v.addLayout(row)
        self.resize(760, 260)

    # -- navigation ---------------------------------------------------------
    def _site(self) -> str:
        return self.site.currentData()

    def _use_timeline(self):
        self.mode = "timeline"
        self.accept()

    def _use_texts(self):
        self.mode = "translate"
        self.accept()

    def _target(self, external: bool) -> str:
        t = self.q.text().strip()
        if t.lower().startswith("http"):
            return t  # lien collé directement (ex. page d'un joueur sur PSNProfiles)
        site = "psthc" if self._site() == "auto" else self._site()
        return search_url(site, t, external, self.console)

    def search(self):
        title = self.q.text().strip()
        if not self.browser_ok:
            self.open_external()
            return
        if self.proc and self.proc.state() != QProcess.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(2000)
        args = ["-m", "ps3trophy.webgrab", self._target(False), self.out]
        if self._site() in ("psthc", "auto") and not title.lower().startswith("http"):
            args.append(title)
        if self._site() == "auto":
            if len(args) == 4:
                args.append("")
            args.append(search_url("psnprofiles", title, False))
        if getattr(sys, "frozen", False):  # app compilée (PyInstaller) : l'exécutable relance son propre navigateur
            args = ["--webgrab"] + args[2:]
        self.proc = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONPATH", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.finished.connect(self._proc_done)
        self.proc.start(sys.executable, args)
        self.status.setText(f"Navigateur ouvert : clique sur le bon jeu (version {self.console})…"
                            + ("\nÉtape 1 : PSTHC (vérification). Après le guide, PSNProfiles s'ouvre : "
                               f"clique à nouveau sur le jeu (version {self.console})." if self._site() == "auto" else ""))

    def _proc_done(self, code, status):
        logtxt = bytes(self.proc.readAll()).decode(errors="replace")[-2000:] if self.proc else ""
        log = os.environ.get("TROPHYFORGE_LOG")
        if log and logtxt.strip():
            with open(log, "a", encoding="utf-8") as f:
                f.write("\n--- navigateur ---\n" + logtxt)
        if status == QProcess.CrashExit or code not in (0,):
            self.browser_ok = False
            if self.result_rarity:
                return
            self.status.setText("Le navigateur intégré a planté sur cet ordinateur. Utilise « Ouvrir dans mon "
                                f"navigateur » puis {tfp.MOD}+A, {tfp.MOD}+C et « Coller la page copiée ».")

    def open_external(self):
        QDesktopServices.openUrl(QUrl(self._target(True)))

    def _file_changed(self, path):
        if path not in self.watch.files():
            self.watch.addPath(path)  # os.replace casse la surveillance : on la remet
        try:
            html = open(self.out, encoding="utf-8", errors="replace").read()
        except OSError:
            return
        if html.strip():
            self._analyse(html, "navigateur")

    def done(self, r):
        if self.proc and self.proc.state() != QProcess.NotRunning:
            self.proc.kill()
        super().done(r)

    # -- résumé court -----------------------------------------------------------
    @staticmethod
    def _reason(note: str) -> str:
        """Raison courte et lisible, tirée de la phrase du guide."""
        n = re.sub(r"\s+", " ", note or "")
        if re.search(r"serveur|server", n, re.I):
            return "les serveurs en ligne ont fermé"
        if re.search(r"retir|supprim|plus disponible|délist|delist", n, re.I):
            return "contenu retiré / plus disponible"
        # sinon : la seule phrase qui contient l'explication
        for phrase in re.split(r"(?<=[.!?])\s+", n):
            if re.search(r"impossible|plus possible|plus obtenable|irréalisable|no longer|unobtainable", phrase, re.I):
                phrase = re.sub(r"(?i)^.*?info importante[^a-z]*pour le platine\s*", "", phrase)
                return phrase.strip(" «»")[:110]
        return "signalé comme plus réalisable par PSTHC"

    def _summary(self, html: str, tl: dict, source: str) -> str:
        lines = []
        plat = self.ts.platinum()
        bad = {i: f for i, f in self.result_flags.items() if f["unobtainable"]}
        others = [i for i in bad if plat is None or i != plat.id]
        base = set(self.ts.base_ids())
        blocking = [i for i in others if i in base]  # un trophée du jeu de base impossible bloque le platine
        plat_bad = plat is not None and (plat.id in bad or bool(blocking))
        if self.result_flags or self.game_notice or self.guide_seen:
            if plat_bad:
                why = bad[plat.id]["note"] if plat.id in bad else bad[blocking[0]]["note"]
                lines.append(f"⛔ Platine plus réalisable — {self._reason(why)}.")
            elif others:
                lines.append(f"⚠️ Platine possible, mais {len(others)} trophée(s) de DLC plus réalisable(s).")
            else:
                lines.append("✅ Tous les trophées sont encore réalisables.")
            if others:
                reasons = {self._reason(bad[i]["note"]) for i in others}
                lines.append(f"{len(others)} trophée(s) concerné(s) — {' / '.join(sorted(reasons))[:120]} "
                             "(liste : survole ce texte).")
        elif source == "psthc" or "psthc" in self.rarity_src:
            lines.append("Vérification PSTHC : en attente du guide…")
        tot = len(self.names)
        src = "PSNProfiles" if self.rarity_src.get("psnprofiles") else ("PSTHC" if self.rarity_src else "")
        n = len(self.rarity_src.get("psnprofiles") or self.result_rarity)
        if n:
            lines.append(f"Rareté : {n}/{tot} trophées ({src})" + (f" · sortie {self.result_release}" if self.result_release else ""))
        elif not lines:
            msg = "Aucun trophée reconnu sur cette page."
            if "just a moment" in html.lower():
                msg += " Vérification Cloudflare en cours : patiente ou coche la case."
            lines.append(msg)
        if tl:
            lines.append(f"Progression du joueur : {len(tl)} trophées datés ({min(tl.values()):%m/%Y} → "
                         f"{max(tl.values()):%m/%Y}), copiable ci-dessous.")
        return "\n".join(lines[:4])

    def _details(self) -> str:
        bad = [(self.names.get(i, str(i)), self._reason(f["note"])) for i, f in self.result_flags.items() if f["unobtainable"]]
        if not bad:
            return ""
        return "Plus réalisables :\n" + "\n".join(f"• {n} — {r}" for n, r in sorted(bad))

    def paste(self):
        md = QGuiApplication.clipboard().mimeData()
        data = md.html() if md.hasHtml() else md.text()
        if not data.strip():
            QMessageBox.information(self, "Coller", f"Le presse-papier est vide : fais {tfp.MOD}+A puis {tfp.MOD}+C sur la page.")
            return
        self._analyse(data, "presse-papier")

    def _analyse(self, html: str, src: str):
        m_url = re.match(r"<!-- url: (\S+) -->", html)
        page_url = m_url.group(1) if m_url else src
        source = "psnprofiles" if "psnprofiles" in page_url else ("psthc" if "psthc" in page_url else "autre")
        # un guide contient des « 30 % » dans ses explications : la rareté ne se lit que sur la liste
        r = {} if re.search(r"guide-trophees|/guide/", page_url) else extract_rarity(html, self.names)
        if r:
            self.rarity_src[source] = r
            # PSNProfiles (beaucoup plus de joueurs) passe avant PSTHC
            r = self.rarity_src.get("psnprofiles") or self.rarity_src.get("psthc") or r
        rel = extract_release(html)
        tl = extract_timeline(html, self.names)
        if tl:
            self.result_timeline = tl
        entries = list_entries(html)
        if entries and any(e["pct"] is not None for e in entries):  # page « liste » : on mémorise les liens
            sm = map_by_position(entries, self.names)
            if not sm:
                byname = {_norm(n): i for i, n in self.names.items()}
                sm = {e["slug"]: byname[_norm(e["title"])] for e in entries if _norm(e["title"]) in byname}
            self.slug_map.update(sm)
        if source != "psnprofiles" and not re.search(r"guide-trophees|/guide/", page_url):
            tx = extract_texts(html, self.names)
            if len(tx) > len(self.result_texts):
                self.result_texts = tx
        if re.search(r"psthc\.fr/unjeu/[^/]+/guide-trophees", page_url):
            self.guide_seen = True
        fl = extract_flags(html, self.names, self.slug_map)
        game = fl.pop("jeu", None)
        self.result_flags.update(fl)
        if game:
            self.game_notice = game["note"]
            if game["serveurs"]:  # serveurs fermés : tous les trophées online deviennent impossibles
                for f in self.result_flags.values():
                    if f["online"] and not f["unobtainable"]:
                        f["unobtainable"], f["note"] = True, game["note"]
            plat = self.ts.platinum()
            if game["platine"] and plat is not None:
                self.result_flags[plat.id] = {"online": False, "unobtainable": True, "note": game["note"]}
        if r:
            self.result_rarity = r
        if rel:
            self.result_release = rel
        self.status.setText(self._summary(html, tl, source))
        self.status.setToolTip(self._details())
        self.status.setWordWrap(True)
        self.b_copy.setEnabled(bool(self.result_timeline))
        self.b_fr.setEnabled(bool(self.result_texts))
        if self.result_texts:
            self.b_fr.setText(f"Traduire le set en français ({len(self.result_texts)}/{len(self.names)})")
        self.b_use.setEnabled(bool(self.result_rarity) or bool(self.result_release) or bool(self.result_flags))
