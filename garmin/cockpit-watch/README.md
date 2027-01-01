# Cockpit — app Connect IQ pour tactix 8 Solar

Affiche au poignet le compteur d'entrées, la contrainte thermique (WBGT) et les
alertes actives du PC Organisation. Vibre sur franchissement de seuil à la
hausse, jamais en boucle.

Dix pages en cycle (HAUT/BAS) : tableau de bord, liste des alertes, main
courante PC org, trafic, météo, fréquentation, guidage, timeline. Un menu de
saut (MENU) permet d'atterrir directement sur n'importe laquelle, plus
« Pics par édition ».

Distribuée en **sideload** uniquement (pas de publication sur le store Connect
IQ) : c'est le directeur des opérations adjoint qui porte la montre, pas le
grand public.

## Cible

Device Connect IQ : `fenix8solar51mm`. C'est l'identifiant Garmin de la
**tactix 8 Solar 51 mm** — il n'existe aucun device `tactix*`, le SDK la range
sous « fēnix® 8 Solar 51mm / tactix® 8 Solar 51mm ».

Écran 280 x 280 rond, MIP transflectif, 8 bpp, centre (140,140), rayon 140.
Pas de dégradé, anti-aliasing médiocre : gros chiffres pleins, aplats francs.
Budgets mémoire : watch-app 768 Ko, glance 64 Ko, background 64 Ko.

## Architecture

Trois points d'entrée (`CockpitApp.mc`) partagent un cache commun :

| Fichier | Rôle |
|---|---|
| `Cache.mc` | cache `Application.Storage` versionné (schéma `v`), partagé par les trois points d'entrée |
| `State.mc` | accès typés au cache : niveaux (`wbgtLevel`, `alertMax`, `worstLevel`), âges (`dataAgeSec` = âge de la donnée, `responseAgeSec` = âge de la réponse HTTP, `worstAgeSec` = le pire des deux) |
| `Fmt.mc` | formatage : groupement des milliers, âges lisibles, WBGT à une décimale, jour et heure d'un epoch (rendus en heure locale de la montre) |
| `Api.mc` | requêtes réseau vers `/api/v1/watch/state` et `/api/v1/watch/editions`, conversion des payloads, garde anti-doublon bornée à 30 s |
| `Alerting.mc` | une alerte = un signal : vibration application ouverte, notification système application fermée |
| `Mock.mc` | cinq scénarios simulés pour travailler sans backend, plus une liste d'éditions |
| `Pages.mc` | accesseurs de lecture des blocs de pages (`mc`/`tr`/`me`/`st`/`gd`) dans le cache Storage dédié, plus `verdictMot`, `vigilanceMot` et `largeurUtile` (corde du cadran rond) |
| `Alertes.mc` / `EcranAlerte.mc` / `Genres.mc` | une alerte en mémoire, son plein écran, ses icônes (`Genres.mc` est généré par `tools/icones_alertes.py`) |
| `CockpitView.mc` / `CockpitDelegate.mc` | console (device app) : tableau de bord (page 0), liste des alertes (page 1), et aiguillage inline (`pageView`) vers les quatre vues de pages annexes (2 à 5) |
| `MainCouranteView.mc` | page « Main courante » : compteurs PC org en cours/terminées par catégorie |
| `TimelineView.mc` | page « Timeline » : le prochain acte en délai, puis la liste feuilletée. **Deux sources** — `nx` du cache pour l'affichage immédiat, `/timeline` pour la liste |
| `GuidageView.mc` | page « Guidage » : flèche vers le point reçu, distance, START choisit une balise ou enregistre un waypoint natif. **GPS allumé ici et sur les balises seulement** |
| `Geo.mc` | distance haversine, cap initial, angle relatif — fonctions pures, testées en valeur |
| `TraficView.mc` | page « Trafic » : livret feuilleté à START — bilan (verdict global, accidents/bouchons/dangers, axe le plus dégradé) puis tous les axes du mur, quatre par écran |
| `MeteoView.mc` | page « Météo », livret START : maintenant, par heure (12 h), par jour (8 jours, `/meteo`) |
| `ListeView.mc`, `DetailView.mc`, `Listes.mc`, `Gps.mc` | pages Balises et Portes, listes en menu natif, détail, « Je prends », cible choisie au poignet, GPS partagé |
| `FrequentationView.mc` | page « Fréquentation » : pic de présents du jour et son heure, comparé au N-1 au même décalage à la course |
| `EditionsView.mc` | consultation des pics par édition, atteinte par le menu de saut (MENU) |
| `SautMenu.mc` | menu de saut : les dix pages du cycle, les listes, « Pics par édition », « Essai vibration » |
| `GlanceView.mc` | glance |
| `BgService.mc` | service de fond (`CockpitService extends ServiceDelegate`) |
| `CockpitApp.mc` | les trois points d'entrée : device app, glance, background |

⚠️ **Les quatre vues de pages annexes sont dessinées EN LIGNE dans
`CockpitView.onUpdate`** (leur propre `onUpdate(dc)` est appelé directement),
jamais poussées sur la pile de vues Connect IQ : HAUT/BAS reste un simple
changement d'entier (`mPage`), sans empiler/dépiler. C'est une contrainte de
conception, pas un oubli — elles n'ont donc **pas** de delegate propre (les
classes `XxxDelegate` qui existaient dans chaque fichier de vue étaient du
code mort, jamais câblé, et ont été supprimées à la tâche 14). Seules
`EditionsView` et `SautMenu`, réellement poussées via `WatchUi.pushView`,
gardent leur delegate (`EditionsDelegate`, `SautMenuDelegate`).

290 tests Run No Evil couvrent `Cache`, `State`, `Fmt`, `Api`, `Alerting`,
`Pages`, la navigation (`CockpitView.nextPage`/`previousPage`/`setPage`/
`pageView`) et les chemins de dessin des six vues (`DessinTest.mc` : le rendu
ne doit lever dans aucun état atteignable, y compris un mode `past` sans pic
ou un bloc de page absent).

⚠️ **`DessinTest.mc` ne prouve qu'une chose : que le rendu ne lève pas.** Il
ne dit rien de ce qui s'affiche, et dessiner hors écran ne lève pas — c'est
ainsi que quatre pages sur six ont pu déborder sans qu'aucun test ne bronche.
C'est **`DebordementTest.mc`** qui porte la garantie géométrique : il capture
les rectangles réellement dessinés, sur la taille d'écran lue à l'exécution,
et échoue si l'un d'eux sort du disque inscrit ou chevauche le pied de page.

Le backend est couvert par 346 tests pytest, dont `watch_api.py`,
`watch_state.py`, `watch_peaks.py`, `watch_pages.py`, `watch_guidage.py`,
`watch_timeline.py`, `trafic_etat.py` et `meteo_etat.py`.

## Navigation

Huit pages en cycle, dans l'ordre d'urgence opérationnelle :

