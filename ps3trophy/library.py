"""Outils « bibliothèque » : archives du stock, préparation en lot, vérification de tout le profil."""
from __future__ import annotations

import datetime as dt
import os
import random
import re
import shutil
import subprocess
import zipfile

from .generator import PARIS, Profile, Settings, apply, check_rules, generate
from .trophyset import TrophySet

ARCHIVES = (".rar", ".zip", ".7z")


# ---------------------------------------------------------------- archives
def _extract(archive: str, dest: str) -> None:
    os.makedirs(dest, exist_ok=True)
    if archive.lower().endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(dest)
        return
    win7z = [os.path.join(os.environ.get(v, ""), "7-Zip", "7z.exe") for v in ("ProgramFiles", "ProgramFiles(x86)")]
    tools = [("/usr/bin/bsdtar", ["-xf", archive, "-C", dest]),          # livré avec macOS (RAR4/RAR5)
             (shutil.which("bsdtar"), ["-xf", archive, "-C", dest]),
             (shutil.which("tar") if os.name == "nt" else None, ["-xf", archive, "-C", dest]),  # Windows 10/11
             *[(p, ["x", "-y", f"-o{dest}", archive]) for p in win7z],      # 7-Zip installé sous Windows
             (shutil.which("unar"), ["-q", "-o", dest, archive]),
             (shutil.which("unrar"), ["x", "-o+", "-inul", archive, dest + "/"]),
             (shutil.which("7z"), ["x", "-y", f"-o{dest}", archive])]
    last = "aucun outil de décompression trouvé"
    for exe, args in tools:
        if exe and os.path.exists(exe):
            r = subprocess.run([exe] + args, capture_output=True, text=True)
            if r.returncode == 0:
                return
            last = (r.stderr or r.stdout).strip()[:200]
    raise RuntimeError(last)


def _trophy_dirs(root: str):
    for d, _subs, files in os.walk(root):
        up = {f.upper() for f in files}
        if {"TROPCONF.SFM", "TROPUSR.DAT", "TROPTRNS.DAT", "PARAM.PFD"} <= up:
            yield d


def _np_of(d: str) -> str | None:
    try:
        raw = open(os.path.join(d, "TROPCONF.SFM"), "rb").read()
        m = re.search(rb"<npcommid>([A-Z]{4}\d{5}_\d{2})</npcommid>", raw)
        return m.group(1).decode() if m else None
    except OSError:
        return None


def tidy_stock(stock: str, log=print) -> dict:
    """Décompresse les archives du stock et range à la racine les sets imbriqués dans des sous-dossiers.
    Ne supprime rien : archives traitées → _archives_traitees/, doublons → _doublons/."""
    res = {"added": [], "dup": [], "errors": []}
    done_dir = os.path.join(stock, "_archives_traitees")
    tmp_root = os.path.join(stock, "_extraction_tmp")

    def adopt(d: str, origin: str):
        np_id = _np_of(d)
        if not np_id:
            res["errors"].append(f"{origin} : TROPCONF.SFM illisible")
            return
        target = os.path.join(stock, np_id)
        if os.path.abspath(d) == os.path.abspath(target):
            return
        if os.path.exists(target):
            dup = os.path.join(stock, "_doublons", f"{np_id}__{re.sub(r'[^A-Za-z0-9]+', '_', origin)[:40]}")
            os.makedirs(os.path.dirname(dup), exist_ok=True)
            if not os.path.exists(dup):
                shutil.move(d, dup)
            res["dup"].append(np_id)
            return
        shutil.move(d, target)
        res["added"].append(np_id)
        log(f"+ {np_id} (depuis {origin})")

    for name in sorted(os.listdir(stock)):
        p = os.path.join(stock, name)
        if name.startswith((".", "_")):
            continue
        if os.path.isfile(p) and name.lower().endswith(ARCHIVES):
            tmp = os.path.join(tmp_root, re.sub(r"[^A-Za-z0-9]+", "_", name))
            try:
                log(f"Décompression de {name}…")
                _extract(p, tmp)
                found = list(_trophy_dirs(tmp))
                if not found:
                    res["errors"].append(f"{name} : aucun set de trophées dedans")
                for d in found:
                    adopt(d, name)
                os.makedirs(done_dir, exist_ok=True)
                shutil.move(p, os.path.join(done_dir, name))
            except Exception as e:
                res["errors"].append(f"{name} : {e}")
        elif os.path.isdir(p) and not re.fullmatch(r"[A-Z]{4}\d{5}_\d{2}", name):
            for d in list(_trophy_dirs(p)):  # dossier « PRO EVOLUTION SOCCER 2018/… »
                adopt(d, name)
    shutil.rmtree(tmp_root, ignore_errors=True)
    return res


