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

from .db import check_counts, connect_ro, reception_state

from . import __version__
from .version import REPORT_FORMAT_VERSION, provenance

FORMAT_VERSION = REPORT_FORMAT_VERSION  # v3 : voir README « Format des rapports »
APP = "TrophyForge-PS4"
REQUIRED = {"tbl_trophy_title": ("id", "trophy_title_id", "title", "progress", "unlocked_trophy_num"),
            "tbl_trophy_flag": ("trophy_title_id", "trophyid", "unlocked", "time_unlocked", "grade", "hidden",
                                "groupid")}
PRAGMAS = ("integrity_check", "foreign_key_check", "user_version", "schema_version", "page_size",
           "page_count", "freelist_count", "journal_mode")
GRADES = {1: "platine", 2: "or", 3: "argent", 4: "bronze"}
TITLE_COUNTERS = ("progress", "unlocked_trophy_num", "unlocked_platinum_num", "unlocked_gold_num",
                  "unlocked_silver_num", "unlocked_bronze_num", "sync_req_num")
SQLITE_MAGIC = b"SQLite format 3\0"


class IncompleteSchema(ValueError):
    """La base ne contient pas les tables / colonnes nécessaires à l'analyse."""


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


def inspect_database(path: str, reception: dict | None = None) -> dict:
    """Lit une base trophy_local.db en lecture seule et renvoie son état complet (rapport PRIVÉ).
    `reception` : état relevé à la sélection du fichier (avant toute connexion) ; sinon relevé ici,
    toujours avant la première connexion SQLite."""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    reception = reception or reception_state(path)
    with open(path, "rb") as f:
        if f.read(16) != SQLITE_MAGIC:
            raise ValueError(f"{os.path.basename(path)} n'est pas une base SQLite")
    c = connect_ro(path)
    try:
        # une seule transaction de lecture : toutes les lectures (compteurs compris) voient le même
        # instantané, WAL compris, même si la base change pendant l'analyse
        c.execute("BEGIN")
        info = {"fichier": os.path.basename(path), "sha256": compute_sha256(path), "taille": os.path.getsize(path),
                "compagnons": sorted(suf for suf in ("-wal", "-journal") if os.path.isfile(os.path.realpath(path) + suf)),
                "pragmas": {p: _pragma(c, p) for p in PRAGMAS}}
        tables = [t for t, in c.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        info["tables"] = {t: c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
        info["colonnes"] = {t: [r[1] for r in c.execute(f'PRAGMA table_info("{t}")')] for t in tables}
        missing = [f"table {t}" for t in REQUIRED if t not in tables]
        missing += [f"colonne {t}.{col}" for t, cols in REQUIRED.items() if t in tables
                    for col in cols if col not in info["colonnes"][t]]
        if missing:
            raise IncompleteSchema("Comparaison impossible : schéma incomplet (" + ", ".join(missing) + ")")
        cols = info["colonnes"].get("tbl_trophy_title", [])
        games, dup_games = {}, set()
        for row in c.execute("SELECT * FROM tbl_trophy_title"):
            r = dict(zip(cols, row))
            if r["trophy_title_id"] in games:
                dup_games.add(r["trophy_title_id"])  # clé stable en double : aucune conclusion possible
            games[r["trophy_title_id"]] = {"id_interne": r["id"], "titre": r.get("title"),
                                           "compteurs": {k: r.get(k) for k in TITLE_COUNTERS},
                                           "revision": r.get("revision"),
                                           "champs": {k: v for k, v in r.items() if k not in ("id",)}}
        info["jeux"] = games
        trophies, dup_troph = {}, set()
        for np_id, tid, unlocked, t, grade, hidden, gid in c.execute(
                "SELECT trophy_title_id, trophyid, unlocked, time_unlocked, grade, hidden, groupid "
                "FROM tbl_trophy_flag"):
            if (np_id, tid) in trophies:
                dup_troph.add((np_id, tid))  # signalé AVANT d'écraser l'entrée : la ligne ne disparaît pas
            trophies[(np_id, tid)] = {"obtenu": bool(unlocked), "date": t if unlocked else None,
                                      "type": GRADES.get(grade, str(grade)), "cache": bool(hidden), "groupe": gid}
        info["trophees"] = trophies
        info["cles_ambigues"] = {"jeux": sorted(dup_games), "trophees": sorted(dup_troph)}
        groups = set()
        if "tbl_trophy_group" in tables:
            gcols = info["colonnes"]["tbl_trophy_group"]
            key = "trophy_title_id" if "trophy_title_id" in gcols else None
            gkey = "groupid" if "groupid" in gcols else None
            if key and gkey:
                groups = {(a, b) for a, b in c.execute(f"SELECT {key}, {gkey} FROM tbl_trophy_group")}
        info["groupes"] = groups
        info["ecarts_compteurs"] = check_counts(path, conn=c)  # même instantané que les données
    finally:
        c.close()
    info["reception"] = reception
    info["mode"] = "lecture_seule"
    info["version_logiciel"] = __version__
    info["provenance"] = provenance()
    return info


# ------------------------------------------------------------------ comparaison
def compare_databases(before: dict | str, after: dict | str, receptions: tuple | None = None) -> dict:
    """Compare deux états (résultats de inspect_database, ou chemins). Rapport PRIVÉ.
    `receptions` : états relevés à la sélection des deux fichiers (voir reception_state)."""
    ra, rb = receptions or (None, None)
    a = inspect_database(before, ra) if isinstance(before, str) else before
    b = inspect_database(after, rb) if isinstance(after, str) else after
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
         "jeux_renumerotes": [g for g in common if ga[g]["id_interne"] != gb[g]["id_interne"]
                              and g not in set(a.get("cles_ambigues", {}).get("jeux", []))
                              | set(b.get("cles_ambigues", {}).get("jeux", []))],
         "trophees_avant": len(a["trophees"]), "trophees_apres": len(b["trophees"])}
    ta, tb = a["trophees"], b["trophees"]
    amb = a.get("cles_ambigues", {"jeux": [], "trophees": []})
    bmb = b.get("cles_ambigues", {"jeux": [], "trophees": []})
    amb_t = set(amb["trophees"]) | set(bmb["trophees"])
    amb_g = set(amb["jeux"]) | set(bmb["jeux"])
    r["cles_ambigues"] = {"trophees": sorted(amb_t), "jeux": sorted(amb_g)}
    keys = set(ta) | set(tb)
    lost, gained, redated, attrs = [], [], [], []
    for k in sorted(keys):
        x, y = ta.get(k), tb.get(k)
        if not x or not y or k in amb_t:  # clé en double : ni gain ni perte ne peut être conclu
            continue
        if x["obtenu"] and not y["obtenu"]:
            lost.append(k)
        elif y["obtenu"] and not x["obtenu"]:
            gained.append(k)
        elif x["obtenu"] and x["date"] != y["date"]:
            redated.append(k)
        if (x["type"], x["cache"], x["groupe"]) != (y["type"], y["cache"], y["groupe"]):
            attrs.append(k)
    r["trophees_ajoutes"] = sorted(set(tb) - set(ta) - amb_t)
    r["trophees_retires"] = sorted(set(ta) - set(tb) - amb_t)
    r["trophees_retires_obtenus"] = [k for k in r["trophees_retires"] if ta[k]["obtenu"]]
    r["trophees_perdus"] = lost
    r["trophees_gagnes"] = gained
    r["dates_modifiees"] = redated
    r["attributs_modifies"] = attrs
    r["groupes_ajoutes"] = sorted(b["groupes"] - a["groupes"])
    r["groupes_retires"] = sorted(a["groupes"] - b["groupes"])
    champs, sens = {}, {}
    for g in common:
        if g in amb_g:
            continue
        for col, v in ga[g]["champs"].items():
            w = gb[g]["champs"].get(col)
            if w != v:
                champs.setdefault(col, []).append(g)
                d = sens.setdefault(col, {"augmente": 0, "diminue": 0, "non_comparable": 0})
                if isinstance(v, (int, float)) and isinstance(w, (int, float)) and not isinstance(v, bool):
                    d["augmente" if w > v else "diminue"] += 1
                else:
                    d["non_comparable"] += 1
    r["sens_des_changements"] = sens
    r["champs_jeux_modifies"] = champs
    r["revision_modifiee"] = champs.get("revision", [])
    trophy_games = {g for g, _ in lost + gained + redated + attrs + r["trophees_ajoutes"] + r["trophees_retires"]}
    meta_games = {g for gs in champs.values() for g in gs}
    r["jeux_changements_trophees"] = sorted(trophy_games)
    r["jeux_changements_metadonnees"] = sorted(meta_games)
    r["jeux_changements_tous"] = sorted(trophy_games | meta_games | set(r["jeux_ajoutes"]) | set(r["jeux_retires"]))
    # jeu touché par une clé ambiguë sans aucune autre différence certaine : on ne peut pas dire « inchangé »
    partial = (amb_g | {g for g, _ in amb_t}) & set(common) - trophy_games - meta_games
    r["jeux_comparaison_partielle"] = sorted(partial)
    r["jeux_categories"] = {"trophees_et_metadonnees": len(trophy_games & meta_games),
                            "metadonnees_seulement": len(meta_games - trophy_games),
                            "trophees_seulement": len(trophy_games - meta_games),
                            "comparaison_partielle": len(partial),
                            "inchanges": len(set(common) - trophy_games - meta_games - partial)}
    r["ecarts_compteurs"] = {"avant": a["ecarts_compteurs"], "apres": b["ecarts_compteurs"]}
    ea = {e["jeu"]: e["ecarts"] for e in a["ecarts_compteurs"]}
    eb = {e["jeu"]: e["ecarts"] for e in b["ecarts_compteurs"]}
    r["incoherences"] = {
        "persistantes": sorted(g for g in set(ea) & set(eb) if sorted(ea[g]) == sorted(eb[g])),
        "nature_changee": sorted(g for g in set(ea) & set(eb) if sorted(ea[g]) != sorted(eb[g])),
        "disparues": sorted(set(ea) - set(eb)),
        "nouvelles": sorted(set(eb) - set(ea))}
    r["details"] = {"trophees": {k: (ta.get(k), tb.get(k)) for k in lost + gained + redated + attrs},
                    "titres": {g: (ga.get(g) or gb.get(g))["titre"] for g in set(ga) | set(gb)}}
    w = []
    if lost or r["trophees_retires_obtenus"] or r["jeux_retires"]:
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
    if amb_t or amb_g:
        w.append("AMBIGUOUS_KEYS")
    r["reception"] = {"avant": a.get("reception"), "apres": b.get("reception")}
    if any((x or {}).get("completude") == "indeterminee" for x in r["reception"].values()):
        w.append("WAL_COMPLETENESS_UNKNOWN")
    if r["structure"]["tables_ajoutees"] or r["structure"]["tables_retirees"] or r["structure"]["colonnes_modifiees"]:
        w.append("SCHEMA_CHANGED")
    r["alertes"] = w
    r["mode"] = "lecture_seule"
    r["version_logiciel"] = __version__
    r["provenance"] = provenance()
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
                           "removed_unlocked_trophies": len(report["trophees_retires_obtenus"]),
                           "games_with_trophy_changes": len(report["jeux_changements_trophees"]),
                           "games_with_metadata_changes": len(report["jeux_changements_metadonnees"]),
                           "games_with_any_changes": len(report["jeux_changements_tous"]),
                           "games_with_both_changes": report["jeux_categories"]["trophees_et_metadonnees"],
                           "games_with_metadata_only": report["jeux_categories"]["metadonnees_seulement"],
                           "games_with_trophy_changes_only": report["jeux_categories"]["trophees_seulement"],
                           "games_partial_comparison": report["jeux_categories"].get("comparaison_partielle", 0),
                           "games_unchanged": report["jeux_categories"]["inchanges"],
                           "game_fields_changed": {k: len(v) for k, v in sorted(report["champs_jeux_modifies"].items())
                                                   if k not in ("trophy_title_id", "title")},
                           "game_fields_direction": {k: {"increased": v["augmente"], "decreased": v["diminue"],
                                                         "not_comparable": v["non_comparable"]}
                                                     for k, v in sorted(report["sens_des_changements"].items())
                                                     if k not in ("trophy_title_id", "title")}},
           "lost": troph(report["trophees_perdus"]), "gained": troph(report["trophees_gagnes"]),
           "redated": troph(report["dates_modifiees"]),
           "removed_unlocked": troph(report["trophees_retires_obtenus"]),
           "counter_mismatches": {
               "before": len(report["ecarts_compteurs"]["avant"]),
               "after": len(report["ecarts_compteurs"]["apres"]),
               **{k: len(v) for k, v in (("persistent", report["incoherences"]["persistantes"]),
                                         ("changed_nature", report["incoherences"]["nature_changee"]),
                                         ("disappeared", report["incoherences"]["disparues"]),
                                         ("new", report["incoherences"]["nouvelles"]))},
               "before_detail": [{"jeu": a(e["jeu"]), "champs": sorted(e["ecarts"])}
                                 for e in report["ecarts_compteurs"]["avant"]],
               "after_detail": [{"jeu": a(e["jeu"]), "champs": sorted(e["ecarts"])}
                                for e in report["ecarts_compteurs"]["apres"]]},
           "ambiguous_keys": {"trophies": len(report.get("cles_ambigues", {}).get("trophees", [])),
                              "games": len(report.get("cles_ambigues", {}).get("jeux", []))},
           "wal_at_reception": {k2: _pub_reception((report.get("reception") or {}).get(k1))
                                for k1, k2 in (("avant", "before"), ("apres", "after"))},
           "structure": {"tables_added": len(report["structure"]["tables_ajoutees"]),
                         "tables_removed": len(report["structure"]["tables_retirees"]),
                         "tables_with_column_changes": len(report["structure"]["colonnes_modifiees"])},
           "warnings": list(report["alertes"]), "source_files_modified": False,
           "software_version": report.get("version_logiciel", __version__), **provenance()}
    return pub


