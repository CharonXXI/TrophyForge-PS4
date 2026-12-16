# Changelog — TrophyForge PS4 Diagnostic

## 1.0.0-alpha.4 — corrections des rendus (contrôle du binaire alpha.3 par Codex, message 009)

- Analyse d'une base seule : alertes calculées (`warnings` : WAL_COMPLETENESS_UNKNOWN, AMBIGUOUS_KEYS,
  COUNTERS_INCONSISTENT, SQLITE_INTEGRITY_ERROR), affichées dans l'onglet Alertes et dans le rapport texte, avec
  l'état à réception (complétude) et les clés en double.
- Export « statistiques uniquement » en texte : ne plantait plus (`KeyError: 'lost'`) ; il indique le niveau
  et ne contient aucun détail par jeu ni par trophée.
- Rapport texte de comparaison : section « état à réception » et explication de chaque alerte.
- Mode automatique : option `--statistiques` ; le script de compilation vérifie aussi cet export.
- L'alpha.3 (compilée, non distribuée) n'a pas ces corrections.

## 1.0.0-alpha.3 — corrections issues de la relecture croisée Claude ↔ Codex (discussion 001 à 007)

- Validée sur les sources par Codex (message 007) : 96 tests, scénarios WAL, liens symboliques, doublons, verrou.

- Diagnostic : l'empreinte d'une base inclut l'état de `-wal` et `-journal` (création, modification,
  disparition). Une transaction validée dans le WAL rend le résultat périmé et bloque l'export.
- Diagnostic : toutes les lectures d'une base (compteurs compris) se font dans une seule transaction,
  donc sur le même instantané.
- Diagnostic : les clés stables en double (jeu, ou jeu + trophée) sont signalées (`AMBIGUOUS_KEYS`,
  `ambiguous_keys`) et exclues des conclusions de gain ou de perte.
- Éditeur : la sauvegarde de `trophy_local.db` est un instantané SQLite cohérent (`Connection.backup`),
  transactions du WAL comprises ; la base expérimentale en est dérivée ; aucun `-wal`/`-shm` ne reste dans
  l'archive ; le contrôle des originaux couvre aussi `-wal`/`-journal`.
- Lot E.4 (relecture Codex 003) : l'état d'une base est relevé À RÉCEPTION, avant toute connexion SQLite
  (`reception_state` : en-tête WAL, compagnons, complétude). Une base en mode WAL reçue sans `-wal` donne
  l'alerte `WAL_COMPLETENESS_UNKNOWN` (complétude indéterminée), visible dans la synthèse et le rapport
  anonymisé (`wal_at_reception`, booléens seulement).
- Lecture seule renforcée : une base en mode WAL sans aucun compagnon est ouverte en `immutable`, pour ne plus
  créer `-wal`/`-shm` à côté du fichier (constaté par Codex dès la sélection du fichier).
- Un jeu touché seulement par une clé ambiguë est classé « comparaison partielle », plus « inchangé ».
- Test des images : cache isolé dans un dossier temporaire.
- Relecture Codex 005 : liens symboliques. Les compagnons (`-wal`, `-shm`, `-journal`) sont cherchés à côté
  du fichier RÉEL, comme le fait SQLite (lecture, instantané, empreintes du Diagnostic et de l'éditeur).
  Avant, un lien vers une base en WAL actif pouvait être lu en `immutable` et perdre les transactions.
- Nouvelle sélection explicite du même fichier : l'état à réception est relevé de nouveau.
- Base verrouillée par un autre programme : message clair, ancien résultat effacé, reprise possible.
- Tests de l'interface : tout dialogue inattendu fait échouer le test avec son texte (plus de blocage).

## 1.0.0-alpha.2 — première distribution expérimentale privée (macOS arm64)

- Validation humaine : MacBook Pro M1, macOS 26.6 (comparaison B → C conforme).
- Design Trophy Forge (thème XMB), disposition compacte, synthèse et onglets redimensionnables,
  message d'accueil, « Export privé » grisé quand il est désactivé.
- Compilation locale sur Mac (`packaging/macos/Compiler le Diagnostic (Mac).command`) : environnement
  virtuel isolé dans un dossier temporaire, Python 3.13 → 3.10 préféré (versions épinglées), paquet complet
  (zip, SHA256SUMS, macos-compat.json, LISEZMOI). Une build avec Python 3.14 est marquée NON CONFORME
  (nom de l'app, Info.plist, titre de la fenêtre, À propos).
- `macos-compat.json` détaillé (politique, minimum observé, conformité, versions, machine de compilation).

## 1.0.0-alpha.1 (en préparation, non publiée)

Application autonome en lecture seule : analyse d'une base `trophy_local.db`, comparaison de deux bases,
rapports anonymisé / statistiques seules / privé. Format de rapport 3.

### Corrigé avant publication (lot E.1)
- Les résultats sont invalidés dès que la sélection change (nouveau fichier, glisser-déposer, inversion,
  retrait, échec d'analyse, fichier modifié pendant ou après l'analyse) ; exports et copie désactivés.
- Compatibilité macOS : la compilation précédente embarquait des modules exigeant macOS 26.0 (PySide6 6.12.1)
  et des frameworks Qt exigeant 14.4, alors que l'Info.plist annonçait 11.0. Politique désormais fixée
  (`MACOS_MIN = 12.0`), PySide6 épinglé en 6.9.3, et contrôle automatique bloquant.

### Ajouté
- Bouton « ⇅ Inverser », fiche de chaque base (taille, jeux, trophées), alias temporaires jamais exportés,
  indication « même fichier » / « fichiers identiques ».
- Versions centralisées (`ps4trophy/version.py`) et identifiant de compilation dans les rapports.
- Archives nommées avec version et architecture, `SHA256SUMS.txt`.

### Compilation locale (macOS)
- Script `packaging/macos/Compiler le Diagnostic (Mac).command`. Avec Python 3.14, PySide6 6.9.3 est indisponible : la build locale utilise une version récente de PySide6, est marquée non conforme et indique son macOS minimal réel (nom de l'app, Info.plist).

### Limites connues
- macOS : Apple Silicon (arm64) uniquement. Applications non signées (Apple, Microsoft).
- Aucune réparation : le Diagnostic constate, il n'explique pas les causes.