| # | Page | Contenu |
|---|------|---------|
| 0 | Tableau de bord | présents/pic (en SAISON : visiteurs libres et entrées du musée), WBGT, voyants, alertes (deux premières lignes) |
| 1 | Alertes | quatre alertes : icône et couleur du type, heure, première ligne de détail |
| 2 | Main courante | compteurs PC org en cours/terminées par catégorie |
| 3 | Trafic | **livret** : bilan, puis tous les axes du mur quatre par écran (START feuillette) |
| 4 | Météo | maintenant et consigne ; START : heures à venir, puis jours à venir |
| 5 | Fréquentation | pic de présents du jour, son heure, comparaison N-1 |
| 6 | Guidage | flèche et distance vers un point envoyé depuis le cockpit |
| 7 | Timeline | ce qui tombe dans les 12 h à venir, en délais (« dans 42 min ») |
| 8 | Balises | balises et tablettes en ligne, les plus proches d'abord, en mètres ; droit « Terrain » requis |
| 9 | Portes | portes ouvertes, les plus tendues d'abord : débit et charge |

| Geste | Effet |
|-------|-------|
| BAS (DOWN) | page suivante (`onNextPage`) |
| HAUT (UP) | page précédente (`onPreviousPage`) ; appui long : MENU |
| ENTER (START) | **Trafic**, **Météo**, **Timeline** : écran suivant ; **Alertes**, **Main courante**, **Fréquentation**, **Balises**, **Portes** : ouvre la liste (alertes, fiches, terrains, balises, portes) ; **Guidage** : choisir une balise, enregistrer le lieu, arrêter ; tableau de bord : rafraîchit |
| **MENU** | **menu de saut** — les dix pages ci-dessus, les listes, « Pics par édition », puis « Essai vibration » (vibre sans serveur et nomme le réglage qui coupe la vibration) ; choisir une page l'affiche directement (`setPage`), sans passer par le cycle |

⚠️ Avec deux pages seulement (état du projet avant la tâche 13), avancer et
reculer revenaient au même — `onPreviousPage` appelait `nextPage()` sans que
ça se voie. Avec six pages c'est devenu un vrai défaut (BAS faisait avancer de
cinq pages) : corrigé à la tâche 14, avec un test dédié qui vérifie qu'un
retour arrière depuis la page 0 atterrit bien sur la page 5.

### Motif du mode `past` (page 0 et Main courante)

Le pied de la page 0 ne se contente pas de dire « hors événement » : il nomme
la cause, cf. `watch_state.py` et `State.motif`.

| `mr` | Sens | Affiché |
|------|------|---------|
| `inactif` | Live-contrôle désactivé côté cockpit — l'état normal 350 jours par an | « live inactif » (gris) |
| `sans_releve` | Le drapeau dit toujours actif, mais plus aucun relevé n'arrive — le collecteur est en panne | « aucun releve » (rouge) |

Confondre les deux perdrait l'information la plus utile : celle qui dit si
une intervention est nécessaire. Aucune des deux garde seule ne suffit — le
drapeau attrape l'arrêt propre en une seconde (la seule fraîcheur mettrait six
heures à s'en apercevoir), la fraîcheur attrape le collecteur planté (où le
drapeau mentirait indéfiniment).

## Le jeton : compilé, donc à vérifier avant le sideload

Une app chargée par sideload **n'a pas d'écran de réglages** (limite de la
plateforme, pas de cette app) : le jeton est donc compilé comme valeur par
défaut de la propriété, par `tools/build-avec-jeton.sh`. Changer de jeton
impose un rebuild et un re-sideload.

⚠️ **Un jeton refusé ne se voyait qu'une fois la montre chargée**, sous la
forme d'un écran figé sur un cache — le pied affichait « maj 3 h », qui
ressemble à un problème de collecteur. Il a fallu une demi-journée pour
nommer la cause.

Le script fait désormais deux choses de plus :

- **il valide la forme du jeton** (base64 url-safe, ni espace ni caractère
  XML) et refuse de construire sinon. Un jeton copié depuis un terminal
  peut porter une coupure de ligne invisible ; le serveur fait `.strip()`
  (`watch_api.py:192`), la montre non — elle enverrait donc un jeton
  différent de celui qui a été émis.
- **il interroge le serveur** avec ce jeton juste après la compilation, et
  dit `ACCEPTE` ou `REFUSE (401)` avant qu'on ne charge quoi que ce soit.
  L'hôte se surcharge avec `WATCH_HOST=`.

⚠️ **« jeton absent » et « jeton refuse » ne veulent pas dire la même
chose.** Sans jeton compilé, `Api.fetch` sort **sans envoyer de requête** :
il n'y a donc ni code HTTP, ni erreur nouvelle. La première version du
diagnostic laissait dans ce cas le dernier code connu — un `401` d'un essai
antérieur restait affiché indéfiniment, et reconstruire l'app n'y changeait
rien puisque rien ne le réécrivait. Ce cas pose maintenant son propre code
(`ERR_SANS_JETON`), hors de la plage HTTP.

| Affiché | Sens | Geste |
|---|---|---|
| `jeton absent` | l'app n'a pas de jeton compilé | rebuild via `build-avec-jeton.sh` |
| `jeton refuse` | le serveur rejette le jeton (401) | réémettre depuis `/watch-admin` |
| `telephone injoignable` | lien BLE coupé | rapprocher le téléphone |
| `trop de requetes` | quota atteint (429) | attendre 5 min |

⚠️ **`Application.Properties` survit aussi au sideload**, et c'est le piège
qui a coûté le plus cher. Une valeur de jeton écrite un jour dans les
réglages **écrase la valeur par défaut compilée**. Le binaire peut porter
le bon jeton pendant que la montre en envoie un autre.

Cas réel : un ancien jeton laissé actif le temps d'une transition, révoqué
cinq heures plus tard. La montre s'est arrêtée en 401, et cinq
reconstructions avec le nouveau jeton n'ont rien changé.

Le jeton vit donc désormais dans `source/Jeton.mc` (`const VALEUR`), rempli
par le script dans une copie temporaire. `Jeton.valeur()` donne la priorité
à la constante ; la Property ne sert plus que de repli (simulateur,
installations existantes). Ce qui est compilé est ce qui part.

Le pied affiche l'**empreinte** du jeton employé (4 caractères) sur les
erreurs `401` et `jeton absent` — assez pour reconnaître un jeton d'un coup
d'œil, trop peu pour en reconstituer un.

⚠️ **`Application.Storage` survit au sideload.** Réinstaller l'app ne vide
pas son stockage : un code d'erreur mémorisé lors d'un essai antérieur —
autre jeton, autre version — restait en place, et n'était effacé qu'après
une requête *réussie*. « jeton refuse » est ainsi resté affiché après
**quatre reconstructions successives**, avec un jeton pourtant accepté
(HTTP 200) et bien présent dans le binaire (vérifié par `strings`).

`CockpitApp.onStart` appelle désormais `Api.oublierErreur()` : au
démarrage, la montre ne sait rien de son lien au serveur, et prétendre le
contraire est faux. L'erreur se reconstruit d'elle-même au premier échange
raté — c'est le principe déjà appliqué par `Alerting` (pas de vibration
sans référence antérieure).

Côté serveur, chaque refus est tracé : `Jeton montre refuse depuis <ip>`
(`watch_api.py:197`). Aucune ligne dans les logs alors que la montre
affiche « jeton refuse » signifierait que les requêtes n'atteignent même
pas Flask.

## Météo : le mur produit DEUX listes, il faut les deux

