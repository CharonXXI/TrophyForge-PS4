"""Emplacements des fichiers de Trophy Forge, selon le système (macOS, Windows, Linux).

- DATA : réglages internes, index du stock, profils de jeux, page lue par le navigateur.
    macOS   ~/Library/Application Support/TrophyForge
    Windows %APPDATA%\\TrophyForge
    Linux   ~/.local/share/TrophyForge
- WORK : dossier de travail visible, « PS3 » sur le Bureau (stock, envois, sauvegardes).
  La variable d'environnement TROPHYFORGE_HOME permet d'en choisir un autre.
"""
from __future__ import annotations

import os
import sys

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform.startswith("win")
MOD = "Cmd" if IS_MAC else "Ctrl"  # touche de raccourci affichée dans les textes


def _data_dir() -> str:
    if IS_MAC:
        return os.path.expanduser("~/Library/Application Support/TrophyForge")
    if IS_WIN:
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "TrophyForge")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "TrophyForge")


def _desktop() -> str:
    try:  # gère le Bureau déplacé (OneDrive sous Windows, langue du système…)
        from PySide6.QtCore import QStandardPaths
        p = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
        if p:
            return p
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


DATA = _data_dir()
WORK = os.environ.get("TROPHYFORGE_HOME") or os.path.join(_desktop(), "PS3")

PROFILES = os.path.join(DATA, "profils")
INDEX = os.path.join(DATA, "index_stock.json")
STOCK = os.path.join(WORK, "Trophees Stock")
OUT = os.path.join(WORK, "Pour PS3")
FROM_PS3 = os.path.join(WORK, "Depuis PS3")
HUB = os.path.join(WORK, "Ma PS3")
BACKUPS = os.path.join(WORK, "Sauvegardes PS3")


def usb_root() -> str:
    """Dossier proposé pour choisir une clé USB."""
    if IS_MAC:
        return "/Volumes"
    if IS_WIN:
        return ""  # la fenêtre de Windows affiche alors « Ce PC » et ses lecteurs
    return "/media" if os.path.isdir("/media") else os.path.expanduser("~")


def downloads() -> str:
    return os.path.join(os.path.expanduser("~"), "Downloads")
