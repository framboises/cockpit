# Radio des épreuves : traitement automatique, page Radio et RETEX

Date : 05/12/2026. Suite de la branche `feat/radio-main-courante` (échanges radio rattachés aux fiches).

## But

Déposer le zip des enregistrements radio d'une épreuve et obtenir, sans manipulation :
la transcription corrigée, le rattachement aux fiches de main courante, les analyses
(RETEX, procédures, saturation portes / parkings, délais, charge radio), et leur
consultation dans Cockpit.

## Décisions prises (05/12/2026)

- **MED SPEC** : analysé en local sur le Mac ; seuls des **agrégats sans texte ni audio**
  entrent dans Cockpit (nombre d'interventions, délais médians, types de problèmes).
  Aucune conversation MED SPEC dans Cockpit, jamais.
- **Consultation** : une **page Radio par épreuve** + une **section radio dans le RETEX
  de fin d'édition** existant (`edition_retex.py`).
- **Scans portes / parkings** : importés dans Cockpit par la chaîne habituelle ; le
  traitement radio les lit depuis la base.
- **SEC EVENTS** = procédures et animations piste : pics de charge normaux, présentés à part,
  jamais comme une saturation.
- **Tout se calcule sur le Mac Studio** (gratuit, local : Whisper MLX, modèle local Qwen) ;
  Cockpit ne fait qu'**importer et afficher** des JSON et l'audio produits sur le Mac. Le texte
  de la section radio du RETEX est rédigé sur le Mac par le modèle local et importé tel quel.
- **Conservation des voix : 3 ans** (décision du 05/12/2026) à compter du dernier jour de
  l'épreuve. Le manifeste porte la date d'échéance ; Cockpit stocke `expire_at` sur chaque
  échange et une purge planifiée retire audio et transcriptions échus.
- Les fiches et les scans sont lus sur le Mac dans une copie récente de la base de prod
  (sauvegarde restaurée dans `titan_dev`) : restaurer la dernière sauvegarde avant de lancer.

## Les 9 pistes retenues (toutes, décision du 05/12/2026)

Chaque piste est calculée sur le Mac (dépôt `TITAN/radio`) et livrée dans le lot (voir `CONTRAT_LOT.md`, version 2). Cockpit ne fait que l'importer et l'afficher.

| # | Piste | Produit sur le Mac | Usage dans Cockpit |
|---|---|---|---|
| 1 | Événements radio sans fiche | `analyses.json` › `sans_fiche` | page Radio, RETEX |
| 2 | RETEX chronologique (frise radio + fiches + Waze + scans) | `analyses.json` › `frise` et `temps_forts` | page Radio, RETEX |
| 3 | Saturation portes / parkings (signaux radio × débits de scans) | `analyses.json` › `saturations` | page Radio, calibrage des seuils de l'alerte saturation porte (`alert_engine`), en lecture |
| 4 | Délais (appel → prise en compte → arrivée) | `analyses.json` › `delais` | page Radio, RETEX |
| 5 | Charge radio par canal / quart d'heure (SEC EVENTS à part) | `analyses.json` › `charge` | page Radio, indicateur radio N-1 sur la timeline |
| 6 | Procédures appliquées / écarts au wiki | `analyses.json` › `procedures` (avec les procédures wiki rapprochées) | page Radio, propositions de mise à jour du wiki (validation humaine) |
| 7 | Formation (vrais extraits choisis) | `formation.json` (questions + extraits, hors MED SPEC, sélection relue) | banque d'extraits pour le test PC Org (`formation/`) |
| 8 | Anticipation de l'édition suivante | `anticipation.json` (créneaux à risque, propositions de tâches) | propositions de tâches (`timeline_tasks`), `pcorg_anticipation` |
| 9 | Mémoire pour Alfred et l'aide à la saisie | `memoire.json` (résumés d'épisodes datés, lexique radio) | précédents d'Alfred (`alfred_precedents`), aide à la saisie (`pcorg_assist`) |
| + | MED SPEC | `medspec_agregats.json` (chiffres seuls) | bloc secours de la page Radio, section secours du RETEX |

## Architecture

```
Mac (lourd, gratuit)                         Cockpit (prod)
--------------------                         --------------
radio_traiter Recordings.zip                 /admin/radio : dépôt du lot
  1 extraction + inventaire                    simulation -> application
  2 transcription (Whisper MLX, filtres)        -> radio_transmissions, radio_links,
  3 lexique (corrections cumulées)                 radio_analyses, audio sous
  4 rattachement aux fiches (+ comptage)           RADIO_AUDIO_ROOT
  5 analyses (hors MED SPEC)                 /radio?event=&year= : page Radio
  6 MED SPEC -> agrégats seuls               edition_retex : bloc "radio"
  7 lot_radio_<epreuve>_<annee>.zip
    + rapport local HTML
```

### 1. Traitement sur le Mac (dépôt séparé `TITAN/radio`)

Le traitement vit dans son propre dépôt, `TITAN/radio`, et non dans cockpit. **Le format du lot, partagé par les deux dépôts, est défini dans `TITAN/radio/CONTRAT_LOT.md`** : c'est la référence pour coder l'import côté Cockpit. Les étapes 1 à 4 et le lot version 1 sont faits et vérifiés : sur les 24H Camions 2026, ils retrouvent exactement le lot déjà livré (60 fiches, 683 liens, 657 échanges).

