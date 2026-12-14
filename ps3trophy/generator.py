"""Générateur de dates de trophées cohérentes.

Principe : on simule un joueur.
1. On détermine l'ORDRE des trophées (profil du jeu > rareté > ordre des ID).
2. On place chaque trophée sur une « durée de jeu » cumulée (0 → durée du platine).
3. On convertit cette durée en vraies dates via des sessions de jeu réalistes
   (soirs en semaine, plus long le week-end, pauses de quelques jours, parfois
   une vraie coupure de 1 à 3 semaines, jamais en pleine nuit).
4. Le platine tombe quelques secondes après le dernier trophée du jeu de base.

Profil de jeu (JSON, optionnel) — exemple :
{
  "sortie": "2007-10-24",
  "heures_platine": 35,
  "etapes": [[1], [2, 3, 4, 5, 6], [7], [8, 9, 10, 11, 12], [13]],
  "libres": [38],
  "rarete": {"1": 92.4, "38": 3.1}
}
- "etapes" : groupes successifs ; l'ordre est libre à l'intérieur d'un groupe.
- "libres" : trophées obtenables à n'importe quel moment de la partie.
- "rarete" : % de joueurs qui l'ont (PSNProfiles / PSTHC) ; sert à ordonner ce
  qui n'est pas dans "etapes" et à repousser les trophées rares vers la fin.
"""
from __future__ import annotations

import datetime as dt
import json
import random
from dataclasses import dataclass, field
from zoneinfo import ZoneInfo

from .trophyset import TrophySet

PARIS = ZoneInfo("Europe/Paris")
TROPHIES_EXIST = dt.date(2008, 7, 2)


@dataclass
class Profile:
    release: dt.date | None = None
    hours: float | None = None
    stages: list[list[int]] = field(default_factory=list)
    free: list[int] = field(default_factory=list)
    rarity: dict[int, float] = field(default_factory=dict)
    online: set = field(default_factory=set)            # trophées en ligne
    unobtainable: dict = field(default_factory=dict)    # {id: note} devenus impossibles
    closure: dt.date | None = None                      # fermeture des serveurs (si connue)
    closures: dict = field(default_factory=dict)        # {id: date} fermeture propre à un trophée

    @classmethod
    def from_json(cls, path: str) -> "Profile":
        return cls.from_dict(json.load(open(path, encoding="utf-8")))

    @classmethod
    def from_dict(cls, d: dict) -> "Profile":
        rel = d.get("sortie")
        return cls(
            release=dt.date.fromisoformat(rel) if rel else None,
            hours=d.get("heures_platine") or None,
            stages=[list(map(int, g)) for g in d.get("etapes", []) if g],
            free=list(map(int, d.get("libres", []))),
            rarity={int(k): float(v) for k, v in d.get("rarete", {}).items()},
            online={int(x) for x in d.get("online", [])},
            unobtainable={int(k): v for k, v in d.get("non_obtenables", {}).items()},
            closure=dt.date.fromisoformat(d["fermeture_serveurs"]) if d.get("fermeture_serveurs") else None,
            closures={int(k): dt.date.fromisoformat(v) for k, v in d.get("fermetures", {}).items() if v},
        )


@dataclass
class Settings:
    start: dt.date                       # premier jour de jeu
    tz: ZoneInfo = PARIS
    hours: float | None = None           # durée totale ; auto si None
    sessions_per_week: float = 3.5
    long_break_chance: float = 0.12      # proba d'une coupure de 1 à 3 semaines
    not_after: dt.datetime | None = None # date limite (par défaut : maintenant)
    seed: int | None = None


