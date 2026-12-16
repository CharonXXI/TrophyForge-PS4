"""Mise à jour de trophy_local.db (la base que la PS4 affiche) à partir d'un set modifié.

/user/home/<utilisateur>/trophy/db/trophy_local.db  (SQLite)
  tbl_trophy_title : un jeu (progression, compteurs par type, dates, révisions des fichiers)
  tbl_trophy_flag  : un trophée (visible, obtenu, time_unlocked, time_unlocked_uc)
  tbl_trophy_group : un pack (DLC)
  tbl_trophy_title_entry : copie des révisions des fichiers

L'import Apollo met les fichiers dans trophy.img mais ne touche pas à cette base : il faut écrire
les deux. Ne pas toucher à trophy_net.db (copie des données du PSN, réécrite à chaque connexion).
"""
from __future__ import annotations

import os
import sqlite3

from .trp import PS4TrophySet, from_ts

FIELD = {1: "unlocked_platinum_num", 2: "unlocked_gold_num", 3: "unlocked_silver_num", 4: "unlocked_bronze_num"}


def connect_ro(db_path: str) -> sqlite3.Connection:
    """Ouvre une base en lecture seule : la lecture ne peut jamais modifier le fichier d'origine."""
    from pathlib import Path
    return sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)


def sidecars(db_path: str) -> dict:
    """Fichiers compagnons SQLite présents à côté de la base (-wal, -shm, -journal)."""
    return {suf: db_path + suf for suf in ("-wal", "-shm", "-journal") if os.path.exists(db_path + suf)}


def snapshot(src: str, dst: str) -> str:
    """Instantané cohérent de la base, transactions validées du WAL comprises (Connection.backup depuis
    une connexion en lecture seule). Le fichier produit est autonome : aucun -wal ni -shm à côté.
    Son empreinte peut différer de celle du fichier d'origine : on vérifie le contenu, pas l'octet."""
    with open(src, "rb") as f:
        wal = f.read(20)[18:20] == b"\x02\x02"  # en-tête SQLite : base en mode WAL ?
    s = connect_ro(src)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
        # même mode de journal que l'original (l'en-tête le note) ; en WAL, la fermeture vide et supprime le -wal
        d.execute("PRAGMA journal_mode=" + ("WAL" if wal else "DELETE"))
        ok = d.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        d.close()
        s.close()
    if ok != "ok":
        raise sqlite3.DatabaseError(f"Instantané incohérent : {ok}")
    left = sidecars(dst)
    if left:
        raise sqlite3.DatabaseError("Instantané non autonome : " + ", ".join(left))
    return ok


def settle(db_path: str) -> None:
    """Reverse le WAL dans la base et ferme proprement (dernière connexion en écriture : SQLite supprime
    alors -wal et -shm). Les connexions en lecture seule ne peuvent pas le faire elles-mêmes."""
    c = sqlite3.connect(db_path)
    try:
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        c.close()


def iso(d) -> str:
    """Format de la base : 2026-12-12T21:57:46.00Z (UTC, centièmes)."""
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 10000:02d}Z"


