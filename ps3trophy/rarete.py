"""Import de la rareté des trophées depuis une page PSNProfiles ou PSTHC.

Pas de scraping automatique (les deux sites sont derrière Cloudflare et
l'interdisent) : tu ouvres la page du jeu dans ton navigateur, tu fais
« Enregistrer sous… » (page HTML), et le tool lit le fichier.

La correspondance se fait par le NOM des trophées : prends la page dans la même
langue que ta console (PSTHC = noms français, PSNProfiles = noms anglais).
"""
from __future__ import annotations

import html
import re
import unicodedata

PCT = re.compile(r"(\d{1,3}(?:[.,]\d{1,2})?)\s*%")
# pourcentage seul dans sa balise (colonne de rareté), prioritaire sur un % dans une description
PCT_ALONE = re.compile(r"¦\s*(\d{1,3}(?:[.,]\d{1,2})?)\s*%\s*¦")


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("’", "'").replace("‘", "'").replace("™", "").replace("®", "")
    return re.sub(r"\s+", " ", s).strip().lower()


def page_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return _norm(html.unescape(raw))


def _pct_after(text: str, pos: int) -> float | None:
    win = text[pos:pos + 600]
    p = PCT_ALONE.search(win) or PCT.search(win)
    if p:
        v = float(p.group(1).replace(",", "."))
        if 0 <= v <= 100:
            return v
    return None


def extract_release(raw: str) -> str | None:
    """Date de sortie affichée par PSTHC (« Date de sortie : 24/10/2007ㅤ») → « 2007-10-24 »."""
    m = re.search(r"date de sortie\s*:\s*(\d{1,2})/(\d{1,2})/(\d{4})", page_text(raw) if "<" in raw else _norm(raw))
    if m:
        d, mo, y = m.groups()
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    return None


def extract_rarity(raw_html: str, names: dict[int, str]) -> dict[int, float]:
    """Retourne {id: % de joueurs} pour les trophées dont le nom apparaît dans la page.

    1) On cherche d'abord le nom comme TITRE (texte complet d'une balise, ex. <a>Nom</a>) :
       ça évite de confondre « Master Summoner » avec la description d'un autre trophée.
    2) À défaut, on cherche le nom n'importe où dans le texte de la page."""
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw_html)
    if "<" not in raw:
        # texte brut (copié-collé depuis le navigateur) : chaque ligne devient un « titre »
        raw = "\n".join(f"<p>{html.escape(l)}</p>" for l in raw.splitlines())
    # chaque balise devient un séparateur « ¦ » : un titre = texte entre deux séparateurs
    marked = _norm(html.unescape(re.sub(r"(?s)<[^>]+>", " ¦ ", raw)))
    text = page_text(raw_html)
    out: dict[int, float] = {}
    for tid, name in sorted(names.items(), key=lambda kv: -len(kv[1])):
        n = _norm(name)
        if len(n) < 2:
            continue
        m = re.search(r"¦\s*" + re.escape(n) + r"\s*¦", marked)
        v = _pct_after(marked, m.end()) if m else None
        if v is None:
            for m2 in re.finditer(r"(?<![\w])" + re.escape(n) + r"(?![\w])", text):
                v = _pct_after(text, m2.end())
                if v is not None:
                    break
        if v is not None:
            out[tid] = v
    if len(out) < 0.8 * len(names):
        pos = map_by_position(list_entries(raw_html), names)
        if pos:
            entries = list_entries(raw_html)
            return {pos[e["slug"]]: e["pct"] for e in entries if e["pct"] is not None}
    return out


# ------------------------------------------------------------------ progression d'un joueur
MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
MONTHS.update({"fév": 2, "fev": 2, "avr": 4, "mai": 5, "juin": 6, "juil": 7, "aoû": 8, "aou": 8, "déc": 12})
DATE_RE = re.compile(
    r"(\d{1,2})\s*¦?\s*(?:st|nd|rd|th|er)?\s*¦?\s*([a-zéû]{3,4})[a-z]*\.?\s+(\d{4})"   # 28th Jun 2026
    r"[\s¦]*(\d{1,2}):(\d{2}):(\d{2})\s*(am|pm)?")                                         # 3:44:23 PM