def stats_only(public: dict) -> dict:
    """Niveau « statistiques uniquement » : retire tout numéro de trophée, type individuel et alias de jeu."""
    out = {k: v for k, v in public.items() if k not in ("lost", "gained", "redated", "removed_unlocked")}
    out["level"] = "statistics_only"
    if "counter_mismatches" in out and isinstance(out["counter_mismatches"], dict):
        out["counter_mismatches"] = {k: v for k, v in out["counter_mismatches"].items() if not k.endswith("_detail")}
    return out


def summary(public: dict) -> list[tuple[str, str]]:
    """Lignes de synthèse (niveau, texte) pour l'interface. Niveaux : ok, info, warn, loss.
    Le texte commence par un symbole, pour ne pas dépendre de la couleur."""
    S = {"ok": "✓", "info": "ℹ", "warn": "⚠", "loss": "✗"}
    out = []

    def add(level, text):
        out.append((level, f"{S[level]} {text}"))
    if "differences" in public:
        d, lib, cm = public["differences"], public["library"], public["counter_mismatches"]
        ok = public["integrity"]["before"] == public["integrity"]["after"] == "ok"
        add("ok" if ok else "loss", "Intégrité SQLite correcte (avant et après)" if ok else
            f"Intégrité SQLite : avant {public['integrity']['before']}, après {public['integrity']['after']}")
        add("info", f"{lib['games_before']} → {lib['games_after']} jeux, "
                    f"{lib['trophies_before']} → {lib['trophies_after']} trophées référencés")
        lost = d["lost_trophies"] + d["removed_unlocked_trophies"]
        if lost:
            add("loss", f"{lost} trophée(s) obtenu(s) dans la base de référence ne le sont plus ou n'existent plus")
        if d["games_removed"]:
            add("loss", f"{d['games_removed']} jeu(x) absent(s) de la base comparée")
        ak = public.get("ambiguous_keys", {})
        if ak.get("trophies") or ak.get("games"):
            add("warn", f"{ak.get('trophies', 0)} trophée(s) et {ak.get('games', 0)} jeu(x) en double (clé ambiguë) : "
                        "exclus des conclusions de gain ou de perte")
        if d.get("games_partial_comparison"):
            add("warn", f"{d['games_partial_comparison']} jeu(x) en comparaison partielle (clé ambiguë, "
                        "aucune autre différence certaine)")
        for side, label in (("before", "de référence"), ("after", "comparée")):
            if ((public.get("wal_at_reception") or {}).get(side) or {}).get("completeness") == "undetermined":
                add("warn", f"Base {label} en mode WAL reçue sans son fichier -wal : des transactions validées "
                            "ont pu ne pas être transmises (complétude indéterminée)")
        if d["gained_trophies"]:
            add("info", f"{d['gained_trophies']} trophée(s) obtenu(s) en plus")
        if d["redated_trophies"]:
            add("warn", f"{d['redated_trophies']} date(s) de trophée modifiée(s)")
        if d["renumbered_games"]:
            add("warn", f"{d['renumbered_games']} identifiant(s) interne(s) de jeu modifié(s) (renumérotation)")
        if d["games_with_metadata_only"]:
            add("info", f"{d['games_with_metadata_only']} jeu(x) avec métadonnées modifiées seulement")
        if cm["new"] or cm["changed_nature"]:
            add("warn", f"{cm['new']} nouvelle(s) incohérence(s) de compteurs, {cm['changed_nature']} de nature changée")
        if cm["persistent"]:
            add("info", f"{cm['persistent']} incohérence(s) de compteurs déjà présente(s) et inchangée(s)")
        if cm["disappeared"]:
            add("info", f"{cm['disappeared']} incohérence(s) de compteurs disparue(s)")
        if cm["after"] == 0:
            add("ok", "Aucune incohérence de compteurs détectée parmi les contrôles effectués (base comparée)")
        if not lost and not d["games_removed"]:
            add("ok", "Aucune perte de trophée détectée parmi les contrôles effectués")
    else:
        lib = public["library"]
        ok = public["integrity"] == "ok"
        add("ok" if ok else "loss", "Intégrité SQLite correcte" if ok else f"Intégrité SQLite : {public['integrity']}")
        add("info", f"{lib['games']} jeux, {lib['trophies']} trophées référencés, {lib['unlocked']} obtenus")
        if lib["unlocked_without_date"]:
            add("warn", f"{lib['unlocked_without_date']} trophée(s) obtenu(s) sans date")
        ak = public.get("ambiguous_keys", {})
        if ak.get("trophies") or ak.get("games"):
            add("warn", f"{ak.get('trophies', 0)} trophée(s) et {ak.get('games', 0)} jeu(x) en double (clé ambiguë)")
        if (public.get("wal_at_reception") or {}).get("completeness") == "undetermined":
            add("warn", "Base en mode WAL reçue sans son fichier -wal : des transactions validées ont pu ne pas "
                        "être transmises (complétude indéterminée)")
        if public["counter_mismatches"]:
            add("warn", f"{public['counter_mismatches']} jeu(x) aux compteurs incohérents")
        else:
            add("ok", "Aucune incohérence de compteurs détectée parmi les contrôles effectués")
    return out


