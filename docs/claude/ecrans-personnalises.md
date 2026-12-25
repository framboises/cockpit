# Ecrans personnalisés : `/mes-ecrans` (`ecrans_perso.py`, `ecrans_sources.py`)

Chaque utilisateur compose jusqu'à 3 écrans (`MAX_ECRANS`) avec les données de son choix et les affiche à l'adresse `/mes-ecrans/<id>`, dans un navigateur connecté à son compte. Conception : `docs/superpowers/specs/2026-12-25-ecrans-personnalises-design.md`.

| Type | Grille (colonnes x lignes) | Rendu |
|---|---|---|
| `tele` | `12x6` | blocs détaillés, gros caractères, aucune interaction (`mur_echelle.css`, tailles en rem) |
| `ordinateur` | `12x8` | blocs détaillés, clic = détail dans un `<dialog>` |
| `petit` | `1x1`, `2x1`, `2x2`, `3x2`, `4x2` au choix | instruments (cadran, valeur, voyant), un par case ; toucher = détail (refermé après 20 s), glisser ou flèches = autre écran `petit` |

12 blocs : `meteo`, `pluie_vent`, `radar`, `portes`, `presents`, `parkings`, `temps_acces`, `trafic`, `fiches`, `intrusions`, `timeline`, `balises`. Pas de partage entre utilisateurs, pas de choix d'événement, aucune action depuis un écran, aucun seuil réglable. Le type est fixé à la création.

## Ne jamais toucher aux TV du portail

Les écrans personnalisés sont **à côté** des 8 écrans TV (afficheurs Raspberry), qui ne doivent pas changer pour eux : `PAGES_AFFICHEUR`, comptes borne, `tv_choix`, en-têtes du mode cadre, `static/css/mur_echelle.css`, `static/js/session_portail.js`, `static/js/tuiles_ign.js`, `balises_mur.py`, gabarits et routes des 8 murs. Ces fichiers sont chargés ou importés ici, jamais modifiés. Un besoin propre aux écrans personnalisés s'écrit dans leurs fichiers (`ecrans*`). `tests/test_afficheur_tv.py` passe sans modification.

Quand un calcul partagé doit évoluer, le défaut reste strictement identique : `_balises_etat(event=, year=)`, `terrains_fill.remplissage(illisible_inconnu=)`, `meteo.radar_images(champs=)`, `_pcorg_ouvertes` (extrait de `/api/pcorg/live`, `tests/test_pcorg_live_caracterisation.py`). `detection.etat_mur` sert un mur : non modifié.

## Fichiers

| Fichier | Rôle |
|---|---|
| `ecrans_perso.py` | blueprint : pages, CRUD, validation, route de données, catalogue `BLOCS` et `GRILLES` |
| `ecrans_sources.py` | registre `SOURCES` : lecture, droits, cache, fraîcheur |
| `templates/mes_ecrans.html`, `static/js/mes_ecrans.js` | liste des 3 emplacements, création, suppression, copie d'adresse, dialogue de zone radar |
| `static/js/ecrans_editeur.js` | éditeur (dans la page Mes écrans) |
| `static/js/ecrans_grille.js` | fonctions pures de placement |
| `templates/ecran_perso.html`, `static/js/ecrans_moteur.js` | affichage, rafraîchissement, pannes, aperçu de l'éditeur |
| `static/js/ecrans_blocs.js` | rendus détaillés (Télé, Ordinateur, détail) et `outils` partagés |
| `static/js/ecrans_instruments.js` | instruments du petit afficheur |
| `static/js/ecrans_radar.js` | radar : bloc, instrument, choix de zone |
| `static/css/ecrans.css` | styles des trois types (`ecr-` = page Mes écrans et éditeur, `ecran-` / `ecb-` / `eci-` / `ecrad-` = affichage) |