def _order(ts: TrophySet, ids: list[int], prof: Profile, rng: random.Random) -> list[int]:
    """Ordre d'obtention des trophées (hors platine), du premier au dernier."""
    ids_set = set(ids)
    rar = prof.rarity

    def by_rarity(group):
        # plus c'est courant, plus c'est tôt ; léger bruit pour ne pas être trop parfait
        if rar:
            return sorted(group, key=lambda i: -(rar.get(i, 50.0) + rng.uniform(-4, 4)))
        g = list(group)
        # sans données : ordre des ID avec petites permutations locales
        g.sort(key=lambda i: i + rng.uniform(-2.5, 2.5))
        return g

    ordered: list[int] = []
    staged = set()
    for g in prof.stages:
        part = [i for i in g if i in ids_set]
        staged.update(part)
        rng.shuffle(part)
        ordered += by_rarity(part) if rar else part
    free = [i for i in prof.free if i in ids_set and i not in staged]
    rest = [i for i in ids if i not in staged and i not in free]
    base_rest = [i for i in rest if ts.get(i).group is None]
    dlc_rest = [i for i in rest if ts.get(i).group is not None]
    if prof.stages:
        # les trophées sans étape se glissent selon leur rareté (ou à la fin)
        for i in by_rarity(base_rest):
            if rar and i in rar:
                pos = int(len(ordered) * (1 - rar[i] / 100.0))
            else:
                pos = len(ordered)
            ordered.insert(min(pos, len(ordered)), i)
    else:
        ordered += by_rarity(base_rest)
    for i in free:
        ordered.insert(rng.randint(0, len(ordered)), i)
    # DLC : chaque pack est joué d'un bloc, après une bonne partie du jeu de base ;
    # une fois sur deux, après le platine (le joueur revient plus tard pour le DLC).
    packs: dict = {}
    for i in dlc_rest:
        packs.setdefault(ts.get(i).group, []).append(i)
    for gid in sorted(packs):
        block = by_rarity(packs[gid])
        if rng.random() < 0.5:
            pos = len(ordered)
        else:
            pos = rng.randint(int(len(ordered) * 0.6), len(ordered))
        ordered[pos:pos] = block
    return ordered


def _positions(order: list[int], prof: Profile, total_h: float, rng: random.Random) -> list[float]:
    """Position (en heures de jeu) de chaque trophée, croissante."""
    n = len(order)
    pos = []
    for k, tid in enumerate(order):
        x = (k + 1) / (n + 1)
        x = x ** 1.35  # début rapide, fin plus lente (les derniers trophées sont durs)
        r = prof.rarity.get(tid)
        if r is not None and r < 10:
            x = min(1.0, x + (10 - r) / 200)  # trophées rares : grind supplémentaire
        pos.append(x * total_h)
    # bruit puis tri pour garder l'ordre
    pos = [max(0.05, p + rng.gauss(0, total_h / (n * 6))) for p in pos]
    pos.sort()
    # un écart minimal de 2 min entre deux trophées (sauf « doublés » volontaires)
    for i in range(1, n):
        if pos[i] - pos[i - 1] < 1 / 30 and rng.random() > 0.15:
            pos[i] = pos[i - 1] + rng.uniform(2, 12) / 60
    return pos


def _sessions(s: Settings, total_h: float, rng: random.Random):
    """Génère des sessions (début, durée en h) jusqu'à couvrir total_h."""
    day = s.start
    played = 0.0
    out = []
    first = True
    while played < total_h + 0.5:
        if not first:
            if rng.random() < s.long_break_chance / s.sessions_per_week:
                day += dt.timedelta(days=rng.randint(7, 21))
            else:
                mean_gap = 7 / s.sessions_per_week
                day += dt.timedelta(days=max(1, round(rng.expovariate(1 / mean_gap))))
        weekend = day.weekday() >= 5
        if weekend:
            start_h = rng.choice([rng.uniform(10, 12.5), rng.uniform(14, 17), rng.uniform(20, 22)])
            length = rng.uniform(1.5, 5)
        else:
            start_h = rng.uniform(18.3, 21.8)
            length = rng.uniform(0.8, 3)
        # jamais au-delà de 1h30 du matin
        length = min(length, 25.5 - start_h)
        if first:
            length = max(length, 1.2)
        start = dt.datetime.combine(day, dt.time(0), tzinfo=s.tz) + dt.timedelta(hours=start_h)
        out.append((start, length))
        played += length
        first = False
    return out


def _to_dates(pos: list[float], sessions, rng: random.Random) -> list[dt.datetime]:
    res = []
    acc = 0.0
    si = 0
    for p in pos:
        while si < len(sessions) and acc + sessions[si][1] < p:
            acc += sessions[si][1]
            si += 1
        start, length = sessions[min(si, len(sessions) - 1)]
        off = min(max(p - acc, 0.03), length)
        res.append(start + dt.timedelta(hours=off, seconds=rng.random() * 59))
    return res