⚠️ `etat_mur` rend `consignes` **et** `contraintes`. La montre ne lisait que
la première.

| Liste | Se déclenche à | Contenu |
|---|---|---|
| `consignes` | rafale ≥ **60** km/h, WBGT danger, orage avéré, pluie ≥ 5 mm | ce qu'il y a à faire, par heure |
| `contraintes` | dès la **vigilance** — rafale ≥ **40** km/h | les 4 décisions permanentes : vent, chaleur, orage, sol |

Il y avait donc un **trou de 40 à 60 km/h** : le mur affichait « Vent —
vigilance — pic 45 km/h à 17:00 — surveiller bâches, signalisation,
chapiteaux » et la montre ne disait rien. Constaté le 17/08/2026 avec une
rafale prévue à 44,8 km/h à 17 h, visible sur le widget et le mur, absente
du poignet.

C'est exactement la contradiction que le commentaire de `build_meteo`
interdit (« AUCUN SEUIL N'EST REINVENTE ICI. Le mur decide […] la montre la
repete ») : aucun seuil n'était réinventé, mais la montre lisait la mauvaise
des deux listes.

Une contrainte devient `Vent 45 km/h 17:00 — Surveiller bacher,
signalisation, chapiteaux` (65 caractères sur les 66 disponibles). Les
**chiffres d'abord**, l'action ensuite — et c'est l'action qui se tronque,
jamais les chiffres, même règle que la ligne d'axe de `TraficView`. L'heure
du pic est le cœur de l'information : c'est une prévision, la valeur
courante étant déjà portée par `rf`.

⚠️ Les quatre contraintes sont **toujours présentes**, la plupart en
`normal` : seules les non-normales sont relayées, sinon la montre parlerait
en permanence. Et l'orage en simple vigilance porte une consigne **vide**
côté mur (rien à préparer pour une instabilité sans déclencheur) — un titre
sans action ne dirait rien, il est écarté.

## Les alertes : aucun filtre sur l'événement

⚠️ **`read_active_alerts` ne filtre PAS sur event/year, et c'est
délibéré.** La première version le faisait, et ne remontait donc jamais
rien hors période d'événement.

`alert_engine.build_context` ne résout un événement que si un paramétrage
couvre la date du jour (repli à sept jours). Hors de cette fenêtre — soit
**~350 jours par an** — chaque handler écrit `context.get("event", "")`,
c'est-à-dire la **chaîne vide** (`alert_engine.py:490`). Aucun couple réel
ne peut la matcher : ni le mode `pinned` ni le mode `auto`.

Constaté en production le 17/08/2026 : deux alertes trafic actives et non
expirées, affichées par le cockpit, **invisibles sur la montre**. Le filtre
Mongo rendait `[]` avant même que `select_alerts` n'ait quelque chose à
trancher.

Le cockpit lui-même ne filtre pas (`app.py:4154` :
`query = {"expiresAt": {"$gt": now}}`). Deux écrans qui se contrediraient
seraient pires qu'un filtre trop large — c'est la règle suivie partout
ailleurs (verdict trafic, consigne météo).

**La sélection reste faite par `select_alerts`** : seuls les slugs cochés
dans `/watch-admin` partent au poignet, et c'est cette liste qui porte
aussi le niveau de gravité. Un filtre, pas deux.

Trois alertes ne sont concernées par rien de tout cela : les **SOS
terrain** (`field.py:3983`) écrivent event/year depuis la tablette
enrôlée, valeurs réelles.

## La page Trafic

La montre affiche **exactement les axes du panneau « Axes » du mur**
(`trafic_etat.axes_mur`) : un par itinéraire Waze balisé `#I`/`#O`/`##`/`#P`,
sans aucune agrégation, avec la sévérité calculée route par route par le
double verrou `severite_axe`. Treize axes sur le relevé d'août 2026, dont
deux parkings.

⚠️ **Ne pas confondre avec `agreger_terrains`**, qui somme les tronçons d'un
même terrain avant de classer et qui alimente
`/trafic/waiting_data_structured`. La montre lisait cette agrégation
jusqu'en août 2026 et pouvait donc afficher, pour un même axe, une sévérité
que le mur n'affiche nulle part : sur `#I# Ouest` (120 s contre 100 s
d'historique) et `#I2# Ouest` (900 contre 300), l'agrégation donne 3 quand
le mur affiche 0 et 4.

### Les alertes sont posées sur un axe

Les routes Waze portent leur polyligne (`line`, un point tous les ~55 m).
`trafic_etat.rattacher_alertes` calcule la distance point-segment de chaque
alerte géofencée à chaque axe et la pose sur **le plus proche, et lui seul**
— deux itinéraires d'un même terrain se longent (`#I# Ouest` et `#I2# Ouest`
passent à 10 m l'un de l'autre), la compter deux fois la ferait apparaître
en double dans la liste.

**Le seuil de 250 m est posé au milieu d'un vide mesuré**, pas au jugé. Sur
les deux relevés Waze disponibles en base, tout rattachement réel tombe
entre 0 et 151 m, et tout le reste à 677 m ou plus — rien entre les deux :

| Alerte | Axe le plus proche | Distance |
|---|---|---|
| ACCIDENT D338 | `## Panorama` | 47 m |
| HAZARD D323 | `#P# A11` | 0 m |
| HAZARD D323 | `#P1# A28` | 1 m |
| JAM D338 | `#I# Antares Sud` | **151 m** |
| ROAD_CLOSED Rue Marcel Cerdan | `## Panorama` | **793 m** |

Une alerte qui ne longe aucun axe compte quand même dans le bilan : elle est
dans le cercle, elle n'accuse simplement personne.

### Pourquoi `ROAD_CLOSED` n'est jamais compté

Le mur l'exclut délibérément (`circulation.html:479`) et les données le
confirment deux fois :

- **relevé de dev, pris après les 24H Motos 2026** : 11 fermetures dans le
  géofence, dont **9 signalements de la même avenue Félix Geneslay**,
  publiés trois jours après la course. Ce sont **nos propres fermetures**,
  remontées par les usagers Waze.
- **relevé de prod** : 2 des 3 fermetures datent du **6 octobre 2025**, sans
  nom de rue, et tombent **à 0 m de l'axe Ouest** — elles le marqueraient
  barré en permanence.

Un quatrième compte afficherait donc un nombre non nul en continu, dont la
valeur ne dépendrait ni d'un incident ni de rien d'actionnable. Décision
prise en connaissance de cause en août 2026, après avoir posé la question ;
la rouvrir demande de nouvelles mesures, pas une nouvelle opinion.

### Ordre des axes

Accidents d'abord, puis les axes porteurs d'une autre alerte, puis la
gravité décroissante, puis les minutes perdues. Un accident qui vient de
tomber sur un axe encore fluide passe donc devant un bouchon installé :
c'est sur lui qu'on engage des moyens, il ne doit pas se retrouver en
troisième sous-page.

### Ce que porte une ligne

**La référence est le bloc « Temps d'accès » de la page principale du
cockpit** (`static/js/traffic.js`), pas le mur circulation. Le mur donne les
seuils de sévérité et le verdict ; le bloc Temps d'accès donne le **format
des chiffres**, et c'est lui qu'on lit sans avoir à deviner.

Deux lignes par axe :

