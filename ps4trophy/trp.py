"""Trophées PS4 : lecture et déblocage dans les fichiers déchiffrés exportés par Apollo.

Fichiers (Apollo → Trophies → « Export decrypted trophy files ») :
  TRPTITLE.DAT  état des trophées (équivalent de TROPUSR.DAT sur PS3)
  TRPTRANS.DAT  journal des déblocages (équivalent de TROPTRNS.DAT)

Format établi en comparant deux exports du même set (NPWR13087_00) avant / après un trophée obtenu
en jeu : aucune signature interne ne change, seules les zones ci-dessous bougent. L'intégrité est
assurée par le conteneur chiffré trophy.img, qu'Apollo reconstruit à l'import.

Fichier = en-tête (magic, version, nb de blocs) + table de blocs (type, taille, nb, offset)
+ blocs ; chaque entrée de bloc = en-tête de 16 octets + données. Dates = microsecondes depuis
l'an 1 (big-endian), toujours par paire : (seconde ronde, même instant + ~1 s avec µs).

Usage hors ligne uniquement : TRPTRANS.DAT est la file que la console envoie au PSN.
"""
from __future__ import annotations

import datetime as dt
import os
import random
import struct

EPOCH = dt.datetime(1, 1, 1)
GRADES = {1: "Platine", 2: "Or", 3: "Argent", 4: "Bronze"}
POINTS = {1: 0, 2: 90, 3: 30, 4: 15}  # progression PS4 : points, DLC compris, platine à 0 (40 jeux sur 40)


def to_ts(d: dt.datetime) -> int:
    if d.tzinfo:
        d = d.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return (d - EPOCH) // dt.timedelta(microseconds=1)


def from_ts(v: int):
    if not v or v >= 1 << 62:
        return None
    return (EPOCH + dt.timedelta(microseconds=v)).replace(tzinfo=dt.timezone.utc)