Ordre des scripts (les deux gabarits) : `leaflet.js`, `tuiles_ign.js`, `ecrans_blocs.js`, `ecrans_instruments.js` (petit seulement sur la page d'affichage), `ecrans_radar.js` (se pose dans les deux registres), `ecrans_moteur.js`. `ecran_perso.html` charge toujours le radar et Leaflet : il peut arriver par un glissement ou une modification faite ailleurs. Données posées par `textContent` ou création de noeuds, jamais `innerHTML`.

## Stockage, version, conflits

Collection `ecrans_perso`, un document par utilisateur (index unique `user_id`) : `{user_id, version, ecrans: [{id, nom, type, grille, blocs: [{bloc, x, y, w, h, options}]}]}`. `nom` de 1 à 40 caractères, sans caractère de contrôle, demi-paire UTF-16 ni changement forcé du sens d'écriture (`nom_invalide`) ; un bloc au plus une fois par écran ; la seule option acceptée est `options.zone` (`{west, south, east, north}`) du radar.

- `version` couvre **toute la liste** : chaque écriture la porte, l'écriture est conditionnée à elle (`_enregistrer`), dépassée = 409 `version_perimee` sans rien écraser. Modifier un autre écran dans un second onglet suffit donc à provoquer un conflit : l'éditeur relit et `comparer()` distingue « intact », « modifié », « supprimé », « déjà enregistré ».
- `valider_ecran` refuse ce que l'éditeur refuse (grille, chevauchement, tailles `min_w` / `min_h`, 1 x 1 sur petit). Un bloc **déjà enregistré** dont le droit a été retiré reste accepté (`existants`) ; une fois retiré il ne revient plus.
- Le serveur ignore toute option qu'il ne connaît pas : un nouveau réglage de bloc s'ajoute dans `valider_ecran`.

## Routes et droits

| Route | Contenu |
|---|---|
| `GET /mes-ecrans`, `/mes-ecrans/<id>` | pages ; hors de `PAGE_REGISTRY` (l'y ajouter la masquerait aux groupes dont les pages sont restreintes) |
| `GET /api/ecrans` | `{version, ecrans, catalogue}` ; `catalogue` = liste ordonnée des blocs **autorisés** (liste et non objet : Flask trierait les clés) |
| `GET /api/ecrans/donnees?sources=a,b` | événement courant (`EC.current_event`), une entrée par source |
| `POST /api/ecrans`, `PUT` / `DELETE /api/ecrans/<id>` | CSRF actif ; 409 `version_perimee` / `limite_atteinte`, 404 `ecran_inconnu`, 403 `bloc_non_autorise`, 400 sinon. `PUT` : champs absents conservés, type fixe |

Rôle user, comptes borne 403 `borne_refusee` (et pas de lien dans le menu). Chacun n'atteint que ses écrans, admin compris : écran d'autrui = 404. En `CODING` seulement, un compte simulé absent de `users` retombe sur `ID_CODING`.

| Bloc | Source | Droit | Cache / rythme | `releve_a` | Périmé |
|---|---|---|---|---|---|
| `meteo` | `meteo_etat.etat_mur`, `meteo_horaire` | bloc `widget-right-1` | 60 s | null | jamais (mention « prévision de 14 h ») |
| `pluie_vent` | `meteo_etat.etat_mur` | idem | 60 s | null | prévision absente ou PIAF > 30 min |
| `radar` | `meteo.radar_images` | idem | 60 s | dernière observation | aucune, ou > 20 min |
| `portes` | `portes_etat.etat(vue="tv")` | page `portes` | 60 s | compteur principal | aucun relevé, ou > 600 s |
| `presents` | `presents_etat` | bloc `widget-counters` | 30 s | compteur principal | idem |
| `parkings` | `terrains_fill.remplissage` | page `parkings` | 30 s | compteur de terrain le plus récent | idem, et par terrain |
| `temps_acces`, `trafic` | `trafic_etat` | blocs `widget-parkings`, `widget-traffic` | 30 s | relevé Waze | > 300 s (`traffic.MONGO_MAX_AGE_SECONDS`) |
| `fiches` | `pcorg`, filtre de `/api/pcorg/live` | bloc `widget-comms` + catégories | 15 s | null | jamais |
| `intrusions` | `detection.etat_mur` | manager **et** page `intrusions_mur` | 10 s | null | jamais |
| `timeline` | `timetable` | bloc `timeline-main` | 60 s | null | jamais |
| `balises` | `app._balises_etat` | page `suivi_gps` + groupes visibles | 10 s | null | jamais |

### Cache : ne jamais servir à l'un ce que voit un autre

- `autorise()` est vérifié à **chaque** requête, avant le cache : un droit retiré donne `non_autorise` sans aucune donnée, même si le résultat est en cache.
- Clé = `(source, event, year, source.cle(ctx))`. **Toute source dont le résultat dépend des droits ou du compte doit fournir `cle`** : `fiches` = filtre de catégories, `balises` = groupes visibles. Une clé oubliée = fuite entre utilisateurs, et aucun test générique ne le voit.
- `cle` et `lire` doivent porter sur la même valeur : la calculer une fois dans `ctx.partage` (`_categories`, `_groupes_visibles`). `_lire_balises` compte sur `_groupes_visibles` appelé avant lui.
- Un résultat en cache n'est jamais modifié sur place : `actualiser` rend des copies. Cache en mémoire, propre au processus ; `vider_cache()` en test.
- **Source lente** : une entrée expirée est gardée. La première requête la recalcule (aucun fil d'arrière-plan : elle seule paie le temps du calcul), les autres reçoivent aussitôt l'ancienne lecture, avec ses vrais `lu_a` et `releve_a`, `actualiser` et la péremption étant rejoués. Limite : `SERVI_MAX_RYTHMES` (3) fois `rythme_s` après la lecture ; au-delà le navigateur la barrerait bientôt (« Non rafraîchi » à 3 x `rythme_s` + 15 s), elle n'est plus servie et la purge la retire.
- Rien à servir : attente du calcul en cours, `ATTENTE_REQUETE_S` (3 s) **au total pour la requête**, toutes sources confondues, puis `indisponible`, pour ne pas immobiliser les 16 fils Waitress. Le délai ne compte que l'attente : un calcul que la requête fait elle-même n'est pas interrompu.
- Une erreur n'est pas mise en cache et **retire l'ancienne entrée** : une source en panne ne paraît pas saine aux autres.
- Chaque source ne rend que les champs de son bloc : pas de `presents` dans `portes`, ni position, trace, fiche ou IMEI dans `balises`, ni photo ni identifiant dans `intrusions`, aucune vente dans `parkings` (`remplissage`, jamais `calculer`).

## Contrat d'une source

```
Source(id, lire, autorise, rythme_s, cle=None)
lire(ctx)  -> _resultat(donnees, releve_a=None, limite_s=None, mention=None, [perime=True], [actualiser=f])
autorise(payload, droits) -> bool        # droits : mémo de la requête
actualiser(maintenant) -> {clés du résultat à remplacer}   # à chaque réponse : ce qui vieillit dans le cache
```

`ctx` : `db`, `payload`, `event`, `year`, `maintenant` (UTC conscient), `partage` (calculs communs à une requête). `releve_a` : heure de la **mesure** (naïf = UTC, comme Mongo), jamais l'heure de lecture. Lever une exception = `indisponible` pour ce seul bloc.

Enveloppe de la route :

```json
{"event": "SAISON", "year": 2026, "maintenant": "2026-12-25T10:00:00Z",
 "sources": {"portes": {"ok": true, "releve_a": "2026-12-25T09:58:00Z", "lu_a": "2026-12-25T10:00:00Z",
                        "limite_s": 600, "perime": false, "mention": null, "rythme_s": 60, "donnees": {}},
             "x": {"ok": false, "erreur": "source_inconnue", "releve_a": null, "lu_a": null,
                   "limite_s": null, "perime": false, "mention": null, "rythme_s": null}}}
```

`erreur` : `non_autorise`, `indisponible`, `source_inconnue`. `lu_a` = instant du calcul (ancien jusqu'à `rythme_s` si servi par le cache, 3 x `rythme_s` pendant un recalcul). Dates en UTC à la seconde, suffixe `Z`, sauf les champs `date` / `heure` (heure de Paris). Plusieurs mentions sont jointes par ` ; `. `MAX_SOURCES` = 12 identifiants distincts par requête, **les suivants sont ignorés**. Requête entière refusée : 401 (`auth_requise`, `session_expiree`...), 403 `borne_refusee`, 404 `utilisateur_inconnu`, 302 pour un compte sans accès à Cockpit.

### `donnees` par source

```
meteo       {temperature_c, picto, jour, date, heure,
             vigilance: {couleur_jour, couleur_max, phenomenes_jour[], phenomenes_max[], perime, retard_collecte} | null}
pluie_vent  {date, heure, rafale_kmh, vent_kmh, direction, direction_deg, seuils: [vigilance, danger, critique],
             prochaine_pluie: {en_cours, attendue, dans_min, a, fin_dans_min, fin_a, intensite_mmh, horizon_min} | null}
radar       {images: [{flux: observation|prevision, valid_at, url, max_mmh, couverture_pct, echeance_min (prévision)}],
             bbox: {west, south, east, north} | null}
portes      {direct, totaux: {debit_entree, debit_sortie, portes_actives, portes_fermees, par_mode, appareils},
             alertes: [{niveau, porte, type, texte, quand}],
             portes: [{porte, mode, niveau, charge, debit: {entree, sortie}, fermee}]}
presents    {direct, valeur, maximum}
parkings    {direct, terrains: [{nom, type: parking|camping, occupe, capacite, taux, niveau, releve_a, perime}]}
temps_acces {terrains: [{terrain, direction: in|out|null, currentTime, historicTime, deltaSeconds, severity}]}
trafic      {verdict: 0..3, comptes: {ACCIDENT, JAM, HAZARD, total}, axes: {suivis, evalues},
             accidents: [{rue, ville, signale_a}]}
fiches      {total, urgences: {EU, UA, UR, IMP, aucune}, plus_anciennes,
             fiches: [{id, ouverte_a, categorie, urgence, texte, zone}]}
intrusions  {en_cours, a_traiter, totaux: {intrusions, human, vehicle, filtrees, hors_planning},
             surveillance: {actives, total} | null,
             liste: [{camera, debut, nature, statut: en_cours|a_traiter}]}
timeline    {elements: [{date, heure, debut, fin, titre, lieu, categorie, fermeture}] | null}
balises     {groupes: [{nom, couleur, icone, total, en_ligne, engagees, libres,
                        unites: [{ref, nom, en_ligne, activite}]}] | null}
```

- `meteo` / `pluie_vent` : sans créneau tout est null (sauf `seuils`), mention « prévision indisponible » (`meteo`, `vigilance` pouvant rester) ; `prochaine_pluie: null` (pas de prévision immédiate) n'est pas `attendue: false` (pas de pluie). `vigilance.perime` / `retard_collecte` : true, false ou null. `jour` : false = nuit.
- `portes`, `presents`, `parkings` hors direct : `{"direct": false}` seul, mention « pas de contrôle d'accès en cours ». `portes` en direct sans calcul disponible : `totaux`, `alertes`, `portes` à null. `charge` : ratio (1.0 = 100 %), celle qu'affiche le mur ; `debit` par heure. Niveaux de porte : `normal`, `vigilance`, `saturation_prevue`, `saturation`.
- `parkings` : `niveau` `normal` (< 80), `vigilance` (80 à 94), `critique` (95 et plus), seuils repris de `capColor` (`templates/terrains.html`) dans `TERRAIN_*`, **seule** copie de seuil du domaine. Tri par taux décroissant, inconnus à la fin ; `taux` peut dépasser 100.
- `temps_acces` : secondes ; `deltaSeconds` null = pas de temps habituel (`severity` 0 = inconnu, pas fluide) ; `currentTime` 0 = temps absent. Pire d'abord.
- `trafic` : le verdict vient des accidents en zone et des axes, pas de `JAM` / `HAZARD`. `verdict: 0` avec `evalues: 0` n'est pas « fluide ».
- `fiches` : `total` compte toutes les ouvertes, `fiches` les 10 plus récentes (`texte` 80 car.). En SAISON : 30 jours comme l'accueil, `plus_anciennes` = le reste (null hors SAISON). Aucune fiche pour l'événement : les quatre à null, « aucune donnée pour cet événement » ; aucune ouverte : 0 et `[]`.
- `intrusions` : exercices « Tester sur le mur TV » exclus ; `totaux` depuis minuit ; `liste` 8 au plus, en cours d'abord. `a_traiter` = le plus grand de la somme des caméras de la carte du mur et de sa liste plafonnée à 8 : **peut être inférieur au réel** (caméra sans position), l'interface écrit « au moins ».
  - `surveillance` : toutes les caméras de détection, **placées sur la carte ou non** (le mur ne montre que les placées), `actives` = même règle que son `cameras[].arme` (appareil activé et au moins un canal hors groupe ou dans un groupe actif : planning, pause, forçage). Le vert « Rien à signaler » exige `actives > 0` ; sinon teinte neutre et « Surveillance en pause », « Aucune caméra surveillée » (`total` 0) ou « Surveillance inconnue » (`null`). Une intrusion en cours ou à traiter reste toujours montrée. Tout passe par `bilanIntrusions` et `texteSurveillance`, communs au bloc, à l'instrument et à l'aperçu.
  - Une caméra **sans position** n'est pas rendue par `etat_mur` : elle n'est comptée ni dans `actives` ni dans `total`. Aucune caméra placée mais des intrusions relevées : `null`.
- `timeline` : 8 au plus à partir de la minute en cours. L'heure est celle qui range la vignette sur l'accueil ; `fermeture: true` = `heure` est une heure de **fin** (écrire « fin HH:MM »), `fin` alors null. En SAISON l'année suivante est lue aussi. Les paires ouverture / fermeture redondantes sont retirées comme sur l'accueil (`_sans_paires` = `removeRedundantOpenClosePairs`, mode « all » : même jour, même type groupé de `merge_config`, même lieu, même heure telle qu'écrite) ; `tests/js/timeline_paires.json` joue les mêmes cas sur la vraie fonction et sur la source. Pas de document : `elements: null` ; rien à venir : `[]`.
- `balises` : `ref` propre à la réponse (même `ref` dans deux groupes = même balise). `activite` : `libre`, `engagee`, `sur_place`, `pause`, `fin`, null ; `engagees` compte `engagee`, `sur_place`, `fin`. Balises désactivées : `groupes: null`. 30 groupes au plus.

### Portes, présents, parkings : jamais les chiffres d'une autre édition

`_acces_en_direct` exige `presents_etat.edition_en_direct` **et** une activation du live-contrôle dans la fenêtre de l'édition (course - 300 j à course + `WINDOW_AFTER`) : large en bas pour un réglage fait au montage, sous un an pour écarter l'édition précédente. SAISON ou épreuve sans date : le nom seul. La règle est `live_frequentation.activation_de_l_edition`, commune avec `find_sources` ; `portes` ne lit en plus que les données de la fenêtre course -10 j / +3 j. La fraîcheur est celle du **compteur**, pas des passages : une nuit calme n'est pas une panne.

## Ajouter un bloc, de bout en bout

1. **Source** (`ecrans_sources.py`) : `_lire_x(ctx)` en réutilisant le calcul existant de Cockpit (aucun calcul ni seuil recopié), puis `Source("x", _lire_x, <droit>, rythme_s, cle=...)` dans `SOURCES`. Droit : `_bloc_accueil("widget-…")`, `_page("…")` ou une fonction `(payload, droits)`.
2. **Catalogue** (`ecrans_perso.BLOCS`) : `_bloc(label, icone, min_w, min_h)`. Le navigateur le reçoit (`window.__ecranBlocs`, `catalogue`) : rien d'autre à déclarer. **Passer aussi `MAX_SOURCES` au nombre de blocs** : au-delà de 12, des blocs d'un même écran ne recevraient jamais de réponse.
3. **Bloc détaillé** (`ecrans_blocs.js`) : `x(noeud, donnees, contexte)`, inscrit dans `EcransBlocs`. `contexte = {type, options, reponse, maintenant (ms, horloge du serveur), detail}` ; rendre `true` si le rendu a écrit lui-même `reponse.mention`. Le noeud est persistant et le rendu rappelé à chaque réponse, minute et redimensionnement. Listes par `poser()`, mesures par `outils.valeur()`, états par une fonction pure de `outils`.
4. **Instrument** (`ecrans_instruments.js`) : titre court dans `TITRES`, `lire.x(donnees, contexte)` (pur). États et mots viennent d'`EcransBlocs.outils` : un instrument ne contredit pas son bloc. Sans rendu, la case reste « Données indisponibles ».
5. **Tests** : `tests/test_ecrans_sources.py` (`TOUTES` et la liste des rythmes de `test_registre` ; droit refusé puis retiré, donnée absente, péremption, clé de cache si le résultat est propre au compte), `tests/js/ecrans_blocs.test.js` et `ecrans_instruments.test.js` avec des null.

## Fraîcheur : zéro, inconnu, indisponible, périmé

- **0** est une mesure. **null** s'écrit « inconnu », jamais 0, et ne donne **jamais un état sain** : teinte neutre et mot qui le dit (`etatAxe`, `etatPorte`, `bilanPortes`, `etatTrafic`, `vigilance`, `bilanIntrusions`). Un résumé auquel il manque des éléments dit combien et n'est pas vert. Exception : trafic calme avec un axe sans référence, pastille verte et mention « 1 axe sur 4 sans référence ».
- **Indisponible** (`ok: false`) : le bloc seul le dit, avec l'heure du dernier succès. **Non autorisé** : le bloc garde sa place, sans donnée.
- **Périmé** : mesures barrées, sans couleur d'état, avec l'heure de la mesure. Rejugé par le navigateur chaque seconde : `releve_a` plus vieux que `limite_s`, ou lecture plus vieille que 3 x `rythme_s` + 15 s (« Non rafraîchi »). Chaque terrain de `parkings` a sa fraîcheur ; « le plus rempli » se choisit d'abord parmi les non périmés.
- Sans `releve_a` (météo, fiches, intrusions, timeline, balises) : « lu à HH:MM », jamais « à jour ».
- Un état n'est jamais porté par la couleur seule.

## Moteur d'affichage (`ecrans_moteur.js`)

L'écran reste ouvert des jours. Règles à tenir :

- **Une** minuterie (1 s), **une** requête en vol (15 s au plus), aucun écouteur posé hors de `demarrer()` et `construire()` (rappelé à chaque changement d'écran).
- Seules les sources dues sont demandées (`sourcesDues`). Échec : reprise à 5, 10 puis 30 s ; « Cockpit ne répond pas » en plein écran après 60 s. Erreur du code d'affichage : console, nouvel essai après 30 s, jamais annoncée comme coupure.
- Réveil après veille (minuterie arrêtée > 30 s) : les échecs d'avant sont oubliés, nouvel essai aussitôt.
- Sans source due, `/api/ecrans` est relu toutes les 60 s : une modification ou une suppression faite ailleurs est reprise en une minute environ.
- Changer de petit écran ne recharge pas la page (le plein écran serait perdu) : `history.replaceState`, puis `construire()`.
- Âges et comptes à rebours sur l'horloge du serveur ; délais sur `performance.now()`.
- `wakeLock` redemandé à chaque retour de visibilité.
- Un bloc en panne ou refusé est **vidé sans préavis**, et la grille reconstruite : un rendu qui détient une ressource (carte, minuterie) doit la libérer lui-même quand son noeud n'est plus affiché.

`creerApercu` sert l'éditeur avec le même dessin des blocs.

## Radar (`ecrans_radar.js`, `_lire_radar`)

- **Limites des données** : une image toutes les 5 minutes (jamais du direct), un point de mesure tous les 500 m environ, couverture limitée à l'emprise collectée (40 km autour du circuit par défaut, `VEILLE_KM_DEFAUT` de `tools/Meteo`). L'élargir se fait à la collecte, pas ici.
- **Emprise** : une seule pour toute l'animation, celle de la grille relevée en dernier (`fetched_at`) ; les images d'une autre emprise sont écartées, `releve_a` compris. Après un changement d'emprise arrivé par la prévision, le bloc est périmé jusqu'à l'observation suivante.
- **Zone** (`options.zone`, propre à l'écran) : raccourcis enceinte (`meteo.BBOX_SITE_DEFAUT`), 10, 20, 40 km, ou cadrage libre. `borner()` la ramène dans l'emprise (côté minimal 5 km, zone disjointe = toute la couverture) : une emprise réduite ne doit jamais donner une carte vide. Le serveur n'en vérifie que la cohérence.
- **« Pas de pluie »** ne s'écrit que si les pixels de la partie **montrée** sont vides **et** `couverture_pct == 100`. Sinon « Mesure incomplète » / « Prévision incomplète », « Images indisponibles » ou « Radar indisponible ». Lu sur une image ancienne, il porte son âge ; rien n'est affirmé tant que la dernière observation charge. Une image à 0 % de couverture est écartée (la collecte l'écrit vide, `max_mmh` 0). `annoncer()` (pure) décide de tous ces textes.
- Les observations ont leur couverture en base (arrondie à 0,1 : 100 peut cacher quelques points) ; celle des prévisions est calculée par le serveur (points à -1, bord d'un point ignoré), une fois par grille (`_couvertures`).
- La prévision d'un calcul PIAF de plus de 30 min est retirée, ainsi que les échéances passées (serveur et navigateur).
- **Légende** (`LEGENDE`) : couleurs de `PALETTE_MMH` / `rendre_png` (`tools/Meteo/grille.py`), où chaque couleur va **jusqu'à** sa borne et rien sous 0,2 mm/h. La première couleur de la palette ne sort donc jamais, et chaque libellé est la borne **basse**. Toute modification de la palette se reporte ici et dans `LEGENDE_RADAR` de `meteo_avance.js` (accueil) : `tests/js/meteo_legende.test.js` vérifie que les deux sont identiques.
- Une carte et une minuterie par noeud (`WeakMap`), détruites par `tic()` dès que le noeud n'est plus affiché. Image absente après 15 s, redemandée après 30 s. Animation arrêtée page masquée et en mouvement réduit.
- Fond OpenStreetMap, comme `/balises-mur`.

## Editeur (`ecrans_editeur.js`)

- Aperçu avec les vraies données, à la taille d'origine du type (1920 x 1080, 1440 x 900, 1024 x 600) réduite par `transform`.
- Gestes : glisser le bloc (déplacer ; échanger sur petit), poignée (taille), Echap annule ; clavier : flèches, Maj + flèches, Suppr ; panneau « bloc choisi » pour le téléphone. `ecrans_grille.js` rend le **même tableau** quand un changement est impossible (test par `===`). Les décisions (`viserDeplacement`, `viserTaille`, `comparer`, `apresEchec`) sont pures et testées.
- Rien n'est enregistré sans le bouton. Un envoi sans réponse reste « non confirmé » (`envois`) : le travail compte comme modifié et la liste est relue à la fermeture.
- **Extension** : `EcransEditeur.options[bloc] = function (conteneur, pose, changer)` remplit les réglages du bloc choisi ; `changer(options)` remplace ses options (ne pas modifier `pose`). Le radar l'utilise (`mes_ecrans.js`). Penser à `valider_ecran`.

## Session

Le jeton du portail dure 8 ou 12 h et les appels à Cockpit ne le renouvellent pas : **reconnexion à chaque prise de poste**, choix assumé. `session_portail.js` coupe alors les appels ; l'écran affiche « Votre session a expiré » avec un bouton. Aucun rechargement automatique (il n'existe qu'avec `?tv=1` ou en page encadrée, comportement de `session_portail.js`). Dans l'éditeur, suivre le lien de reconnexion met le travail de côté dans `sessionStorage` (`cockpit-ecran-brouillon`, cet onglet seulement), repris après la première lecture réussie.

## Tests

```bash
~/venvs/cockpit-tests/bin/python -m pytest tests/test_ecrans_perso.py tests/test_ecrans_sources.py \
  tests/test_pcorg_live_caracterisation.py tests/test_afficheur_tv.py -q
node --test tests/js/*.test.js
```

Pièges :

- Base jetable `titan_test_*` (fixture `env` de `tests/test_afficheur_tv.py`), MongoDB local.
- Vider entre les tests `S.vider_cache()` **et** les caches de module indexés sans le nom de la base (`portes_etat`, `presents_etat`) : fixture `_cache_vide`.
- `anoloc` ouvre sa propre connexion : remplacer `anoloc._mongo_db`, sinon la visibilité des groupes lit une autre base.
- `node --test` prend les fichiers (`tests/js/*.test.js`). Seules les fonctions pures sont testées : **le câblage DOM (moteur, éditeur, carte) n'a pas de test automatique** (pas de jsdom), il se vérifie au navigateur (3840 x 2160, 1920 x 1080, 1024 x 600, 480 x 320, souris et toucher).

## Limites connues

**Jamais essayé sur matériel réel** : télévision, petit afficheur, écran tactile (dont pincement), plein écran et `wakeLock` sur la durée, vraie veille de machine (horloge simulée), plusieurs jours d'affichage, lecteur d'écran, navigateur autre que Chromium / Chrome, images radar de production.

- Heure répétée d'octobre : ambiguë pour `prochaine_pluie` (heures naïves de Paris).
- La mention du jour de la prévision peut retarder de 60 s après minuit (cache).
- Dans Portes, le pied « et N autres » mêle alertes et portes.
- Intrusions : une caméra active mais sans position échappe au compte ; si elle est seule et n'a rien relevé, le bloc écrit « Aucune caméra surveillée » (neutre).
- Une très petite case d'instrument déborde (planchers en px).
- Polices et icônes viennent de Google Fonts : hors ligne, les icônes manquent, les mots restent.