def _pub_reception(r: dict | None) -> dict | None:
    """Version partageable de reception_state : uniquement des booléens et un statut, aucun chemin."""
    if not r:
        return None
    return {"header_wal": bool(r["en_tete_wal"]), "wal_present": "-wal" in r["compagnons"],
            "journal_present": "-journal" in r["compagnons"],
            "completeness": {"complete": "complete", "wal_fourni": "wal_provided",
                             "indeterminee": "undetermined"}[r["completude"]]}


def _single_warnings(info: dict) -> list[str]:
    """Alertes d'une analyse de base seule (mêmes codes que la comparaison, quand ils ont un sens ici)."""
    w = []
    if info["ecarts_compteurs"]:
        w.append("COUNTERS_INCONSISTENT")
    if info["pragmas"]["integrity_check"] != "ok":
        w.append("SQLITE_INTEGRITY_ERROR")
    amb = info.get("cles_ambigues", {})
    if amb.get("trophees") or amb.get("jeux"):
        w.append("AMBIGUOUS_KEYS")
    if (info.get("reception") or {}).get("completude") == "indeterminee":
        w.append("WAL_COMPLETENESS_UNKNOWN")
    return w


def _anonymize_single(info: dict) -> dict:
    return {"warnings": _single_warnings(info), "format_version": FORMAT_VERSION, "application": APP, "analysis_mode": "read_only", "anonymized": True,
            "integrity": info["pragmas"]["integrity_check"],
            "sqlite": {p: info["pragmas"][p] for p in PRAGMAS},
            "library": {"games": len(info["jeux"]), "trophies": len(info["trophees"]),
                        "unlocked": sum(t["obtenu"] for t in info["trophees"].values()),
                        "unlocked_without_date": sum(1 for t in info["trophees"].values()
                                                     if t["obtenu"] and (not t["date"] or t["date"].startswith("0001"))),
                        "tables": dict(sorted(info["tables"].items()))},
            "counter_mismatches": len(info["ecarts_compteurs"]),
            "ambiguous_keys": {"trophies": len(info.get("cles_ambigues", {}).get("trophees", [])),
                               "games": len(info.get("cles_ambigues", {}).get("jeux", []))},
            "wal_at_reception": _pub_reception(info.get("reception")),
            "counter_mismatch_fields": sorted({k for e in info["ecarts_compteurs"] for k in e["ecarts"]}),
            "source_files_modified": False, "software_version": info.get("version_logiciel", __version__),
            **provenance()}


