"""Lecture de TROPHY.TRP (PS4, /user/trophy/conf/<NPWR>/) : en-tête DCA24D00, table d'entrées de 0x40 octets
(nom 32, offset u64, taille u64, drapeaux u32). Les .ESFM (textes) sont chiffrés, les .PNG sont en clair."""
from __future__ import annotations

import os
import struct

MAGIC = 0xDCA24D00


def list_entries(data: bytes) -> list[tuple[str, int, int, int]]:
    magic, _ver, _size, count, esize = struct.unpack(">IIQII", data[:24])
    if magic != MAGIC:
        raise ValueError("pas un fichier TROPHY.TRP")
    out = []
    for i in range(count):
        e = data[0x60 + i * esize:0x60 + (i + 1) * esize]
        name = e[:32].split(b"\0")[0].decode(errors="replace")
        off, size = struct.unpack(">QQ", e[32:48])
        flags = struct.unpack(">I", e[48:52])[0]
        out.append((name, off, size, flags))
    return out


def extract_png(trp_path: str, dest: str) -> int:
    """Extrait les images (ICON0, TROPxxx, GRxxx) du TROPHY.TRP vers `dest`. Retourne leur nombre."""
    data = open(trp_path, "rb").read()
    os.makedirs(dest, exist_ok=True)
    n = 0
    for name, off, size, _fl in list_entries(data):
        blob = data[off:off + size]
        if name.upper().endswith(".PNG") and blob[:4] == b"\x89PNG":
            with open(os.path.join(dest, name.upper()), "wb") as f:
                f.write(blob)
            n += 1
    return n
