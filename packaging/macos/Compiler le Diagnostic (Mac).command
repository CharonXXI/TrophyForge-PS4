#!/bin/bash
# Compile TrophyForge PS4 Diagnostic sur CE Mac (Apple Silicon), sans rien installer dans le système :
# tout se passe dans un dossier temporaire, puis l'app est copiée à côté de ce fichier.
set -e
ICI="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d -t tf_diag_build)"
echo "=== Trophy Forge PS4 Diagnostic — compilation locale ==="
echo "Dossier de travail temporaire : $TMP"

# Python 3.10 à 3.13 de préférence (PySide6 6.9.3, version épinglée du projet) ; sinon le Python le plus
# récent du Mac avec une version de PySide6 qui le prend en charge (build locale, usage sur ce Mac).
PY=""
for v in 3.13 3.12 3.11 3.10; do
  for p in /Library/Frameworks/Python.framework/Versions/$v/bin/python3 /opt/homebrew/bin/python$v /usr/local/bin/python$v; do
    if [ -z "$PY" ] && [ -x "$p" ]; then PY="$p"; fi
  done
done
if [ -z "$PY" ]; then
  for p in /Library/Frameworks/Python.framework/Versions/Current/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
    if [ -z "$PY" ] && [ -x "$p" ] && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' 2>/dev/null; then PY="$p"; fi
  done
fi
if [ -z "$PY" ]; then echo "Python 3.9+ introuvable. Installe-le depuis python.org."; read -n1 -p "Appuie sur une touche…"; exit 1; fi
echo "Python : $PY ($("$PY" -V))"

cd "$TMP"
unzip -q "$ICI/sources_diagnostic.zip" -d src
"$PY" -m venv venv
venv/bin/pip install -q --upgrade pip
if venv/bin/python -c 'import sys; sys.exit(0 if sys.version_info < (3, 14) else 1)'; then
  echo "Installation de PySide6 6.9.3 et PyInstaller (version épinglée du projet, 1 à 2 minutes)…"
  venv/bin/pip install -q -r src/packaging/requirements-diagnostic.txt
else
  echo "Python $(venv/bin/python -V | cut -d' ' -f2) : PySide6 6.9.3 ne le prend pas en charge."
  echo "Installation d'une version récente de PySide6 (build locale pour CE Mac, 1 à 2 minutes)…"
  venv/bin/pip install -q "PySide6-Essentials>=6.10.1,<6.13" "pyinstaller==6.22.3"
fi
echo "PySide6 installé : $(venv/bin/python -c 'import PySide6; print(PySide6.__version__)')"

echo "Compilation…"
cd src
../venv/bin/python -m PyInstaller packaging/TrophyForgeDiagnostic.spec --noconfirm --log-level WARN

APP="dist/TrophyForgePS4 Diagnostic.app"
echo
echo "--- Compatibilité macOS de l'app compilée ---"
../venv/bin/python packaging/check_macos_min.py "$APP" --json compat.json > compat.txt 2>&1 && CONFORME=1 || CONFORME=0
MINOS=$(../venv/bin/python -c "import json; print(json.load(open('compat.json'))['max_minos'])")
POLICY=$(../venv/bin/python -c "import json; print(json.load(open('compat.json'))['policy'])")
PYSIDE=$(../venv/bin/python -c 'import PySide6; print(PySide6.__version__)')
# l'Info.plist doit dire la vérité : on y inscrit le minimum réel de CETTE compilation
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $MINOS" "$APP/Contents/Info.plist" 2>/dev/null || true
codesign --force --deep -s - "$APP" >/dev/null 2>&1 || true
if [ "$CONFORME" = "1" ]; then
  echo "✓ Conforme à la politique du projet : fonctionne à partir de macOS $POLICY (PySide6 $PYSIDE)."
  SUFFIXE="compilée"
else
  echo "⚠ BUILD LOCALE, NON CONFORME à la politique du projet (macOS $POLICY minimum)."
  echo "  Python $(../venv/bin/python -V | cut -d' ' -f2) + PySide6 $PYSIDE → cette app exige macOS $MINOS ou plus récent."
  echo "  Elle fonctionne sur CE Mac (macOS $(sw_vers -productVersion)), mais ne doit pas être distribuée :"
  echo "  sur un Mac plus ancien que macOS $MINOS, elle ne s'ouvrirait pas."
  echo "  Pour une build distribuable : installer Python 3.13 depuis python.org, puis relancer ce script."
  SUFFIXE="compilée, macOS $MINOS+"
fi

echo
echo "Test automatique de l'app compilée…"
mkdir -p t && cp "$ICI/Bases test Diagnostic/B_notre_modif.db" t/B.db 2>/dev/null && cp "$ICI/Bases test Diagnostic/C_reconstruite_console.db" t/C.db 2>/dev/null \
  && "$APP/Contents/MacOS/TrophyForgePS4-Diagnostic" --test-auto t/rapport.txt t/B.db t/C.db | head -6 || echo "(test automatique ignoré)"

DEST="$ICI/TrophyForgePS4 Diagnostic ($SUFFIXE).app"
if [ -e "$DEST" ]; then mv "$DEST" "$ICI/_ancienne version/TrophyForgePS4 Diagnostic (compilée) $(date +%Y%m%d-%H%M%S).app"; fi
ditto "$APP" "$DEST"
echo
echo "✓ Terminé : $DEST"
[ "$CONFORME" = "1" ] || echo "  (exige macOS $MINOS ou plus récent — indiqué dans son nom et dans son Info.plist)"
echo "  Taille : $(du -sh "$DEST" | cut -f1)"
rm -rf "$TMP"
open "$DEST"
read -n1 -p "Appuie sur une touche pour fermer…"