# ------------------------------------------------------------------ rendu / export
def render_text(rep: dict) -> str:
    """Rendu lisible d'un rapport (anonymisé ou privé, comparaison ou base seule)."""
    L = ["TROPHY FORGE PS4 — DIAGNOSTIC (lecture seule)", "=" * 46,
         f"Diagnostic {rep.get('application_version', '?')} · projet {rep.get('project_version', __version__)} · "
         f"format de rapport {FORMAT_VERSION} · compilation {rep.get('build_commit', '?')}"]
    none = "  Aucun changement parmi les éléments analysés."
    if "differences" in rep:  # comparaison anonymisée
        d, lib = rep["differences"], rep["library"]
        L += ["", "INTÉGRITÉ SQLITE", f"  Avant : {rep['integrity']['before']}   Après : {rep['integrity']['after']}",
              "", "BIBLIOTHÈQUE", f"  Jeux      {lib['games_before']} → {lib['games_after']}",
              f"  Trophées  {lib['trophies_before']} → {lib['trophies_after']}",
              f"  Jeux renumérotés (identifiants internes) : {d['renumbered_games']}",
              "", "JEUX CONCERNÉS",
              f"  Trophées et métadonnées           {d['games_with_both_changes']}",
              f"  Métadonnées seulement             {d['games_with_metadata_only']}",
              f"  Trophées seulement                {d['games_with_trophy_changes_only']}",
              f"  Au total (union)                  {d['games_with_any_changes']}",
              f"  Comparaison partielle (doublons)  {d.get('games_partial_comparison', 0)}",
              f"  Sans changement recensé           {d['games_unchanged']}",
              "", "CHANGEMENTS DE TROPHÉES",
              f"  Perdus (obtenu → non obtenu)   {d['lost_trophies']}",
              f"  Gagnés                         {d['gained_trophies']}",
              f"  Dates modifiées                {d['redated_trophies']}",
              f"  Attributs modifiés             {d['attribute_changes']}",
              f"  Lignes retirées / dont obtenus {d['trophies_removed']} / {d['removed_unlocked_trophies']}",
              f"  Lignes ajoutées                {d['trophies_added']}",
              f"  Clés en double (exclues)       {rep.get('ambiguous_keys', {}).get('trophies', 0)} trophée(s), "
              f"{rep.get('ambiguous_keys', {}).get('games', 0)} jeu(x)",
              f"  Jeux ajoutés / retirés         {d['games_added']} / {d['games_removed']}"]
        if rep.get("level") == "statistics_only":
            L.append("  (Niveau « statistiques uniquement » : aucun détail par jeu ni par trophée.)")
        for lab, key in (("Perdus", "lost"), ("Gagnés", "gained"), ("Redatés", "redated"),
                         ("Retirés alors qu'obtenus", "removed_unlocked")):
            for g, items in rep.get(key, {}).items():
                L.append(f"  {lab} — {g} : " + ", ".join(f"n° {i['trophee']} ({i['type']})" for i in items))
        cm = rep["counter_mismatches"]
        L += ["", "COHÉRENCE DES COMPTEURS", f"  Avant                       {cm['before']}",
              f"  Après                       {cm['after']}",
              f"  Persistantes (identiques)   {cm['persistent']}",
              f"  Nature changée              {cm['changed_nature']}",
              f"  Disparues                   {cm['disappeared']}", f"  Nouvelles                   {cm['new']}"]
        L += [f"  Avant — {e['jeu']} : {', '.join(e['champs'])}" for e in cm.get("before_detail", [])]
        L += [f"  Après — {e['jeu']} : {', '.join(e['champs'])}" for e in cm.get("after_detail", [])]
        L += ["", "CHAMPS DE JEU MODIFIÉS (nombre de jeux)"]
        def _dir(k):
            x = d["game_fields_direction"].get(k, {})
            parts = [f"{n} {lab}" for lab, n in (("↑", x.get("increased", 0)), ("↓", x.get("decreased", 0)),
                                                  ("non comparable", x.get("not_comparable", 0))) if n]
            return f"  ({', '.join(parts)})" if parts else ""
        L += [f"  {k} : {v}{_dir(k)}" for k, v in d["game_fields_changed"].items()] or [none]
        L += ["  ↑ / ↓ : valeur numérique augmentée / diminuée. Une variation n'est pas forcément une anomalie."
              ] if d["game_fields_changed"] else []
        sq = rep["sqlite"]
        L += ["", "SQLITE (avant → après)"]
        L += [f"  {p} : {v[0]} → {v[1]}" for p, v in sq.items() if v[0] != v[1]] or [none]
        st = rep["structure"]
        L += ["", "STRUCTURE"]
        L += ([f"  Tables ajoutées {st['tables_added']}, retirées {st['tables_removed']}, "
               f"à colonnes modifiées {st['tables_with_column_changes']}"] if any(st.values()) else [none])
        L += _wal_lines({" de référence": (rep.get("wal_at_reception") or {}).get("before"),
                         " comparée": (rep.get("wal_at_reception") or {}).get("after")})
        L += _warning_lines(rep["warnings"])
        L += ["", "Aucune réparation effectuée. Aucun fichier analysé n'a été modifié.", "Rapport anonymisé : oui"]
    elif "library" in rep:  # base seule anonymisée
        lib = rep["library"]
        L += ["", f"Intégrité SQLite : {rep['integrity']}", f"Jeux : {lib['games']} · trophées : {lib['trophies']} · "
              f"obtenus : {lib['unlocked']} (sans date : {lib['unlocked_without_date']})",
              f"Compteurs incohérents : {rep['counter_mismatches']} "
              + (f"({', '.join(rep['counter_mismatch_fields'])})" if rep["counter_mismatch_fields"] else ""),
              f"Clés en double : {rep.get('ambiguous_keys', {}).get('trophies', 0)} trophée(s), "
              f"{rep.get('ambiguous_keys', {}).get('games', 0)} jeu(x)",
              "", "SQLITE"] + [f"  {p} : {v}" for p, v in rep["sqlite"].items()]
        L += _wal_lines({"": rep.get("wal_at_reception")})
        L += _warning_lines(rep.get("warnings", []))
        L += ["", "Aucun fichier analysé n'a été modifié.", "Rapport anonymisé : oui"]
    else:  # rapport privé : JSON lisible
        L += ["RAPPORT PRIVÉ — contient des identifiants de jeux, titres et dates. Ne pas publier.", "",
              json.dumps(_jsonable(rep), ensure_ascii=False, indent=2)]
    return "\n".join(L) + "\n"


