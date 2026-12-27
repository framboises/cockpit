# Écrans personnalisés : plan de réalisation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** chaque utilisateur compose jusqu'à 3 écrans (Télé, Ordinateur, Petit afficheur) avec ses données, dont un radar de pluie sur la zone de son choix.

**Architecture:** un blueprint Flask (stockage et routes) et un registre de sources qui réutilise les calculs existants, avec droits vérifiés avant un cache court. Le navigateur interroge une seule route et dessine un rendu détaillé ou un instrument selon le type.

**Tech Stack:** Flask, MongoDB, JS vanilla, SVG, Leaflet de `static/libs/leaflet`.

**Spec:** `docs/superpowers/specs/2026-12-25-ecrans-personnalises-design.md`

## Global Constraints

- Ne pas modifier : `PAGES_AFFICHEUR`, `mur_echelle.css`, `session_portail.js`, `tuiles_ign.js`, `balises_mur.py`, gabarits et routes des 8 écrans TV.
- `tests/test_afficheur_tv.py` passe sans modification.
- Guillemets droits seulement dans le code. Aucune nouvelle dépendance.
- 3 écrans max. par utilisateur, nom de 1 à 40 caractères, un bloc au plus une fois par écran.
- Types : `tele` (12 x 6), `ordinateur` (12 x 8), `petit` (`1x1`, `2x1`, `2x2`, `3x2`, `4x2`).
- Jamais de `innerHTML` avec une donnée : `textContent` ou création de noeuds.
- Tests : `~/venvs/cockpit-tests/bin/python -m pytest <fichier> -q`, sur une base `titan_test_*` jetable (reprendre la fixture `env` de `tests/test_afficheur_tv.py`).
- Commits locaux sur `main`. Pousser seulement sur demande.

## Review Focus

1. Droit de groupe retiré alors que la donnée est en cache : « non autorisé », aucune donnée (tâche 2).
2. Contrôle d'accès réglé sur une autre épreuve : aucun chiffre (tâche 3).
3. Nuit sans passage aux portes, collecte active : pas de fausse péremption (tâche 3).
4. Même écran modifié dans deux onglets : 409, rien n'est écrasé (tâche 1).
5. Emprise radar réduite après l'enregistrement d'une zone : zone ramenée dans l'emprise, pas de carte vide (tâche 9).

## Fichiers

| Fichier | Rôle |
|---|---|
| `ecrans_perso.py` | blueprint : pages, CRUD, validation, route de données |
| `ecrans_sources.py` | registre des 12 sources, droits, cache, fraîcheur |
| `templates/mes_ecrans.html`, `static/js/mes_ecrans.js` | liste, création, éditeur |
| `templates/ecran_perso.html`, `static/js/ecrans_moteur.js` | affichage, rafraîchissement, pannes |
| `static/js/ecrans_grille.js` | fonctions pures de placement |
| `static/js/ecrans_blocs.js`, `ecrans_instruments.js`, `ecrans_radar.js` | rendus |
| `static/css/ecrans.css` | styles des trois types |

---

### Task 1: Stockage et API des écrans

**Files:** Create `ecrans_perso.py`, `tests/test_ecrans_perso.py` ; Modify `app.py` (enregistrement du blueprint, après `watch_bp`).

**Interfaces — Produces:**
- `BLOCS: dict[str, dict]` dans `ecrans_perso.py` : clés `meteo`, `pluie_vent`, `radar`, `portes`, `presents`, `parkings`, `temps_acces`, `trafic`, `fiches`, `intrusions`, `timeline`, `balises` ; valeurs `{"label", "icone", "min_w", "min_h"}`. Minimum 3 x 2, radar 4 x 3 ; toujours 1 x 1 sur `petit`.
- `valider_ecran(data: dict, autorises: set[str], existants: set[str] = frozenset()) -> tuple[dict | None, str | None]` : écran normalisé ou code d'erreur. `existants` : blocs déjà présents, conservés même si leur droit a été retiré.
- Collection `ecrans_perso` : `{user_id, version: int, ecrans: [{id, nom, type, grille, blocs}]}`, index unique sur `user_id`.
- `GET /api/ecrans` → `{version, ecrans, catalogue}` ; `POST /api/ecrans` ; `PUT` et `DELETE /api/ecrans/<id>`. Les écritures portent `version` et rendent `{ok, version, ecran}`.

