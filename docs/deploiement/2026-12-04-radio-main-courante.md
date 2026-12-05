# Déploiement du 04/12/2026 : échanges radio rattachés aux fiches de main courante

Instructions pour Claude Code sur le serveur de production (VM Windows, PowerShell). Cockpit tourne
sur le port 4008 (Waitress, `TITAN_ENV=prod`) derrière IIS, dans `E:\TITAN\production\cockpit`,
base MongoDB `titan`.

Fonctionnalité : dans la fiche d'une main courante, section « Echanges radio (N) » sous la
Chronologie, avec transcription et lecteur audio. Détail technique :
`docs/claude/main-courante.md`, section « Échanges radio rattachés aux fiches ».

Lot de données livré à part (WeTransfer) : dossier `envoi_prod_radio_24hcamions_2026`
(24H Camions 2026 : 657 échanges rattachés à 60 fiches, 14 Mo, **aucun échange du canal MED
SPEC**).

**Règles** : ne rien supprimer en base ; ne jamais afficher, journaliser ni commiter un secret ;
s'arrêter et prévenir le responsable (Ludovic Arnault) à la première erreur inattendue.

## 0. Sauvegarde

Sauvegarder la base MongoDB `titan` selon la procédure habituelle du serveur, avant toute autre
action. L'import n'écrit que la collection `radio_transmissions` (nouvelle) et les champs
`radio_links`, `radio_links_at`, `bounce_rev` de 60 fiches `pcorg`.

## 1. Code

1. `git pull` sur `main` dans `E:\TITAN\production\cockpit` (lot : `pcorg_radio.py`,
   `scripts/import_radio_transmissions.py`, `app.py`, `static/js/pcorg.js`,
   `static/css/style.css`, docs, `tests/test_pcorg_radio.py`). Aucune nouvelle dépendance Python.
2. Vérifier : `E:\TITAN\production\titan_prod\Scripts\python.exe -m pytest -q tests/test_pcorg_radio.py`
   (4 tests verts).

## 2. Fichiers audio