Une commande, depuis `TITAN/radio` : `~/venvs/radio/bin/python -m radio.traiter Recordings.zip --epreuve "24H CAMIONS" --annee 2026`.
Chaque étape écrit ses fichiers dans un dossier de travail et **reprend là où elle s'est
arrêtée** (transcription longue : un arrêt ne fait pas tout recommencer).

1. **Extraction** : WAV par canal, horodatage depuis le nom de fichier, inventaire.
2. **Transcription** : Whisper large-v3 MLX, seuils anti-hallucination actuels (no_speech,
   logprob, compression, RMS / durée).
3. **Lexique** : `lexique.json` versionné dans le dépôt (corrections, termes valides,
   glossaire), enrichi d'épreuve en épreuve. Les termes inconnus nouveaux sont listés dans
   `termes_nouveaux.json` pour relecture facultative (l'application locale de relecture
   reste disponible) ; ils ne bloquent pas la suite.
4. **Rattachement aux fiches** : fiches lues dans Mongo (prod ou export), fenêtre
   -45 / +10 min, ancres score >= 1.0 (3 max), conversation du même canal autour
   (-90 s / +120 s, 15 max). Comptage publié : fiches couvertes / total, échanges
   rattachés, fiches sans radio, délai radio -> fiche.
5. **Analyses** (hors MED SPEC), chacune avec ses extraits sources (id d'échange) :
   - événements radio **sans fiche** (grappes de messages d'incident sans fiche proche) ;
   - **signaux de saturation** portes / parkings (« sature », « complet », « bouchonne »,
     renforts demandés), localisés, croisés avec débits de scans et Waze ;
   - **délais** demande -> prise en compte -> arrivée (renforts, patrouilles) ;
   - **charge radio** par canal / quart d'heure (SEC EVENTS à part) ;
   - **procédures appliquées** (gestes, consignes) pour comparaison au wiki ;
   - temps forts thématiques (enfants perdus, objets, ...).
   Repérage par règles + modèle local (Qwen) pour classer / résumer ; aucune donnée vocale
   envoyée à un service externe.
6. **MED SPEC** : extraction locale des interventions (demande, engagement, sur place,
   bilan, évacuation) -> agrégats : nombre, délais médians / p90 par étape, types de
   problèmes rencontrés (catégories, sans détail nominatif). Seul `medspec_agregats.json`
   sort de l'étape. Les textes MED SPEC restent dans le dossier de travail du Mac.
7. **Lot** : `transmissions.jsonl`, `liens.json`, `analyses.json`, `medspec_agregats.json`,
   `manifest.json` (épreuve, année, versions, comptages, empreintes), `audio/` = extraits
   rattachés ou cités par une analyse (MP3 mono 16 kHz 32 kbps ; pas les ~20 000 messages).
   Contrôle bloquant : aucun échange MED SPEC dans le lot.

### 2. Import dans Cockpit (`/admin/radio`, admin)

- Dépôt du lot zip (limite IIS déjà à 200 Mo), vérification du manifeste et des empreintes,
  **simulation** affichée (fiches trouvées / introuvables, échanges, audio), puis
  **application** : mêmes règles que `scripts/import_radio_transmissions.py` (upsert,
  garde `cockpit_rev`, `bounce_rev`, rien supprimé, MED SPEC refusé), audio copié sous
  `RADIO_AUDIO_ROOT`, analyses dans `radio_analyses` (une par épreuve / année, versionnée).
- Le script en ligne de commande reste disponible et partage le même code.

### 3. Page Radio par épreuve (`/radio`)

- Bandeau : volumes par canal, couverture des fiches (rattachement), délai médian radio -> fiche.
- Frise : charge radio par canal (SEC EVENTS distinct), signaux de saturation, débits de
  scans et Waze superposés.
- Listes : événements sans fiche, saturations, délais, procédures ; chaque ligne écoute
  ses extraits (route audio existante, droits de la fiche ou rôle manager pour les extraits
  sans fiche).
- Bloc secours : agrégats MED SPEC uniquement (chiffres).

### 4. RETEX de fin d'édition

Nouveau bloc `radio` dans `edition_retex.build` (source indépendante, `indisponible` si
aucune analyse importée) : il reprend le texte rédigé sur le Mac (section
`radio_et_communications`) et les agrégats ; les agrégats MED SPEC nourrissent la section
`secours`. Aucun calcul radio côté serveur.

## Hors périmètre

Validation opérateur des rattachements (bouton « retirer ») ; transcription en direct ;
annuaire des ID radio.

## Risques

- Qualité de transcription (noms, numéros) : analyses présentées comme tendances, chaque
  chiffre renvoie à ses extraits pour vérification à l'écoute.
- Extraction MED SPEC par modèle local : précision à mesurer sur un échantillon écouté
  avant d'afficher des délais.
- Données vocales : conservation 3 ans, purge à écrire (étape 3).

## Ordre de réalisation

1. Traitement Mac étapes 1-4 + lot (FAIT, vérifié sur 24H Camions 2026).
2. Analyses des pistes 1 à 9 hors MED SPEC (Mac, dépôt radio) + rapport local + contrat v2 figé.
3. Page d'import Cockpit.
4. Page Radio.
5. Bloc RETEX.
6. MED SPEC agrégats (après mesure de précision sur échantillon).
