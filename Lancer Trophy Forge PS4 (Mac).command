#!/bin/bash
# Lanceur de Trophy Forge PS4 pour macOS (depuis les sources).
# Premier lancement : crée un environnement Python et installe Qt (1 à 3 minutes).
cd "$(dirname "$0")" || exit 1
SUP="$HOME/Library/Application Support/TrophyForge"
VENV="$SUP/venv"
mkdir -p "$SUP"

find_python() {
  for p in /opt/homebrew/bin/python3 /usr/local/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /usr/bin/python3; do
    if [ -x "$p" ] && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then
      echo "$p"; return
    fi
  done
}

if ! "$VENV/bin/python" -c "import PySide6.QtWebView, cryptography" 2>/dev/null; then
  if [ ! -x "$VENV/bin/python" ]; then
    PY="$(find_python)"
    if [ -z "$PY" ]; then
      echo "Python 3.9+ introuvable. Installe-le depuis https://www.python.org/downloads/ puis relance."
      read -r -p "Entrée pour fermer"; exit 1
    fi
    echo "Première installation de Trophy Forge PS4, 1 à 3 minutes…"
    "$PY" -m venv "$VENV" || exit 1
  fi
  "$VENV/bin/pip" install -q --upgrade pip && "$VENV/bin/pip" install -q -r requirements.txt || {
    echo "L'installation a échoué. Vérifie ta connexion Internet et relance."; read -r -p "Entrée pour fermer"; exit 1; }
fi

exec "$VENV/bin/python" -m ps4trophy "$@"
