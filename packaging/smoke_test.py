"""Lance le programme COMPILÉ (sans Python) en mode --test-auto, avec un délai maximal, et vérifie les rapports.
Essaie d'abord sans fenêtre visible (offscreen), puis avec la plateforme graphique native du système.

Usage : smoke_test.py EXE RAPPORT.txt AVANT.db APRES.db [BASE_WAL.db]
  1. comparaison anonymisée AVANT → APRES (1 perte attendue) ;
  2. même comparaison au niveau « statistiques uniquement », en TXT et en JSON ;
  3. si BASE_WAL.db est fournie (base en mode WAL fermée proprement, sans compagnon) : analyse seule, en TXT et
     en JSON, avec l'alerte WAL_COMPLETENESS_UNKNOWN attendue et aucun -wal / -shm créé.
(relecture Codex, messages 009 et 014)"""
import json
import os
import re
import subprocess
import sys

exe, out, a, b = sys.argv[1:5]
wal_db = sys.argv[5] if len(sys.argv) > 5 else None
PRIVE = re.compile(r"NPWR\d{5}_\d{2}|CUSA\d{5}|[0-9a-f]{64}")


def run(env, args, dest):
    if os.path.exists(dest):
        os.remove(dest)
    r = subprocess.run([exe, "--test-auto", dest, *args], env=env, capture_output=True, timeout=120)
    print("code", r.returncode, "·", dest)
    print(r.stdout.decode(errors="replace")[-1500:])
    if r.stderr:
        print(r.stderr.decode(errors="replace")[-1500:])
    assert r.returncode == 0 and os.path.exists(dest), f"échec de l'export {dest}"
    return open(dest, encoding="utf-8").read()


def companions(p):
    return [s for s in ("-wal", "-shm", "-journal") if os.path.exists(p + s)]


def checks(env):
    base, _ = os.path.splitext(out)
    # 2) statistiques uniquement
    t = run(env, [a, b, "--statistiques"], base + "_stats.txt")
    assert "statistiques uniquement" in t and not PRIVE.search(t), "export statistiques TXT incorrect"
    assert "jeu 1" not in t and "n° " not in t, "détail individuel dans les statistiques TXT"
    assert re.search(r"Perdus \(obtenu → non obtenu\)\s+1", t), "perte absente des statistiques TXT"
    j = json.loads(run(env, [a, b, "--statistiques"], base + "_stats.json"))
    assert j["level"] == "statistics_only" and j["differences"]["lost_trophies"] == 1
    assert not {"lost", "gained", "redated", "removed_unlocked"} & set(j), "listes individuelles dans le JSON"
    assert "before_detail" not in j["counter_mismatches"] and "jeu 1" not in json.dumps(j, ensure_ascii=False)
    print("OK : statistiques uniquement (TXT + JSON), 1 perte, aucun détail individuel")
    # 3) base seule en WAL, fermée proprement
    if wal_db:
        assert not companions(wal_db), "la base WAL de test ne doit pas avoir de compagnon au départ"
        t = run(env, [wal_db], base + "_wal.txt")
        assert "WAL_COMPLETENESS_UNKNOWN" in t and "INDÉTERMINÉE" in t and "ÉTAT À RÉCEPTION" in t, "alerte WAL absente du TXT"
        j = json.loads(run(env, [wal_db], base + "_wal.json"))
        assert "WAL_COMPLETENESS_UNKNOWN" in j["warnings"] and j["wal_at_reception"]["completeness"] == "undetermined"
        assert not companions(wal_db), "le programme a créé -wal / -shm à côté de la base"
        print("OK : base seule en WAL, complétude indéterminée signalée (TXT + JSON), aucun compagnon créé")


for platform in ("offscreen", "native"):
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    if platform != "native":
        env["QT_QPA_PLATFORM"] = platform
    print(f"--- essai avec la plateforme Qt : {platform}", flush=True)
    try:
        txt = run(env, [a, b], out)
    except subprocess.TimeoutExpired as e:
        print("délai dépassé (120 s)", (e.stdout or b"").decode(errors="replace"), (e.stderr or b"").decode(errors="replace"))
        continue
    except AssertionError as e:
        print(e)
        continue
    print(txt[:3000])
    assert "Perdus (obtenu → non obtenu)   1" in txt, "perte non détectée"
    print("OK : programme compilé fonctionnel, perte détectée")
    checks(env)  # mêmes réglages d'affichage que l'essai qui a fonctionné ; toute erreur fait échouer le contrôle
    sys.exit(0)
sys.exit(1)