def _marked(raw_html: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw_html)
    if "<" not in raw:
        raw = "\n".join(f"<p>{html.escape(l)}</p>" for l in raw.splitlines())
    return _norm(html.unescape(re.sub(r"(?s)<[^>]+>", " ¦ ", raw)))


def _parse_date(m) -> "dt.datetime | None":
    import datetime as dt
    d, mon, y, hh, mm, ss, ap = m.groups()
    mo = MONTHS.get(mon[:3]) or MONTHS.get(mon[:4])
    if not mo:
        return None
    h = int(hh)
    if ap == "pm" and h != 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    try:
        return dt.datetime(int(y), mo, int(d), h, int(mm), int(ss))
    except ValueError:
        return None


def extract_timeline(raw_html: str, names: dict[int, str]) -> dict:
    """Dates d'obtention d'un joueur (page PSNProfiles « /trophies/<jeu>/<pseudo> »).

    Retourne {id: datetime sans fuseau}. On cherche chaque nom de trophée comme titre, puis la date
    qui suit, avant la rareté (« % ») de la même ligne. Si les noms ne correspondent pas (console en
    français, page en anglais), on retombe sur l'ordre des lignes = ordre des ID."""
    # 1) ligne par ligne du tableau des trophées (comme pour la rareté) : fiable même si
    #    la page contient d'autres dates (barre latérale, activité récente…)
    rows = [e for e in list_entries(raw_html) if "guide_trophy" not in e.get("html", "")[:40]]
    if rows:
        def row_date(e):
            txt = _marked(e["html"])
            p = PCT_ALONE.search(txt)
            m = DATE_RE.search(txt[:p.start()] if p else txt)
            return _parse_date(m) if m else None
        by_name = {_norm(n): tid for tid, n in names.items() if _norm(n)}
        out, used = {}, set()
        for e in rows:
            tid = by_name.get(_norm(e["title"]))
            if tid is not None:
                used.add(tid)
                d = row_date(e)
                if d:
                    out[tid] = d
        if len(used) < len(names):
            pos = map_by_position(rows, names)      # langues différentes : même ordre que l'ID
            if pos:
                for e in rows:
                    tid = pos[e["slug"]]
                    if tid not in used:
                        d = row_date(e)
                        if d:
                            out[tid] = d
        if out:
            return out
    marked = _marked(raw_html)
    out = {}
    for tid, name in sorted(names.items(), key=lambda kv: -len(kv[1])):
        n = _norm(name)
        if not n:
            continue
        m = re.search(r"¦\s*" + re.escape(n) + r"\s*¦", marked)
        if not m:
            continue
        seg = marked[m.end():m.end() + 700]
        # coupe à la colonne de rareté (« 9.93% » seul dans sa case), pas à un « 100% » de la description
        p = PCT_ALONE.search(seg)
        if p:
            seg = seg[:p.start()]
        dm = DATE_RE.search(seg)
        if dm:
            d = _parse_date(dm)
            if d:
                out[tid] = d
    # par position. Seules les lignes de trophées ont « date + heure » : si le joueur a tout,
    # il y a exactement une date par trophée, dans l'ordre des ID.
    dates = [_parse_date(m) for m in DATE_RE.finditer(marked)]
    ids = sorted(names)
    if len(dates) == len(ids) and all(dates):
        pos = dict(zip(ids, dates))
        same = sum(1 for t, d in out.items() if pos.get(t) == d)
        if not out or same >= len(out) * 0.8:
            for t in ids:            # complète les trophées dont le nom n'a pas été retrouvé
                out.setdefault(t, pos[t])
            return out
    return out