1. Créer `E:\TITAN\production\radio_audio` (hors du dépôt, PAS sous `uploads\` : le dossier des
   photos est purgé à 30 jours).
2. Copier le contenu du dossier `audio\` du lot dedans, en gardant l'arborescence :
   `E:\TITAN\production\radio_audio\24H_CAMIONS\2026\<CANAL>\rc26-....mp3` (657 fichiers).
3. Le compte de service qui fait tourner Cockpit doit pouvoir LIRE ce dossier (lecture seule
   suffit).

## 3. Variable d'environnement

Déclarer `RADIO_AUDIO_ROOT=E:\TITAN\production\radio_audio` là où sont déclarées les autres
variables de Cockpit (même emplacement que `JWT_SECRET`). Sans elle, la liste des échanges
s'affiche mais l'audio répond 503 `audio_non_configure`.

## 4. Import des données (OBSOLETE)

> **OBSOLETE** : l'import par dossier et l'option `--check-audio` ont ete supprimes. Importer le
> zip du lot par la page `/admin/radio` (section C de la mise a jour du 05/12/2026 ci-dessous) ou
> par `scripts/import_radio_transmissions.py LOT.zip [--apply]`. Section gardee pour l'historique.

Copier les fichiers `transmissions.jsonl` et `liens.json` du lot dans un dossier de travail
(ex. `E:\TITAN\imports\radio_24hcamions_2026\`), puis depuis `E:\TITAN\production\cockpit` :

```powershell
$env:TITAN_ENV = "prod"
$env:RADIO_AUDIO_ROOT = "E:\TITAN\production\radio_audio"
E:\TITAN\production\titan_prod\Scripts\python.exe scripts\import_radio_transmissions.py E:\TITAN\imports\radio_24hcamions_2026 --check-audio
```

Simulation attendue (rien n'est écrit) :

- `Base titan - mode SIMULATION`
- `Echanges lus : 657 (MED SPEC ecartes : 0, ...)`
- `Audio sous E:\TITAN\production\radio_audio : 657 presents, 0 absents`
- `Fiches du fichier : 60 - a rattacher : 60 - introuvables en base : 0`

**S'arrêter** si des fiches sont introuvables ou des fichiers audio absents. Sinon relancer avec
`--apply` (même commande). Attendu : `radio_transmissions : 657 echanges ecrits`,
`pcorg : 60 fiches mises a jour`. Si quelques fiches ne sont pas écrites (modifiées pendant le
passage), relancer la même commande : l'import est rejouable.

## 5. Redémarrage et contrôle

1. Redémarrer Cockpit selon la procédure habituelle (variable d'environnement prise en compte au
   démarrage).
2. Dans Cockpit, sélectionner 24H CAMIONS 2026, ouvrir une fiche close, par exemple
   « stationnement interdit twingo gris foncé » (26/09 07:33) : section « Echanges radio (13) »
   sous la Chronologie, bouton « Afficher les echanges », lecture d'un extrait.
3. Vérifier qu'aucun échange du canal MED SPEC n'existe :
   `db.radio_transmissions.countDocuments({canal: /MED/i})` doit rendre 0.

## Retour arrière

Le code se retire par `git revert` (la section disparaît, les données restent inertes). Les données
ne sont pas supprimées sans accord du responsable : `radio_transmissions` est une collection à part,
`radio_links` un champ ignoré par la synchro Prysm et par le reste de Cockpit.

## Mise a jour du 05/12/2026 : import par la page, page Radio, purge, RETEX

Cette section remplace l'import par dossier (section 4) : les lots sont desormais des **zips** importes
par la page `/admin/radio` (ou `scripts\import_radio_transmissions.py LOT.zip`). Detail :
`docs/claude/radio.md`.

### A. Pre-requis

1. **MongoDB >= 5.0** : le journal des lots (`radio_lots.manifest`) contient des cles pointees
   (`analyses.json`...). Verifier avec `db.version()` dans mongosh sur la base de production
   AVANT le premier import. En dessous de 5.0, ne pas importer et prevenir le responsable.
2. Sauvegarder la base `titan` (nouvelles collections `radio_analyses`, `radio_lots`, champs
   `expire_at` sur `radio_transmissions`).

### B. Code et configuration

1. `git pull` sur `main`, redemarrer Cockpit. Aucune nouvelle dependance Python.
2. `RADIO_AUDIO_ROOT=E:\TITAN\production\radio_audio` declaree comme les autres variables de Cockpit
   (obligatoire pour l'import et la purge en ecriture).
3. **`web.config` : limite IIS inchangee.** L'envoi se fait par morceaux de 8 Mio, aucune limite a relever.
4. Dossier `uploads\radio_lots` : cree a la demande, doit rester inscriptible par le compte de Cockpit ;
   les envois abandonnes sont balayes (2 h) et les zips assembles aussi (24 h).
5. **Pages par groupe** : ajouter la page `radio` aux groupes qui doivent voir `/radio` (managers
   concernes) ; la page admin `radio_import` est reservee aux administrateurs. Un manager d'un groupe
   sans la page `radio` ne lit pas les echanges qui n'ont pas de fiche.

### C. Import du lot

1. Ouvrir `/admin/radio` (admin), deposer le zip du lot. Lire la simulation (rien n'est ecrit) :
   fiches introuvables = 0, **MED SPEC verifie** coherent, audio nouveaux = attendus.
2. **S'arreter** sur toute erreur de refus (`medspec_refuse`, `audio_non_reference`, `expiration_hors_politique`...) et
   prevenir le responsable. Sinon **Appliquer**. Rejeu sans risque : rapport « 0 nouveaux ».
3. Controle : `/radio` affiche l'epreuve ; une fiche liee affiche « Echanges radio (N) » ;
   `db.radio_transmissions.countDocuments({canal: /MED/i})` rend 0 ;
   `db.radio_transmissions.countDocuments({expire_at: null})` rend 0.

### D. Tache planifiee de purge

Creer la tache Windows **« Cockpit - Purge radio »**, quotidienne (ex. 03:30), compte de service de
Cockpit, repertoire `E:\TITAN\production\cockpit` :

```powershell
E:\TITAN\production\titan_prod\Scripts\python.exe scripts\radio_purge.py --apply
```

`TITAN_ENV=prod` et `RADIO_AUDIO_ROOT` doivent etre dans l'environnement du compte de la tache (pas
seulement celui du service Cockpit). Premier essai en simulation (sans `--apply`) : tous les comptes
a 0 tant qu'aucune echeance n'est atteinte, `audio_orphelins` et `envois_balayes` compris ;
`sans_echeance`, `audio_invalides` et `audio_verrouilles` doivent rester a 0.

### Retour arriere

Le code se retire par `git revert` ; les donnees restent inertes. La purge n'agit qu'a l'echeance
(3 ans apres l'epreuve) : desactiver la tache planifiee suffit a la suspendre.