Codes : 400 `nom_invalide`, `type_invalide`, `grille_invalide`, `bloc_inconnu`, `bloc_en_double`, `hors_grille`, `chevauchement`, `trop_petit`, `zone_invalide` ; 403 `bloc_non_autorise`, `borne_refusee` ; 404 `ecran_inconnu` ; 409 `limite_atteinte`, `version_perimee`.

- [ ] **Step 1: Tests qui échouent**, un par comportement :
  - création des 3 types, puis quatrième → 409 `limite_atteinte` ;
  - chaque code 400 ci-dessus, en paramétré ;
  - A ne lit, ne modifie ni ne supprime l'écran de B → 404, même si A est admin ;
  - deux `PUT` avec la même `version` : le second → 409 et le document garde le premier ;
  - changement de `type` par `PUT` → 400 `type_invalide` ;
  - afficheur : `GET /api/ecrans` → 403 `borne_refusee` ;
  - sans CSRF, `POST` refusé quand `WTF_CSRF_ENABLED` est actif ;
  - `options.zone` acceptée sur `radar` seulement, avec `west < east`, `south < north`, valeurs finies.
- [ ] **Step 2:** lancer le fichier. Attendu : échec, module absent.
- [ ] **Step 3: Implémenter.** Utilisateur : `users.email` → `_id`, comme `get_map_preferences`. Écriture atomique : `update_one({"user_id", "version"}, ...)`, `modified_count == 0` → 409. `id` : `secrets.token_urlsafe(9)`. Import tardif de `role_required` comme `musee_api._role_required`. Provisoirement, `autorises` = tous les blocs ; la tâche 2 le remplace.
- [ ] **Step 4:** lancer ce fichier et `tests/test_afficheur_tv.py`. Attendu : PASS.
- [ ] **Step 5: Commit** `feat(ecrans): stockage et API des ecrans personnalises`

### Task 2: Moteur de données, météo, radar et trafic

**Files:** Create `ecrans_sources.py`, `tests/test_ecrans_sources.py` ; Modify `ecrans_perso.py`, `meteo.py` (extraction sans changement de réponse).

**Interfaces:**
- Consumes: `BLOCS`.
- Produces:
  - `Source(id, lire, autorise, rythme_s, cle=None)` ; `SOURCES: dict[str, Source]`.
  - `lire(ctx) -> dict` : `{"donnees": dict, "releve_a": datetime | None, "limite_s": int | None, "mention": str | None}`. `ctx` : `db, payload, event, year: int, maintenant` (UTC conscient).
  - `blocs_autorises(payload) -> set[str]`.
  - `lire_sources(ids: list[str], ctx) -> dict[str, dict]`.
  - `meteo.radar_images(db, minutes=60) -> dict` : corps actuel de `sequence_radar`, qui l'appelle.
  - `GET /api/ecrans/donnees?sources=a,b` → `{event, year, maintenant, sources: {id: {ok, releve_a, lu_a, perime, mention, rythme_s, donnees | erreur}}}`. Erreurs : `non_autorise`, `indisponible`, `source_inconnue`.

Droits : `meteo`, `pluie_vent`, `radar` → bloc `widget-right-1` ; `temps_acces` → `widget-parkings` ; `trafic` → `widget-traffic`. Test de bloc : `get_user_allowed_blocks` (`None` = tout).

