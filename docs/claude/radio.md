# Radio : import des lots, purge, page Radio, bloc RETEX

Les echanges radio d'une epreuve (un enregistrement par prise de parole, transcrit et analyse par le modele local du Mac) arrivent dans Cockpit par un **lot** (zip) produit hors serveur. Cockpit les stocke, les rattache aux fiches de main courante, les affiche (fiche, page `/radio`), nourrit le RETEX avec des chiffres, et les **purge a echeance**.

Contrat du lot (autorite, versions 1, 2, 3) : `TITAN/radio/CONTRAT_LOT.md`. Conception : `docs/superpowers/specs/2026-12-05-radio-cockpit-import-page-retex-design.md`. Rattachement aux fiches et audio d'une fiche : `docs/claude/main-courante.md` (section Echanges radio).

## Fichiers

| Fichier | Role |
|---|---|
| `radio_lot.py` | Lecture / validation du zip (`open_lot`), `simulate`, `apply`, `LotError` (code + detail). Aucune route. |
| `radio_admin.py` | Page admin `/admin/radio` et API d'envoi par morceaux, jobs en fond, `sweep`. |
| `radio_page.py` | Page `/radio` et `/api/radio/{editions,edition,echanges}` (lecture seule). |
| `pcorg_radio.py` | Routes par fiche, audio, `can_read_tx`, `channel_excluded`, `safe_audio_path`. |
| `radio_retex.py` | Bloc `radio` du RETEX (liste blanche, `scrub`), purge de la section radio des RETEX. |
| `scripts/import_radio_transmissions.py` | Meme import en ligne de commande (simulation par defaut, `--apply`). |
| `scripts/radio_purge.py` | Purge a echeance (simulation par defaut, `--apply`). |
| `static/js/radio.js`, `static/js/admin_radio.js` | Interfaces. |

## Collections