def generate(ts: TrophySet, settings: Settings, profile: Profile | None = None,
             ids: list[int] | None = None) -> dict[int, dt.datetime]:
    """Calcule des dates pour les trophées `ids` (par défaut : tous).
    Retourne {id: date} (UTC). Le platine est ajouté si tout le jeu de base est inclus."""
    prof = profile or Profile()
    rng = random.Random(settings.seed)
    plat = ts.platinum()
    if ids is None:
        ids = [t.id for t in ts.trophies]
    ids = [i for i in ids if not ts.get(i).synced and (plat is None or i != plat.id)]
    if not ids:
        return {}
    total_h = settings.hours or prof.hours or max(6.0, min(80.0, len(ids) * 0.9))
    total_h *= len(ids) / max(1, len([t for t in ts.trophies if t.grade != "P"])) if ids else 1
    total_h = max(total_h, 3.0)

    # les trophées n'existent sur PS3 que depuis le firmware 2.40 (2 juillet 2008)
    floor = max(TROPHIES_EXIST, prof.release or TROPHIES_EXIST)
    if settings.start < floor:
        settings.start = floor
    order = _order(ts, ids, prof, rng)
    pos = _positions(order, prof, total_h, rng)
    sess = _sessions(settings, total_h, rng)
    dates = _to_dates(pos, sess, rng)
    out = {tid: d.astimezone(dt.timezone.utc) for tid, d in zip(order, dates)}

    # platine : quelques secondes après le dernier trophée du jeu de base
    base = set(ts.base_ids())
    have_all = all(i in out or ts.get(i).unlocked for i in base)
    if plat is not None and not plat.synced and have_all and base:
        last = max(out.get(i) or ts.get(i).time for i in base)
        out[plat.id] = last + dt.timedelta(seconds=rng.uniform(2, 9))

    limit = settings.not_after or dt.datetime.now(dt.timezone.utc)
    # un pack DLC joué après le platine : le joueur revient quelques jours/semaines plus tard
    if plat is not None and plat.id in out:
        packs: dict = {}
        for tid in out:
            g = ts.get(tid).group
            if g is not None:
                packs.setdefault(g, []).append(tid)
        shift = dt.timedelta(0)
        for g in sorted(packs, key=lambda g: min(out[i] for i in packs[g])):
            if min(out[i] for i in packs[g]) > out[plat.id]:
                shift += dt.timedelta(days=rng.randint(3, 40))
                if max(out[i] for i in packs[g]) + shift < limit:
                    for i in packs[g]:
                        out[i] += shift
    generate.dropped = enforce_closure(ts, out, prof, rng)
    if out and max(out.values()) > limit:
        raise ValueError("Les dates dépassent la date limite : choisis un début plus tôt "
                         "ou une durée plus courte.")
    return out


def apply(ts: TrophySet, dates: dict[int, dt.datetime]) -> None:
    for tid, d in dates.items():
        ts.set_time(tid, d)
    got = [t.time for t in ts.trophies if t.unlocked]
    if got:
        first = min(got)
        if ts.created is None or ts.created > first or (first - ts.created).days > 2:
            ts.created = first - dt.timedelta(minutes=random.uniform(6, 25))


def restricted(prof: Profile | None) -> set:
    """Trophées qui dépendent de serveurs : online + ceux signalés comme devenus impossibles."""
    if not prof:
        return set()
    return set(prof.online) | set(prof.unobtainable)


def enforce_closure(ts: TrophySet, out: dict, prof: Profile | None, rng: random.Random) -> list[int]:
    """Après la fermeture des serveurs, un trophée online ne peut plus tomber.
    - fermeture connue : un trophée online daté après est ramené dans une session antérieure,
      ou retiré si le joueur n'avait pas encore commencé le jeu ;
    - le platine est retiré si un trophée du jeu de base devient impossible.
    Retourne la liste des trophées retirés."""
    if not prof or not (prof.closure or prof.closures):
        return []
    dropped = []
    plat0 = ts.platinum()
    for tid in sorted(restricted(prof)):
        day = prof.closures.get(tid) or prof.closure
        if day is None or tid not in out or (plat0 is not None and tid == plat0.id):
            continue  # le platine suit simplement le dernier trophée du jeu de base (voir plus bas)
        limit = dt.datetime.combine(day, dt.time(0), tzinfo=PARIS).astimezone(dt.timezone.utc)
        if out[tid] < limit:
            continue
        before = sorted(t for i, t in out.items() if t < limit and i not in restricted(prof))
        if len(before) >= 2:
            anchor = before[rng.randrange(0, len(before) - 1)]
            out[tid] = min(anchor + dt.timedelta(minutes=rng.uniform(5, 40)), limit - dt.timedelta(hours=1))
        else:
            del out[tid]
            dropped.append(tid)
    plat = ts.platinum()
    if plat is not None and plat.id in out:
        base = set(ts.base_ids())
        if any(i in dropped for i in base):
            del out[plat.id]
            dropped.append(plat.id)
        else:  # le platine reste après le dernier trophée du jeu de base
            last = max(out.get(i) or ts.get(i).time for i in base)
            if out[plat.id] <= last:
                out[plat.id] = last + dt.timedelta(seconds=rng.uniform(2, 9))
    return dropped