Champs rendus :
- `meteo` : température, picto, heure de la prévision, vigilance ; mention « prévision de HH h ».
- `pluie_vent` : rafale, vent, direction, prochaine pluie, `seuils: [40, 60, 80]` lus dans `titan_shared.meteo.seuils` ; `perime` si `fraicheur.ok` est faux.
- `radar` : `images`, `bbox` ; `releve_a` = dernière `observation`, limite `RADAR_FRAICHEUR_MAX_MIN`.
- `temps_acces` : `agreger_terrains(lire_routes)` avec `severite_axe`, pire en premier ; limite 360 s.
- `trafic` : `verdict_global`, comptes, accidents en zone ; plus ancienne des deux fraîcheurs, limite 360 s.

- [ ] **Step 1: Tests qui échouent :**
  - une source qui lève une exception → `indisponible`, les autres `ok` ;
  - droit retiré entre deux appels, cache chaud → `non_autorise`, sans clé `donnees` ;
  - deux appels rapprochés : `lire` appelée une fois ; `meteo` et `pluie_vent` ensemble : un seul `etat_mur` ;
  - radar observé il y a 21 min → `perime: true` ; 19 min → `false` ;
  - routes fraîches et alertes de 10 min → `trafic` périmé ;
  - `/api/meteo/radar/sequence` rend exactement la même réponse qu'avant l'extraction ;
  - afficheur → 403 ; plus de 12 sources ou source inconnue : réponse bornée, jamais 500.
- [ ] **Step 2:** lancer. Attendu : échec, module absent.
- [ ] **Step 3: Implémenter.** Cache mémoire `(id, event, year, cle)` d'une durée `rythme_s`, un verrou par clé, erreurs non mises en cache, `perime` recalculé à chaque réponse. Dates de Mongo : naïves UTC. Brancher `blocs_autorises` dans `ecrans_perso.py`.
- [ ] **Step 4:** lancer les deux fichiers de tests et `tests/test_meteo_vent.py`. Attendu : PASS.
- [ ] **Step 5: Commit** `feat(ecrans): moteur de donnees, meteo, radar et trafic`

### Task 3: Portes, présents et parkings

**Files:** Modify `ecrans_sources.py`, `tests/test_ecrans_sources.py`.

**Interfaces — Consumes:** `Source`, `ctx`. **Produces:** sources `portes`, `presents`, `parkings`. Hors direct, toutes rendent `{"donnees": {"direct": False}, "mention": "pas de contrôle d'accès en cours"}`.

Droits : pages `portes` et `parkings` par `_user_allowed_pages` (`None` = toutes) ; `presents` → bloc `widget-counters`.

- [ ] **Step 1: Tests qui échouent :**
  - `___GLOBAL___.evenement` différent de l'événement courant → `direct: False`, aucun chiffre, pour les trois ;
  - `portes` : ni `presents` ni série dans la réponse ;
  - dernière tranche de 3 h mais relevé `data_access` de 2 min → `portes` non périmé ; relevé de 11 min → périmé ;
  - `parkings` : trié par occupation décroissante, `type` rendu, aucune clé de vente ; `niveau` : 79 % `normal`, 80 % `vigilance`, 95 % `critique`, capacité absente `None` ;
  - `presents` : compteur absent → valeur `None`, jamais 0 ; `maximum` = `upper_limit` si > 0, sinon `None`.
- [ ] **Step 2:** lancer. Attendu : échec, sources absentes.
- [ ] **Step 3: Implémenter** avec `presents_etat.read_global`, `edition_en_direct`, `principal_location`, `presents_principal`, `portes_etat.etat(..., vue="tv")` et `terrains_fill.remplissage(db, event, str(year))`. Fraîcheur de `portes` et `presents` : relevé du compteur principal, limite 600 s ; `parkings` : relevé le plus récent, même limite.
- [ ] **Step 4:** lancer. Attendu : PASS.
- [ ] **Step 5: Commit** `feat(ecrans): portes, presents et parkings`

### Task 4: Fiches, intrusions, timeline et balises

**Files:** Modify `ecrans_sources.py`, `tests/test_ecrans_sources.py`.

