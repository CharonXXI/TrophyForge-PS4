#!/bin/bash
# Compile TrophyForge PS4 Diagnostic sur CE Mac (Apple Silicon) et prépare le paquet de distribution privée.
#
# Isolation : rien n'est installé dans le système ni dans un Python existant. Tout (sources, environnement
# virtuel, PySide6, PyInstaller, compilation) se passe dans un dossier temporaire NEUF, supprimé à la fin.
# Résultat, à côté de ce fichier :
#   - « TrophyForgePS4 Diagnostic (compilée).app »  (l'ancienne est rangée dans « _ancienne version »)
#   - « TrophyForgeDiagnostic-<version>-macos-arm64 (paquet) » : zip, SHA256SUMS.txt, macos-compat.json,
#     TAILLES.txt, LISEZMOI.txt, CHANGELOG.md, LICENSE
# À placer à côté de sources_diagnostic.zip (archive du dépôt).
set -e
ICI="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d -t tf_diag_build)"          # dossier temporaire neuf : aucun résidu d'une build précédente
trap 'rm -rf "$TMP"' EXIT
echo "=== Trophy Forge PS4 Diagnostic — compilation locale ==="
echo "Dossier de travail temporaire (supprimé à la fin) : $TMP"
[ "$(uname -m)" = "arm64" ] || { echo "Ce script vise les Mac Apple Silicon (arm64)."; read -n1 -p "Touche…"; exit 1; }

# Python : version la plus récente compatible avec la version épinglée du projet (3.13, puis 3.12, 3.11, 3.10).
# Seulement à défaut, le Python le plus récent du Mac, et la build sera marquée NON CONFORME.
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
if [ -z "$PY" ]; then echo "Python 3.9+ introuvable. Installe Python 3.13 depuis python.org."; read -n1 -p "Touche…"; exit 1; fi
echo "Python : $PY ($("$PY" -V))"

cd "$TMP"
unzip -q "$ICI/sources_diagnostic.zip" -d src
"$PY" -m venv venv                              # environnement virtuel ISOLÉ (n'affecte aucun autre projet)
V=venv/bin/python
$V -m pip install -q --upgrade pip
if $V -c 'import sys; sys.exit(0 if sys.version_info < (3, 14) else 1)'; then
  echo "Installation de PySide6 6.9.3 et PyInstaller 6.22.3 (versions épinglées du projet)…"
  $V -m pip install -q -r src/packaging/requirements-diagnostic.txt
  export TF_BUILD_NOTE=""
else
  echo "⚠ Python $($V -V | cut -d' ' -f2) : PySide6 6.9.3 ne le prend pas en charge → PySide6 récent, build NON CONFORME."
  $V -m pip install -q "PySide6-Essentials>=6.10.1,<6.13" "pyinstaller==6.22.3"
  export TF_BUILD_NOTE="Build locale NON CONFORME (Python $($V -V | cut -d' ' -f2)) — ne pas distribuer"
fi
export TF_LOCAL_BUILD=1
VERSION=$($V -c "import sys; sys.path.insert(0, 'src'); from ps4trophy.version import DIAGNOSTIC_VERSION as v; print(v)")
echo "PySide6 $($V -c 'import PySide6; print(PySide6.__version__)') · version de l'application : $VERSION"

echo "Compilation…"
cd src
../$V -m PyInstaller packaging/TrophyForgeDiagnostic.spec --noconfirm --log-level WARN
APP="dist/TrophyForgePS4 Diagnostic.app"

echo
echo "--- Compatibilité macOS de l'app compilée ---"
../$V packaging/check_macos_min.py "$APP" --json macos-compat.json > compat.txt 2>&1 && CONFORME=1 || CONFORME=0
MINOS=$(../$V -c "import json; print(json.load(open('macos-compat.json'))['observed_macos_min'])")
POLICY=$(../$V -c "import json; print(json.load(open('macos-compat.json'))['policy_macos_min'])")
if [ "$CONFORME" = "1" ]; then
  echo "✓ Conforme à la politique du projet : fonctionne à partir de macOS $POLICY."
  SUFFIXE="compilée"