def check_rules(ts: TrophySet, prof: Profile | None) -> list[str]:
    """Avertissements liés aux trophées online / devenus impossibles."""
    if not prof:
        return []
    out = []
    names = lambda ids: ", ".join(ts.get(i).name or str(i) for i in ids)
    unob = [i for i in prof.unobtainable if 0 <= i < len(ts.trophies) and ts.get(i).unlocked]
    plat = ts.platinum()
    dated = [i for i in restricted(prof) if prof.closures.get(i) or prof.closure]
    late = [i for i in dated if 0 <= i < len(ts.trophies) and (plat is None or i != plat.id)
            and ts.get(i).unlocked
            and ts.get(i).time >= dt.datetime.combine(prof.closures.get(i) or prof.closure, dt.time(0), tzinfo=PARIS)]
    if late:
        out.append(f"Trophée(s) obtenu(s) après la fermeture de leurs serveurs : {names(late)}")
    unob = [i for i in unob if i not in dated and (plat is None or i != plat.id)]
    if unob:
        out.append(f"Trophée(s) aujourd'hui impossible(s) débloqué(s) ({names(unob)}) : renseigne la date de "
                   "fermeture des serveurs dans le profil pour vérifier que les dates sont crédibles.")
    return out


def copy_timeline(ts: TrophySet, timeline: dict, shift_days: int = 0, jitter_min: float = 45,
                  tz: ZoneInfo = PARIS, seed: int | None = None, prof: Profile | None = None) -> dict[int, dt.datetime]:
    """Reprend la progression d'un vrai joueur en la décalant légèrement.

    - les trophées obtenus dans la même session restent ensemble (même décalage) ;
    - chaque session est décalée de `shift_days` jours ± `jitter_min` minutes ;
    - quelques secondes de variation par trophée, l'ordre d'origine est conservé ;
    - le platine tombe quelques secondes après le dernier trophée du jeu de base.
    """
    rng = random.Random(seed)
    plat = ts.platinum()
    items = sorted((t, tid) for tid, t in timeline.items()
                   if 0 <= tid < len(ts.trophies) and not ts.get(tid).synced
                   and (plat is None or tid != plat.id))
    if not items:
        return {}
    out: dict[int, dt.datetime] = {}
    prev_src = None
    offset = None
    last_new = None
    for src, tid in items:
        if prev_src is None or (src - prev_src) > dt.timedelta(hours=3):
            offset = dt.timedelta(days=shift_days, minutes=rng.uniform(-jitter_min, jitter_min))
        new = (src + offset).replace(tzinfo=tz) + dt.timedelta(seconds=rng.uniform(-20, 20))
        if last_new is not None and new <= last_new:
            new = last_new + dt.timedelta(seconds=rng.uniform(4, 40))
        out[tid] = new.astimezone(dt.timezone.utc)
        prev_src, last_new = src, new
    base = set(ts.base_ids())
    # trophées du jeu de base absents de la page (nom introuvable, ou joueur qui ne l'a pas) :
    # on les place pendant une des sessions du joueur, avant son dernier trophée, pour que le platine tombe.
    filled = []
    known = sorted(out[i] for i in base if i in out)
    for i in sorted(base):
        if i in out or ts.get(i).unlocked or ts.get(i).synced or len(known) < 2:
            continue
        anchor = known[rng.randrange(0, len(known) - 1)]
        new = anchor + dt.timedelta(minutes=rng.uniform(4, 35), seconds=rng.uniform(0, 59))
        out[i] = min(new, known[-1] - dt.timedelta(seconds=rng.uniform(30, 300)))
        filled.append(i)
    if plat is not None and not plat.synced and base and all(i in out or ts.get(i).unlocked for i in base):
        last = max(out.get(i) or ts.get(i).time for i in base)
        out[plat.id] = last + dt.timedelta(seconds=rng.uniform(2, 9))
    copy_timeline.filled = filled
    copy_timeline.dropped = enforce_closure(ts, out, prof, rng)
    if not out:
        raise ValueError("Aucun trophée possible avec ce décalage (serveurs déjà fermés).")
    first = min(out.values())
    if first.date() < TROPHIES_EXIST:
        raise ValueError("Avec ce décalage, des trophées tomberaient avant juillet 2008.")
    if max(out.values()) > dt.datetime.now(dt.timezone.utc):
        raise ValueError("Avec ce décalage, des trophées tomberaient dans le futur.")
    return out
