"""Lance le programme COMPILÉ (sans Python) en mode --test-auto, avec un délai maximal, et vérifie le rapport.
Essaie d'abord sans fenêtre visible (offscreen), puis avec la plateforme graphique native du système."""
import os
import subprocess
import sys

exe, out, a, b = sys.argv[1:5]
for platform in ("offscreen", "native"):
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    if platform != "native":
        env["QT_QPA_PLATFORM"] = platform
    if os.path.exists(out):
        os.remove(out)
    print(f"--- essai avec la plateforme Qt : {platform}", flush=True)
    try:
        r = subprocess.run([exe, "--test-auto", out, a, b], env=env, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired as e:
        print("délai dépassé (120 s)", (e.stdout or b"").decode(errors="replace"), (e.stderr or b"").decode(errors="replace"))
        continue
    print("code", r.returncode)
    print(r.stdout.decode(errors="replace"))
    print(r.stderr.decode(errors="replace")[-3000:])
    if r.returncode == 0 and os.path.exists(out):
        txt = open(out, encoding="utf-8").read()
        print(txt[:3000])
        assert "Perdus (obtenu → non obtenu)   1" in txt, "perte non détectée"
        print("OK : programme compilé fonctionnel, perte détectée")
        sys.exit(0)
sys.exit(1)