- `radio_transmissions` : `_id` = `rc26-<sha1>`, `canal`, `date`, `heure`, `radio_id`, `duree`, `texte`, `texte_corrige`, `audio` (chemin relatif sous `RADIO_AUDIO_ROOT`), `event`, `year`, `lot_id`, `imported_at`, **`expire_at`**. Index `expire_at` et `(event, year, date, heure)`.
- `radio_analyses` : un document par fichier d'analyse du lot (`analyses.json`, `formation.json`, `anticipation.json`, `memoire.json`, `medspec_agregats.json`, `retex_radio.json`) : `event`, `year`, `fichier`, `data`, `expurge` (bool), `version_lot`, `lot_id`, `courant`, `imported_at`, `expire_at`. Un nouvel import passe les anciens a `courant: false` (rien n'est supprime avant la purge).
- `radio_lots` : journal des lots (`_id` = `lot_id`) : `manifest`, `simulation`, `imported_by`, `expire_at`.
- Fiches `pcorg` : champ de premier niveau `radio_links: [{tx_id, score, ecart_min, source}]` + `radio_links_at`, jamais dans `comment_history`.
- `edition_retex` : `dataset.blocs.radio` et `section_radio` (retex_radio.json d'origine, affiche tel quel dans le HTML).

### `expire_at`

Minuit Paris du lendemain de `expire_le` du manifeste, en UTC aware (`"2029-09-27"` devient `2029-09-27T22:00:00+00:00` en heure d'ete). **Borne de politique** : `expire_at` ne peut pas depasser `periode.fin` + 3 ans + 7 jours (sinon lot refuse, code `expiration_hors_politique`) ; un lot v1 sans `periode` est borne au 31/12 de l'annee + 3 ans + 7 jours. Au rejeu, les echanges de l'epreuve sans `expire_at` (anciens imports) la recoivent (`echeance_rattrapee`).

## Import

### Page `/admin/radio` (admin, page admin `radio_import`)

1. **Envoi par morceaux de 8 Mio** (`/api/admin/radio/upload/start`, `.../<token>/chunk?index=N`, `.../<token>/finish`) : la limite IIS du `web.config` n'a pas a etre relevee. Morceaux envoyes en `application/octet-stream`. Le serveur refuse un morceau sans `Content-Length`, copie le flux par blocs de 1 Mo avec un budget de 8 Mo, verifie le sha256 d'ensemble a l'assemblage. `finish` est idempotent (rejouable apres une coupure). Zip assemble sous `uploads/radio_lots/<token>/lot.zip` (gitignore).
2. **Job de fond** (`/api/admin/radio/job/<job>`) : `open_lot` puis `simulate`, resultat consultable par interrogation. Rien n'est ecrit.
3. **Appliquer** (`.../apply`) lance `apply` en fond ; **Abandonner** (`.../abandon`) supprime le zip. Le zip est aussi supprime apres application.
4. **Limites** : 3 sessions d'envoi en cours au plus (429 `trop_d_envois`), 3 jobs vivants au plus ; une session non terminee est balayee apres **2 h**, un zip assemble apres **24 h** (`_sweep_uploads`, appele a l'envoi, a `/lots` et au chargement de la page : expire d'abord les jobs `pret` de plus de 24 h (`_purge_jobs`, dossier supprime), puis `sweep`, qui ne touche jamais un job vivant). Si la page n'est jamais rouverte, la purge quotidienne (`scripts/radio_purge.py --apply`) balaye aussi `uploads/radio_lots` : tout dossier de plus de 24 h (`envois_balayes`). Garantie : les voix ne restent pas plus de 24 h environ sur le serveur par un envoi abandonne.

La simulation affiche : epreuve, version, periode, echeance, echanges (rattaches, cites seulement, nouveaux), fiches (dans le lot, trouvees, introuvables, hors epreuve), liens a ecrire / ecartes, **liens automatiques retires** (`liens.auto_retires`) et fiches videes (`fiches.videes`), audio (nouveaux / deja presents), analyses presentes, fichiers expurges, MED SPEC verifie, echanges sans echeance en base.

### Script

```
python scripts/import_radio_transmissions.py LOT.zip              # simulation
python scripts/import_radio_transmissions.py LOT.zip --apply
```

Options `--db`, `--mongo`, `--audio-root`, `--by`. Code de sortie 2 si le lot est refuse. `RADIO_AUDIO_ROOT` obligatoire pour ecrire (`audio_non_configure`).

### Regles de l'application (`radio_lot.apply`)

- **Rien n'est supprime** a l'import, sauf le remplacement des liens `source == "auto"` des fiches presentes dans le lot : liens auto remplaces, **dedoublonnes par `tx_id` (un lien manuel l'emporte)** ; un lien dont l'echange n'est pas dans le lot est **ecarte** (orphelin).
- **Fiches limitees a l'epreuve du lot** (`event` identique, `year` en int ou str) : une fiche d'une autre epreuve est comptee `hors_epreuve`, jamais ecrite.
- Ecriture des fiches : garde `cockpit_rev`, `$inc bounce_rev` ; une fiche modifiee pendant le passage est listee dans `fiches_non_ecrites` (relancer).
- Idempotent : echanges en upsert, audio copie seulement s'il manque (taille comparee), analyses non reinserees si deja presentes. Un rejeu rend `audio_copies: 0`, `analyses_inserees: 0`.
- Refus du lot (`LotError`) : zip dangereux (chemins absolus, `..`), taille decompressee > 2 Go, fichier d'analyse > 15 Mo, version hors 1/2/3, **tout canal MED SPEC** (echange, audio, ou chemin d'audio), expiration hors politique, echange sans son audio (`audio_manquant`), **membre `audio/` cite par aucun echange** (`audio_non_reference` : il resterait orphelin sur le disque). Chemin d'audio non canonique (`./`, `//`, `/` final ; membre du zip ou champ `audio` d'un echange) : `chemin_dangereux`. Un job pret de plus de 24 h ne s'applique plus (409 `lot_expire_redeposer`).

## Purge (`scripts/radio_purge.py`)

Supprime ce dont `expire_at <= maintenant` : fichiers audio, echanges, liens `radio_links` des fiches (`$pull`, `$inc bounce_rev`), `radio_analyses`, `radio_lots`, et marque **purgee** la section radio des RETEX de l'epreuve (`dataset.blocs.radio = {statut: "purge", purge_le}`, `section_radio = None`).

- **Ordre** : echanges par lots de 1000 ; **RETEX avant les lots** (si la purge des RETEX echoue, le lot reste et le passage suivant reprend) ; un RETEX deja purge est ignore.
- Simulation par defaut (compte sans rien supprimer), rapport : `echanges, audio_supprimes, fiches_nettoyees, analyses, lots, retex, sans_echeance, audio_invalides, audio_verrouilles, audio_orphelins, envois_balayes`.
- **`audio_verrouilles`** : suppression de l'audio refusee par le systeme (`OSError` hors fichier absent : fichier ouvert, antivirus...) ; l'echange et ses liens sont gardes, journal en avertissement, le passage continue et le suivant reprend.
- **`audio_orphelins`** : fichiers audio (extensions de `pcorg_radio.AUDIO_MIMETYPES`) sous `RADIO_AUDIO_ROOT` cites par aucun echange (`radio_transmissions.audio`) et dont le mtime a plus de **24 h** (protege un import en cours, qui copie les voix avant d'ecrire les echanges). Comparaison sur les chemins resolus des deux cotes (`safe_audio_path` des echanges, realpath du fichier, `normcase` : casse ignoree sous Windows). Liens symboliques ignores, jamais hors de la racine (realpath). Supprimes en `--apply`, comptes en simulation.
- **`envois_balayes`** : dossiers de `uploads/radio_lots` de plus de 24 h (processus separe du serveur : aucun job vivant connu, envois non termines compris).
- `--apply` sans `RADIO_AUDIO_ROOT` : refus (code 2), les voix resteraient sur le disque.
- **`audio_invalides`** : echange dont le chemin d'audio est refuse par `safe_audio_path` ; il est conserve (avec ses liens) et signale a chaque passage. **`sans_echeance`** : echanges sans `expire_at`, jamais purges, a traiter (rejouer le lot de l'epreuve le rattrape).
- Tache planifiee Windows quotidienne **« Cockpit - Purge radio »** : `python scripts\radio_purge.py --apply` depuis `E:\TITAN\production\cockpit` (interpreteur du venv de production), avec `TITAN_ENV=prod` et `RADIO_AUDIO_ROOT` dans l'environnement du compte de la tache. Surveiller la sortie : `sans_echeance`, `audio_invalides` et `audio_verrouilles` doivent rester a 0.

## Droits

| Acces | Droit |
|---|---|
| `/admin/radio`, `/api/admin/radio/*` | admin (page admin `radio_import`) |
| `/radio`, `/api/radio/*` | manager + page `radio` (`PAGE_REGISTRY`, pages par groupe) |
| Texte / audio d'un echange **rattache** a une fiche | user + categorie d'au moins une fiche liee lisible par le groupe, **quel que soit le role** |
| Texte / audio d'un echange **sans fiche** | manager **et** page `radio` du groupe |
| Canal MED SPEC | jamais (`pcorg_radio.channel_excluded`, refus au service en plus du refus a l'import) |

## Page Radio (`/radio`)

Choix de l'epreuve, bandeau du lot (comptages, import, echeance), onglets Sans fiche, Saturations, Delais, Procedures, Temps forts, charge par canal, formation / anticipation / memoire. Lecture seule. Regles d'affichage :

- **Donnee absente du lot = « indisponible », jamais zero** (fichier d'analyse absent, delai a `null` sous 5 cas).
- **SEC EVENTS (`piste: true`)** : groupe distinct en gris neutre, charge normale de procedures piste, **jamais une saturation**. Seuls les canaux operationnels et les saturations par lieu parlent de saturation.
- Textes du modele local (resume, titre, synthese, proposition) toujours etiquetes « proposition du modele local ».
- Toute valeur venue de l'API passe par `esc()` avant le DOM.

## Bloc RETEX (`radio_retex.block_radio`, `edition_retex.py`)

Le bloc `radio` du RETEX est calcule par epreuve (pas en SAISON). Il rassemble des chiffres et, pour un lot v3, des textes expurges.

**Ce qui part vers Claude** (liste blanche, champ par champ) : chiffres agreges, libelles de site (canaux, lieux, natures, procedures du wiki), et les seuls champs `X_expurge` des fichiers marques `manifest.expurge[fichier] == true`, passes par `scrub()`.

**`scrub()`** masque les e-mails (`[email]`), les telephones quel que soit le groupement des chiffres (`[tel]`), les plaques (`[plaque]`) et les suites de 5 chiffres ou plus (`[num]`). Les **noms** sont masques **en amont par le Mac** (champs `X_expurge`) : Cockpit ne produit jamais `[nom]`. Avant les masques, le texte est normalise : **NFKC** (chiffres pleine chasse, espaces de compatibilite), **retrait des caracteres invisibles** de categorie Unicode `Cf` (U+200B..U+200D, U+2060, U+00AD, U+FEFF...) qui couperaient un numero, puis **tout blanc Unicode** (insecable, fine, tabulation...) ramene a une espace, sauts de ligne conserves.

- **Jamais** `texte` / `texte_corrige`, jamais un champ non expurge, **jamais de repli sur `X` quand `X_expurge` manque** (le champ n'est pas envoye).
- **Lot v1 / v2 ou fichier non marque** : `textes` vide, **aucun texte radio ne part vers Claude (seuls des chiffres agrégés)**.
- Un champ ajoute par le Mac ne part pas tant que `radio_retex.py` n'est pas modifie.
- `affichage.retex_radio` (retex_radio.json d'origine, non expurge) sert a la section HTML « Radio et communications » et est **retire par `edition_retex.build_prompts`** : jamais vers Claude.
- Agregats MED SPEC : si `verifiee` vaut false, a citer « non verifies » ; un delai a `null` n'est pas publie. Consignes correspondantes dans le prompt systeme du RETEX.
- Apres purge : bloc `{statut: "purge"}`, section HTML remplacee par « Donnees radio purgees le ... ».

## Pieges

- **MED SPEC** : aucun echange, texte ou audio dans Cockpit. Le lot est refuse a l'import ; le Mac ne fournit que `medspec_agregats.json`.
- **Piste** : SEC EVENTS n'est pas de la saturation (voir ci-dessus).
- **Indisponible n'est pas zero** : ne jamais coalescer une valeur absente a 0 dans l'API, la page ou le RETEX.
- **Cles pointees dans `radio_lots.manifest`** (`manifest.expurge["analyses.json"]`...) : MongoDB **>= 5.0** pour les ecrire (en 4.x, erreur d'insertion). Verifier en prod avec `db.version()` AVANT le premier import ; le dev local est en 8.2.
- `radio` est deja le nom de `content_category.radio` (fiche ouverte depuis la radio) : ne pas l'utiliser pour les liens de fiche (`radio_links`).
- Audio : jamais sous `uploads/field_photos` (purge 30 j). `RADIO_AUDIO_ROOT` hors depot ; sans lui, liste visible, audio en 503 `audio_non_configure`, import en ecriture refuse.
- La simulation sans `RADIO_AUDIO_ROOT` gonfle `audio_invalides` de la purge (chemins non verifiables).
- `auto_retires` est approximatif au plafond `MAX_LINKS` (50 liens par fiche, borne de securite ; le contrat en garantit 15).
- Aucun index TTL Mongo : la purge est un script (l'audio doit partir avec le document).

## Mise en production

Voir `docs/deploiement/2026-12-04-radio-main-courante.md` (variable `RADIO_AUDIO_ROOT`, groupes, tache de purge).
