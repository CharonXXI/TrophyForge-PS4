"""Vérifie que le code reproduit à l'octet près ce qu'écrit la PS4 (A Way Out, trophée n°1 obtenu en jeu)."""
import datetime as dt, os, shutil, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from ps4trophy import trp, db
DATA = os.path.join(HERE, "..", "exemples", "A_Way_Out_NPWR13087_00")


def test_reproduction_exacte(tmp_path):
    shutil.copytree(os.path.join(DATA, "1_export_initial"), tmp_path / "s")
    seq = [bytes.fromhex("00e32275c68d83c000e32275c6a36d41"), bytes.fromhex("00e32275ae3bedc000e32275ae5d0669")]
    old_pair, old_rand = trp.ts_pair, trp.os.urandom
    trp.ts_pair = lambda d: seq.pop(0)
    trp.os.urandom = lambda n: bytes.fromhex("814e4850")
    try:
        ts = trp.PS4TrophySet(str(tmp_path / "s"))
        ts.unlock(1, dt.datetime(2026, 12, 12, 21, 49, 11), session_start=dt.datetime(2026, 12, 12, 21, 42, 23))
        ts.save()
    finally:
        trp.ts_pair, trp.os.urandom = old_pair, old_rand
    for f in ("TRPTITLE.DAT", "TRPTRANS.DAT"):
        assert open(tmp_path / "s" / f, "rb").read() == open(os.path.join(DATA, "2_apres_trophee1_en_jeu", f), "rb").read()


def test_compte(tmp_path):
    shutil.copytree(os.path.join(DATA, "1_export_initial"), tmp_path / "s")
    ts = trp.PS4TrophySet(str(tmp_path / "s"))
    assert ts.account_id == 0x0123456789ABCDEF
    ts.set_account(0x1122334455667788)
    ts.save()
    ts2 = trp.PS4TrophySet(str(tmp_path / "s"))
    assert ts2.account_id == 0x1122334455667788
    assert ts2.trans.u64(ts2.trans.entry(2) + 0x20) == 0x1122334455667788


def test_base(tmp_path):
    src = os.path.join(DATA, "4_export_apres_import")
    shutil.copy(os.path.join(src, "trophy_local.db"), tmp_path / "t.db")
    r = db.sync_db(str(tmp_path / "t.db"), trp.PS4TrophySet(src))
    assert r == {"jeu": "NPWR13087_00", "progression": 11, "obtenus": 2, "integrite": "ok"}


def test_coherence_base():
    p = os.path.join(DATA, "4_export_apres_import", "trophy_local.db")
    assert db.check_counts(p) == []


def test_bitset_suit_les_fiches(tmp_path):
    """Le bitset 0x600 (relu par la console pour ses compteurs) doit suivre les trophées obtenus."""
    shutil.copytree(os.path.join(DATA, "2_apres_trophee1_en_jeu"), tmp_path / "s")
    ts = trp.PS4TrophySet(str(tmp_path / "s"))
    assert ts.unlocked_bits() == 0b10                  # écrit par la console : trophée n°1
    ts.unlock(2, dt.datetime(2026, 12, 12, 21, 57, 46))
    assert ts.unlocked_bits() == 0b110                 # n°1 + n°2, PAS le platine (bit 0)
    assert not ts.repair_bits()