```
Antares Sud                    ACC
ENT        4m 20s             +45s
```

| Élément | Source | Rôle |
|---|---|---|
| nom | Waze | **seul élément élastique** |
| badge | rattachement géométrique | la pire alerte posée sur cet axe |
| `ENT`/`SOR`/vide | `dirLabel` | entrée / sortie / **pas de direction** |
| `4m 20s` | `formatTime` | temps de parcours |
| `+45s` | `formatDelay` | retard sur l'historique |

⚠️ **Le tag Waze `#P` désigne les AUTOROUTES, pas les parkings.** A28 et
A11 le portent ; les parkings (Panorama, Beauséjour, Raineries) sont en
`##`, sans direction. Le cockpit le prouve trois fois : son onglet
« Autoroutes » filtre sur `tag === "P"`, son onglet « Parkings » sur
`category === "pkg_aa" && tag !== "P"`, et `tagLabel("P")` rend l'icône
`fork_right` — une bifurcation d'autoroute.

La première version affichait `PKG` sur les autoroutes et `--` sur les
parkings : **les deux étaient faux, en sens inverse**. Un axe sans
direction rend désormais une **colonne vide**, comme le cockpit — et
surtout pas un tiret, qui signifie « valeur inconnue » partout ailleurs
dans cette app alors qu'ici il n'y a rien à connaître.

⚠️ **Le retard est TOUJOURS affiché, `+0s` compris**, comme dans le
cockpit. La première version le masquait à zéro : un axe fluide (retard
connu, nul) et un axe dont on ignore le retard se ressemblaient alors. Un
sabotage l'a confirmé — masquer le zéro laissait 264 tests au vert.

⚠️ **Le temps est en `4m 20s`, jamais `24'`.** Sur des trajets allant de
33 secondes à 25 minutes, une unité implicite se devine mal. C'est
exactement ce que le format du cockpit résout.

⚠️ **Deux lignes, donc quatre axes par écran** au lieu de six. Le format du
cockpit demande 176 px dans son pire cas sur une corde utile de 186 : il ne
reste rien pour le nom sur une seule ligne. Deux axes de moins par écran,
mais des chiffres qu'on n'a plus à interpréter.

⚠️ **Le nom cède, les chiffres jamais.** Un temps ou un retard tronqué
serait une valeur **fausse**, pas un mot abrégé — et rien dans un contrôle
géométrique ne distingue les deux. D'où des tests sur les valeurs
réellement dessinées.

Mesuré sur les 13 axes réels : le bloc pèse 495 octets, et aucun chiffre
n'est tronqué.

### Fraîcheur : la montre date, le mur masque

Le collecteur Waze est un **processus externe** (`waze_collector.py`, tâche
planifiée **toutes les 2 minutes**), qui réécrit un document unique par
collection : `_id: "latest"`. Il dépose en plus un **snapshot** dans
`waze_trafic_history` toutes les 16-18 min — ne pas confondre les deux : la
montre lit `latest`, jamais l'historique.

⚠️ **La montre lit `{"_id": "latest"}`, comme le mur** (`traffic.py:166`),
et non le plus récent par tri sur `fetched_at`. Les deux donnent le même
document tant que la collection n'en contient qu'un ; mais un tri dépend de
ce que la collection contient, là où un accès par clé primaire dit ce qu'on
veut : *le* relevé courant.

⚠️ **Le mur a un troisième étage que la montre n'a pas.** Si le document
Mongo dépasse `MONGO_MAX_AGE_SECONDS` (300 s), `traffic.py` appelle
**l'API Waze en direct**. Le mur est donc frais même collecteur arrêté — la
montre, elle, affiche l'âge réel du dernier relevé.

**Conséquence à connaître : un « maj 42 min » au poignet alors que le mur
paraît normal signale un collecteur en panne, pas un défaut de la montre.**
C'est le comportement voulu — une supervision qui masque l'âge de ses
données ne supervise plus rien.

### L'indicateur de pagination

Une rangée de petits losanges en haut à droite — **plein** pour la
sous-page courante, **contour seul** pour les autres. C'est la seule chose
qui dise qu'il *y a* d'autres pages : sans elle, qui n'a jamais appuyé sur
START ne peut pas deviner qu'il en existe.

Partagé par les deux pages à livret (Trafic et Timeline), dans `Pages.mc`.

⚠️ **Au-delà de 8 pages, la rangée se tait** : elle déborderait de la corde
disponible (122 px mesurés à cette ordonnée) et les losanges deviendraient
indistinguables. Le compteur du pied (`7/9`) prend alors le relais — un
indicateur illisible vaut moins qu'une absence d'indicateur.

⚠️ **En haut à droite et non centré** : l'en-tête de page (`AXES 5-8 / 18`)
occupe déjà toute la corde à son ordonnée. Les losanges vivent au-dessus,
sur une bande où rien d'autre ne se dessine — un test le vérifie.

Le losange est **incliné à angles vifs** plutôt que rond : sur un écran MIP
sans anti-aliasing, un petit cercle rend un moignon baveux de six pixels.

## La page Timeline

C'est la raison d'etre du cockpit ramenee au poignet : non pas un chiffre,
mais **ce qui tombe dans l'heure**.

La valeur n'est pas l'heure mais le **délai**. « 08:00 » oblige à un calcul
mental ; « dans 42 min » se lit d'un coup. Le compte à rebours est calculé
**au poignet** à partir d'un epoch — un « dans 42 min » figé côté serveur
serait faux à l'arrivée, et le relevé peut avoir trois minutes de retard.

### Aucun calcul métier n'est réécrit

`pcorg_summary.get_upcoming_timetable` existait déjà, et fait tout le
travail : fenêtre glissante, tri, et surtout la **factorisation des
ouvertures simultanées**. Sur la journée de course des 24H Motos 2026, elle
ramène **65 vignettes brutes à 9 lignes** — huit parkings qui ouvrent à 7 h
font une ligne, pas huit. C'est exactement ce qui rend l'information lisible
sur un cadran.

`watch_timeline.py` ne fait que compacter sa sortie pour le transport.

### Deux sources, et c'est délibéré

| Champ | Transport | Contenu |
|---|---|---|
| `nx` | payload principal, ~70 octets | la **prochaine vignette seule** |
| `tl` | `/timeline`, requête paresseuse, ~570 octets | la **liste complète** |

Ce n'est pas de la redondance : c'est ce qui fait qu'on n'attend jamais
devant un écran vide. Le héros s'affiche depuis le cache dès l'ouverture,
**même hors de portée du téléphone**, et la liste se remplit derrière.

⚠️ **La liste ne pouvait pas entrer dans le payload principal** : il ne
reste que 182 octets sur le budget de 2 Ko. Et il serait absurde de
transmettre 570 octets toutes les minutes pour une page consultée quelques
fois par jour. `/timeline` suit le modèle de `/editions` : cache **commun à
toutes les montres** (contrairement au guidage), donc le document timetable
n'est lu qu'une fois par minute quel que soit le nombre de montres.

### `nx` est calculé dans les deux modes

Contrairement aux blocs `mc` et `st`, qui ne vivent qu'en mode live. La
première version le réservait au live par économie ; **un sabotage a montré
que cette garde ne coûtait rien et retirait de l'information** :