def set_bit(buf, off: int, k: int):
    buf[off + k // 8] |= 1 << (k % 8)


def ts_pair(d: dt.datetime) -> bytes:
    """La console écrit (heure à la seconde, heure ~1 s plus tard avec les µs)."""
    a = to_ts(d.replace(microsecond=0))
    b = a + random.randint(400_000, 1_900_000)
    return struct.pack(">QQ", a, b)


class DatFile:
    def __init__(self, path: str):
        self.path = path
        self.d = bytearray(open(path, "rb").read())
        name = os.path.basename(path)
        if len(self.d) < 0x30:
            raise ValueError(f"{name} : fichier vide ou tronqué ({len(self.d)} octets)")
        n = struct.unpack(">I", self.d[8:12])[0]
        if not 1 <= n <= 64 or 0x30 + n * 0x20 > len(self.d):
            raise ValueError(f"{name} : en-tête invalide (fichier chiffré, tronqué ou d'un autre type)")
        self.blocks = {}
        for i in range(n):
            t, size, _, count, off = struct.unpack(">IIIIQ", self.d[0x30 + i * 0x20:0x30 + i * 0x20 + 24])
            if off + count * (size + 16) > len(self.d):
                raise ValueError(f"{name} : fichier tronqué (bloc {t:#x} dépasse la fin du fichier)")
            self.blocks[t] = (size, count, off)

    def entry(self, t: int, k: int = 0) -> int:
        """Offset des DONNÉES de l'entrée k du bloc t."""
        size, count, off = self.blocks[t]
        if k >= count:
            raise IndexError(f"bloc {t:#x} : entrée {k} / {count}")
        return off + k * (size + 16) + 16

    def u32(self, o):
        return struct.unpack(">I", self.d[o:o + 4])[0]

    def set_u32(self, o, v):
        self.d[o:o + 4] = struct.pack(">I", v)

    def u64(self, o):
        return struct.unpack(">Q", self.d[o:o + 8])[0]

    def set_u64(self, o, v):
        self.d[o:o + 8] = struct.pack(">Q", v)

    def save(self, path: str | None = None):
        open(path or self.path, "wb").write(bytes(self.d))


class PS4TrophySet:
    def __init__(self, folder: str):
        self.folder = folder
        self.title = DatFile(os.path.join(folder, "TRPTITLE.DAT"))
        self.trans = DatFile(os.path.join(folder, "TRPTRANS.DAT"))
        for f, need in ((self.title, (0x2, 0x200, 0x300, 0x500, 0x600, 0x700, 0x800)), (self.trans, (0x2, 0x100, 0x200))):
            miss = [hex(t) for t in need if t not in f.blocks]
            if miss:
                raise ValueError(f"{os.path.basename(f.path)} : blocs manquants {', '.join(miss)} "
                                 "(fichiers inversés, chiffrés ou d'un autre format)")
        if self.title.blocks[0x500][1] != self.title.blocks[0x800][1]:
            raise ValueError("TRPTITLE.DAT : nombre de trophées incohérent entre les blocs 0x500 et 0x800")
        o = self.title.entry(0x300)
        self.np_id = bytes(self.title.d[o:o + 16]).split(b"\0")[0].decode()
        o = self.title.entry(0x200)
        self.title_id = bytes(self.title.d[o:o + 16]).split(b"\0")[0].decode()  # CUSAxxxxx_00

    # -------------------------------------------------------------- compte
    @property
    def account_id(self) -> int:
        """ID du compte PSN (8 octets, bloc 2 +0x20 dans les deux fichiers)."""
        return self.title.u64(self.title.entry(2) + 0x20)

    def set_account(self, account_id: int):
        """Passe le set sur un autre compte (équivalent PS4 de « adapter à mon compte »)."""
        for f in (self.title, self.trans):
            f.set_u64(f.entry(2) + 0x20, account_id)

    # -------------------------------------------------------------- lecture
    @property
    def count(self) -> int:
        return self.title.blocks[0x500][1]

    def trophies(self) -> list[dict]:
        out = []
        for k in range(self.count):
            o = self.title.entry(0x500, k)
            tid, grade, hidden = self.title.u32(o), self.title.u32(o + 4), self.title.u32(o + 8)
            u = self.title.entry(0x800, k)
            unlocked = self.title.u32(u + 4) == 1
            out.append({"id": tid, "grade": grade, "type": GRADES.get(grade, "?"), "hidden": bool(hidden),
                        "unlocked": unlocked, "date": from_ts(self.title.u64(u + 16)) if unlocked else None})
        return out

    def group_of(self, k: int) -> int:
        """Groupe du trophée (fiche 0x500 +0x14) : -1 = jeu de base, sinon n° du pack."""
        return struct.unpack(">i", self.title.d[self.title.entry(0x500, k) + 0x14:self.title.entry(0x500, k) + 0x18])[0]

    def _group_entry(self, gid: int) -> int:
        size, count, _ = self.title.blocks[0x700]
        for j in range(count):
            o = self.title.entry(0x700, j)
            if struct.unpack(">i", self.title.d[o:o + 4])[0] == gid:
                return o
        return self.title.entry(0x700, 0)

    def unlocked_bits(self) -> int:
        """Bitset des trophées obtenus (0x600 +0x60, 16 octets, bit k = octet k//8, bit k%8).
        C'est ce que la console relit pour ses compteurs : il doit suivre les fiches 0x800."""
        o = self.title.entry(0x600) + 0x60
        return int.from_bytes(bytes(self.title.d[o:o + 16]), "little")

    def repair_bits(self) -> bool:
        """Recalcule les bitsets (0x600 et chaque groupe 0x700) à partir des fiches 0x800.
        Renvoie True si quelque chose a changé."""
        T = self.title
        before = bytes(T.d)
        s = T.entry(0x600) + 0x60
        T.d[s:s + 16] = bytes(16)
        size, count, _ = T.blocks[0x700]
        for j in range(count):
            o = T.entry(0x700, j) + 0x20
            T.d[o:o + 16] = bytes(16)
        for k, t in enumerate(self.trophies()):
            if t["unlocked"]:
                set_bit(T.d, s, t["id"])
                set_bit(T.d, self._group_entry(self.group_of(k)) + 0x20, t["id"])
        return bytes(T.d) != before

    def progress(self) -> int:
        tr = self.trophies()
        tot = sum(POINTS.get(t["grade"], 0) for t in tr)
        got = sum(POINTS.get(t["grade"], 0) for t in tr if t["unlocked"])
        return got * 100 // tot if tot else 0

    # -------------------------------------------------------------- écriture
    def unlock(self, tid: int, when: dt.datetime, session_start: dt.datetime | None = None):
        """Débloque un trophée comme le fait la console (mêmes zones, mêmes valeurs)."""
        tr = {t["id"]: (k, t) for k, t in enumerate(self.trophies())}
        if tid not in tr:
            raise KeyError(f"trophée {tid} absent (0 à {self.count - 1})")
        k, t = tr[tid]
        if t["unlocked"]:
            raise ValueError(f"trophée {tid} déjà obtenu")
        T, R = self.title, self.trans
        pair = ts_pair(when)
        # 1) fiche du trophée (bloc 0x800) : obtenu + attribut + dates
        u = T.entry(0x800, k)
        T.set_u32(u + 4, 1)
        T.set_u32(u + 8, 0x00002000)
        T.d[u + 16:u + 32] = pair
        # 2) bloc 0x600 : compteur, lancement du jeu, dernier trophée, bitset des trophées obtenus
        s = T.entry(0x600)
        T.set_u64(s, T.u64(s) + 1)
        start = session_start or (when - dt.timedelta(minutes=random.randint(4, 25)))
        if not session_start and T.u64(s + 0x30) and from_ts(T.u64(s + 0x30)) > start.astimezone(dt.timezone.utc):
            start = from_ts(T.u64(s + 0x20))  # même session que le trophée précédent
        T.d[s + 0x20:s + 0x30] = ts_pair(start)
        T.d[s + 0x30:s + 0x40] = pair
        set_bit(T.d, s + 0x60, tid)
        # 3) bloc 0x700 (une entrée par groupe : jeu de base = -1, puis les packs) : dernier trophée + bitset
        g = self._group_entry(self.group_of(k))
        T.d[g + 0x10:g + 0x20] = pair
        set_bit(T.d, g + 0x20, tid)
        # 4) bloc 2 : compteur d'écritures + date de dernière mise à jour
        h = T.entry(2)
        T.set_u64(h + 8, T.u64(h + 8) + 4)
        T.d[h + 16:h + 32] = pair
        # 5) journal TRPTRANS : nouvelle entrée « déblocage »
        c = R.entry(0x100)
        n = R.u32(c + 0x34)
        e = R.entry(0x200, n)
        R.set_u32(e, n)
        R.set_u32(e + 4, 2)  # 2 = trophée obtenu (1 = installation)
        R.d[e + 32:e + 48] = self.title_id.encode().ljust(16, b"\0")
        R.set_u32(e + 48, tid)
        R.set_u32(e + 52, t["grade"])
        R.set_u32(e + 56, 0x00002000)
        R.d[e + 60:e + 64] = os.urandom(4)  # identifiant de transaction (rôle inconnu, pas vérifié localement ?)
        R.d[e + 64:e + 80] = pair
        R.set_u32(c + 0x34, n + 1)
        r2 = R.entry(2)
        R.set_u64(r2 + 8, R.u64(r2 + 8) + 4)
        R.d[r2 + 16:r2 + 32] = pair
        return pair

    def save(self, folder: str | None = None):
        folder = folder or self.folder
        os.makedirs(folder, exist_ok=True)
        self.title.save(os.path.join(folder, "TRPTITLE.DAT"))
        self.trans.save(os.path.join(folder, "TRPTRANS.DAT"))


if __name__ == "__main__":
    import sys
    ts = PS4TrophySet(sys.argv[1])
    print(ts.np_id, ts.title_id, f"compte {ts.account_id:016x}", f"progression {ts.progress()} %")
    for t in ts.trophies():
        print(f"{t['id']:3} {t['type']:8} {'caché ' if t['hidden'] else '      '}"
              f"{t['date'].astimezone().strftime('%d/%m/%Y %H:%M:%S') if t['date'] else '—'}")
