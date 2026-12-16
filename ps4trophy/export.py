"""Génération de l'archive à réimporter avec Apollo, sans jamais toucher aux fichiers d'origine.

Arborescence produite (dossier + zip du même nom, suffixe _PRIVE) :

    <NPWR>_<date>_PRIVE/
        ARCHIVE_PRIVEE.txt        avertissement : données personnelles, ne pas publier
        LISEZMOI.txt              import et retour arrière
        manifest.json             empreintes SHA-256 (aucun identifiant de compte)
        a_importer/<NPWR>/        set modifié, à copier dans /data/apollo/<utilisateur>/
        a_importer/trophy_local.db   base modifiée — SEULEMENT si l'option expérimentale est cochée
        sauvegarde/<NPWR>/        copie des fichiers d'origine (retour arrière)
        sauvegarde/trophy_local.db   copie de la base d'origine (si une base était ouverte)

Règles :
- construction dans un dossier temporaire unique du même disque, publication par renommage atomique ;
  le nom final n'est réservé qu'au moment du renommage (deux générations simultanées ne peuvent pas
  obtenir le même dossier) ;
- empreintes des originaux vérifiées avant, après, et après une erreur ;
- une erreur avant publication ne laisse rien ; une erreur sur le zip (après publication) est signalée comme
  réussite PARTIELLE : le dossier est complet, le zip absent.
"""
from __future__ import annotations

import datetime as dt
import errno
import hashlib
import json
import os
import shutil
import tempfile
import zipfile

from . import __version__
from .db import check_counts, settle, sidecars, snapshot, sync_db
from .trp import PS4TrophySet

APP_VERSION = __version__
SET_FILES = ("TRPTITLE.DAT", "TRPTRANS.DAT")
IMPORT_DIR, BACKUP_DIR = "a_importer", "sauvegarde"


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
    """child est parent ou un de ses sous-dossiers : par chemin réel (liens symboliques, chemins relatifs),
    puis par identité de fichier (os.path.samefile) sur chaque ancêtre (liens physiques, montages)."""
    c, p = _real(child), _real(parent)
    if c == p or c.startswith(p.rstrip(os.sep) + os.sep):
        return True
    if not os.path.exists(parent):
        return False
    cur = c
    while True:
        try:
            if os.path.exists(cur) and os.path.samefile(cur, parent):
                return True
        except OSError:
            pass
        up = os.path.dirname(cur)
        if up == cur:
            return False
        cur = up


def originals(view) -> dict[str, str]:
    out = {f: os.path.join(view.set_dir, f) for f in SET_FILES}
    if view.db_path:
        out["trophy_local.db"] = view.db_path
    return out


def _publish(tmp: str, out_dir: str, base: str) -> str:
    """Renomme tmp en un nom libre ; le nom est réservé de façon exclusive au moment du renommage."""
    k = 1
    while True:
        final = os.path.join(out_dir, base if k == 1 else f"{base}_{k}")
        if not os.path.lexists(final) and not os.path.lexists(final + ".zip"):
            try:
                if os.name == "nt":
                    os.rename(tmp, final)  # échoue si final existe
                else:
                    os.mkdir(final)  # réservation exclusive : échoue si une autre génération l'a pris
                    try:
                        os.rename(tmp, final)  # remplace le dossier vide qu'on vient de réserver
                    except OSError:
                        os.rmdir(final)
                        raise
                return final
            except FileExistsError:
                pass
            except OSError as e:
                if e.errno not in (errno.EEXIST, errno.ENOTEMPTY):
                    raise
        k += 1
        if k > 999:
            raise ExportError("Impossible de trouver un nom de dossier libre.")


def _fingerprints(src) -> dict:
    """Empreintes des originaux, compagnons SQLite compris (-wal, -journal) : une transaction validée
    dans le WAL change l'état de la base sans changer le fichier principal."""
    out = {k: sha256(p) for k, p in src.items()}
    if "trophy_local.db" in src:
        for suf, p in sidecars(src["trophy_local.db"]).items():
            if suf != "-shm":  # mémoire partagée : change à la simple lecture, sans changer les données
                out["trophy_local.db" + suf] = sha256(p)
    return out


def _check_originals(src, before) -> bool:
    try:
        return _fingerprints(src) == before
    except OSError:
        return False