- en mode auto hors événement, `resolve_event` rend déjà `(None, None)` et
  la fonction sort sans toucher Mongo — la garde n'économisait rien ;
- en mode épinglé, elle supprimait la timeline **précisément quand elle sert
  le plus** : la veille et le matin, pendant le montage, avant que le
  live-contrôle ne soit armé. Le live-contrôle dit « on compte les entrées »,
  pas « il se passe quelque chose ».

`/timeline`, lui, garde les deux gardes (drapeau live **et** fraîcheur du
relevé) en mode auto : sans elles, il servirait la timeline d'une édition
terminée — le défaut que `watch_state.read_counter` documente.

### Le compte de factorisation ne cède jamais

⚠️ Trouvé à la sonde : `Ouverture des tribunes nord es (12)` tronqué à la
corde sortait `Ouverture des tribunes nord es (1` — **un chiffre faux**, qui
annonce une tribune là où il y en a douze. Un mot abrégé se voit ; un nombre
amputé se lit comme une valeur.

Même règle que la ligne d'axe de `TraficView` : le **nom** est le seul
élément élastique, les chiffres ne cèdent jamais. `ajusterLibelle` réserve
la place du compte avant de tronquer l'activité, et un test compare le texte
**réellement dessiné**.

### « Rien de prévu » n'est pas une panne

L'état normal l'essentiel de l'année. La page le distingue explicitement de
« indisponible » (source injoignable) — confondre les deux ferait chercher un
incident là où il n'y en a pas.

## La page Guidage

Le cockpit envoie un point GPS à **une montre précise** (`/watch-admin`,
section Guidage : on clique la carte, on nomme le point, on choisit la
montre). La montre le reçoit dans son relevé normal et affiche une flèche,
la distance et le nom. **START > Enregistrer le pousse dans les lieux natifs**,
d'où la navigation Garmin le reprend — carte, fil d'Ariane, alerte hors
trajet, tout ce que 280 pixels ne feront jamais.

### Le GPS ne tourne que sur cette page