**Interfaces — Produces:** sources `fiches`, `intrusions`, `timeline`, `balises`, toutes avec `releve_a: None` (affichage « lu à HH:MM »).

- [ ] **Step 1: Tests qui échouent :**
  - deux utilisateurs aux catégories différentes, appels successifs : chacun ne reçoit que ses fiches ;
  - `fiches` : total des ouvertes, par urgence, 10 plus récentes ; en SAISON, même fenêtre que `/api/pcorg/live` ;
  - `intrusions` : `user` → `non_autorise` ; `manager` sans la page `intrusions_mur` → `non_autorise` ; `manager` avec → `ok` ;
  - `balises` : groupe non visible absent ; aucune clé `fiche_texte` ;
  - `timeline` : `year` cherché en chaîne, éléments passés exclus, 8 prochains triés, ceux de demain inclus, vignette sans heure ignorée ;
  - aucun document pour l'événement → mention « aucune donnée pour cet événement », pas une panne.
- [ ] **Step 2:** lancer. Attendu : échec, sources absentes.
- [ ] **Step 3: Implémenter** avec `_pcorg_cat_query`, `_pcorg_open_years`, `PCORG_SAISON_OPEN_DAYS`, `detection.etat_mur` et `app._balises_etat(None, SUIVI_MAX_GROUPES)`. Droits : bloc `widget-comms` ; rôle manager + page ; bloc `timeline-main` ; page `suivi_gps`. Clé de cache : filtre de catégories pour `fiches`, email pour `balises`.
- [ ] **Step 4:** lancer. Attendu : PASS.
- [ ] **Step 5: Commit** `feat(ecrans): fiches, intrusions, timeline et balises`

### Task 5: Page « Mes écrans »

**Files:** Create `templates/mes_ecrans.html`, `static/js/mes_ecrans.js`, `static/css/ecrans.css` ; Modify `ecrans_perso.py`, `templates/_sidebar.html`, `tests/test_ecrans_perso.py`.

**Interfaces — Produces:** `GET /mes-ecrans` ; `window.MesEcrans.ouvrirEditeur(ecran)` (rempli en tâche 8).

- [ ] **Step 1: Tests qui échouent :** `/mes-ecrans` → 200 pour un `user` dont le groupe a `allowed_pages: ["cockpit"]` ; 403 pour un afficheur ; lien présent dans la barre latérale.
- [ ] **Step 2:** lancer. Attendu : échec 404.
- [ ] **Step 3: Implémenter.** Lien « Mes écrans » (icône `dashboard_customize`) juste après « Cockpit », hors du groupe « Écrans TV ». Trois emplacements ; création en deux temps : nom, puis trois grandes cartes Télé / Écran d'ordinateur / Petit afficheur, avec choix de grille pour ce dernier. Chaque écran : Afficher, Modifier, Copier l'adresse, Supprimer (confirmation dans la page, jamais `confirm()`). Écritures avec `X-CSRFToken` et un rejeu après `CockpitCsrf.refresh()` sur `code: "csrf"`.
- [ ] **Step 4:** tests PASS, puis dans le navigateur (`CODING=true`) : créer un écran de chaque type, vérifier que la quatrième création est impossible, supprimer.
- [ ] **Step 5: Commit** `feat(ecrans): page Mes ecrans`

### Task 6: Affichage Télé et Ordinateur

**Files:** Create `templates/ecran_perso.html`, `static/js/ecrans_moteur.js`, `static/js/ecrans_blocs.js`, `tests/js/ecrans_moteur.test.js` ; Modify `ecrans_perso.py`, `ecrans.css`, `tests/test_ecrans_perso.py`.