# ------------------------------------------------------------------ trophées online / non obtenables
UNOBTAINABLE = re.compile(
    r"plus (?:possible|jamais possible) d'obtenir|n'est plus (?:possible|obtenable|réalisable|faisable)"
    r"|ne peut plus être (?:obtenu|réalisé|débloqué)|(?:devenu|désormais|maintenant) (?:impossible|irréalisable)"
    r"|impossible à (?:obtenir|réaliser|débloquer)|plus obtenable|non obtenable|inobtenable|irréalisable"
    r"|serveurs?[^.!]{0,60}(?:fermés?|fermeture|coupés?|arrêtés?)"
    r"|unobtainable|no longer (?:obtainable|possible|available)|servers?[^.!]{0,40}(?:shut ?down|closed|offline)",
    re.I)


def extract_flags(raw_html: str, names: dict[int, str], slug_map: dict[str, int] | None = None) -> dict[int, dict]:
    """Trophées online / devenus impossibles, d'après un guide PSTHC (ou PSNProfiles).

    Retourne {id: {"online": bool, "unobtainable": bool, "note": str}} pour les trophées concernés.
    Sur PSTHC, l'icône « Trophée online » marque les trophées en ligne, et le guide écrit en rouge
    quand un trophée n'est plus réalisable (serveurs fermés…)."""
    out: dict[int, dict] = {}
    by_name = {_norm(n): tid for tid, n in names.items() if n}
    blocks = re.split(r'(?=<div class="guide_trophy")', raw_html) if "guide_trophy" in raw_html else []
    rows = [] if blocks else list_entries(raw_html)
    if rows:
        # page liste (PSNProfiles…) : on ne lit QUE les lignes du tableau des trophées, jamais la
        # barre latérale (sujets du forum, commentaires) qui parle parfois d'un autre problème
        pos = map_by_position(rows, names) or {}
        for e in rows:
            tid = by_name.get(_norm(e["title"]), pos.get(e["slug"]))
            if tid is None:
                continue
            seg = _marked(re.split(r"(?i)</tr>", e["html"])[0]).replace("¦", " ")  # la ligne seule
            u = UNOBTAINABLE.search(seg)
            if u:
                out[tid] = {"online": False, "unobtainable": True,
                            "note": re.sub(r"\s+", " ", seg[max(0, u.start() - 60):u.end() + 60]).strip()}
        return out
    if not blocks:
        # texte brut ou autre site : un bloc = d'un nom de trophée au suivant
        marked = _marked(raw_html)
        pos = sorted((m.start(), tid) for n, tid in by_name.items()
                     for m in [re.search(r"¦\s*" + re.escape(n) + r"\s*¦", marked)] if m)
        for k, (p, tid) in enumerate(pos):
            seg = marked[p:pos[k + 1][0] if k + 1 < len(pos) else p + 3000]
            u = UNOBTAINABLE.search(seg)
            if u:
                out[tid] = {"online": False, "unobtainable": True, "note": seg[max(0, u.start() - 60):u.end() + 60].replace("¦", " ").strip()}
        return out
    # en-tête du guide (ligne de conduite) : annonce qui concerne tout le jeu / le platine
    head = re.sub(r'(?is)<img[^>]*alt="\(?([^")]*)\)?"[^>]*>', r" \1 ", blocks[0])  # icône (Platine) → « Platine »
    head = re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", head))))
    u = UNOBTAINABLE.search(head)
    if u:
        note = head[max(0, u.start() - 120):u.end() + 60].strip()
        out["jeu"] = {"note": note,
                      "platine": bool(re.search(r"platine|platinum", head[max(0, u.start() - 200):u.end() + 40], re.I)),
                      "serveurs": bool(re.search(r"serveur|server|en ligne|online", note, re.I))}
    for b in blocks[1:]:
        h4 = re.search(r"(?is)<h4>(.*?)</h4>", b)
        if not h4:
            continue
        title = _norm(html.unescape(re.sub(r"(?s)<[^>]+>", " ", h4.group(1))))
        tid = by_name.get(title)
        if slug_map:
            sl = re.search(r'href="[^"]*/trophee/(?:[^"?]*/)?([^"/?]+)', h4.group(1))
            if sl and sl.group(1) in slug_map:
                tid = slug_map[sl.group(1)]
        if tid is None:
            continue
        online = bool(re.search(r"ico_online|trophy-online|Trophée online", h4.group(1), re.I))
        text = html.unescape(re.sub(r"(?s)<[^>]+>", " ", b))
        u = UNOBTAINABLE.search(text)
        if online or u:
            note = re.sub(r"\s+", " ", text[max(0, u.start() - 80):u.end() + 80]).strip() if u else ""
            out[tid] = {"online": online, "unobtainable": bool(u), "note": note}
    return out