C'est le **seul capteur continu de toute l'app**, et l'oublier allumé
viderait une batterie qui tient [30 jours en mode montre](https://www.garmin.com/en-US/p/1390829/).
`CockpitView.entrerPage`/`quitterPage` l'allument et l'éteignent à chaque
changement de page, et `onHide` est le dernier filet à la fermeture de
l'app.

⚠️ **Cette extinction est invisible à l'écran, donc invisible à tout test de
dessin.** Un sabotage l'a montré : supprimer l'appel à `desactiver()`
laissait 194 tests au vert. Quatre tests dédiés (`DessinTest.mc`) vérifient
maintenant l'allumage et les trois chemins d'extinction (HAUT/BAS, menu de
saut, fermeture).

Conséquence assumée : **pas de guidage en arrière-plan**, pas de « tu
t'approches », pas de suivi continu. C'est le prix de la batterie.

### La flèche ne ment jamais

Sans cap de la montre, `angleFleche()` rend `null` et **aucune flèche n'est
dessinée** — un disque neutre tient la place. On connaîtrait la direction du
point dans le monde, mais pas l'orientation du poignet : dessiner
reviendrait à pointer le nord en prétendant montrer la route.

Le cap vient de `Sensor.Info.heading`, pas de `Position.Info.heading` : le
premier bascule sur la **boussole magnétique à l'arrêt** et sur la direction
de déplacement en mouvement, le second est un cap route qui ne veut rien
dire quand on s'arrête pour regarder sa montre.

⚠️ Là encore, une flèche pointant le nord par défaut tient **parfaitement**
dans l'écran : `testGuidageNeDessinePasDeFlecheSansCap` compare la liste de
ce qui est réellement dessiné, avec sa contre-épreuve.

### Le pied de page ne fait que 134 px

Corde mesurée à l'ordonnée du pied (`y=241`, hauteur 22) : **133,7 px**, la
plus étroite de la page. Les premières rédactions sortaient tronquées au
milieu d'un mot — `GPS faible  .  STA`, `boussole indispo` — ce qu'aucun
contrôle géométrique ne signale, puisque le texte coupé tient dans l'écran.

Tous les libellés sont donc mesurés :

| Libellé | Largeur | |
|---|---|---|
| `GPS bon` | 63 px | ✓ |
| `GPS faible` | 79 px | ✓ |
| `enregistre` | 78 px | ✓ |
| `sans boussole` | 108 px | ✓ |
| `non enregistre` | 109 px | ✓ |
| `recherche GPS` | 111 px | ✓ |
| `boussole indisponible` | 164 px | ✗ |
| `enregistrement refuse` | 168 px | ✗ |
| `enregistre dans les lieux` | 186 px | ✗ |
| `GPS faible . START = enregistrer` | 255 px | ✗ |

L'indice sur START vit donc sur l'**écran vide** — celui qu'on voit presque
toujours, et où la corde est large. Cinq tests comparent le texte
réellement dessiné au texte entier attendu.

### Un point par montre, jamais partagé

⚠️ **`/state` sert un payload mis en cache 20 s, identique pour toutes les
montres.** Le guidage, lui, est adressé à une seule : il est donc ajouté par
`watch_api._avec_guidage` sur une **copie**, après le cache, à partir du
jeton porteur de la requête. Trois tests verrouillent cette isolation, dont
un qui vérifie que le payload en cache ne porte jamais de guidage.

Deux champs, volontairement séparés :

| Champ | Où | Pourquoi |
|---|---|---|
| `gd` | blocs de pages | le point complet, lu par la seule page Guidage |
| `gs` | noyau du payload | la séquence seule — le service de fond ne lit que le noyau, et c'est lui qui fait vibrer |

`seq` s'incrémente à **chaque** envoi, même identique : renvoyer le même
point est un acte volontaire de l'opérateur (« je te le redis ») qui doit se
faire sentir. Et la montre vibre sur tout **changement** de séquence, pas
seulement à la hausse — effacer puis renvoyer fait repartir le compteur à 1,
qu'une règle « à la hausse » rendrait silencieux.

### Latence et précision

Garmin n'a pas de notification poussée vers une app : le point arrive au
prochain relevé, soit **dans les 3 minutes**, ou immédiatement en
rafraîchissant depuis une autre page. La vibration part aussi depuis le
service de fond, app fermée.

Le fix GPS demande 30 à 60 s à froid. Entre les tribunes et les structures
métalliques, GPS et boussole se dégradent : ±10 m suffit pour trouver une
porte, pas pour retrouver quelqu'un dans une foule. La qualité du fix est
**nommée** au pied de page, jamais portée par la seule couleur de la flèche.

### Permissions ajoutées au manifeste

`Positioning` (GPS), `Sensor` (boussole), `PersistedContent` (waypoint
natif). Vérifiées à la compilation pour `fenix8solar51mm`.

## Les deux modes

Le payload porte un champ `m` qui vaut `live` ou `past`.

**`live`** — un événement tourne : le collecteur live-contrôle est armé *et* le
compteur principal a un relevé de moins de 6 h. La console affiche les entrées
cumulées, le débit, et date le compteur en pied d'écran.

**`past`** — hors événement. `e`, `er` et `t` valent `null` ; le grand chiffre
devient le **pic de présents** de l'édition rapportée, sa sous-ligne donne le
jour et l'heure de ce pic, et le pied dit « edition terminee ».

Dans ce mode la montre n'affiche **jamais** « périmé » : le pic d'une édition
close est définitif, rien n'y vieillit. La détection de péremption reste
entière en `live`, où elle signale un vrai incident (téléphone hors de portée,
jeton révoqué, certificat expiré).

## Prérequis

- Connect IQ SDK 9.2.0 installé via le SDK Manager Garmin
- Java (le 1.8 du poste suffit, vérifié)
- Une clé développeur

### Générer la clé développeur

Elle n'est pas dans le dépôt et ne doit jamais y entrer.

```bash
mkdir -p ~/.garmin_keys
openssl genrsa -out ~/.garmin_keys/developer_key.pem 4096
openssl pkcs8 -topk8 -inform PEM -outform DER \
  -in ~/.garmin_keys/developer_key.pem \
  -out ~/.garmin_keys/developer_key.der -nocrypt
```

## Commandes

Toutes depuis `garmin/cockpit-watch/`. `$SDK` désigne le dossier du SDK.

```bash
export SDK="$HOME/Library/Application Support/Garmin/ConnectIQ/Sdks/connectiq-sdk-mac-9.2.0-2026-06-09-92a1605b2"
```

### Build de développement

```bash
mkdir -p bin
"$SDK/bin/monkeyc" -o bin/cockpit.prg -f monkey.jungle \
  -y ~/.garmin_keys/developer_key.der -d fenix8solar51mm
```

### Build de release (pour le sideload)

```bash
"$SDK/bin/monkeyc" -o bin/cockpit.prg -f monkey.jungle \
  -y ~/.garmin_keys/developer_key.der -d fenix8solar51mm -r
```

### Simulateur

```bash
"$SDK/bin/connectiq" &
"$SDK/bin/monkeydo" bin/cockpit.prg fenix8solar51mm
```

⚠️ **L'éditeur de réglages du simulateur ne fonctionne pas pour ce projet.**
`File > Edit Persistent Storage > Edit Application.Properties data` répond
« No settings file found for this app ». `monkeydo` ne pousse que le `.prg` et
jamais le `cockpit-settings.json`, que l'éditeur cherche dans le système de
fichiers de l'appareil simulé (`0:/GARMIN/Settings/`). Constaté, non résolu.

Pour changer une valeur, construire un `.prg` dédié — c'est de toute façon la
méthode retenue pour la montre elle-même (section Réglages) :

```bash
# avec un jeton, pour interroger la vraie production
tools/build-avec-jeton.sh <JETON> debug essai
"$SDK/bin/monkeydo" bin/essai.prg fenix8solar51mm
```

Pour les quatre scénarios simulés, patcher `Api.fetch` dans une copie
temporaire du projet (`var mock = true; var scenario = N;`) et compiler un
`.prg` par scénario : 0 nominal, 1 WBGT en hausse, 2 alerte critique,
3 donnée périmée.

Voir la glance : **Simulation > Glance View**.
Déclencher le service de fond : **Simulation > Trigger Background Event**.

### Tests

```bash
"$SDK/bin/connectiq" &
"$SDK/bin/monkeyc" -t -o bin/test.prg -f monkey.jungle \
  -y ~/.garmin_keys/developer_key.der -d fenix8solar51mm
"$SDK/bin/monkeydo" bin/test.prg fenix8solar51mm -t
```

Un test isolé :

```bash
"$SDK/bin/monkeydo" bin/test.prg fenix8solar51mm -t testAlertsOnRise
```

⚠️ **`monkeydo -t` renvoie un code de sortie 1 même quand tous les tests
passent.** Revérifié pour cette rédaction : `echo $?` après un run 100 % vert
renvoie `1`. C'est la sortie texte qui fait foi, jamais le code de sortie :

```
PASSED (passed=29, failed=0, errors=0)
```

Un script CI qui se fierait au code de sortie casserait silencieusement dès
le premier lancement.

Tests backend, depuis la racine du dépôt Cockpit (pas ce dossier) :

```bash
python3 -m pytest tests/ -q
```

`222 passed` — `test_watch_state.py`, `test_watch_api.py`, `test_watch_peaks.py`,
`test_watch_pages.py`, `test_trafic_etat.py`, `test_meteo_etat.py`,
`test_conftest.py`.

### Sideload

Pas de publication sur le store. On copie le `.prg` a la main dans
`GARMIN/APPS/` sur la montre.

⚠️ **La tactix 8 ne se monte pas comme une cle USB.** Elle expose du **MTP**,
que macOS ne gere pas nativement : il n'y a donc **aucun volume dans
`/Volumes/`** et aucun chemin a copier en ligne de commande. Verifie sur ce
poste — `diskutil list external` ne renvoie rien alors que la montre est bien
vue sur le bus USB (vendor Garmin `0x091E`).

Les instructions qu'on trouve partout du genre
`cp bin/cockpit.prg /Volumes/GARMIN/GARMIN/APPS/` valent pour les modeles plus
anciens, en stockage de masse. Pas pour celui-ci.

**Methode retenue — Android File Transfer** (client MTP, souvent deja installe
sur un Mac ayant croise un appareil Android) :

1. `tools/build-avec-jeton.sh <JETON>` — produit `bin/cockpit.prg` en release
2. brancher la montre, ouvrir **Android File Transfer**
3. deposer `cockpit.prg` dans `GARMIN/APPS/`
4. ejecter, la montre redemarre et l'app apparait dans la liste

**Si Android File Transfer n'affiche pas la montre** — il est pense pour les
appareils Android et rechigne parfois sur les autres peripheriques MTP :

```bash
brew install libmtp
mtp-detect                                   # confirme que la montre repond
mtp-sendfile bin/cockpit.prg /GARMIN/APPS/cockpit.prg
```

Autre client graphique possible : openMTP.

Au premier lancement, la montre cree elle-meme un fichier `.SET` du meme nom
dans `/GARMIN/Apps/SETTINGS/`, rempli avec les valeurs par defaut compilees
dans le `.prg`. C'est ce fichier qui porte les reglages cote appareil — pas le
`cockpit-settings.json` produit par le build, qui ne sert qu'a l'outillage de
developpement.

**Le `.prg` doit contenir le jeton** : une app sideloadee ne peut pas etre
configuree depuis le telephone, voir la section Reglages.

## Réglages

⚠️ **Une app chargée par sideload ne peut pas voir ses réglages modifiés
depuis Connect IQ Mobile ni Garmin Express.** Après sideload, l'app n'a
simplement pas de bouton de réglages — son icône apparaît même en carré gris.
C'est une limite de la plateforme Connect IQ, pas de cette app :

> *« It's not possible to set app settings of a side loaded app from GCM or
> GE. »*
> — [forums Garmin, fil marqué SOLVED](https://forums.garmin.com/developer/connect-iq/f/discussion/429848/solved-settings-connect-iq-app-for-sideloaded-app---is-this-possible)

Le cahier des charges de ce projet demandait à la fois le jeton dans les
Properties, saisi depuis les réglages Connect IQ, **et** une distribution par
sideload. Les deux sont incompatibles. Personne ne l'a vu avant le premier
essai sur le simulateur.

### La parade retenue : compiler le jeton dans le `.prg`

C'est ce que recommande le même fil pour des valeurs statiques. Un script s'en
charge, sans jamais écrire le jeton dans le dépôt :

```bash
tools/build-avec-jeton.sh <JETON>                    # release, pour la montre
tools/build-avec-jeton.sh <JETON> debug essai        # debug, pour le simulateur
```

La copie de travail vit dans un dossier temporaire supprimé en sortie, et le
`.prg` produit va dans `bin/`, exclu par `.gitignore`.

**Changer de jeton impose donc un rebuild et un re-sideload** — deux minutes.
En contrepartie le jeton reste révocable en un clic depuis `/watch-admin`, ce
qui est la protection qui compte : un binaire perdu se neutralise côté serveur.

### Les deux autres options, écartées

- **Copier un fichier `.SET`** portant exactement le nom du `.prg` dans
  `/GARMIN/Apps/SETTINGS/` sur la montre. C'est la solution du fil, mais elle
  ajoute une manipulation à chaque changement et le format `.SET` n'est pas
  celui que produit notre build.
- **Publier l'app sur le store Connect IQ**, même en privé : les réglages
  redeviennent éditables depuis le téléphone. Exclu par le cahier des charges.

### Les réglages disponibles

| Réglage | Défaut | Rôle |
|---|---|---|
| `host` | `cockpit.lemans.org` | domaine de l'endpoint, **HTTPS obligatoire** |
| `token` | vide | jeton Bearer, émis depuis `/watch-admin` |
| `pollPeak` | 60 s | période quand ça chauffe |
| `pollNormal` | 180 s | période au repos |
| `peremption` | 660 s | au-delà, la donnée est affichée comme périmée (glance grisée, pied rouge). Remplace `staleAfter`, dont la valeur 90 s aurait survécu au rechargement |
| `alertVibrate` | vrai | couper vibrations et notifications |
| `mockData` | faux | travailler sans réseau |
| `mockScenario` | 0 | scénario simulé (0 nominal, 1 WBGT, 2 alerte critique, 3 donnée périmée, **4 hors événement**) |

## Backend

L'app consomme `GET /api/v1/watch/state` de l'application cockpit,
authentifié par `Authorization: Bearer <jeton>`.

Émettre un jeton : page `/watch-admin` (admin). Le jeton en clair n'est
affiché **qu'une seule fois**. Il est stocké haché en base et révocable.

Un jeton émis en dev (`titan_dev`) ne vaut rien en prod (`titan`).

C'est aussi dans `/watch-admin` qu'on choisit l'événement rapporté (mode
auto par défaut, qui suit le compteur) et quelles alertes partent à la
montre, avec leur niveau 1-3.

## Métriques mesurées

Mémoire, mesurée avec `monkeyc --build-stats 0` (fiable partout ; l'interface
**View Memory** du simulateur est bloquée dans certains environnements) :

```
Glance      11 344 octets sur 65 536   (17,3 %)   -- donnees 5886 + code 5458
Background  10 835 octets sur 65 536   (16,5 %)   -- donnees 5804 + code 5031
Foreground  24 365 octets sur 786 432  ( 3,1 %)   -- donnees 8719 + code 15 646
```

```bash
"$SDK/bin/monkeyc" -o bin/cockpit.prg -f monkey.jungle \
  -y ~/.garmin_keys/developer_key.der -d fenix8solar51mm -r \
  --build-stats 0
```

Ces chiffres sont ceux du **build de release** (`-r`), celui qu'on charge sur
la montre, mesurés après l'ajout des quatre pages opérationnelles (tâches
9-13). Un build de debug donne des totaux légèrement supérieurs, les blocs
annotés `(:debug)` y étant conservés. Comparer deux mesures faites dans des
modes différents donne un écart qui n'a rien à voir avec le code.