**Interfaces — Produces:**
- `GET /mes-ecrans/<id>` (404 si l'écran n'est pas à l'utilisateur).
- `EcransMoteur.demarrer(ecran, racine)` ; `EcransMoteur.sourcesDues(etat, maintenant) -> string[]` ; `EcransMoteur.etatBloc(reponse, maintenant) -> "ok" | "perime" | "panne" | "refuse"`.
- Rendu : `EcransBlocs[id](noeud, donnees, contexte)`, `contexte = {type, options, reponse}`.
- Les fichiers à fonctions pures exportent aussi par `module.exports` quand `module` existe.

- [ ] **Step 1: Tests qui échouent :** page d'autrui → 404 ; afficheur → 403. Node : `sourcesDues` respecte chaque `rythme_s` ; `etatBloc` couvre les 4 états ; une réponse `ok` ancienne devient `perime` sans nouvelle réponse du serveur.
- [ ] **Step 2:** `node --test tests/js/` et pytest. Attendu : échec.
- [ ] **Step 3: Implémenter.** Une seule requête en vol, délai de 15 s, reprise après erreur à 5, 10 puis 30 s. En panne : garder l'heure du dernier succès. `CockpitSession.coupee()` ou serveur injoignable depuis 60 s : message sur tout l'écran, avec `CockpitSession.lienConnexion()` si la session a expiré. `tele` charge `mur_echelle.css` et n'utilise que des rem. `ordinateur` : clic = détail. Bouton plein écran et `navigator.wakeLock` redemandé au retour de visibilité.
- [ ] **Step 4:** tests PASS. Navigateur : 1920 x 1080 et 3840 x 2160 sans débordement ; Cockpit arrêté → message plein écran, puis reprise seule au redémarrage.
- [ ] **Step 5: Commit** `feat(ecrans): affichage tele et ordinateur`

### Task 7: Instruments du petit afficheur

**Files:** Create `static/js/ecrans_instruments.js`, `tests/js/ecrans_instruments.test.js` ; Modify `ecran_perso.html`, `ecrans_moteur.js`, `ecrans.css`.

**Interfaces — Produces:** `EcransInstruments[id](noeud, donnees, contexte)` ; `EcransInstruments.angle(valeur, min, max) -> number` (de -120 à +120 degrés, borné) ; `EcransInstruments.formater(n) -> string` (`null` → `--`, jamais `0`).

- [ ] **Step 1: Tests qui échouent :** `angle(0,0,100) === -120`, `angle(50,0,100) === 0`, `angle(130,0,100) === 120` ; `formater(null) === "--"`, `formater(0) === "0"`.
- [ ] **Step 2:** `node --test tests/js/`. Attendu : échec.
- [ ] **Step 3: Implémenter** en SVG, dimensions en unités de conteneur (`cqmin`), fond noir, repères clairs. Rafale : 0 à 100 km/h, zones 40 / 60 / 80. Présents : cadran si `maximum`, sinon valeur seule. État par couleur et par texte ou forme. Périmé : valeur barrée et âge. Toucher = détail (rendu de `EcransBlocs`), retour au toucher ou après 20 s. Glisser de plus de 60 px à l'horizontale = écran `petit` suivant.
- [ ] **Step 4:** tests PASS. Navigateur : 480 x 320 et 1024 x 600 en tactile simulé, dans les 5 grilles ; aucune valeur coupée en `4x2`.
- [ ] **Step 5: Commit** `feat(ecrans): instruments du petit afficheur`

### Task 8: Éditeur

**Files:** Create `static/js/ecrans_grille.js`, `tests/js/ecrans_grille.test.js` ; Modify `mes_ecrans.html`, `mes_ecrans.js`, `ecrans.css`.

**Interfaces — Produces:** `EcransGrille.placeLibre(blocs, grille, w, h) -> {x, y} | null` ; `deplacer(blocs, id, x, y, grille) -> blocs` ; `redimensionner(blocs, id, w, h, grille, min) -> blocs` ; `echanger(blocs, idA, x, y) -> blocs`. Un déplacement impossible rend les blocs inchangés.

- [ ] **Step 1: Tests qui échouent :** première place libre, grille pleine → `null`, chevauchement et sortie refusés, taille minimale respectée, échange de deux cases et vers une case vide, tableau d'entrée jamais modifié.
- [ ] **Step 2:** `node --test tests/js/`. Attendu : échec.
- [ ] **Step 3: Implémenter.** Catalogue de `GET /api/ecrans`, ajout au clic, Pointer Events et flèches du clavier (Maj + flèches = taille). Aperçu avec les rendus et données réels, au format du type. Bouton Enregistrer, avertissement avant de quitter avec des changements. 409 `version_perimee` : proposer de recharger, sans perdre l'affichage en cours.
- [ ] **Step 4:** tests PASS. Navigateur : composer les 3 types, enregistrer, recharger, disposition identique ; deux onglets → conflit annoncé.
- [ ] **Step 5: Commit** `feat(ecrans): editeur des ecrans`

### Task 9: Radar et choix de la zone

**Files:** Create `static/js/ecrans_radar.js`, `tests/js/ecrans_radar.test.js` ; Modify `mes_ecrans.html`, `mes_ecrans.js`, `ecran_perso.html`, `ecrans.css`.

**Interfaces:**
- Consumes: source `radar` `{images: [{url, flux, valid_at, echeance_min?, max_mmh}], bbox}`, `options.zone`.
- Produces: `EcransRadar.rendre(noeud, donnees, contexte)`, `EcransRadar.choisirZone(noeud, bbox, zone, onChange)`, `EcransRadar.borner(zone, bbox) -> zone`, `EcransRadar.zoneAutour(km, bbox) -> zone`.

- [ ] **Step 1: Tests qui échouent :** `borner` ramène une zone débordante dans l'emprise ; zone entièrement dehors ou absente → emprise complète ; `zoneAutour(10, bbox)` centrée sur le circuit (47.93827, 0.22295) et contenue dans l'emprise.
- [ ] **Step 2:** `node --test tests/js/`. Attendu : échec.
- [ ] **Step 3: Implémenter.** `leaflet.js` local puis `tuiles_ign.js` ; fond « plan » de `balises_mur.html`. `L.imageOverlay` à 0,72 d'opacité, `fitBounds` sur la zone, images préchargées, 550 ms par image et 3 s sur la dernière observation. Bandeau permanent : heure et « observé » ou « prévu ». Repère du circuit. Carte figée en affichage, déplaçable dans le détail. Une seule instance Leaflet par bloc, conservée entre les rafraîchissements, `invalidateSize` au redimensionnement. Éditeur : cadrage de la carte, emprise visible, raccourcis Enceinte (`BBOX_SITE_DEFAUT` de `meteo.py`, transmis par la page), 10, 20 et 40 km.
- [ ] **Step 4:** tests PASS. Navigateur, avec des documents `meteo_grilles` de test dans une base jetable : deux écrans avec deux zones, zone conservée après rechargement, aucune image → « radar indisponible », observation de 25 min → périmé.
- [ ] **Step 5: Commit** `feat(ecrans): radar de pluie sur une zone choisie`

### Task 10: Documentation et vérification finale

**Files:** Create `docs/claude/ecrans-personnalises.md` ; Modify `CLAUDE.md` (une ligne dans « Documentation par domaine »).

- [ ] **Step 1:** documenter le contrat des sources, l'ajout d'un bloc, les droits, la fraîcheur et l'interdiction de toucher aux TV du portail.
- [ ] **Step 2:** lancer toute la suite pytest et `node --test tests/js/`. Attendu : aucun échec nouveau par rapport à `main` avant la tâche 1 (relever cette base au départ).
- [ ] **Step 3:** `git diff --stat` depuis le début : aucun fichier interdit des Global Constraints.
- [ ] **Step 4:** recherche des guillemets typographiques dans les fichiers de code créés. Attendu : aucun. Puis `graphify update .` à la racine TITAN.
- [ ] **Step 5: Commit** `docs(ecrans): documentation des ecrans personnalises`