def export(view, out_dir: str, with_db: bool = False, account: int | None = None,
           now: dt.datetime | None = None) -> dict:
    """Construit l'archive privée. Renvoie {"statut": "ok"|"partiel", "dossier", "zip", "zip_erreur", …}.
    Lève ExportError sans rien laisser derrière elle si l'erreur survient avant la publication."""
    if not os.path.isdir(out_dir):
        raise ExportError(f"Dossier de sortie introuvable : {out_dir}")
    src = originals(view)
    for p in src.values():
        if not os.path.isfile(p) or os.path.getsize(p) == 0:
            raise ExportError(f"Fichier d'origine absent ou vide : {p}")
    if _inside(out_dir, view.set_dir):
        raise ExportError("Le dossier de sortie est à l'intérieur du dossier du jeu d'origine : choisis un autre "
                          "dossier (sinon le dossier du jeu serait pollué et Apollo pourrait importer le surplus).")
    before = _fingerprints(src)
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
    base = f"{name}_{stamp}_PRIVE"
    with_db = with_db and "trophy_local.db" in src
    tmp = None
    try:
        tmp = tempfile.mkdtemp(prefix=f".{base}_", suffix=".en_cours", dir=out_dir)  # nom unique, même disque
        imp, bak = os.path.join(tmp, IMPORT_DIR), os.path.join(tmp, BACKUP_DIR)
        # 1) sauvegarde des originaux (toujours, base comprise si elle était ouverte)
        os.makedirs(os.path.join(bak, name))
        for f in SET_FILES:
            shutil.copy2(src[f], os.path.join(bak, name, f))
        if "trophy_local.db" in src:  # instantané cohérent : transactions validées du WAL comprises
            snapshot(src["trophy_local.db"], os.path.join(bak, "trophy_local.db"))
        # 2) set modifié, toujours reconstruit depuis les originaux, puis relu
        built = view.build()
        if account is not None:
            built.set_account(account)
        built.save(os.path.join(imp, name))
        if PS4TrophySet(os.path.join(imp, name)).repair_bits():
            raise ExportError("Contrôle échoué : bitsets incohérents dans le set généré.")
        # 3) base modifiée : option expérimentale
        report = {}
        if with_db:
            db_out = os.path.join(imp, "trophy_local.db")
            shutil.copy2(os.path.join(bak, "trophy_local.db"), db_out)  # dérivée de l'instantané
            report = sync_db(db_out, built)
            report["textes"] = view.write_texts(db_out)
            report["ecarts_autres_jeux"] = check_counts(db_out)
            settle(db_out)
            if sidecars(db_out):
                raise ExportError("Contrôle échoué : la base générée n'est pas un fichier unique (-wal/-shm).")
        # 4) avertissement, mode d'emploi, manifeste
        with open(os.path.join(tmp, "ARCHIVE_PRIVEE.txt"), "w", encoding="utf-8") as f:
            f.write(PRIVATE_NOTICE)
        with open(os.path.join(tmp, "LISEZMOI.txt"), "w", encoding="utf-8") as f:
            f.write(readme(name, with_db, "trophy_local.db" in src))
        files = {}
        for root, _d, fs in os.walk(tmp):
            for f in fs:
                p = os.path.join(root, f)
                files[os.path.relpath(p, tmp).replace(os.sep, "/")] = sha256(p)
        manifest = {"type": "archive_privee", "app": "Trophy Forge PS4", "version": APP_VERSION, "date": stamp,
                    "jeu": view.np_id, "titre": view.title, "ajoutes": len(view.plan()),
                    "progression": built.progress(), "base_modifiee_incluse": with_db,
                    "sauvegarde_base_incluse": "trophy_local.db" in src,
                    "originaux_sha256": before, "fichiers_sha256": files}
        with open(os.path.join(tmp, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False, indent=2)
        # 5) originaux intacts ?
        if not _check_originals(src, before):
            raise ExportError("Un fichier d'origine a changé pendant la génération : opération annulée.")
        # 6) publication atomique
        final = _publish(tmp, out_dir, base)
        tmp = None
    except Exception as e:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
        note = "" if _check_originals(src, before) else \
            "\n\n⚠ Les fichiers d'origine ne sont plus identiques : vérifie-les avant tout."
        if isinstance(e, ExportError):
            raise ExportError(str(e) + note) from e
        if isinstance(e, PermissionError):
            raise ExportError(f"Droits insuffisants pour écrire dans {out_dir}." + note) from e
        if isinstance(e, OSError):
            raise ExportError(f"Écriture impossible ({e.strerror or e}) : vérifie les droits et l'espace disque."
                              + note) from e
        raise ExportError(f"Erreur pendant la génération : {e}" + note) from e

    res = {"statut": "ok", "dossier": final, "zip": None, "zip_erreur": None, "set": name,
           "progression": built.progress(), "ajoutes": len(view.plan()), "base": report,
           "base_modifiee_incluse": with_db, "originaux_intacts": True}
    try:
        res["zip"] = make_zip(final)
    except Exception as e:  # le dossier publié reste complet et utilisable
        res["statut"], res["zip_erreur"] = "partiel", str(e) or e.__class__.__name__
    res["originaux_intacts"] = _check_originals(src, before)
    return res


def make_zip(folder: str) -> str:
    """Zip vérifié de `folder`, écrit sous un nom temporaire puis publié sans écraser."""
    out_dir, base = os.path.dirname(folder), os.path.basename(folder)
    fd, ztmp = tempfile.mkstemp(prefix=f".{base}_", suffix=".zip.en_cours", dir=out_dir)
    os.close(fd)
    try:
        with zipfile.ZipFile(ztmp, "w", zipfile.ZIP_DEFLATED) as z:
            for root, _d, fs in os.walk(folder):
                for f in sorted(fs):
                    p = os.path.join(root, f)
                    z.write(p, os.path.join(base, os.path.relpath(p, folder)))
        with zipfile.ZipFile(ztmp) as z:
            bad = z.testzip()
            if bad is not None:
                raise ExportError(f"Zip endommagé à la vérification ({bad}).")
        zpath = folder + ".zip"
        if os.path.lexists(zpath):
            raise ExportError(f"{os.path.basename(zpath)} existe déjà : zip non écrasé.")
        os.replace(ztmp, zpath)
        return zpath
    finally:
        if os.path.exists(ztmp):
            os.remove(ztmp)


PRIVATE_NOTICE = """ARCHIVE PRIVÉE

Cette archive contient des données personnelles provenant de tes fichiers originaux
(identifiant de compte dans les fichiers du set, bibliothèque et dates dans la base).

Ne pas publier sur GitHub.
Ne pas transmettre à un tiers.

Pour obtenir de l'aide, utilise uniquement l'export du RAPPORT ANONYMISÉ
(Trophy Forge PS4 → Diagnostic).
"""


def readme(name: str, with_db: bool, has_db_backup: bool) -> str:
    s = f"""Trophy Forge PS4 — archive privée

CONTENU
  a_importer/{name}/        set modifié
"""
    if with_db:
        s += "  a_importer/trophy_local.db   base modifiée (option expérimentale)\n"
    s += f"  sauvegarde/{name}/        tes fichiers d'origine, pour revenir en arrière\n"
    if has_db_backup:
        s += "  sauvegarde/trophy_local.db   ta base d'origine, pour revenir en arrière\n"
    s += f"""
IMPORTER SUR LA PS4
1. Garde cette archive : « sauvegarde/ » contient l'état d'avant la modification.
2. Copie a_importer/{name} dans /data/apollo/<utilisateur>/ sur la PS4.
3. Apollo → Trophées → le jeu → Import.
"""
    if with_db:
        s += """4. (Expérimental) En FTP, copie d'abord /user/home/<id>/trophy/db/trophy_local.db sur ton PC,
   puis remplace-la par a_importer/trophy_local.db. Une base modifiée peut être reconstruite par la console,
   ce qui a déjà fait disparaître des trophées qui n'existaient que dans la base.
"""
    s += f"""
REVENIR EN ARRIÈRE
- Importe avec Apollo le dossier sauvegarde/{name} à la place.
"""
    if has_db_backup:
        s += "- Si tu avais remplacé la base : remets sauvegarde/trophy_local.db dans /user/home/<id>/trophy/db/.\n"
    s += """  Note : la restauration complète de l'état de la console n'a pas encore été validée sur console.

Ne synchronise jamais un set modifié avec le PSN.
"""
    return s
