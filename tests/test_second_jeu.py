"""Deuxième jeu (The Binding of Isaac: Rebirth, NPWR06922_00), 2 trophées obtenus EN JEU sur console.
On reproduit chaque déblocage avec unlock() : tous les octets doivent être identiques, sauf ceux que la
console tire elle-même et qu'on ne peut pas connaître (fractions de seconde, heure de lancement du jeu,
4 octets du journal)."""
import os
import shutil

import pytest

from ps4trophy.trp import PS4TrophySet, from_ts

D = os.path.join(os.path.dirname(__file__), "..", "exemples", "Binding_of_Isaac_NPWR06922_00")
CAS = [("0_avant", "1_apres_trophee_49_en_jeu", 49), ("1_apres_trophee_49_en_jeu", "2_apres_trophee_69_en_jeu", 69)]


def _libres(s: PS4TrophySet, tid: int):
    """Plages d'octets que la console remplit avec des valeurs imprévisibles pour nous."""
    T, R = s.title, s.trans
    rng = set()

    def add(off, n):
        rng.update(range(off, off + n))
    pairs_t = [T.entry(2) + 0x10, T.entry(0x800, tid) + 0x10, T.entry(0x600) + 0x30]
    g = s.group_of(tid)
    ge = s._group_entry(g)
    if ge is not None:
        pairs_t.append(ge + 0x10)
    for p in pairs_t:
        add(p + 8, 8)                      # 2e moitié d'une paire de dates : µs tirées par la console
    add(T.entry(0x600) + 0x20, 16)         # heure de lancement du jeu (session)
    n = R.u32(R.entry(0x100) + 0x34) - 1
    j = R.entry(0x200, n)
    add(j + 60, 4)                         # 4 octets inconnus du journal
    add(j + 72, 8)                         # 2e moitié de la paire du journal
    add(R.entry(2) + 0x18, 8)
    return rng


@pytest.mark.parametrize("avant,apres,tid", CAS)
def test_reproduction_octet_par_octet(tmp_path, avant, apres, tid):
    shutil.copytree(os.path.join(D, avant), tmp_path / "s")
    s, ref = PS4TrophySet(str(tmp_path / "s")), PS4TrophySet(os.path.join(D, apres))
    j = ref.trans.entry(0x200, ref.trans.u32(ref.trans.entry(0x100) + 0x34) - 1)
    s.unlock(tid, from_ts(ref.trans.u64(j + 64)))
    s.save(str(tmp_path / "o"))
    out = PS4TrophySet(str(tmp_path / "o"))
    for nom, a, b, libres in (("TRPTITLE", out.title.d, ref.title.d, _libres(ref, tid)),
                              ("TRPTRANS", out.trans.d, ref.trans.d, _libres(ref, tid))):
        assert len(a) == len(b)
        diff = [i for i in range(len(b)) if a[i] != b[i]]
        hors = [hex(i) for i in diff if i not in libres]
        assert not hors, f"{nom} : octets différents hors des champs imprévisibles : {hors[:10]}"
    assert not out.repair_bits() and out.progress() == ref.progress()
    assert [t["id"] for t in out.trophies() if t["unlocked"]] == [t["id"] for t in ref.trophies() if t["unlocked"]]


def test_quatre_octets_du_journal_observations():
    """Relevé des 27 valeurs réelles : multiples de 0x10 avec le bit 4 à 1, dans une plage étroite, identiques
    pour des déblocages rapprochés d'une même session. Ce test documente l'observation, il ne l'explique pas."""
    s = PS4TrophySet(os.path.join(D, "2_apres_trophee_69_en_jeu"))
    R = s.trans
    vals = [R.u32(R.entry(0x200, i) + 60) for i in range(1, R.u32(R.entry(0x100) + 0x34))]
    assert len(vals) == 27
    assert all(v % 0x20 == 0x10 for v in vals)
    assert all(0x81000000 <= v < 0x83000000 for v in vals)
    assert len(set(vals)) < len(vals)  # des valeurs répétées
