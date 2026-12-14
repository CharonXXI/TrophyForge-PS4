"""Point d'entrée : `python -m ps3trophy` (ou l'exécutable compilé)."""
import sys


def run():
    if len(sys.argv) > 1 and sys.argv[1] == "--webgrab":  # navigateur intégré, lancé dans un processus à part
        sys.argv = [sys.argv[0]] + sys.argv[2:]
        from .webgrab import main
    else:
        from .gui import main
    main()


if __name__ == "__main__":
    run()
