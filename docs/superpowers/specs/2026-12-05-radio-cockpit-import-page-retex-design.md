# Radio dans Cockpit : import du lot, purge, droits, page Radio, bloc RETEX

Date : 05/12/2026. Suite de `2026-12-05-radio-retex-pipeline-design.md` (vue d'ensemble Mac + Cockpit).
Référence du format : `TITAN/radio/CONTRAT_LOT.md` (dépôt radio). Le lire avant de coder.

## Intention

Le Mac Studio produit, par épreuve, un lot zip (échanges radio transcrits, liens aux fiches,
audio, six fichiers d'analyse). Cockpit doit l'**accueillir** : l'importer sans manipulation,
le conserver 3 ans puis le purger, le montrer dans une page Radio par épreuve, et **enrichir le
RETEX de fin d'édition** avec ce que la radio révèle (événements sans fiche, saturations,
délais, charge, procédures, secours). Aucun calcul radio côté serveur : Cockpit importe et affiche.

## Objectifs

1. Page d'import `/admin/radio` : dépôt du zip, vérifications, simulation, application.
2. Conservation 3 ans : `expire_at` sur tout ce qui vient du lot, purge planifiée.
3. Droits sur l'audio et le texte des échanges sans fiche.
4. Page Radio par épreuve `/radio`.
5. Bloc `radio` du RETEX (`edition_retex.py`), avec envoi à Claude de textes **expurgés**.

## Non-objectifs (second temps, conception séparée)

Usages en aval : banque d'extraits pour le test PC Org (`formation/`), propositions de tâches
(`timeline_tasks`), précédents d'Alfred, aide à la saisie (`pcorg_assist`), validation des
propositions wiki, calibrage des seuils de saturation. Cette conception stocke les données de
façon à ce qu'ils puissent les lire, sans les brancher.

Hors périmètre aussi (repris de la conception d'ensemble) : retrait manuel d'un rattachement,
transcription en direct, annuaire des ID radio.

## Anti-objectifs (échec même si « ça marche »)

- Un échange, un texte ou un audio **MED SPEC** dans Cockpit, à l'import comme au service.
- Une **transcription** (`texte`, `texte_corrige`) envoyée à Claude, ou un texte radio non
  expurgé envoyé à Claude.
- Une donnée absente du lot affichée comme **zéro** (elle est « indisponible »).
- Le canal **SEC EVENTS** (`piste: true`) présenté comme une saturation.
- Un texte du modèle local présenté comme un fait (ce sont des **propositions**).
- Une copie des voix qui échappe à la purge (zip déposé conservé, cache, export).
- Une suppression en base à l'import (seule la purge à échéance supprime).

## Contraintes

- Prod Windows, Waitress derrière IIS : corps de requête plafonné à 200 Mo (`web.config`,
  `maxAllowedContentLength`), ARR coupe à 2 min : traitement long = **job de fond** (modèle :
  import des scans, `docs/claude/scans.md` « Import en deux temps »).
- Audio hors dépôt sous `RADIO_AUDIO_ROOT` (déjà en place, `pcorg_radio.safe_audio_path`).
- Fiches : champ de premier niveau `radio_links`, garde `cockpit_rev`, `bounce_rev` incrémenté
  (règles de `scripts/import_radio_transmissions.py`, `docs/claude/main-courante.md`).
- Pas de guillemets typographiques dans le code. Pas d'environnement pytest disponible à ce jour
  sur le Mac (le venv noté en mémoire a disparu) : en trouver ou en créer un avant les tests.

## Approches (expurgation des textes envoyés à Claude)

L'utilisateur accepte que les textes issus de la radio partent vers Claude, **à condition d'être
expurgés des données personnelles**.

- **A (retenue)** : expurgation sur le Mac par le modèle local + filet dans Cockpit. Le Mac
  produit, à côté de chaque texte rédigé, sa version expurgée (`[nom]`, `[tel]`, `[plaque]`...).
  Cockpit n'envoie à Claude que les versions expurgées des fichiers marqués expurgés, après un
  filtre déterministe de plus. Le modèle local repère les noms en contexte ; rien ne quitte le
  Mac pour ça. Coût : évolution du contrat.
- B : filtre par règles dans Cockpit seulement. Rejeté : les noms sont mal repérés.
- C : expurgation dans Cockpit par Ollama sur la VM. Rejeté : appel lent sur le chemin de chaque
  rédaction, alors que le lot le fait une fois.

Règle commune : **jamais de transcription vers Claude**, seulement les textes rédigés par le
modèle local (`resume`, `titre`, `synthese`, `consignes`, `proposition`...), le lexique et les
chiffres.

## Évolution du contrat (version 3)

À écrire dans `TITAN/radio/CONTRAT_LOT.md` et à signaler à la session du dépôt radio.

- `manifest.json` : `"version": 3`, et `"expurge": {"<fichier>": true, ...}` par fichier d'analyse.
- Dans chaque fichier d'analyse marqué, tout champ texte rédigé `X` a un frère `X_expurge`
  (même type : chaîne ou liste de chaînes). Champs concernés : `resume`, `titre`, `synthese`,
  `points_forts`, `points_amelioration`, `recommandations`, `secours`, `consignes`, `proposition`,
  `consignes_observees[].consigne`, `appliquees`, `absentes_du_wiki`, `question`,
  `reponse_attendue`, `points_cles`, `pourquoi`, `lexique[].definition`, `precision.note`.
- Les champs non texte (chiffres, heures, `canal`, `nature`, `lieux`, `tx_ids`) ne changent pas.
  `lieux` reste en clair (ce sont des lieux du site, pas des personnes).
- Cockpit accepte les versions 1, 2 et 3. En version 1 ou 2, ou pour un fichier non marqué,
  aucun texte radio ne part vers Claude (seuls des chiffres agrégés) ; l'affichage est inchangé.

## Ce qui est décidé

### Données (MongoDB)

- `radio_transmissions` (existante) : upsert par `id` comme aujourd'hui, plus `rattache_fiche`
  (absent en version 1 : vrai), `expire_at` (datetime UTC), `lot_id`.
- `radio_lots` (nouvelle) : un document par import appliqué : `_id` = sha256 du zip, `event`,
  `year`, `version`, manifeste complet, rapport de simulation, `imported_at`, `imported_by`,
  `expire_at`. Historique, jamais réécrit.
- `radio_analyses` (nouvelle) : un document par fichier d'analyse et par import :
  `{event, year, fichier, version_lot, lot_id, data, expurge: bool, imported_at, expire_at,
  courant: bool}`. Un nouvel import passe les précédents à `courant: false` (rien supprimé).
  Taille observée : `analyses.json` 0,7 Mo, `memoire.json` 0,5 Mo (sous la limite de 16 Mo ;
  refuser proprement un fichier au-delà de 15 Mo).
- Index : `radio_transmissions` (`event`, `year`, `date`, `heure`) existe ; ajouter `expire_at` ;
  `radio_analyses` (`event`, `year`, `fichier`, `courant`).

### Module commun `radio_lot.py`

Lecture et vérification d'un zip, simulation, application. Utilisé par la page et par le script
`scripts/import_radio_transmissions.py`, qui prend désormais un zip ou un dossier (le code de
liens actuel y migre).

Vérifications (lot refusé au moindre écart, message précis) :
- `manifest.json` présent, `type == "lot_radio"`, `version` dans {1, 2, 3}, `epreuve`, `annee`,
  `expire_le` valides ;
- chaque entrée de `fichiers` présente et de sha256 identique ; aucun fichier de données non listé ;
- noms d'entrées sûrs (pas de chemin absolu ni de `..`), taille décompressée totale bornée
  (anti-bombe zip : 2 Go) ;
- aucun échange dont le canal est MED SPEC (`pcorg_radio.channel_excluded`), aucun chemin audio
  sous un dossier de canal MED SPEC : **refus du lot**, pas écartement silencieux ;
- chaque échange qui porte `audio` a son fichier dans le zip ; `event`/`year` des échanges égaux
  au manifeste.

Simulation affichée : épreuve, année, version, période, échéance ; échanges (rattachés / cités
seulement), fiches trouvées / introuvables, liens écrits / écartés, audio (nouveaux / déjà
présents), analyses présentes / absentes (absent = « indisponible »), expurgation par fichier,
précision MED SPEC vérifiée ou non, comptages du manifeste.

Application, dans cet ordre : audio copié sous `RADIO_AUDIO_ROOT` (fichier existant de même
taille gardé) ; échanges upsert avec `expire_at` ; liens des fiches (règles actuelles) ; analyses
insérées et basculées `courant` ; document `radio_lots`. Rejouer le même lot ne crée rien de neuf.

`expire_at` = fin du jour `expire_le` en heure de Paris, convertie en UTC. Un lot dont
`expire_le` est déjà passé est refusé.

### Page d'import `/admin/radio` (admin)

- Entrée de `ADMIN_PAGE_REGISTRY`. Dépôt du zip écrit en flux sous `uploads/radio_lots/`
  (dossier ajouté au `.gitignore`), job de fond, suivi par statut, puis bouton « Appliquer ».
- Le zip est **supprimé** après application ou abandon, et balayé sur la date du fichier au-delà
  de 24 h (aucune copie des voix hors `RADIO_AUDIO_ROOT`).
- Liste des lots importés (`radio_lots`) : épreuve, année, version, date, auteur, échéance.

### Purge à échéance

Script `scripts/radio_purge.py`, tâche planifiée Windows quotidienne (simulation par défaut,
`--apply` dans la tâche). Pour tout ce dont `expire_at` est passé :
supprimer le fichier audio, retirer les liens correspondants des fiches (`$pull` sur
`radio_links`, `bounce_rev` incrémenté), supprimer les échanges, les `radio_analyses` et les
`radio_lots`. Elle efface aussi, dans les documents `edition_retex` de l'épreuve (toutes
versions), le bloc `radio` du `dataset` et la section « Radio et communications », remplacés par
`{"statut": "purge", "purge_le": ...}` ; le rendu affiche « données radio purgées le ... » et le
reste du rapport est intact (décision du 05/12/2026). Les sections rédigées par Claude ne sont pas
retouchées : elles n'ont reçu que des textes expurgés et des chiffres. Journal du nombre de suppressions. Pas d'index TTL Mongo : l'audio sur disque
doit partir avec le document.

### Droits

- `/admin/radio` et ses API : admin.
- Page `/radio` et ses API : **manager**, et entrée dans `PAGE_REGISTRY` (pages par groupe).
  Elle montre des échanges sans fiche, qui n'ont pas de catégorie dont hériter.
- Audio et texte d'un échange **rattaché** à une fiche : inchangé (user, catégories du groupe
  sur au moins une fiche liée).
