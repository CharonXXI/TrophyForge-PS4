"""Génération du dossier à réimporter avec Apollo, sans jamais toucher aux fichiers d'origine.

Règles :
- tout est écrit dans un NOUVEAU dossier daté (jamais dans le dossier du set ni à côté de la base d'origine) ;
- le dossier est d'abord construit sous un nom temporaire, puis renommé d'un coup : une erreur en cours de route
  ne laisse pas de dossier à moitié écrit ;
- une copie des originaux est jointe (dossier « original/ ») pour pouvoir revenir en arrière sur la console ;
- les empreintes SHA-256 des originaux sont vérifiées avant et après : si un original a changé, on s'arrête.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import zipfile

from .db import check_counts, sync_db
from .trp import PS4TrophySet

APP_VERSION = "1.0-dev"
SET_FILES = ("TRPTITLE.DAT", "TRPTRANS.DAT")


class ExportError(Exception):
    pass


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def _real(p: str) -> str:
    return os.path.normcase(os.path.realpath(p))


def _inside(child: str, parent: str) -> bool:
    child, parent = _real(child), _real(parent)
    return child == parent or child.startswith(parent.rstrip(os.sep) + os.sep)


def originals(view) -> dict[str, str]:
    """Fichiers d'origine (chemin réel) à protéger."""
    out = {f: os.path.join(view.set_dir, f) for f in SET_FILES}
    if view.db_path:
        out["trophy_local.db"] = view.db_path
    return out


