import datetime as dt
import os
import shutil

from ps3trophy.generator import PARIS, Settings, apply, copy_timeline, generate
from ps4trophy.db import check_counts, sync_db
from ps4trophy.trp import PS4TrophySet
from ps4trophy.view import PS4View

SRC = os.path.join(os.path.dirname(__file__), "..", "exemples", "A_Way_Out_NPWR13087_00", "4_export_apres_import")


def _view(tmp_path):
    d = tmp_path / "NPWR13087_00"
    shutil.copytree(SRC, d)
    return PS4View(str(d), str(d / "trophy_local.db"))


def test_vue_et_generateur(tmp_path):
    v = _view(tmp_path)
    assert v.title == "A Way Out" and v.get(1).synced and v.platinum().id == 0
    dates = generate(v, Settings(start=dt.date(2026, 1, 5), hours=20), None, None)
    apply(v, dates)
    built = v.build()
    assert built.progress() == 100 and not built.repair_bits()
    db = str(tmp_path / "out.db")
    shutil.copy(v.db_path, db)
    sync_db(db, built)
    assert check_counts(db) == []


def test_copie_progression(tmp_path):
    v = _view(tmp_path)
    tl = {i: dt.datetime(2026, 6, 1, 20) + dt.timedelta(minutes=30 * i) for i in range(3, 15)}
    d = copy_timeline(v, tl, 1, 10)
    apply(v, d)
    plan = v.plan()
    assert [p[1] for p in plan] == sorted(p[1] for p in plan)
    assert v.get(0).time and v.get(0).time >= max(v.get(i).time for i in v.base_ids())
    ts = v.build()
    assert all(t["unlocked"] for t in ts.trophies())


def _fake_trp(path, files):
    import struct
    head = 0x60 + 0x40 * len(files)
    blobs, table, off = b"", b"", head
    for name, data in files:
        table += name.encode().ljust(32, b"\0") + struct.pack(">QQI", off, len(data), 0) + b"\0" * 12
        blobs += data
        off += len(data)
    hdr = struct.pack(">IIQIII", 0xDCA24D00, 3, head + len(blobs), len(files), 0x40, 0).ljust(0x60, b"\0")
    open(path, "wb").write(hdr + table + blobs)


def test_images_trophy_trp(tmp_path, monkeypatch):
    # cache d'images isolé : ne dépend pas d'un dossier de l'utilisateur accessible en écriture (relecture Codex 003)
    monkeypatch.setattr("ps3trophy.paths.DATA", str(tmp_path / "cache"))
    from ps4trophy.trpfile import extract_png
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 20
    conf = tmp_path / "conf" / "NPWR13087_00"
    conf.mkdir(parents=True)
    _fake_trp(str(conf / "TROPHY.TRP"), [("TROP.ESFM", b"chiffre"), ("ICON0.PNG", png), ("TROP003.PNG", png)])
    (conf / "TRPPARAM.INI").write_text("NPCOMMID=NPWR13087_00\n", encoding="utf-8")
    assert extract_png(str(conf / "TROPHY.TRP"), str(tmp_path / "x")) == 2
    v = _view(tmp_path)  # dossier conf/NPWR13087_00 à côté de l'export : trouvé tout seul
    assert v.icon(3) and v.images.get("ICON0") and not v.icon(4)