- Audio et texte d'un échange **sans fiche** : manager. La route audio actuelle
  (`/api/pcorg/radio/audio/<tx_id>`) accepte donc soit une fiche lisible, soit le rôle manager.
- MED SPEC refusé au service (déjà en place) ; le contrôle reste même si le lot l'a garanti.

### Page Radio `/radio?event=&year=` (manager)

Lecture des `radio_analyses` courantes et des échanges cités. Chaque bloc dont le fichier manque
affiche « indisponible ». Les textes du modèle local portent la mention « proposition du modèle
local ». Les lignes qui citent `tx_ids` ouvrent leurs extraits (texte + lecteur audio).

- Bandeau : comptages du manifeste (fiches couvertes / total, échanges, délai médian radio ->
  fiche), date d'import, échéance de conservation.
- Frise (`frise.serie`, Chart.js) : messages, messages piste à part, signaux de saturation,
  fiches, sans fiche, gravité ; retard Waze si `waze_disponible`.
- Charge par canal (`charge`) : SEC EVENTS dans un groupe « piste » distinct, jamais coloré
  comme une saturation ; pics opérationnels et pics piste dans deux listes.
- Onglets : Sans fiche (filtre nature / gravité), Saturations (par lieu, signaux, scans si
  présents), Délais, Procédures (avec `ecarts` et leur statut, affichés seulement, aucune
  validation dans cette étape), Temps forts.