def sync_db(db_path: str, ts: PS4TrophySet) -> dict:
    """Recopie l'état du set (trophées obtenus, dates, progression, révisions) dans la base."""
    T, R = ts.title, ts.trans
    c = sqlite3.connect(db_path)
    try:
        row = c.execute("SELECT id FROM tbl_trophy_title WHERE trophy_title_id=?", (ts.np_id,)).fetchone()
        if not row:
            raise KeyError(f"{ts.np_id} absent de la base : lance le jeu une fois sur ce profil")
        counts = {k: 0 for k in FIELD}
        last = None
        for k, t in enumerate(ts.trophies()):
            if t["unlocked"]:
                u = T.entry(0x800, k)
                a, b = from_ts(T.u64(u + 16)), from_ts(T.u64(u + 24))
                c.execute("UPDATE tbl_trophy_flag SET visible=1, unlocked=1, time_unlocked=?, time_unlocked_uc=? "
                          "WHERE trophy_title_id=? AND trophyid=?", (iso(a), iso(b or a), ts.np_id, t["id"]))
                counts[t["grade"]] = counts.get(t["grade"], 0) + 1
                if not last or a > last[0]:
                    last = (a, b or a)
        n = sum(counts.values())
        drev = T.u64(T.entry(2) + 8)
        nrev = R.u64(R.entry(2) + 8)
        sync = R.u32(R.entry(0x100) + 0x34)
        sets = ", ".join(f"{FIELD[g]}={counts[g]}" for g in FIELD)
        args = [ts.progress(), n, sync]
        q = f"UPDATE tbl_trophy_title SET progress=?, unlocked_trophy_num=?, sync_req_num=?, {sets}"
        if last:
            q += ", time_last_unlocked=?, time_last_update=?, time_last_update_uc=?"
            args += [iso(last[0]), iso(last[0]), iso(last[1])]
        q += (", data_file_revision=?, trophies_data_file_revision=?, net_trans_file_revision=?, "
              "trophies_net_trans_file_revision=? WHERE trophy_title_id=?")
        c.execute(q, args + [drev, drev, nrev, nrev, ts.np_id])
        c.execute("UPDATE tbl_trophy_title_entry SET data_file_revision=?, net_trans_file_revision=? "
                  "WHERE trophy_title_id=?", (drev, nrev, ts.np_id))
        if last:
            c.execute("UPDATE tbl_trophy_title_entry SET time_last_update=?, time_last_update_uc=? "
                      "WHERE trophy_title_id=?", (iso(last[0]), iso(last[1]), ts.np_id))
        c.commit()
        ok = c.execute("PRAGMA integrity_check").fetchone()[0]
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"jeu": ts.np_id, "progression": ts.progress(), "obtenus": n, "integrite": ok}
    finally:
        c.close()


POINTS = {1: 0, 2: 90, 3: 30, 4: 15}


def check_counts(db_path: str, conn: sqlite3.Connection | None = None) -> list[dict]:
    """Vérifie, pour chaque jeu, que les compteurs de tbl_trophy_title correspondent aux trophées
    obtenus dans tbl_trophy_flag (par type) et que la progression suit la formule aux points.
    Renvoie la liste des écarts (vide = base cohérente). Sert à valider un import ou une modification.
    Avec `conn`, lit dans la connexion (et donc l'instantané) de l'appelant, sans la fermer."""
    c = conn or connect_ro(db_path)
    try:
        out = []
        for tid, np_id, prog, n, *by in c.execute(
                "SELECT id, trophy_title_id, progress, unlocked_trophy_num, unlocked_platinum_num, "
                "unlocked_gold_num, unlocked_silver_num, unlocked_bronze_num FROM tbl_trophy_title").fetchall():
            rows = c.execute("SELECT grade, unlocked, groupid FROM tbl_trophy_flag WHERE title_id=?", (tid,)).fetchall()
            got = {g: sum(1 for gr, u, _ in rows if u and gr == g) for g in (1, 2, 3, 4)}
            # progression sur TOUS les trophées, DLC compris (38 jeux sur 40 conformes ; 2 jeux à DLC
            # s'en écartent encore : règle exacte des packs à confirmer)
            tot = sum(POINTS.get(gr, 0) for gr, _, _ in rows)
            pts = sum(POINTS.get(gr, 0) for gr, u, _ in rows if u)
            calc = pts * 100 // tot if tot else 0
            diff = {}
            if n != sum(got.values()):
                diff["unlocked_trophy_num"] = (n, sum(got.values()))
            for g, v in zip((1, 2, 3, 4), by):
                if v != got[g]:
                    diff[FIELD[g]] = (v, got[g])
            if prog != calc:
                diff["progress"] = (prog, calc)
            if diff:
                out.append({"jeu": np_id, "ecarts": diff})
        return out
    finally:
        if conn is None:
            c.close()