def export(view, out_dir: str, with_db: bool = True, account: int | None = None,
           now: dt.datetime | None = None) -> dict:
    """Construit <out_dir>/<NPWR>_<date>/ et son zip. Renvoie un résumé. Lève ExportError sans rien laisser
    derrière elle en cas de problème."""
    if not os.path.isdir(out_dir):
        raise ExportError(f"Dossier de sortie introuvable : {out_dir}")
    src = originals(view)
    for p in src.values():
        if not os.path.isfile(p) or os.path.getsize(p) == 0:
            raise ExportError(f"Fichier d'origine absent ou vide : {p}")
    before = {k: sha256(p) for k, p in src.items()}

    if _inside(out_dir, view.set_dir):
        raise ExportError("Le dossier de sortie est à l'intérieur du dossier du jeu d'origine : choisis un autre "
                          "dossier (sinon le dossier du jeu serait pollué et Apollo pourrait importer le surplus).")
    need = 3 * sum(os.path.getsize(p) for p in src.values()) + (1 << 20)
    try:
        free = shutil.disk_usage(out_dir).free
    except OSError:
        free = None
    if free is not None and free < need:
        raise ExportError(f"Espace disque insuffisant dans {out_dir} ({free // 1024} Ko libres, "
                          f"{need // 1024} Ko nécessaires).")

    name = os.path.basename(os.path.normpath(view.set_dir))
    stamp = (now or dt.datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    final = os.path.join(out_dir, f"{name}_{stamp}")
    k = 1
    while os.path.exists(final) or os.path.exists(final + ".zip"):
        k += 1
        final = os.path.join(out_dir, f"{name}_{stamp}_{k}")
    tmp = final + ".en_cours"
    # garde-fou : la destination ne peut ni contenir ni être un original
    for p in src.values():
        if _inside(p, tmp) or _inside(p, final):
            raise ExportError("La destination contiendrait les fichiers d'origine : choisis un autre dossier.")

    try:
        os.makedirs(tmp)
        # 1) copie des originaux, pour le retour arrière
        org = os.path.join(tmp, "original")
        os.makedirs(os.path.join(org, name))
        for f in SET_FILES:
            shutil.copy2(src[f], os.path.join(org, name, f))
        if "trophy_local.db" in src:
            shutil.copy2(src["trophy_local.db"], os.path.join(org, "trophy_local.db"))

        # 2) set modifié (toujours reconstruit depuis les originaux)
        built = view.build()
        if account is not None:
            built.set_account(account)
        built.save(os.path.join(tmp, name))
        check = PS4TrophySet(os.path.join(tmp, name))  # relecture du résultat
        if check.repair_bits():
            raise ExportError("Contrôle échoué : bitsets incohérents dans le set généré.")

        # 3) base (optionnelle)
        report = {}
        if with_db and "trophy_local.db" in src:
            db_out = os.path.join(tmp, "trophy_local.db")
            shutil.copy2(src["trophy_local.db"], db_out)
            report = sync_db(db_out, built)
            report["textes"] = view.write_texts(db_out)
            report["ecarts_autres_jeux"] = check_counts(db_out)

        # 4) manifeste (aucun identifiant de compte) et mode d'emploi
        files = {}
        for root, _d, fs in os.walk(tmp):
            for f in fs:
                p = os.path.join(root, f)
                files[os.path.relpath(p, tmp).replace(os.sep, "/")] = sha256(p)
        manifest = {"app": "Trophy Forge PS4", "version": APP_VERSION, "date": stamp, "jeu": view.np_id,
                    "titre": view.title, "ajoutes": len(view.plan()), "progression": built.progress(),
                    "base_incluse": bool(report), "originaux_sha256": before, "fichiers_sha256": files}
        with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        with open(os.path.join(tmp, "LISEZMOI.txt"), "w", encoding="utf-8") as f:
            f.write(readme(name, bool(report)))

        # 5) les originaux n'ont pas bougé ?
        after = {k: sha256(p) for k, p in src.items()}
        if after != before:
            raise ExportError("Un fichier d'origine a changé pendant la génération : opération annulée.")

        # 6) mise en place d'un coup, puis zip
        os.replace(tmp, final)
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            intact = {k: sha256(p) for k, p in src.items()} == before
        except OSError:
            intact = False
        note = "" if intact else "\n\n⚠ Les fichiers d'origine ne sont plus identiques : vérifie-les avant tout."
        if isinstance(e, ExportError):
            raise ExportError(str(e) + note) from e
        if isinstance(e, PermissionError):
            raise ExportError(f"Droits insuffisants pour écrire dans {out_dir}." + note) from e
        if isinstance(e, OSError):
            raise ExportError(f"Écriture impossible ({e.strerror or e}) : vérifie les droits et l'espace disque."
                              + note) from e
        raise ExportError(f"Erreur pendant la génération : {e}" + note) from e

    zpath = final + ".zip"
    ztmp = zpath + ".en_cours"
    try:
        with zipfile.ZipFile(ztmp, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _d, fs in os.walk(final):
                for f in sorted(fs):
                    p = os.path.join(root, f)
                    z.write(p, os.path.join(os.path.basename(final), os.path.relpath(p, final)))
        with zipfile.ZipFile(ztmp) as z:
            if z.testzip() is not None:
                raise ExportError("Zip endommagé à la création.")
        os.replace(ztmp, zpath)
    except Exception:
        if os.path.exists(ztmp):
            os.remove(ztmp)
        zpath = None  # le dossier reste utilisable sans zip
    return {"dossier": final, "zip": zpath, "set": name, "progression": built.progress(),
            "ajoutes": len(view.plan()), "base": report}


def readme(name: str, with_db: bool) -> str:
    s = f"""Trophy Forge PS4 — dossier généré

IMPORTER SUR LA PS4
1. Avant tout, garde ce dossier : « original/ » contient l'état d'avant la modification.
2. Copie le dossier {name} dans /data/apollo/<utilisateur>/ sur la PS4.
3. Apollo → Trophées → le jeu → Import.
"""
    if with_db:
        s += """4. En FTP, copie d'abord /user/home/<id>/trophy/db/trophy_local.db sur ton PC (sauvegarde du jour),
   puis remplace-la par trophy_local.db de ce dossier.
"""
    s += f"""
REVENIR EN ARRIÈRE
- Importe avec Apollo le dossier original/{name} à la place.
"""
    if with_db:
        s += """- Remets original/trophy_local.db (ou ta sauvegarde du jour) dans /user/home/<id>/trophy/db/.
"""
    s += """
Ne synchronise jamais un set modifié avec le PSN.
manifest.json : empreintes SHA-256 de tous les fichiers (aucun identifiant de compte).
"""
    return s