Confortablement sous les trois budgets.

⚠️ **`monkeyc --build-stats` ne mesure pas ce qui est réellement compilé par
espace mémoire.** Vérifié par expérience contrôlée à la tâche 8 : une
fonction morte, jamais appelée, sans aucune annotation `(:glance)` ni
`(:background)`, gonfle la glance ET le fond du même montant que si elle
était réellement utilisée par ces deux espaces. Cette métrique ne dit donc
rien sur ce qui s'exécute réellement dans la glance ou en tâche de fond — elle
mesure la taille du binaire produit, pas son partitionnement logique.

**La vraie garantie que le calcul des quatre pages (`Pages.mc` + les cinq
vues annexes) ne s'exécute jamais en glance ni en tâche de fond est
STRUCTURELLE, pas métrique** : aucun de ces fichiers ne porte d'annotation
`(:glance)` ou `(:background)`, et les blocs qu'ils lisent vivent dans une clé
`Application.Storage` séparée (`Cache.KEY_PAGES`, distincte de `Cache.KEY`)
que ni `GlanceView.mc` ni `BgService.mc` ne lisent jamais — voir grep ci-après.

```bash
grep -rn "(:glance)\|(:background)" source/Pages.mc source/MainCouranteView.mc \
  source/TraficView.mc source/MeteoView.mc source/FrequentationView.mc
# aucune correspondance
```

Affichage, mesuré via `dc.getFontHeight()` sur `fenix8solar51mm` :

```
FONT_XTINY = 22 px, FONT_MEDIUM = 39 px, FONT_NUMBER_MEDIUM = 69 px, FONT_GLANCE = 26 px
Ecran rond 280 x 280, centre (140,140), rayon 140
Zone de glance : 217 x 88 px, rectangulaire (pas de contrainte de bord rond)
```

## Pièges rencontrés

Chacun a coûté un aller-retour de compilation ou d'exécution. Ils sont
consignés ici pour ne pas les redécouvrir :

1. **`monkeydo -t` renvoie 1 même en succès complet** — voir section Tests.
2. **`hidden` est invalide au niveau module**, variables comme fonctions. Le
   compilateur répond `extraneous input 'hidden' expecting {... 'public'
   ...}`. Réservé aux membres de classe (utilisé par exemple sur
   `CockpitView.largeurUtile`).
3. **`method(:maFonction)` ne fonctionne pas depuis l'intérieur d'un
   module**, seulement depuis une classe. Depuis un module, il faut
   `new Lang.Method(MonModule, :maFonction)`.
4. **`Test.assertEqual(X, null)` plante à l'exécution.** La signature du SDK
   est `assertEqual(value1 as Lang.Object, value2 as Lang.Object or Null)` :
   seul le **second** argument accepte `null`. Utiliser `Test.assert(X ==
   null)`.
5. **Certains callbacks exigent une annotation de type stricte.**
   `Timer.start` impose `as Void` sur sa méthode cible ; le callback de
   `makeWebRequest` impose la signature complète, `PersistedContent.Iterator`
   compris.
6. **Sur un écran rond, la largeur utile dépend de la hauteur**, et c'est le
   bord du bloc **le plus éloigné du centre** qui contraint : le sommet pour
   un bloc de la moitié haute, le bas pour la moitié basse.
   `CockpitView.largeurUtile(dc, y)` calcule la corde. Un texte qui tient au
   milieu déborde en haut ou en bas.
7. **La zone de glance est rectangulaire**, elle : n'y importe pas la
   logique de corde ci-dessus.
