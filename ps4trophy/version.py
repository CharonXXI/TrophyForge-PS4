"""Source UNIQUE des numéros de version et de la politique de compatibilité.

- PROJECT_VERSION      : le projet TrophyForge-PS4 (éditeur compris).
- DIAGNOSTIC_VERSION   : l'application TrophyForge PS4 Diagnostic (affichée et dans les rapports).
- REPORT_FORMAT_VERSION: le format des rapports JSON, indépendant des deux autres.
- MACOS_MIN            : version minimale de macOS DÉCIDÉE par le projet. La compilation est refusée si un
                         binaire embarqué exige plus (packaging/check_macos_min.py). Ce n'est pas une conséquence
                         de la dernière version de PySide6 : c'est une politique.
- BUILD_COMMIT         : injecté à la compilation (fichier _build.py généré, non versionné), sinon « sources ».
"""
PROJECT_VERSION = "1.0-dev"
DIAGNOSTIC_VERSION = "1.0.0-alpha.4"
DIAGNOSTIC_BUNDLE_VERSION = "1.0.0"  # métadonnée numérique Apple (CFBundleShortVersionString)
REPORT_FORMAT_VERSION = 3
MACOS_MIN = "12.0"

try:
    from ._build import BUILD_COMMIT  # type: ignore
except ImportError:
    BUILD_COMMIT = "sources"
try:  # note de compilation : vide pour une build conforme, sinon l'avertissement à afficher
    from ._build import BUILD_NOTE  # type: ignore
except ImportError:
    BUILD_NOTE = ""


def provenance() -> dict:
    """Bloc d'identification ajouté à chaque rapport (aucune donnée personnelle)."""
    return {"application": "TrophyForge Diagnostic", "application_version": DIAGNOSTIC_VERSION,
            "project_version": PROJECT_VERSION, "format_version": REPORT_FORMAT_VERSION,
            "build_commit": BUILD_COMMIT, **({"build_note": BUILD_NOTE} if BUILD_NOTE else {})}
