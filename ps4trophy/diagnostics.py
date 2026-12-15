"""Diagnostic en LECTURE SEULE de trophy_local.db et des fichiers d'un set, et comparaison de deux états.

Aucune fonction de ce module n'écrit dans les fichiers analysés : les bases sont ouvertes avec mode=ro,
les fichiers sont lus en binaire. Indépendant de Qt (utilisable en ligne de commande et dans les tests) :

    python -m ps4trophy.diagnostics avant.db apres.db            # rapport anonymisé (texte)
    python -m ps4trophy.diagnostics avant.db apres.db --prive    # rapport complet, à garder pour soi
    python -m ps4trophy.diagnostics base.db                      # analyse d'une seule base
    options : --json, -o fichier

Comparaison : les lignes sont appariées par leurs clés STABLES (identifiant NPWR du jeu, numéro du trophée,
identifiant de groupe), jamais par les identifiants internes SQLite, que la console renumérote quand elle
reconstruit la base.

Rapport anonymisé : construit par LISTE BLANCHE. Il ne contient que des compteurs, des résultats de
contrôles et des numéros de trophées rattachés à des alias (« jeu 1 »…). Pas d'identifiant de jeu, de titre,
de date, de chemin, d'identifiant de compte ni d'empreinte de fichier.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys

from .db import check_counts, connect_ro

FORMAT_VERSION = 1
APP = "TrophyForge-PS4"
PRAGMAS = ("integrity_check", "foreign_key_check", "user_version", "schema_version", "page_size",
           "page_count", "freelist_count", "journal_mode")
GRADES = {1: "platine", 2: "or", 3: "argent", 4: "bronze"}
TITLE_COUNTERS = ("progress", "unlocked_trophy_num", "unlocked_platinum_num", "unlocked_gold_num",
                  "unlocked_silver_num", "unlocked_bronze_num", "sync_req_num")
SQLITE_MAGIC = b"SQLite format 3\0"


def compute_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ fichiers
def inspect_files(paths: list[str]) -> list[dict]:
    """Présence, taille, empreinte et type reconnu de chaque fichier. Lecture seule."""
    out = []
    for p in paths:
        r = {"chemin": p, "nom": os.path.basename(p), "present": os.path.isfile(p)}
        if not r["present"]:
            out.append(r)
            continue
        try:
            r["taille"] = os.path.getsize(p)
            r["sha256"] = compute_sha256(p)
            with open(p, "rb") as f:
                head = f.read(16)
            if head == SQLITE_MAGIC:
                r["type"] = "sqlite"
            elif head[:4] == b"\xdc\xa2\x4d\x00":
                r["type"] = "TROPHY.TRP"
            elif r["nom"].upper() in ("TRPTITLE.DAT", "TRPTRANS.DAT"):
                from .trp import DatFile
                DatFile(p)  # lève ValueError si vide, tronqué ou chiffré
                r["type"] = r["nom"].upper()
            else:
                r["type"] = "inconnu"
            r["erreur"] = None
        except (OSError, ValueError) as e:
            r["erreur"] = str(e)
        out.append(r)
    return out


# ------------------------------------------------------------------ base
def _pragma(c, name):
    rows = c.execute(f"PRAGMA {name}").fetchall()
    if name == "foreign_key_check":
        return len(rows)
    if name == "integrity_check":
        return "ok" if rows == [("ok",)] else "; ".join(r[0] for r in rows[:10])
    return rows[0][0] if rows else None


def inspect_database(path: str) -> dict:
    """Lit une base trophy_local.db en lecture seule et renvoie son état complet (rapport PRIVÉ)."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    with open(path, "rb") as f:
        if f.read(16) != SQLITE_MAGIC:
            raise ValueError(f"{os.path.basename(path)} n'est pas une base SQLite")
    c = connect_ro(path)
    try:
        info = {"fichier": os.path.basename(path), "sha256": compute_sha256(path), "taille": os.path.getsize(path),
                "pragmas": {p: _pragma(c, p) for p in PRAGMAS}}
        tables = [t for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        info["tables"] = {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        info["colonnes"] = {t: [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')] for t in tables}
        cols = info["colonnes"].get("tbl_trophy_title", [])
        games = {}
        for row in c.execute("SELECT * FROM tbl_trophy_title"):
            r = dict(zip(cols, row))
            games[r["trophy_title_id"]] = {"id_interne": r["id"], "titre": r.get("title"),
                                           "compteurs": {k: r.get(k) for k in TITLE_COUNTERS},
                                           "revision": r.get("revision"),
                                           "champs": {k: v for k, v in r.items() if k not in ("id",)}}
        info["jeux"] = games
        trophies = {}
        for np_id, tid, unlocked, t, grade, hidden, gid in c.execute(
                "SELECT trophy_title_id, trophyid, unlocked, time_unlocked, grade, hidden, groupid "
                "FROM tbl_trophy_flag"):
            trophies[(np_id, tid)] = {"obtenu": bool(unlocked), "date": t if unlocked else None,
                                      "type": GRADES.get(grade, str(grade)), "cache": bool(hidden), "groupe": gid}
        info["trophees"] = trophies
        groups = set()
        if "tbl_trophy_group" in tables:
            gcols = info["colonnes"]["tbl_trophy_group"]
            key = "trophy_title_id" if "trophy_title_id" in gcols else None
            gkey = "groupid" if "groupid" in gcols else None
            if key and gkey:
                groups = {(a, b) for a, b in c.execute(f"SELECT {key}, {gkey} FROM tbl_trophy_group")}
        info["groupes"] = groups
    finally:
        c.close()
    info["ecarts_compteurs"] = check_counts(path)
    info["mode"] = "lecture_seule"
    return info


# ------------------------------------------------------------------ comparaison
def compare_databases(before: dict | str, after: dict | str) -> dict:
    """Compare deux états (résultats de inspect_database, ou chemins). Rapport PRIVÉ."""
    a = inspect_database(before) if isinstance(before, str) else before
    b = inspect_database(after) if isinstance(after, str) else after
    ga, gb = a["jeux"], b["jeux"]
    common = sorted(set(ga) & set(gb))
    r = {"avant": a["fichier"], "apres": b["fichier"],
         "integrite": {"avant": a["pragmas"]["integrity_check"], "apres": b["pragmas"]["integrity_check"]},
         "pragmas": {p: (a["pragmas"][p], b["pragmas"][p]) for p in PRAGMAS},
         "structure": {"tables_ajoutees": sorted(set(b["tables"]) - set(a["tables"])),
                       "tables_retirees": sorted(set(a["tables"]) - set(b["tables"])),
                       "colonnes_modifiees": sorted(t for t in set(a["colonnes"]) & set(b["colonnes"])
                                                    if a["colonnes"][t] != b["colonnes"][t])},
         "lignes": {t: (a["tables"].get(t), b["tables"].get(t)) for t in sorted(set(a["tables"]) | set(b["tables"]))},
         "jeux_avant": len(ga), "jeux_apres": len(gb),
         "jeux_ajoutes": sorted(set(gb) - set(ga)), "jeux_retires": sorted(set(ga) - set(gb)),
         "jeux_renumerotes": [g for g in common if ga[g]["id_interne"] != gb[g]["id_interne"]],
         "trophees_avant": len(a["trophees"]), "trophees_apres": len(b["trophees"])}
    ta, tb = a["trophees"], b["trophees"]
    keys = set(ta) | set(tb)
    lost, gained, redated, attrs = [], [], [], []
    for k in sorted(keys):
        x, y = ta.get(k), tb.get(k)
        if not x or not y:
            continue
        if x["obtenu"] and not y["obtenu"]:
            lost.append(k)
        elif y["obtenu"] and not x["obtenu"]:
            gained.append(k)
        elif x["obtenu"] and x["date"] != y["date"]:
            redated.append(k)
        if (x["type"], x["cache"], x["groupe"]) != (y["type"], y["cache"], y["groupe"]):
            attrs.append(k)
    r["trophees_ajoutes"] = sorted(set(tb) - set(ta))
    r["trophees_retires"] = sorted(set(ta) - set(tb))
    r["trophees_perdus"] = lost
    r["trophees_gagnes"] = gained
    r["dates_modifiees"] = redated
    r["attributs_modifies"] = attrs
    r["groupes_ajoutes"] = sorted(b["groupes"] - a["groupes"])
    r["groupes_retires"] = sorted(a["groupes"] - b["groupes"])
    champs = {}
    for g in common:
        for col, v in ga[g]["champs"].items():
            if gb[g]["champs"].get(col) != v:
                champs.setdefault(col, []).append(g)
    r["champs_jeux_modifies"] = champs
    r["revision_modifiee"] = champs.get("revision", [])
    r["ecarts_compteurs"] = {"avant": a["ecarts_compteurs"], "apres": b["ecarts_compteurs"]}
    r["details"] = {"trophees": {k: (ta.get(k), tb.get(k)) for k in lost + gained + redated + attrs},
                    "titres": {g: (ga.get(g) or gb.get(g))["titre"] for g in set(ga) | set(gb)}}
    w = []
    if lost or r["trophees_retires"] or r["jeux_retires"]:
        w.append("DATA_LOSS_DETECTED")
    if r["jeux_renumerotes"]:
        w.append("INTERNAL_IDS_CHANGED")
    sa, sb = a["pragmas"]["schema_version"], b["pragmas"]["schema_version"]
    if isinstance(sa, int) and isinstance(sb, int) and sb < sa and r["jeux_renumerotes"]:
        w.append("RECREATION_PROBABLE")  # indice seulement : schema_version n'est pas un compteur de reconstructions
    if b["ecarts_compteurs"]:
        w.append("COUNTERS_INCONSISTENT")
    if r["integrite"]["apres"] != "ok":
        w.append("SQLITE_INTEGRITY_ERROR")
    if r["structure"]["tables_ajoutees"] or r["structure"]["tables_retirees"] or r["structure"]["colonnes_modifiees"]:
        w.append("SCHEMA_CHANGED")
    r["alertes"] = w
    r["mode"] = "lecture_seule"
    return r


# ------------------------------------------------------------------ anonymisation (liste blanche)
def anonymize_report(report: dict) -> dict:
    """Construit un rapport PARTAGEABLE à partir d'un rapport de comparaison, en ne recopiant que des champs
    autorisés. Les jeux deviennent « jeu 1 », « jeu 2 »… (alias propres à ce rapport)."""
    if "trophees_perdus" not in report:
        return _anonymize_single(report)
    alias: dict[str, str] = {}

    def a(g):
        return alias.setdefault(g, f"jeu {len(alias) + 1}")

    def troph(keys):
        out = {}
        for g, tid in keys:
            x, y = report["details"]["trophees"].get((g, tid), (None, None))
            out.setdefault(a(g), []).append({"trophee": tid, "type": (x or y or {}).get("type")})
        return out

    pub = {"format_version": FORMAT_VERSION, "application": APP, "analysis_mode": "read_only", "anonymized": True,
           "integrity": dict(zip(("before", "after"), report["integrite"].values())),
           "sqlite": {p: list(v) for p, v in report["pragmas"].items()},
           "library": {"games_before": report["jeux_avant"], "games_after": report["jeux_apres"],
                       "trophies_before": report["trophees_avant"], "trophies_after": report["trophees_apres"]},
           "differences": {"games_added": len(report["jeux_ajoutes"]), "games_removed": len(report["jeux_retires"]),
                           "renumbered_games": len(report["jeux_renumerotes"]),
                           "trophies_added": len(report["trophees_ajoutes"]),
                           "trophies_removed": len(report["trophees_retires"]),
                           "lost_trophies": len(report["trophees_perdus"]),
                           "gained_trophies": len(report["trophees_gagnes"]),
                           "redated_trophies": len(report["dates_modifiees"]),
                           "attribute_changes": len(report["attributs_modifies"]),
                           "affected_games": len({g for g, _ in report["trophees_perdus"] + report["trophees_gagnes"]
                                                  + report["dates_modifiees"]}),
                           "game_fields_changed": {k: len(v) for k, v in sorted(report["champs_jeux_modifies"].items())
                                                   if k not in ("trophy_title_id", "title")}},
           "lost": troph(report["trophees_perdus"]), "gained": troph(report["trophees_gagnes"]),
           "redated": troph(report["dates_modifiees"]),
           "counter_mismatches": {"before": len(report["ecarts_compteurs"]["avant"]),
                                  "after": len(report["ecarts_compteurs"]["apres"]),
                                  "after_detail": [{"jeu": a(e["jeu"]), "champs": sorted(e["ecarts"])}
                                                   for e in report["ecarts_compteurs"]["apres"]]},
           "structure": {"tables_added": len(report["structure"]["tables_ajoutees"]),
                         "tables_removed": len(report["structure"]["tables_retirees"]),
                         "tables_with_column_changes": len(report["structure"]["colonnes_modifiees"])},
           "warnings": list(report["alertes"]), "source_files_modified": False}
    return pub


def _anonymize_single(info: dict) -> dict:
    return {"format_version": FORMAT_VERSION, "application": APP, "analysis_mode": "read_only", "anonymized": True,
            "integrity": info["pragmas"]["integrity_check"],
            "sqlite": {p: info["pragmas"][p] for p in PRAGMAS},
            "library": {"games": len(info["jeux"]), "trophies": len(info["trophees"]),
                        "unlocked": sum(t["obtenu"] for t in info["trophees"].values()),
                        "unlocked_without_date": sum(1 for t in info["trophees"].values()
                                                     if t["obtenu"] and (not t["date"] or t["date"].startswith("0001"))),
                        "tables": dict(sorted(info["tables"].items()))},
            "counter_mismatches": len(info["ecarts_compteurs"]),
            "counter_mismatch_fields": sorted({k for e in info["ecarts_compteurs"] for k in e["ecarts"]}),
            "source_files_modified": False}


# ------------------------------------------------------------------ rendu / export
def render_text(rep: dict) -> str:
    """Rendu lisible d'un rapport (anonymisé ou privé, comparaison ou base seule)."""
    L = ["TROPHY FORGE PS4 — DIAGNOSTIC (lecture seule)", "=" * 46]
    if "differences" in rep:  # comparaison anonymisée
        d, lib = rep["differences"], rep["library"]
        L += ["", "INTÉGRITÉ SQLITE", f"  Avant : {rep['integrity']['before']}   Après : {rep['integrity']['after']}",
              "", "BIBLIOTHÈQUE", f"  Jeux      {lib['games_before']} → {lib['games_after']}",
              f"  Trophées  {lib['trophies_before']} → {lib['trophies_after']}",
              f"  Jeux renumérotés (identifiants internes) : {d['renumbered_games']}",
              "", "CHANGEMENTS",
              f"  Trophées perdus      {d['lost_trophies']}", f"  Trophées gagnés      {d['gained_trophies']}",
              f"  Dates modifiées      {d['redated_trophies']}", f"  Attributs modifiés   {d['attribute_changes']}",
              f"  Jeux / trophées ajoutés ou retirés : {d['games_added']}/{d['games_removed']} · "
              f"{d['trophies_added']}/{d['trophies_removed']}"]
        for lab, key in (("Perdus", "lost"), ("Gagnés", "gained"), ("Redatés", "redated")):
            for g, items in rep[key].items():
                L.append(f"  {lab} — {g} : " + ", ".join(f"n° {i['trophee']} ({i['type']})" for i in items))
        cm = rep["counter_mismatches"]
        L += ["", f"COMPTEURS INCOHÉRENTS  avant {cm['before']} · après {cm['after']}"]
        L += [f"  {e['jeu']} : {', '.join(e['champs'])}" for e in cm["after_detail"]]
        if d["game_fields_changed"]:
            L += ["", "CHAMPS DE JEU MODIFIÉS (nombre de jeux)"]
            L += [f"  {k} : {v}" for k, v in d["game_fields_changed"].items()]
        sq = rep["sqlite"]
        L += ["", "SQLITE (avant → après)"] + [f"  {p} : {v[0]} → {v[1]}" for p, v in sq.items() if v[0] != v[1]]
        if rep["warnings"]:
            L += ["", "ALERTES : " + ", ".join(rep["warnings"])]
        if "DATA_LOSS_DETECTED" in rep["warnings"]:
            L += ["  Des trophées obtenus dans l'état initial ne le sont plus dans l'état final."]
        L += ["", "Aucune réparation effectuée. Aucun fichier analysé n'a été modifié.", "Rapport anonymisé : oui"]
    elif "library" in rep:  # base seule anonymisée
        lib = rep["library"]
        L += ["", f"Intégrité SQLite : {rep['integrity']}", f"Jeux : {lib['games']} · trophées : {lib['trophies']} · "
              f"obtenus : {lib['unlocked']} (sans date : {lib['unlocked_without_date']})",
              f"Compteurs incohérents : {rep['counter_mismatches']} "
              + (f"({', '.join(rep['counter_mismatch_fields'])})" if rep["counter_mismatch_fields"] else ""),
              "", "SQLITE"] + [f"  {p} : {v}" for p, v in rep["sqlite"].items()]
        L += ["", "Aucun fichier analysé n'a été modifié.", "Rapport anonymisé : oui"]
    else:  # rapport privé : JSON lisible
        L += ["RAPPORT PRIVÉ — contient des identifiants de jeux, titres et dates. Ne pas publier.", "",
              json.dumps(_jsonable(rep), ensure_ascii=False, indent=2)]
    return "\n".join(L) + "\n"


def _jsonable(o):
    if isinstance(o, dict):
        return {(" / ".join(map(str, k)) if isinstance(k, tuple) else str(k)): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set)):
        return [_jsonable(v) for v in (sorted(o, key=str) if isinstance(o, set) else o)]
    return o


def export_report(report: dict, destination: str) -> str:
    """Écrit le rapport en .json ou en texte (.txt) selon l'extension. Écriture atomique ; refuse d'écraser."""
    if os.path.exists(destination):
        raise FileExistsError(destination)
    text = (json.dumps(_jsonable(report), ensure_ascii=False, indent=2) if destination.lower().endswith(".json")
            else render_text(report))
    tmp = destination + ".en_cours"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, destination)
    return destination


# ------------------------------------------------------------------ ligne de commande
def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="python -m ps4trophy.diagnostics", description=__doc__.split("\n")[0])
    p.add_argument("bases", nargs="+", help="une base (analyse) ou deux bases (avant, après)")
    p.add_argument("--prive", action="store_true", help="rapport complet (identifiants de jeux, titres, dates)")
    p.add_argument("--json", action="store_true")
    p.add_argument("-o", "--sortie")
    a = p.parse_args(argv)
    if len(a.bases) > 2:
        p.error("une ou deux bases")
    rep = compare_databases(*a.bases) if len(a.bases) == 2 else inspect_database(a.bases[0])
    if not a.prive:
        rep = anonymize_report(rep)
    if a.sortie:
        export_report(rep, a.sortie)
    else:
        sys.stdout.write(json.dumps(_jsonable(rep), ensure_ascii=False, indent=2) + "\n" if a.json else render_text(rep))


if __name__ == "__main__":
    main()
