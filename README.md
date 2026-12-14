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

**Protection des données :**
- les fichiers d'origine ne sont jamais modifiés, quel que soit le dossier de sortie choisi ;
- chaque génération crée un nouveau dossier daté, construit sous un nom temporaire puis renommé d'un coup ;
- une erreur (droits, disque plein…) ne laisse rien derrière elle ;
- les bases sont lues en lecture seule ;
- une copie des originaux (`original/`) est jointe pour revenir en arrière, avec un `manifest.json` d'empreintes SHA-256, sans identifiant de compte ;
- un `LISEZMOI.txt` donne l'import et le retour arrière.

- Lancer : `Lancer Trophy Forge PS4 (Mac).command` / `(Windows).bat`, ou `python -m ps4trophy`.
- Compiler : `pyinstaller TrophyForgePS4.spec`.

| Éditeur | Menu Dates |
|---|---|
| ![Éditeur](docs/img/app/editeur.png) | ![Menu Dates](docs/img/app/menu_dates.png) |
| **Dates cohérentes** | **Génération du dossier Apollo** |
| ![Dates cohérentes](docs/img/app/dates_coherentes.png) | ![Génération](docs/img/app/generation.png) |

![Infos en ligne PSTHC / PSNProfiles](docs/img/app/en_ligne.png)

⚠ Usage hors ligne uniquement : ne synchronise jamais un set modifié avec le PSN.

## Où on en est

| | |
|---|---|
| ✅ | Format de `TRPTITLE.DAT` / `TRPTRANS.DAT` décodé |
| ✅ | Déblocage avec date choisie, **reproduit à l'octet près** ce qu'écrit la console |
| ✅ | Fichiers modifiés importés avec Apollo : **acceptés par la PS4** (ré-export identique) |
| ✅ | Mise à jour de `trophy_local.db` (ce que la console affiche) |
| ✅ | **Affichage validé sur console** : trophée visible avec la date choisie, progression 11 % (14/12/2026) |
| ✅ | Compteur platine à 1 expliqué et corrigé (bitset des trophées obtenus) : **validé sur console**, 0 platine · 1 or · 1 argent · 11 % |
| ⏳ | Erreur NP-35645-3 sur tous les jeux, apparue après les tests : piste = trophy_local.db modifiée (test : laisser la console la reconstruire) |
| ⏳ | 4 octets du journal encore inconnus |
| 🔜 | Homebrew PS4 (C/C++, OpenOrbis) |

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
