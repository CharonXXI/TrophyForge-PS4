"""Vue « Trophy Forge » d'un set PS4 : mêmes objets que le set PS3 (Trophy, platinum(), base_ids()…),
pour réutiliser tel quel le générateur de dates cohérentes, la copie de progression et les infos en ligne."""
from __future__ import annotations

import datetime as dt
import sqlite3

from ps3trophy.trophyset import Trophy

from .trp import PS4TrophySet

LETTER = {1: "P", 2: "G", 3: "S", 4: "B"}


class PS4View:
    console = "PS4"

    def __init__(self, set_dir: str, db_path: str | None = None):
        self.set_dir = set_dir
        self.src = PS4TrophySet(set_dir)
        self.np_id = self.src.np_id
        self.title_id = self.src.title_id
        self.title = self.np_id
        self.created = None  # utilisé par generator.apply, sans effet sur PS4
        self.texts_changed: dict[int, tuple[str, str]] = {}
        self.trophies: list[Trophy] = []
        for k, t in enumerate(self.src.trophies()):
            g = self.src.group_of(k)
            self.trophies.append(Trophy(id=t["id"], grade=LETTER.get(t["grade"], "B"), hidden=t["hidden"],
                                        group=None if g < 0 else f"{g:03d}", time=t["date"],
                                        synced=t["unlocked"]))  # déjà obtenus sur la console : intouchables
        self.trophies.sort(key=lambda t: t.id)
        self.db_path = None
        self.images: dict[str, str] = {}  # "ICON0" / "TROP000" / "GR001" → chemin du PNG
        self.find_images()
        if db_path:
            self.load_db(db_path)

    # ---------------------------------------------------------------- base
    def load_db(self, db_path: str):
        from .db import connect_ro
        c = connect_ro(db_path)
        try:
            row = c.execute("SELECT title FROM tbl_trophy_title WHERE trophy_title_id=?", (self.np_id,)).fetchone()
            if not row:
                raise KeyError(f"{self.np_id} n'est pas dans cette base : le jeu doit avoir été lancé une fois "
                               "sur ce profil.")
            self.title = row[0] or self.np_id
            for tid, name, desc in c.execute("SELECT trophyid, title, description FROM tbl_trophy_flag "
                                             "WHERE trophy_title_id=?", (self.np_id,)):
                if 0 <= tid < len(self.trophies):
                    self.trophies[tid].name, self.trophies[tid].detail = name or "", desc or ""
        finally:
            c.close()
        self.db_path = db_path

    # -------------------------------------------------------------- images
    def find_images(self, extra: str | None = None) -> int:
        """Cherche les images du jeu : TROPHY.TRP (dossier /user/trophy/conf/<NPWR>/ de la PS4, extrait
        automatiquement) ou des PNG déjà extraits (ICON0, TROPxxx, GRxxx), dans le dossier choisi, dans le set, son sous-dossier conf, ou un dossier voisin du même nom."""
        import os
        up = os.path.dirname(self.set_dir)
        cands = [extra] if extra else []
        cands += [self.set_dir, os.path.join(self.set_dir, "conf"), os.path.join(up, "conf", self.np_id),
                  os.path.join(up, "conf"), os.path.join(up, self.np_id + "_conf"),
                  os.path.join(up, "conf_" + self.np_id)]
        found = {}
        self.mismatch = None
        for d in cands:
            if not d or not os.path.isdir(d):
                continue
            trp = next((os.path.join(d, f) for f in os.listdir(d) if f.upper() == "TROPHY.TRP"), None)
            ini = os.path.join(d, "TRPPARAM.INI")
            if os.path.isfile(ini) and self.np_id not in open(ini, encoding="utf-8-sig", errors="replace").read():
                self.mismatch = d  # dossier d'un autre jeu
                continue
            if trp:  # dossier conf de la PS4 : les images sont dans TROPHY.TRP
                from ps3trophy import paths as tfp
                from .trpfile import extract_png
                d = os.path.join(tfp.DATA, "ps4_images", self.np_id)
                try:
                    extract_png(trp, d)
                except (OSError, ValueError):
                    continue
            for root, _dirs, files in os.walk(d):
                for f in files:
                    stem, ext = os.path.splitext(f)
                    if ext.lower() == ".png":
                        found.setdefault(stem.upper(), os.path.join(root, f))
                if root.count(os.sep) - d.count(os.sep) >= 1:
                    break
            if found:
                break
        self.images = found
        return len(found)

    def icon(self, tid: int) -> str | None:
        return self.images.get(f"TROP{tid:03d}")

    # ------------------------------------------------- interface TrophySet
    def get(self, tid: int) -> Trophy:
        return self.trophies[tid]

    def set_time(self, tid: int, when: dt.datetime | None) -> None:
        t = self.get(tid)
        if t.synced:
            raise ValueError(f"Le trophée {tid} est déjà obtenu sur la console")
        t.time = when

    def platinum(self) -> Trophy | None:
        return next((t for t in self.trophies if t.grade == "P"), None)

    def base_ids(self) -> list[int]:
        return [t.id for t in self.trophies if t.group is None and t.grade != "P"]

    def set_texts(self, texts: dict[int, tuple[str, str]]) -> int:
        n = 0
        for tid, (name, desc) in texts.items():
            if 0 <= tid < len(self.trophies):
                t = self.trophies[tid]
                if (name.strip(), desc.strip()) != (t.name, t.detail):
                    t.name, t.detail = name.strip(), desc.strip()
                    self.texts_changed[tid] = (t.name, t.detail)
                    n += 1
        return n

    # ------------------------------------------------------------ résultat
    def plan(self) -> list[tuple[int, dt.datetime]]:
        """Trophées ajoutés, dans l'ordre chronologique (le journal de la console l'est)."""
        return sorted(((t.id, t.time) for t in self.trophies if t.time and not t.synced), key=lambda x: x[1])

    def build(self) -> PS4TrophySet:
        ts = PS4TrophySet(self.set_dir)  # toujours repartir des fichiers d'origine
        ts.repair_bits()
        for tid, when in self.plan():
            ts.unlock(tid, when)
        return ts

    def write_texts(self, db_path: str) -> int:
        if not self.texts_changed:
            return 0
        c = sqlite3.connect(db_path)
        try:
            for tid, (name, desc) in self.texts_changed.items():
                c.execute("UPDATE tbl_trophy_flag SET title=?, description=? WHERE trophy_title_id=? AND trophyid=?",
                          (name, desc, self.np_id, tid))
            c.commit()
        finally:
            c.close()
        return len(self.texts_changed)
