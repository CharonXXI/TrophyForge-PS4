"""Index des listes de trophées d'un profil : dev_hdd0/home/XXXXXXXX/trophy/_TROPSYS_/TROPSYS.DAT.

La console n'affiche que les listes inscrites ici (le jeu les inscrit à son premier lancement).
Le fichier est chiffré comme TROPTRNS.DAT (clé de l'entrée de PARAM.PFD) et a le même format
d'enregistrements que TROPUSR.DAT (magic 818F54AD) :
  type 1, 3 : en-têtes      type 2 : date de dernière mise à jour (µs depuis 0001-01-01)
  type 0x100 (80 octets / liste) : npcommid (16) · drapeau 01 (16) · valeur de 16 octets
  identique pour toutes les listes du profil · 32 octets nuls.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import struct

from .pfd import PFD

MAGIC = b"\x81\x8f\x54\xad"
REC = 0x100
EPOCH = dt.datetime(1, 1, 1, tzinfo=dt.timezone.utc)


class TropsysError(Exception):
    pass


def _types(d: bytes) -> list[list]:
    if d[:4] != MAGIC:
        raise TropsysError("TROPSYS.DAT illisible (mauvaise clé ?)")
    n = struct.unpack(">I", d[8:12])[0]
    return [list(struct.unpack(">iiiiqq", d[48 + i * 32:80 + i * 32])) for i in range(n)]


def listed(plain: bytes) -> list[str]:
    for tid, size, _, used, off, _ in _types(plain):
        if tid == REC:
            out = []
            for k in range(used):
                o = off + k * (16 + size) + 16
                out.append(plain[o:o + 16].split(b"\0")[0].decode())
            return out
    return []


def add_sets(plain: bytes, np_ids: list[str]) -> tuple[bytes, list[str]]:
    """Ajoute des listes à l'index (déchiffré). Retourne (nouveau contenu, listes ajoutées)."""
    d = bytearray(plain)
    types = _types(d)
    k = next((i for i, t in enumerate(types) if t[0] == REC), None)
    if k is None:
        raise TropsysError("pas de section des listes dans TROPSYS.DAT")
    tid, size, u, used, off, u2 = types[k]
    if size != 80 or off + used * 96 != len(d):
        raise TropsysError(f"format inattendu (taille {size}, {used} listes, fichier {len(d)} o)")
    have = listed(bytes(d))
    if used:
        val = bytes(d[off + 16 + 32:off + 16 + 48])  # valeur commune aux listes déjà inscrites
    else:
        raise TropsysError("aucune liste inscrite pour servir de modèle : lance d'abord un jeu une fois "
                           "sur ce profil")
    added = []
    for np in np_ids:
        np = np.upper()
        if np in have or np in added:
            continue
        if not re.fullmatch(r"NP[A-Z]{2}\d{5}_\d\d", np):
            raise TropsysError(f"identifiant de liste invalide : {np}")
        rec = struct.pack(">iiii", REC, 80, used, 0)
        rec += np.encode().ljust(16, b"\0") + b"\x01" + b"\0" * 15 + val + b"\0" * 32
        d += rec
        used += 1
        added.append(np)
    types[k][3] = used
    struct.pack_into(">iiiiqq", d, 48 + k * 32, *types[k])
    # date de mise à jour (type 2)
    for t in types:
        if t[0] == 2:
            now = (dt.datetime.now(dt.timezone.utc) - EPOCH) // dt.timedelta(microseconds=1)
            struct.pack_into(">Q", d, t[4] + 16, now)
    return bytes(d), added


def register(folder: str, np_ids: list[str]) -> list[str]:
    """Inscrit les listes dans le _TROPSYS_ local (dossier avec TROPSYS.DAT + PARAM.PFD), re-chiffre
    et re-signe. Retourne les listes ajoutées (vide si elles y étaient déjà)."""
    pfd = PFD(folder)
    plain = pfd.decrypt_file("TROPSYS.DAT") if pfd.is_encrypted("TROPSYS.DAT") else \
        open(os.path.join(folder, "TROPSYS.DAT"), "rb").read()
    new, added = add_sets(plain, np_ids)
    if not added:
        return []
    data = pfd.encrypt_bytes("TROPSYS.DAT", new) if pfd.is_encrypted("TROPSYS.DAT") else new
    with open(os.path.join(folder, "TROPSYS.DAT"), "wb") as f:
        f.write(data)
    pfd.resign(files=["TROPSYS.DAT"])
    pfd.save()
    if not all(PFD(folder).verify().values()):
        raise TropsysError("signature de _TROPSYS_ invalide après modification")
    return added