# ------------------------------------------------------------------ correspondance par position / par lien
def list_entries(raw_html: str) -> list[dict]:
    """Lignes de trophées d'une page liste (PSTHC ou PSNProfiles), dans l'ordre de la page.
    [{"slug": ..., "title": ..., "pct": float|None}] — la page PSTHC est triée « ordre console »."""
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", raw_html)
    out = []
    if "guide_trophy" in raw:
        for b in re.split(r'(?=<div class="guide_trophy")', raw)[1:]:
            a = re.search(r'(?is)<h4>.*?<a[^>]*href="([^"]*/trophee/[^"]+)"[^>]*>(.*?)</a>', b)
            if not a:
                continue
            pct = PCT.search(html.unescape(re.sub(r"(?s)<[^>]+>", " ", b)))
            dm = re.search(r'(?is)<p[^>]*class="[^"]*guide_trophy_description[^"]*"[^>]*>(.*?)</p>', b)
            desc = re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", dm.group(1)))).strip() if dm else None
            out.append({"slug": a.group(1).split("?")[0].rsplit("/", 1)[-1],
                        "title": re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", a.group(2)))).strip(),
                        "pct": float(pct.group(1).replace(",", ".")) if pct else None, "desc": desc, "html": b})
        return out
    for row in re.split(r"(?i)(?=<tr[\s>])", raw)[1:]:
        a = re.search(r'(?is)<a[^>]*class="title"[^>]*href="([^"]*/trophy/[^"]+)"[^>]*>(.*?)</a>', row) or \
            re.search(r'(?is)<a[^>]*href="([^"]*/trophy/[^"]+)"[^>]*class="title"[^>]*>(.*?)</a>', row)
        if not a:
            continue
        txt = _marked(row)
        p = PCT_ALONE.search(txt) or PCT.search(txt)
        out.append({"slug": a.group(1).split("?")[0].rsplit("/", 1)[-1], "title": html.unescape(re.sub(r"<[^>]+>", "", a.group(2))).strip(),
                    "pct": float(p.group(1).replace(",", ".")) if p else None, "html": row})
    return out


def map_by_position(entries: list[dict], names: dict[int, str]) -> dict[str, int] | None:
    """Si la page liste a exactement autant de trophées que le set, on associe par position
    (utile quand la langue diffère : console en anglais, PSTHC en français).
    Vérifie que les noms identiques dans les deux langues tombent bien au même endroit."""
    ids = sorted(names)
    if len(entries) != len(ids):
        return None
    clash = ok = 0
    for e, tid in zip(entries, ids):
        same = [i for i, n in names.items() if _norm(n) == _norm(e["title"])]
        if same:
            if tid in same:
                ok += 1
            else:
                clash += 1
    if clash > max(1, ok // 4):
        return None
    return {e["slug"]: tid for e, tid in zip(entries, ids)}


def extract_texts(raw_html: str, names: dict[int, str]) -> dict[int, tuple[str, str]]:
    """Noms + descriptions des trophées sur la liste PSTHC (en français), associés aux ID du set.
    Par position (même ordre que la console) quand le nombre de trophées est le même,
    sinon par nom identique. Retourne {id: (nom, description)}."""
    entries = [e for e in list_entries(raw_html) if e.get("desc") is not None and e["title"]]
    if not entries:
        return {}
    sm = map_by_position(entries, names)
    if sm:
        return {sm[e["slug"]]: (e["title"], e["desc"]) for e in entries}
    by = {_norm(n): i for i, n in names.items()}
    return {by[_norm(e["title"])]: (e["title"], e["desc"]) for e in entries if _norm(e["title"]) in by}