# ---------------------------------------------------------------- lot
def prepare_batch(stock: str, out: str, np_ids: list[str], first_day: dt.date, gap_days=(2, 21),
                  per_week: float = 3.5, account: str | None = None, user: str = "00000001",
                  profile_loader=None, log=print, seed: int | None = None) -> list[dict]:
    """Prépare plusieurs jeux à la suite, comme un vrai joueur : un jeu après l'autre, avec des pauses.
    Ordre : identifiant NPWR croissant (≈ ordre de sortie des jeux)."""
    rng = random.Random(seed)
    now = dt.datetime.now(dt.timezone.utc)
    cursor = first_day
    report = []
    for np_id in sorted(np_ids):
        src, dst = os.path.join(stock, np_id), os.path.join(out, np_id)
        item = {"np": np_id}
        try:
            if os.path.exists(dst):
                stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
                os.makedirs(os.path.join(out, "_anciens"), exist_ok=True)
                shutil.move(dst, os.path.join(out, "_anciens", f"{np_id}_{stamp}"))
            os.makedirs(out, exist_ok=True)
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("PARAM.SFO_ORIGINAL", ".DS_Store"))
            ts = TrophySet.load(dst)
            item["title"] = ts.title
            for t in ts.trophies:
                if not t.synced:
                    t.time = None
            if account:
                ts.adopt(account, user)
            prof = profile_loader(np_id) if profile_loader else Profile()
            start = max(cursor, prof.release or cursor)
            dates = generate(ts, Settings(start=start, sessions_per_week=per_week,
                                          seed=rng.randrange(1 << 30)), prof)
            apply(ts, dates)
            last = max(dates.values())
            if last > now:
                raise ValueError("on dépasse la date du jour : sélection trop longue ou début trop tard")
            ts.save(backup=False)
            item.update(first=min(dates.values()), last=last, n=len(dates), total=len(ts.trophies),
                        plat=bool(ts.platinum() and ts.platinum().unlocked),
                        dropped=list(getattr(generate, "dropped", [])), warn=check_rules(ts, prof) + ts.problems())
            cursor = last.astimezone(PARIS).date() + dt.timedelta(days=rng.randint(*gap_days))
            log(f"{np_id} {ts.title} : {min(dates.values()).astimezone(PARIS):%d/%m/%Y} → {last.astimezone(PARIS):%d/%m/%Y}")
        except Exception as e:
            item["error"] = str(e)
            log(f"{np_id} : ERREUR {e}")
            shutil.rmtree(dst, ignore_errors=True)
            if "date du jour" in str(e):
                report.append(item)
                break
        report.append(item)
    return report


# ---------------------------------------------------------------- vérification du profil
def check_profile(folders: list[str], profile_loader=None, account_created: dt.date | None = None) -> list[str]:
    """Contrôle tous les jeux d'un profil ensemble : incohérences internes, jeux qui se chevauchent,
    nuits blanches, journées impossibles, rythme de platines."""
    out: list[str] = []
    events = []  # (date, np, titre, trophée)
    sets = []
    for f in folders:
        try:
            ts = TrophySet.load(f)
        except Exception as e:
            out.append(f"{os.path.basename(f)} : illisible ({e})")
            continue
        sets.append(ts)
        prof = profile_loader(ts.np_id) if profile_loader else None
        for p in ts.problems() + check_rules(ts, prof):
            out.append(f"{ts.title} : {p}")
        for t in ts.trophies:
            if t.unlocked:
                events.append((t.time.astimezone(PARIS), ts.np_id, ts.title, t))
    events.sort(key=lambda e: e[0])
    if account_created:
        early = [e for e in events if e[0].date() < account_created]
        if early:
            games = sorted({e[2] for e in early})
            out.insert(0, f"{len(early)} trophée(s) datés avant la création du compte ({account_created:%d/%m/%Y}) : "
                          + ", ".join(games[:5]) + ("…" if len(games) > 5 else ""))
    # deux jeux mélangés dans la même session (moins de 20 min entre des trophées de jeux différents)
    clashes = set()
    for a, b in zip(events, events[1:]):
        if a[1] != b[1] and (b[0] - a[0]) < dt.timedelta(minutes=20):
            clashes.add((a[0].date(), a[2], b[2]))
    for d, x, y in sorted(clashes)[:20]:
        out.append(f"{d:%d/%m/%Y} : « {x} » et « {y} » joués en même temps (trophées à moins de 20 min d'écart)")
    # nuits blanches
    night = [e for e in events if 3 <= e[0].hour < 7]
    if night:
        out.append(f"{len(night)} trophée(s) entre 3h et 7h du matin, par ex. le {night[0][0]:%d/%m/%Y à %H:%M} ({night[0][2]})")
    # journées impossibles : plus de 14 h entre le premier et le dernier trophée d'une même journée
    # (une « journée » va de 6h à 6h : jouer jusqu'à 1h du matin compte pour la veille)
    by_day: dict = {}
    for e in events:
        by_day.setdefault((e[0] - dt.timedelta(hours=6)).date(), []).append(e[0])
    long_days = [d for d, ts_ in by_day.items() if (max(ts_) - min(ts_)) > dt.timedelta(hours=14)]
    if long_days:
        out.append(f"{len(long_days)} journée(s) de jeu de plus de 14 h, par ex. le {sorted(long_days)[0]:%d/%m/%Y}")
    # trop de platines rapprochés
    plats = sorted(t.time for ts in sets for t in ts.trophies if t.grade == "P" and t.unlocked)
    for i in range(len(plats) - 2):
        if plats[i + 2] - plats[i] < dt.timedelta(days=7):
            out.append(f"3 platines en moins d'une semaine (à partir du {plats[i].astimezone(PARIS):%d/%m/%Y})")
            break
    if not out:
        out.append(f"Aucune incohérence sur {len(sets)} jeu(x) et {len(events)} trophée(s).")
    return out
