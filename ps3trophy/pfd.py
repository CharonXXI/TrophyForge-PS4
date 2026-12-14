"""Lecture, vérification et re-signature de PARAM.PFD (dossiers de trophées PS3).

Port Python de pfdtool (flatz, 2012), d'après le code de bucanero/pfd_sfo_tools.
Les fichiers de trophées ne sont pas chiffrés : seule la signature (hashes
HMAC-SHA1) doit être recalculée après modification de TROPUSR.DAT / TROPTRNS.DAT.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

# Clés publiques de la scène PS3 (identiques au global.conf de pfdtool).
SYSCON_MANAGER_KEY = bytes.fromhex("D413B89663E1FE9F75143D3BB4565274")
KEYGEN_KEY = bytes.fromhex("6B1ACEA246B745FD8F93763B920594CD53483B82")
TROPHY_PARAM_SFO_KEY = bytes.fromhex("5D5B647917024E9BB8D330486B996E795D7F4392")
FILE_KEYS = {
    "TROPSYS.DAT": bytes.fromhex("B080C40FF358643689281736A6BF15892CFEA436"),
    "TROPUSR.DAT": bytes.fromhex("8711EFF406913F0937F115FAB23DE1A9897A789A"),
    "TROPTRNS.DAT": bytes.fromhex("91EE81555ACC1C4FB5AAE5462CFE1C62A4AF36A5"),
    "TROPCONF.SFM": bytes.fromhex("E2ED33C71C444EEBC1E23D635AD8E82F4ECA4E94"),
    "PARAM.SFO": TROPHY_PARAM_SFO_KEY,
}

MAGIC = 0x50464442
HEADER_KEY_OFF = 16
SIG_OFF = 32
SIG_SIZE = 64
HT_OFF = 96
ENTRY_SIZE = 272
NAME_SIZE = 65
ENTRY_DATA_SIZE = 192  # clé + hashes + padding + taille


def _uid_key(user_id: bytes) -> bytes:
    if len(user_id) != 8:
        raise ValueError("Le n° de profil doit faire 8 caractères (ex. 00000001)")
    k, j = bytearray(20), 0
    for i in range(20):
        if i == 3:
            k[i] = 11
        elif i == 7:
            k[i] = 14
        else:
            k[i] = user_id[j % 8]
            j += 1
    return bytes(k)


def _cid2_key(console_id: bytes) -> bytes:
    k, j = bytearray(20), 0
    for i in range(20):
        if i in (4, 8, 9, 10):
            k[i] = {4: 11, 8: 10, 9: 14, 10: 15}[i]
        else:
            k[i] = console_id[j]
            j += 1
    return bytes(k)


# IDPS de la console (16 octets) : la PS3 vérifie le hash « DHK_CID2 » de PARAM.SFO avec. Réglé par l'appli.
CONSOLE_ID: bytes | None = None


def parse_idps(txt: str) -> bytes:
    h = "".join(c for c in (txt or "") if c in "0123456789abcdefABCDEF")
    if len(h) != 32:
        raise ValueError("L'IDPS doit faire 32 caractères hexadécimaux (16 octets)")
    return bytes.fromhex(h)


class PFDError(Exception):
    pass


def _aes_cbc(key: bytes, iv: bytes, data: bytes, encrypt: bool) -> bytes:
    c = Cipher(algorithms.AES(key), modes.CBC(iv))
    op = c.encryptor() if encrypt else c.decryptor()
    return op.update(data) + op.finalize()


def _hmac(key: bytes, data: bytes) -> bytes:
    return hmac.new(key, data, hashlib.sha1).digest()


class PFD:
    def __init__(self, folder: str):
        self.folder = folder
        self.path = os.path.join(folder, "PARAM.PFD")
        with open(self.path, "rb") as f:
            self.data = bytearray(f.read())
        magic, self.version = struct.unpack(">QQ", self.data[:16])
        if magic != MAGIC or self.version not in (3, 4):
            raise PFDError("PARAM.PFD invalide")
        hk = bytes(self.data[HEADER_KEY_OFF:SIG_OFF])
        sig = _aes_cbc(SYSCON_MANAGER_KEY, hk, bytes(self.data[SIG_OFF:SIG_OFF + SIG_SIZE]), False)
        self.sig = bytearray(sig)  # bottom(20) top(20) hash_key(20) pad(4)
        hash_key = bytes(sig[40:60])
        self.real_key = _hmac(KEYGEN_KEY, hash_key) if self.version == 4 else hash_key
        self.capacity, self.num_reserved, self.num_used = struct.unpack(">QQQ", self.data[HT_OFF:HT_OFF + 24])
        self.entry_off = HT_OFF + 24 + self.capacity * 8
        self.esig_off = self.entry_off + self.num_reserved * ENTRY_SIZE

    # --- structure -------------------------------------------------------
    def _ht(self, i: int) -> int:
        return struct.unpack(">Q", self.data[HT_OFF + 24 + i * 8:HT_OFF + 32 + i * 8])[0]

    def _entry(self, i: int) -> int:
        return self.entry_off + i * ENTRY_SIZE

    def entry_name(self, i: int) -> str:
        o = self._entry(i) + 8
        return bytes(self.data[o:o + NAME_SIZE]).split(b"\0")[0].decode()

    def names(self) -> list[str]:
        return [self.entry_name(i) for i in range(self.num_used)]

    def _slot(self, name: str) -> int:
        h = 0
        for c in name.encode():
            h = ((h << 5) - h + c) & 0xFFFFFFFFFFFFFFFF
        return h % self.capacity

    def _file_hash_off(self, i: int, kind: int) -> int:
        return self._entry(i) + 8 + NAME_SIZE + 7 + 64 + kind * 20

    def _entry_chain_hash(self, slot: int) -> bytes:
        idx = self._ht(slot)
        m = hmac.new(self.real_key, digestmod=hashlib.sha1)
        while idx < self.num_reserved:
            o = self._entry(idx)
            m.update(bytes(self.data[o + 8:o + 8 + NAME_SIZE]))
            m.update(bytes(self.data[o + 80:o + 80 + ENTRY_DATA_SIZE]))
            idx = struct.unpack(">Q", self.data[o:o + 8])[0]
        return m.digest()

    def _top(self) -> bytes:
        return _hmac(self.real_key, bytes(self.data[HT_OFF:HT_OFF + 24 + self.capacity * 8]))

    def _bottom(self) -> bytes:
        return _hmac(self.real_key, bytes(self.data[self.esig_off:self.esig_off + self.capacity * 20]))

    def _file_hmac(self, name: str) -> bytes | None:
        key = FILE_KEYS.get(name.upper())
        p = os.path.join(self.folder, name)
        if key is None or not os.path.exists(p):
            return None
        with open(p, "rb") as f:
            return _hmac(key, f.read())

    # --- API -------------------------------------------------------------
    def verify(self) -> dict[str, bool]:
        """Vérifie tout ce qui peut l'être sans les identifiants de la console."""
        res = {"structure (top)": self._top() == bytes(self.sig[20:40]),
               "structure (bottom)": self._bottom() == bytes(self.sig[0:20])}
        for i in range(self.num_used):
            n = self.entry_name(i)
            slot = self._slot(n)
            o = self.esig_off + slot * 20
            res[f"entrée {n}"] = self._entry_chain_hash(slot) == bytes(self.data[o:o + 20])
            h = self._file_hmac(n)
            if h is not None:
                o = self._file_hash_off(i, 0)
                res[f"fichier {n}"] = h == bytes(self.data[o:o + 20])
        return res

    def resign(self, files=("TROPUSR.DAT", "TROPTRNS.DAT"), sfo_user_id: str | None = None,
               console_id: bytes | None = None) -> None:
        """Recalcule les hashes des fichiers modifiés puis toute la chaîne de signature.
        PARAM.SFO n'est re-signé que si sfo_user_id est donné (n° de profil, ex. "00000001").
        Les sets partagés en ligne sont signés avec un ID console nul, que le CFW accepte."""
        if console_id is None:
            console_id = CONSOLE_ID or b"\0" * 16
        wanted = {f.upper() for f in files}
        if sfo_user_id is not None:
            i = self._index_of("PARAM.SFO")
            sfo = open(os.path.join(self.folder, "PARAM.SFO"), "rb").read()
            for kind, key in ((0, TROPHY_PARAM_SFO_KEY), (2, _cid2_key(console_id)),
                              (3, _uid_key(sfo_user_id.encode()))):
                o = self._file_hash_off(i, kind)
                self.data[o:o + 20] = _hmac(key, sfo)
        for i in range(self.num_used):
            n = self.entry_name(i)
            if n.upper() in wanted:
                h = self._file_hmac(n)
                if h is None:
                    raise PFDError(f"{n} introuvable")
                o = self._file_hash_off(i, 0)
                self.data[o:o + 20] = h
                so = self._entry(i) + ENTRY_SIZE - 8
                self.data[so:so + 8] = struct.pack(">Q", os.path.getsize(os.path.join(self.folder, n)))
        empty = _hmac(self.real_key, b"")
        for s in range(self.capacity):
            if self._ht(s) >= self.capacity:
                o = self.esig_off + s * 20
                self.data[o:o + 20] = empty
        for i in range(self.num_used):
            s = self._slot(self.entry_name(i))
            o = self.esig_off + s * 20
            self.data[o:o + 20] = self._entry_chain_hash(s)
        self.sig[0:20] = self._bottom()
        self.sig[20:40] = self._top()

    # --- identifiant console ----------------------------------------------
    def _sfo_hash(self, kind: int) -> bytes:
        i = self._index_of("PARAM.SFO")
        o = self._file_hash_off(i, kind)
        return bytes(self.data[o:o + 20])

    def console_signed(self) -> bool:
        """True si PARAM.SFO a été signé par une vraie console (hash DHK_CID2 ≠ ID console nul)."""
        sfo = open(os.path.join(self.folder, "PARAM.SFO"), "rb").read()
        h = self._sfo_hash(2)
        return h != b"\0" * 20 and h != _hmac(_cid2_key(b"\0" * 16), sfo)

    def matches_console(self, console_id: bytes) -> bool:
        """True si PARAM.SFO est signé pour cette console (permet de vérifier un IDPS)."""
        sfo = open(os.path.join(self.folder, "PARAM.SFO"), "rb").read()
        return self._sfo_hash(2) == _hmac(_cid2_key(console_id), sfo)

    # --- chiffrement des fichiers (TROPTRNS.DAT est chiffré) ---------------
    def _index_of(self, name: str) -> int:
        for i in range(self.num_used):
            if self.entry_name(i).upper() == name.upper():
                return i
        raise PFDError(f"{name} absent de PARAM.PFD")

    def _entry_key(self, i: int) -> bytes:
        name = self.entry_name(i).upper()
        hk = FILE_KEYS.get(name)
        if hk is None:
            raise PFDError(f"Pas de clé connue pour {name}")
        o = self._entry(i) + 80
        enc = bytes(self.data[o:o + 64])
        return _aes_cbc(SYSCON_MANAGER_KEY, hk[:16], enc, False)[:16]

    @staticmethod
    def _xts_like(key: bytes, data: bytes, encrypt: bool) -> bytes:
        ecb = Cipher(algorithms.AES(key), modes.ECB())
        n = len(data) // 16
        ctr_in = b"".join(struct.pack(">QQ", i, 0) for i in range(n))
        e = ecb.encryptor()
        ctr = e.update(ctr_in) + e.finalize()
        if encrypt:
            x = bytes(a ^ b for a, b in zip(data, ctr))
            e = ecb.encryptor()
            return e.update(x) + e.finalize()
        d = ecb.decryptor()
        y = d.update(data) + d.finalize()
        return bytes(a ^ b for a, b in zip(y, ctr))

    def is_encrypted(self, name: str) -> bool:
        """Heuristique : les fichiers de trophées en clair commencent par 818F54AD."""
        with open(os.path.join(self.folder, name), "rb") as f:
            return f.read(4) != b"\x81\x8f\x54\xad"

    def decrypt_file(self, name: str) -> bytes:
        i = self._index_of(name)
        size = struct.unpack(">Q", self.data[self._entry(i) + ENTRY_SIZE - 8:self._entry(i) + ENTRY_SIZE])[0]
        with open(os.path.join(self.folder, name), "rb") as f:
            raw = f.read()
        raw = raw[:len(raw) - len(raw) % 16]
        return self._xts_like(self._entry_key(i), raw, False)[:size]

    def encrypt_bytes(self, name: str, plain: bytes) -> bytes:
        i = self._index_of(name)
        pad = (-len(plain)) % 16
        enc = self._xts_like(self._entry_key(i), plain + b"\0" * pad, True)
        so = self._entry(i) + ENTRY_SIZE - 8
        self.data[so:so + 8] = struct.pack(">Q", len(plain))
        return enc

    def save(self) -> None:
        hk = bytes(self.data[HEADER_KEY_OFF:SIG_OFF])
        self.data[SIG_OFF:SIG_OFF + SIG_SIZE] = _aes_cbc(SYSCON_MANAGER_KEY, hk, bytes(self.sig), True)
        with open(self.path, "wb") as f:
            f.write(self.data)