WARNING_TEXT = {
    "DATA_LOSS_DETECTED": "Des trophées obtenus dans l'état initial ne le sont plus (ou n'existent plus) dans l'état final.",
    "WAL_COMPLETENESS_UNKNOWN": "Base en mode WAL reçue sans son fichier -wal : des transactions validées ont pu ne "
                                "pas être transmises. Complétude indéterminée : demander aussi le fichier -wal s'il existe.",
    "AMBIGUOUS_KEYS": "Des clés stables apparaissent plusieurs fois : ces éléments sont exclus des conclusions.",
    "COUNTERS_INCONSISTENT": "Des compteurs ne correspondent pas aux trophées marqués obtenus.",
    "SQLITE_INTEGRITY_ERROR": "SQLite signale un défaut de structure.",
}


def _warning_lines(warnings) -> list[str]:
    L = ["", "ALERTES : " + (", ".join(warnings) if warnings else "aucune")]
    return L + [f"  {w} : {WARNING_TEXT[w]}" for w in warnings if w in WARNING_TEXT]


def _wal_lines(sides: dict) -> list[str]:
    """Lignes « état à réception » (mode WAL, -wal fourni, complétude) pour le rapport texte."""
    lab = {"complete": "complète (pas de mode WAL)", "wal_provided": "fichier -wal fourni",
           "undetermined": "INDÉTERMINÉE (mode WAL, fichier -wal absent)"}
    out = [f"  Base{k} : {lab.get(v['completeness'], v['completeness'])}" for k, v in sides.items() if v]
    return (["", "ÉTAT À RÉCEPTION (avant toute ouverture)"] + out) if out else []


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