- Secours : `medspec_agregats.json`, chiffres seuls ; mention « non vérifiés » tant que
  `precision.verifiee` est faux.
- Sélecteur d'épreuve : les couples (event, year) présents dans `radio_analyses`.

### Bloc RETEX

- `edition_retex.build` gagne un bloc `radio` via `_run_source` (indisponible si aucune analyse
  courante pour l'édition, jamais bloquant).
- Données envoyées à Claude : chiffres (charge par canal hors piste et piste à part, sans fiche
  par nature et gravité, saturations par lieu, délais par étape, procédures : effectifs),
  agrégats MED SPEC avec `verifiee`, et **seulement les champs `_expurge`** des fichiers marqués
  expurgés (synthèse radio, résumés des temps forts et des sans fiche les plus graves, bornés en
  nombre). Avant envoi, filtre déterministe sur ces textes : téléphones, e-mails, plaques
  d'immatriculation, suites de 5 chiffres ou plus (ID radio) remplacés par une étiquette.
- Consignes du prompt : utiliser le bloc radio dans les sections existantes (chronologie,
  secours, flux et accès, alertes et réactivité, recommandations) ; MED SPEC non vérifié cité
  comme tel ; SEC EVENTS jamais comme une saturation. `SECTION_KEYS` inchangé.
- Rendu HTML : une section « Radio et communications » reprend `retex_radio.json` **tel quel**
  (version d'origine, non expurgée, rapport réservé aux admins), marquée « rédigée par le modèle
  local ».

### Choix du rédacteur après relecture (à vérifier)

- **Taille du lot** : le lot réel des 24H Camions 2026 fait déjà 164 Mo (8 273 audio) ; les
  24 Heures dépasseront 200 Mo. Dépôt **par morceaux** de 8 Mo (route d'envoi de morceau,
  réassemblage sur disque, sha256 du zip complet vérifié), sans toucher à la limite IIS ni au
  contrat. Le script en ligne de commande accepte aussi un zip déjà posé sur le serveur.
- **Second lot pour la même épreuve** (lot corrigé) : les liens `source: "auto"` d'une fiche
  présente dans le nouveau lot sont remplacés (un rattachement n'est pas une donnée d'archive,
  c'est le résultat du calcul) ; un lien d'une autre source serait gardé. Les échanges de
  l'ancien lot absents du nouveau sont gardés. `expire_at` de **tous** les échanges et analyses
  de l'épreuve prend la valeur du dernier lot.
- **Données déjà importées en version 1** (sans `expire_at`) : l'application d'un lot donne
  `expire_at` à tout échange de la même épreuve qui n'en a pas ; la page d'import affiche le
  nombre d'échanges sans échéance, toutes épreuves confondues, pour qu'aucun n'échappe à la purge.
  Les identifiants étant stables, réimporter le lot v2 réel rattrape les 24H Camions.
- **Contrat v3** : écrit dans `TITAN/radio/CONTRAT_LOT.md` par ce chantier (le dépôt radio a
  demandé que toute évolution passe par le contrat avec prévenance), puis signalé à la session
  radio. Les tests utilisent un petit lot v3 fabriqué dans les tests ; l'essai réel se fait avec
  le lot v2 (aucun texte radio vers Claude, seuls des chiffres agrégés) puis avec le premier lot v3 du Mac.

### Nettoyage préalable

Retirer de `main` la copie du traitement restée dans cockpit : `tools/` et
`tests/test_radio_traitement.py` (le traitement vit dans `TITAN/radio`).

### Documentation

Nouveau `docs/claude/radio.md` (import, collections, purge, droits, page, RETEX, contrat v3),
ligne dans la liste des domaines de `CLAUDE.md`, renvoi depuis `docs/claude/main-courante.md`.

## Laissé au constructeur

- Mise en page fine de `/radio` (suivre les pages manager existantes, `style.css`).
- Bornes exactes du nombre de textes envoyés à Claude (garder le prompt raisonnable).
- Découpage du job de fond (registre en mémoire comme les scans, ou en base).
- Expressions exactes du filtre déterministe, avec tests.

## Tests attendus

`radio_lot` : manifeste invalide, empreinte fausse, fichier non listé, chemin dangereux, MED SPEC
(échange et chemin audio), audio manquant, `expire_le` passé, rejeu idempotent, version 1 / 2 / 3.
Purge : audio, liens, échanges, analyses supprimés à échéance, rien avant. Droits audio : fiche
lisible, manager, user sans fiche refusé, MED SPEC refusé. RETEX : aucun champ `texte` ni texte
non expurgé dans le prompt, filtre déterministe, fichier non marqué exclu, bloc indisponible.
Essai réel avec `~/RadioTraitements/24H_CAMIONS_2026/lot_radio_24H_CAMIONS_2026.zip` sur
`titan_dev`.
