<p align="center"><img src="docs/img/ICON0.png" width="160" alt="Trophy Forge PS4"></p>

# Trophy Forge PS4


Recherche et code pour lire et modifier les **trophées PS4** : débloquer un trophée **à la date de son choix**,
avec la progression, les sessions et le journal cohérents, dans les fichiers déchiffrés d'un set
(export Apollo) **et** dans la base que la console affiche.

> Projet de recherche, en cours. L'application de bureau ci-dessous est expérimentale. Un homebrew PS4 est prévu.
> Version PS3 (application Mac / Windows) : [CharonXXI/TrophyForge](https://github.com/CharonXXI/TrophyForge).

## L'application Trophy Forge PS4

Elle édite les trophées d'une PS4 jailbreakée à partir d'un export **Apollo** (`TRPTITLE.DAT` / `TRPTRANS.DAT`) et de la base `trophy_local.db` du profil. Elle reprend le moteur de [Trophy Forge](https://github.com/CharonXXI/TrophyForge), embarqué ici dans `ps3trophy/` :

- dates cohérentes (sessions, rareté, étapes, fermeture des serveurs) ;
- vérifications et rareté PSTHC / PSNProfiles ;
- copie de la progression d'un joueur ;
- traduction PSTHC.

Elle affiche aussi les images du jeu, qu'elle lit dans `TROPHY.TRP`. Les trophées déjà obtenus sur la console restent intouchables. L'app génère le dossier à réimporter avec Apollo, plus la base corrigée (désactivable), dans un zip.

**Archive générée (privée) :**

```text
<NPWR>_<date>_PRIVE/            (+ <NPWR>_<date>_PRIVE.zip)
  ARCHIVE_PRIVEE.txt            données personnelles : ne pas publier, ne pas transmettre
  LISEZMOI.txt                  import et retour arrière
  manifest.json                 empreintes SHA-256, sans identifiant de compte
  a_importer/<NPWR>/            set modifié, à importer avec Apollo
  a_importer/trophy_local.db    base modifiée : seulement si l'option EXPÉRIMENTALE est cochée (décochée par défaut)
  sauvegarde/<NPWR>/            tes fichiers d'origine
  sauvegarde/trophy_local.db    ta base d'origine (toujours, si une base était ouverte)
```

**Protection des données :**
- les fichiers d'origine ne sont jamais modifiés, quel que soit le dossier de sortie ;
- une sortie à l'intérieur du dossier du jeu est refusée. Le contrôle passe par le chemin réel et l'identité de fichier, ce qui couvre les liens symboliques et physiques ;
- la construction se fait dans un dossier temporaire unique du même disque, puis la publication se fait par renommage atomique, avec un nom réservé de façon exclusive : deux générations simultanées ne se mélangent pas ;
- une erreur avant publication ne laisse rien derrière elle. Une erreur sur le zip est annoncée comme **réussite partielle** : le dossier est complet, le zip est absent ;
- les empreintes des originaux sont vérifiées avant, après, et après une erreur ;
- les bases sont lues en lecture seule ;
- **l'option « inclure la base modifiée » est expérimentale et décochée par défaut** (menu Avancé). Une base modifiée a déjà été suivie d'une reconstruction par la console, pendant laquelle 3 trophées ont disparu. L'absence de base modifiée n'est pas pour autant une garantie de compatibilité.

- Lancer : `Lancer Trophy Forge PS4 (Mac).command` / `(Windows).bat`, ou `python -m ps4trophy`.
- Compiler : `pyinstaller TrophyForgePS4.spec`.

| Éditeur | Menu Dates |
|---|---|
| ![Éditeur](docs/img/app/editeur.png) | ![Menu Dates](docs/img/app/menu_dates.png) |
| **Dates cohérentes** | **Génération du dossier Apollo** |
| ![Dates cohérentes](docs/img/app/dates_coherentes.png) | ![Génération](docs/img/app/generation.png) |

![Infos en ligne PSTHC / PSNProfiles](docs/img/app/en_ligne.png)

⚠ Usage hors ligne uniquement : ne synchronise jamais un set modifié avec le PSN.

## Où on en est : niveau de confiance

« Validation » dit comment c'est établi, « Échantillon » sur combien de cas. Tout vient d'**une seule console et d'un seul profil**.

| Élément | Validation | Échantillon | Généralisation |
|---|---|---|---|
| Format `TRPTITLE.DAT` / `TRPTRANS.DAT` (dates, compteurs, journal) | Reproduit à l'octet près (hors champs tirés par la console) | **2 jeux**, 4 déblocages réels en jeu | À élargir |
| Fichiers modifiés acceptés à l'import Apollo | Vérifié sur console (ré-export identique) | 1 jeu | À élargir |
| Octet 0x600+0x60 / 0x700+0x20 = bitset des trophées obtenus | Vérifié sur console (platine fantôme corrigé : 0 · 1 · 1 · 0, 11 %) | 1 jeu | Limitée |
| Affichage d'un trophée avec la date choisie | Vérifié sur console | 1 jeu | Limitée |
| Formule de progression (or 90, argent 30, bronze 15, platine 0, DLC compris, arrondi bas) | Vérifiée dans une base reconstruite par la console | 40 jeux, dont 11 avec DLC et 2 sans platine | À élargir |
| Identifiant de compte (8 octets) dans les deux fichiers du set | Observé | 1 profil | Non établie |
| La console peut recréer `trophy_local.db` à partir des sets | Fortement étayé par la comparaison avant/après (identifiants renumérotés, fichier recompacté) | 1 événement | Déclencheur inconnu |
| **Perte de trophées lors de cette recréation** | Observée (3 trophées obtenus → non obtenus, sur 2 jeux jamais touchés par l'outil) | 1 événement | Cause non démontrée |
| `TROPHY.TRP` : images PNG en clair, textes `.ESFM` chiffrés | Vérifié | 1 jeu | À élargir |
| Erreur NP-35645-3 (tous les jeux) | Observée | 1 console | Cause inconnue, signification officielle inconnue |
| 4 octets du journal (+60) | Inconnus. Observé sur **28 valeurs réelles** : multiples de 0x10 avec le bit 4 à 1, plage étroite (0x8138… – 0x820C…), valeurs répétées pour des déblocages rapprochés d'une même session, sans lien avec l'heure. Allure d'une adresse mémoire du jeu plutôt que d'une somme de contrôle (hypothèse). L'outil continue d'y écrire des octets aléatoires et ne cherche pas à imiter ces valeurs. | 2 jeux | Non établie |
| Heure de lancement du jeu (0x600 + 0x20) | Observé : mise à jour à chaque lancement du jeu | 1 jeu, 3 lancements | À élargir |
| Champ `revision` (sha1) de la base | Inconnu : ne correspond à aucun SHA-1 de fichier, bloc ou entrée testé | 1 profil | Non établie |
| Compilation autonome (PyInstaller) | Non testée | 0 | Non établie |
| Homebrew PS4 | Prévu | — | — |

### Hypothèses abandonnées

À ne pas réintroduire sans nouvelle observation.

- *Les 8 octets du bloc 2 sont un hash.* Faux : c'est l'identifiant du compte.
- *L'octet 0x600+0x60 est une progression.* Faux : c'est un bitset des trophées obtenus. Il causait le platine fantôme.
- *La base contient des tables comme `ACCOUNT_INFO_tbl`.* Ce schéma, proposé par une autre IA, n'existe pas dans la base réelle.
- *NP-35645-3 est sans lien avec nos fichiers.* Conclusion retirée : témoignage contraire de l'utilisateur, cause non établie.
- *`schema_version` qui diminue prouve une reconstruction.* Ce n'est qu'un indice parmi d'autres, pas un compteur de reconstructions.

## TrophyForge PS4 Diagnostic (application autonome, 1.0.0-alpha.1)

Une application séparée, **en lecture seule**, qui analyse une base `trophy_local.db` ou en compare deux, puis exporte des rapports. Elle **n'embarque pas** le moteur PS3 ni les modules de modification. Elle ne communique ni avec la console ni avec Internet, et ne garde aucun historique des fichiers ouverts.

- Lancer depuis les sources : `python TrophyForgeDiagnostic.py`.
- Compiler : `pyinstaller packaging/TrophyForgeDiagnostic.spec --noconfirm` (mode dossier).
- **Compiler sur son Mac** : `packaging/macos/Compiler le Diagnostic (Mac).command`, à placer à côté de `sources_diagnostic.zip` (archive du dépôt). Le script travaille dans un dossier temporaire.
  - **Python 3.10 à 3.13** : il utilise PySide6 6.9.3, la version épinglée du projet, et produit une app **conforme** (macOS 12 minimum).
  - **Python 3.14 seulement** : PySide6 6.9.3 ne le prend pas en charge, donc le script installe une version récente de PySide6. L'app produite est une **build locale non conforme**. Elle exige une version plus récente de macOS : le script l'affiche, l'inscrit dans le nom de l'app et dans son `Info.plist`, et la re-signe. Elle fonctionne sur le Mac qui l'a compilée, mais **ne doit pas être distribuée**. Pour une build distribuable, il faut installer Python 3.13 depuis python.org.
- Versions compilées Windows, macOS et Linux : générées par GitHub Actions (onglet *Actions*, workflow « Diagnostic »). Ce workflow exécute la suite de tests complète sur chaque système, compile l'application, puis lance le programme compilé (mode `--test-auto`) sur des bases de test rangées dans un dossier dont le nom contient un accent et un espace.
- Exports possibles :
  - **anonymisé** (par défaut, partageable) ;
  - **statistiques seules** (aucun numéro de trophée) ;
  - **privé** (avec confirmation, à ne pas diffuser).
- Les niveaux de gravité sont signalés par des symboles (✓ ℹ ⚠ ✗) en plus des couleurs.

## Diagnostic (lecture seule)

Menu **Diagnostic** de l'app, ou en ligne de commande :

```text
python -m ps4trophy.diagnostics avant.db apres.db            # comparaison, rapport anonymisé
python -m ps4trophy.diagnostics base.db                      # une seule base
python -m ps4trophy.diagnostics avant.db apres.db --prive    # rapport complet, à garder pour soi
options : --json, -o fichier
```

- **Lecture seule :** les bases sont ouvertes avec `mode=ro` et rien n'est réparé.
- **Appariement par clés stables :** NPWR pour un jeu, (NPWR, numéro) pour un trophée. On n'utilise jamais les identifiants internes que la console renumérote.
- **Catégories distinguées :**
  - trophées perdus, gagnés ou redatés ;
  - lignes supprimées, dont celles de trophées obtenus ;
  - jeux disparus ;
  - attributs ;
  - métadonnées de jeu ;
  - incohérences de compteurs persistantes, de nature changée, disparues ou nouvelles ;
  - structure et organisation physique SQLite.
- **Rapport anonymisé :** construit par **liste blanche**. Il ne contient que des compteurs, des résultats de contrôles et des numéros de trophées rattachés à des alias (« jeu 1 »…, propres à chaque rapport). Il ne contient aucun NPWR, titre, date, chemin, identifiant de compte ni empreinte de fichier. Il ne faut pas le confondre avec l'**archive privée** produite par la génération.

### Format des rapports

`format_version` 3 (`1.0-dev`).

Changements de la version 3 :

- ajout de `differences.games_with_both_changes`, `games_with_metadata_only`, `games_with_trophy_changes_only` et `games_unchanged` ;
- ajout de `differences.game_fields_direction` : pour chaque champ, valeur augmentée, diminuée ou non comparable. **Une variation n'est pas qualifiée d'anomalie.**
- nouveau niveau d'export `level: statistics_only`, sans numéros de trophées ni alias de jeux.

Changements de la version 2 (par rapport à la version 1) :

- `differences.affected_games` est **supprimé**. Il était ambigu : il ne comptait que les jeux dont les trophées avaient changé. Il est remplacé par :
  - `games_with_trophy_changes` ;
  - `games_with_metadata_changes` ;
  - `games_with_any_changes` (l'union des deux, pas leur somme).
- Ajouts :
  - `differences.removed_unlocked_trophies` et `removed_unlocked` ;
  - `counter_mismatches.persistent`, `changed_nature`, `disappeared`, `new` et `before_detail` ;
  - `software_version`.
- `DATA_LOSS_DETECTED` est aussi émis quand la ligne d'un trophée obtenu disparaît, ou quand un jeu disparaît.

### Limites du diagnostic

- Il ne compare que `trophy_local.db`. Les fichiers de set et `trophy_net.db` ne sont qu'inspectés (présence, taille, empreinte, structure).
- Une « perte » veut dire « obtenu dans l'état A, non obtenu ou absent dans l'état B ». Le diagnostic constate, il **n'explique pas la cause**.
- `RECREATION_PROBABLE` n'est qu'un indice : baisse de `schema_version` et renumérotation observées ensemble. Par construction, cette alerte n'apparaît que dans le sens chronologique.
- La cohérence des compteurs repose sur la formule de progression, vérifiée sur un seul profil de 40 jeux.
- Un schéma incomplet (table ou colonne manquante) est refusé, pas comparé partiellement.

## Contenu

```
ps4trophy/trp.py   lecture d'un set, compte PSN, déblocage d'un trophée
ps4trophy/db.py    recopie l'état du set dans trophy_local.db
tests/             5 tests (reproduction exacte, compte, base, cohérence, bitset)
exemples/A_Way_Out_NPWR13087_00/   un vrai set, anonymisé, à chaque étape
   1_export_initial/          aucun trophée
   2_apres_trophee1_en_jeu/   après un trophée obtenu EN JOUANT (référence)
   3_notre_zip_trophee2/      + un trophée écrit par notre code
   4_export_apres_import/     ré-export après import Apollo (= identique au 3) + base locale
docs/img/ICON0.png            icône du futur homebrew
```

## Utilisation

```bash
python3 -m pytest -q                                             # 5 passed
python3 -m ps4trophy.trp exemples/A_Way_Out_NPWR13087_00/4_export_apres_import
```

```python
import datetime as dt
from zoneinfo import ZoneInfo
from ps4trophy import trp, db

ts = trp.PS4TrophySet("dossier_export_apollo")      # contient TRPTITLE.DAT + TRPTRANS.DAT
ts.unlock(3, dt.datetime(2026, 12, 14, 21, 30, tzinfo=ZoneInfo("Europe/Paris")))
ts.save()
db.sync_db("trophy_local.db", ts)                   # copie de la base récupérée par FTP
```

Puis, sur la PS4 (jailbreak + GoldHEN + Apollo) :
1. Copier `TRPTITLE.DAT` et `TRPTRANS.DAT` par FTP dans le dossier d'export d'Apollo, **sur la console** :
   `/data/apollo/<utilisateur>/<NPWR>_<dossier>/`.
2. Apollo → Trophies → le jeu → **Import decrypted trophy files** (les deux fichiers, un par un).
3. Remplacer `/user/home/<utilisateur>/trophy/db/trophy_local.db` par la base modifiée (garder l'original).
4. Redémarrer.

⚠️ Toujours garder une copie des originaux. Sur un profil lié au PSN, les trophées modifiés peuvent être
synchronisés et le compte banni.

## Ce qu'on sait

### Les fichiers sur la console
| Fichier | Rôle |
|---|---|
| `/user/home/<id>/trophy/data/<NPWR>/trophy.img` | conteneur PFS chiffré du set |
| `/user/home/<id>/trophy/data/<NPWR>/sealedkey` | clé du conteneur, propre au profil et à la console |
| `/user/home/<id>/trophy/db/trophy_local.db` | base SQLite **affichée** par la console |
| `/user/home/<id>/trophy/db/trophy_net.db` | copie des données du PSN (rareté, profils consultés), réécrite en ligne |

Le conteneur ne s'ouvre que sur la console elle-même (Apollo le monte avec les fonctions système).
Un set n'existe sur un profil que si le jeu y a été lancé une fois : pas de « stock » de sets comme sur PS3.

### Format de TRPTITLE.DAT / TRPTRANS.DAT
Même principe que `TROPUSR.DAT` / `TROPTRNS.DAT` sur PS3 : en-tête, table de blocs (type, taille, nombre,
offset), chaque entrée = 16 octets d'en-tête + données, big-endian.
Dates = microsecondes depuis le 01/01/0001 UTC, **toujours par paire** (heure à la seconde, puis le même
instant ~1 s plus tard avec les microsecondes).

| Fichier / bloc | Contenu |
|---|---|
| bloc 2 (les deux fichiers) | +8 révision (+4 par écriture), +16 paire « dernière mise à jour », **+0x20 ID du compte PSN** (8 octets) |
| TRPTITLE 0x200 / 0x300 | CUSA du jeu / NPWR |
| TRPTITLE 0x500[k] | fiche fixe : id, type (1 platine, 2 or, 3 argent, 4 bronze), caché |
| TRPTITLE 0x800[k] | +4 obtenu = 1, +8 = 0x2000, +16 paire de dates |
| TRPTITLE 0x600 | +0 compteur +1, +0x20 paire « lancement du jeu », +0x30 paire « dernier trophée », **+0x60 bitset des trophées obtenus** (16 octets, bit k = octet k//8, bit k%8) |
| TRPTITLE 0x700[g] | une entrée par groupe (+0 = n° de groupe, -1 = jeu de base) : +0x10 paire dernier trophée, **+0x20 bitset des trophées obtenus du groupe** |
| TRPTRANS 0x100 | +0x34 nombre d'entrées du journal ; contient aussi un bloc de 0x90 octets au rôle inconnu, qui ne change pas (remplacé par `AA…` dans les exemples) |
| TRPTRANS 0x200[n] | journal : n°, type (1 installation, 2 trophée), CUSA, id, type du trophée, 0x2000, **4 octets inconnus**, paire de dates |

- **Aucune signature ne change** quand un trophée tombe : la protection, c'est le conteneur chiffré.
- **Le set porte l'ID du compte** (bloc 2) : `set_account()` le change, comme « adapter à mon compte » sur PS3.
  Non testé sur console.
- **Progression %** = points obtenus / points totaux, **DLC compris**, platine non compté (Or 90, Argent 30,
  Bronze 15), arrondi vers le bas. Conforme pour **40 jeux sur 40** après reconstruction de la base par la console.
- **La console reconstruit `trophy_local.db` à partir des fichiers** : ses compteurs par type viennent du **bitset**
  0x600 +0x60, pas des fiches. Un bitset faux donne des compteurs faux (cas vécu : platine compté à 1).
  `repair_bits()` recalcule les bitsets à partir des fiches.
- **Les 4 octets du journal** n'existent que dans les entrées « trophée » (l'entrée « installation » a une autre
  disposition). Un seul échantillon produit par la console à ce jour (`814e4850`) : ce n'est ni un CRC32, ni un
  Adler-32, ni le début d'un MD5/SHA-1/SHA-256 des champs de l'entrée, du compte ou du NPWR (255 combinaisons
  testées). Il faut un deuxième trophée obtenu en jeu pour savoir s'ils sont constants ou propres à chaque entrée.

### La base affichée (trophy_local.db)
`tbl_trophy_title` (un jeu : progression, compteurs par type, dates, révisions des fichiers),
`tbl_trophy_flag` (un trophée : visible, obtenu, `time_unlocked`, `time_unlocked_uc` au format
`2026-12-12T21:57:46.00Z`), `tbl_trophy_group` (packs), `tbl_trophy_title_entry`.
**L'import Apollo ne la met pas à jour** : il faut écrire les deux, d'où `db.sync_db`.
`db.check_counts` vérifie que les compteurs de chaque jeu (par type) et la progression correspondent aux
trophées obtenus : utile pour contrôler une base après import ou modification.
La base **ne contient pas l'ID du compte** (vérifié sur deux bases réelles) : il n'est que dans les fichiers du set.

### Outils existants (relus)
- **Apollo** (bucanero) : export / import des fichiers déchiffrés ; son déblocage « XMB only » écrit seulement
  dans la base, à l'heure actuelle, et compte la progression au nombre de trophées.
- **PS4 Tools** (xDPx) : déblocage par la base puis méthode « hijack ». **Trophy Unlocker** : pkg fabriqué depuis
  les fichiers d'un jeu. **GoldHEN** : correctif des horodatages.
- Aucun outil public trouvé qui écrit des dates choisies dans les vrais fichiers du set.

## Exemples anonymisés
Les fichiers de `exemples/` viennent d'un vrai export. L'ID du compte y est remplacé par `0123456789abcdef`,
le bloc inconnu de `TRPTRANS` par des `AA`, et la base ne contient plus que ce jeu (autres jeux, révision
utilisateur et dates de synchronisation effacés). Ils servent aux tests et à l'étude du format, pas à être
importés sur une console.

## Licence
MIT. Pas affilié à Sony Interactive Entertainment. PlayStation et PS4 sont des marques de Sony.

## Images des trophées : `TROPHY.TRP`

Les images ne sont pas dans l'export Apollo. Elles se trouvent dans `/user/trophy/conf/<NPWR>/TROPHY.TRP`, à côté de `TRPPARAM.INI`, qui contient `NPCOMMID=<NPWR>`.

Format, en big-endian :

- en-tête : magic `DC A2 4D 00`, version 3, taille du fichier (u64), nombre d'entrées, taille d'une entrée (`0x40`) ;
- table des entrées à partir de `0x60` : nom (32 octets), offset (u64), taille (u64), drapeaux (u32).

Les `.ESFM` (textes, drapeaux `3`) sont chiffrés. Les `.PNG` (`ICON0`, `TROPxxx`, `GRxxx`, drapeaux `0`) sont en clair et s'extraient directement.