8. **Les titres de `settings.xml` doivent être des ressources, jamais des
   littéraux.** Écrire `title="Domaine"` en dur le compile en `$literal0$`,
   rangé sous une pseudo-langue interne nommée `valyrian`. Les réglages
   deviennent alors illisibles par tout éditeur — donc impossible de saisir
   le jeton, donc montre muette. Passer par `title="@Strings.SetHost"`.
9. **Chaque langue déclarée dans le manifeste exige son dossier
   `resources-<lang>/`.** Déclarer `<iq:language>fre</iq:language>` sans
   `resources-fre/` ne produit aucune traduction utilisable. Vérifié sur le
   sample `Strings` du SDK : 12 langues déclarées, 12 dossiers. Le dossier
   `resources/` sert de défaut et n'a pas besoin d'être déclaré.
10. **L'éditeur de réglages du simulateur ne lit pas le fichier produit par
    le build.** Il attend un fichier agrégé, aux clés `apps` / `languages`,
    dans le système de fichiers de l'appareil simulé — là où `monkeyc`
    produit un fichier aux clés `settings` / `languages` à côté du `.prg`.
    Les deux ne sont pas interchangeables, et `monkeydo` ne pousse jamais le
    second. Pour tester un scénario sans passer par cet éditeur, construire
    un `.prg` dédié avec la valeur en dur.

## Ce qui peut rendre la montre silencieusement muette

C'est le vrai risque d'exploitation : dans chaque cas, la montre continue
d'afficher quelque chose, sans jamais signaler qu'elle a perdu le fil.

- **Certificat expiré.** Celui de `cockpit.lemans.org` est valide jusqu'au
  21/02/2027 (vérifié le 14/08/2026 : `CN=*.lemans.org`, émis par RapidSSL
  TLS RSA CA G1 / DigiCert Global Root G2). Passé cette date, `makeWebRequest`
  refuse la requête et **la montre affiche une donnée qui vieillit sans
  message explicite** — elle repasse simplement en rouge au bout de
  `peremption`.
- **Jeton révoqué** depuis `/watch-admin`, ou jeton émis dans le mauvais
  environnement : un jeton créé en dev (`titan_dev`) ne vaut rien en prod
  (`titan`). Même symptôme que le certificat : la donnée affichée vieillit,
  rien n'indique pourquoi.
- **Téléphone hors de portée ou Garmin Connect Mobile fermé.** C'est le
  téléphone qui exécute la requête, pas la montre : sans lui, aucun appel ne
  part, même si le réseau cellulaire est excellent là où se trouve le
  directeur des opérations.
- **Flux Skidata arrêté alors que l'API répond parfaitement.** Le cache
  distingue deux âges, `t` (âge de la donnée) et `rx` (âge de la réponse) :
  l'app affiche toujours le pire des deux. Une API qui répond à l'heure mais
  sert une donnée figée reste donc détectée — mais seulement via l'âge
  affiché, jamais par un message dédié.
- **Aucune alerte configurée** dans `/watch-admin` : la collection ne
  portant aucune sévérité, un slug absent de la configuration ne part jamais
  à la montre. Une page d'admin vide donne une montre qui n'alerte sur rien,
  ce qui se lit exactement comme une situation calme.

## Le mode 24 h

Le mode « usage continu 24 h » désigne la **glance + le service de fond**,
pas la device app ouverte en permanence. Une app Connect IQ ouverte empêche
la montre de retomber en veille, et certains firmwares la tuent au bout d'un
moment d'inactivité. La device app est ce qu'on ouvre pour regarder ; le
service de fond, cadencé à 5 minutes (le plancher imposé par la plateforme,
pas un choix), entretient le cache et alerte entre deux consultations.

## Points à savoir

- **HTTPS avec certificat valide est obligatoire.** `makeWebRequest` refuse
  un auto-signé. Le simulateur tolère HTTP, la montre non.
- **La requête est exécutée par le téléphone** via Garmin Connect Mobile :
  l'endpoint doit être joignable depuis Internet.
- **5 minutes est le plancher** du service de fond, imposé par la
  plateforme, un seul événement temporel enregistré à la fois.
- **L'alerte ne se déclenche que sur transition montante.** Une redescente
  ou un plateau reste silencieux, sinon l'alerte devient un bruit de fond
  qu'on finit par ignorer.

## Constats sur montre réelle

**À compléter** — la validation sur la tactix 8 Solar physique (tâche 11)
n'a pas encore eu lieu : elle demande un accès USB à la montre, qui n'a pas
été disponible pendant ce projet. Trois questions restent ouvertes.

### 1. La notification application fermée arrive-t-elle au poignet ?

`Attention` n'est pas disponible dans un service de fond : la montre n'a
jamais vibré application fermée, et l'alerte était pourtant notée comme
signalée. Le fond passe désormais par `Notifications.showNotification`
(permission `Notifications`). **À vérifier sur la montre** : quitter Cockpit,
envoyer « Alerte d'essai » depuis `/watch-admin`, attendre cinq minutes. Si
rien n'arrive : réglages de notifications de la montre, puis mode Ne pas
déranger.

### 2. Consommation réelle sur 24 h

Relever le pourcentage de batterie au départ, laisser la montre en usage
normal (app fermée, glance consultée de temps en temps, service de fond
actif), relever après 24 h.

**Résultat constaté :** _(à compléter après la tâche 11)_ % sur 24 h

### 3. Rendu visuel des quatre scénarios simulés — VALIDÉ

Le layout avait été établi **par le calcul**, à partir des hauteurs de police
mesurées sur le device (section Métriques mesurées) et de
`CockpitView.largeurUtile` : le sandbox de développement bloquait les
captures d'écran du simulateur.

**Résultat constaté (14/08/2026, simulateur, fenix8solar51mm)** : les quatre
scénarios s'affichent correctement. Les trois défauts corrigés au calcul sont
confirmés absents à l'écran — le compteur d'entrées ne mord pas sur la ligne
de débit, les lignes d'alerte ne se chevauchent pas, et le pied de page n'est
pas rogné par le bord rond.

Pour reproduire sans passer par l'éditeur de réglages du simulateur (voir
piège 10), construire quatre exécutables avec le scénario en dur :

```bash
# depuis une copie temporaire du projet, remplacer dans Api.fetch
#   var mock = Application.Properties.getValue("mockData");  ->  var mock = true;
#   var scenario = Application.Properties.getValue(...);      ->  var scenario = N;
# puis compiler un .prg par scenario
```

### 4. Le jeton compilé est-il bien pris en compte ?

La question d'origine — « Connect IQ Mobile affiche-t-il les huit réglages ? »
— **est tranchée par la documentation, la réponse est non** : une app
sideloadee n'a pas de bouton de reglages. Voir la section Reglages.

Ce qui reste a verifier est donc different : que le jeton compile dans le
`.prg` par `tools/build-avec-jeton.sh` est bien lu au demarrage, et que la
montre joint la production.

Protocole : construire avec un jeton emis en prod, sideloader, ouvrir l'app.

Attendu : le compteur d'entrees et le WBGT s'affichent avec un age coherent.
Si tout reste a `--`, la requete echoue — jeton refuse, reseau, ou certificat.

**Résultat constaté :**
