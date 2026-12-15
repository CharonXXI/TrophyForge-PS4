"""Empreinte SHA-256 reproductible d'un dossier (ex. une application .app) :
SHA-256 de la liste triée « chemin relatif, type, empreinte du contenu ou cible du lien ».
Indépendante des dates, des permissions et de l'ordre du système de fichiers.

    python packaging/tree_hash.py "TrophyForgePS4 Diagnostic.app"
"""
import hashlib
import os
import sys


def tree_hash(root: str) -> str:
    lines = []
    for d, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(dirs + files):
            p = os.path.join(d, name)
            rel = os.path.relpath(p, root).replace(os.sep, "/")
            if os.path.islink(p):
                lines.append(f"L {rel} -> {os.readlink(p)}")
            elif os.path.isfile(p):
                h = hashlib.sha256()
                with open(p, "rb") as f:
                    for b in iter(lambda: f.read(1 << 16), b""):
                        h.update(b)
                lines.append(f"F {rel} {h.hexdigest()}")
            elif os.path.isdir(p):
                lines.append(f"D {rel}")
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


if __name__ == "__main__":
    print(tree_hash(sys.argv[1]))