else
  # l'Info.plist doit dire la vérité : on y inscrit le minimum réel, puis on re-signe
  /usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $MINOS" "$APP/Contents/Info.plist"
  codesign --force --deep -s - "$APP" >/dev/null 2>&1 || true
  echo "⚠ BUILD LOCALE NON CONFORME : exige macOS $MINOS ou plus récent (politique : $POLICY)."
  echo "  Fonctionne sur CE Mac, NE DOIT PAS être distribuée. Installe Python 3.13 (python.org) et relance."
  SUFFIXE="compilée, NON CONFORME, macOS $MINOS+"
fi

echo
echo "Test automatique de l'app compilée…"
mkdir -p t && cp "$ICI/Bases test Diagnostic/B_notre_modif.db" t/B.db 2>/dev/null && cp "$ICI/Bases test Diagnostic/C_reconstruite_console.db" t/C.db 2>/dev/null \
  && "$APP/Contents/MacOS/TrophyForgePS4-Diagnostic" --test-auto t/rapport.txt t/B.db t/C.db | head -6 \
  && { "$APP/Contents/MacOS/TrophyForgePS4-Diagnostic" --test-auto t/stats.txt t/B.db t/C.db --statistiques >/dev/null \
       && grep -q "statistiques uniquement" t/stats.txt && ! grep -q "jeu 1" t/stats.txt \
       && echo "✓ Export « statistiques uniquement » : totaux présents, aucun détail individuel" \
       || { echo "✗ Export « statistiques uniquement » en échec"; exit 1; }; } \
  || echo "(test automatique ignoré : bases de test absentes)"

# --- application installée à côté du script
DEST="$ICI/TrophyForgePS4 Diagnostic ($SUFFIXE).app"
if [ -e "$DEST" ]; then mkdir -p "$ICI/_ancienne version"; mv "$DEST" "$ICI/_ancienne version/$(basename "$DEST" .app) $(date +%Y%m%d-%H%M%S).app"; fi
ditto "$APP" "$DEST"

# --- paquet de distribution privée (seulement pour une build conforme)
if [ "$CONFORME" = "1" ]; then
  NOM="TrophyForgeDiagnostic-$VERSION-macos-arm64"
  PK="$TMP/paquet"; mkdir -p "$PK"
  ditto -c -k --keepParent "$APP" "$PK/$NOM.zip"          # archive définitive, jamais recompressée ensuite
  cp macos-compat.json CHANGELOG.md LICENSE "$PK/"
  sed "s/__VERSION__/$VERSION/g" packaging/LISEZMOI-diagnostic.txt > "$PK/LISEZMOI.txt"
  ( cd "$PK" && shasum -a 256 "$NOM.zip" > SHA256SUMS.txt )
  echo "$(../$V packaging/tree_hash.py "$APP")  $NOM.zip:TrophyForgePS4 Diagnostic.app/ (empreinte du dossier, packaging/tree_hash.py)" >> "$PK/SHA256SUMS.txt"
  { echo "Application (dossier) : $(du -sh "$APP" | cut -f1)"; echo "Archive : $(du -sh "$PK/$NOM.zip" | cut -f1)"; } > "$PK/TAILLES.txt"
  PDEST="$ICI/$NOM (paquet)"
  if [ -e "$PDEST" ]; then mkdir -p "$ICI/_ancienne version"; mv "$PDEST" "$ICI/_ancienne version/$NOM (paquet) $(date +%Y%m%d-%H%M%S)"; fi
  ditto "$PK" "$PDEST"
  echo
  echo "=== Paquet prêt : $PDEST ==="
  cat "$PDEST/SHA256SUMS.txt"
  cat "$PDEST/TAILLES.txt"
  echo "Compilation : $(grep -o '"build_commit": "[^"]*"' macos-compat.json) · $(grep -o '"python": "[^"]*"' macos-compat.json)"
else
  echo
  echo "(Pas de paquet de distribution : build non conforme.)"
fi

echo
echo "✓ Application : $DEST"
open "$DEST"
read -n1 -p "Appuie sur une touche pour fermer…"
