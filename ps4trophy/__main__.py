"""Point d'entrée : `python -m ps4trophy` (ou l'exécutable Trophy Forge PS4 compilé)."""
import sys


def run():
    if len(sys.argv) > 1 and sys.argv[1] == "--webgrab":  # navigateur intégré (PSTHC / PSNProfiles)
        sys.argv = [sys.argv[0]] + sys.argv[2:]
        from ps3trophy.webgrab import main
    else:
        from .app import main
    main()


if __name__ == "__main__":
    run()
