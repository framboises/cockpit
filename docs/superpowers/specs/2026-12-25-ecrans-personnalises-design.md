# Écrans personnalisés

Date : 25/12/2026. Statut : approuvé le 25/12/2026, avec ajout du radar.
[D] = décidé par l'utilisateur. [P] = proposition de conception, corrigeable.

## 1. Intention

Chaque utilisateur de Cockpit compose jusqu'à 3 écrans avec les données de son choix [D], et les affiche sur une télé, un écran d'ordinateur ou un petit afficheur (éventuellement tactile) posé devant son écran, à la façon des instruments d'un cockpit d'avion [D].

But supposé [P] : suivre ce qui concerne son métier d'un coup d'oeil, sans jongler entre les 8 écrans TV.

Réussi si : un utilisateur crée un écran sans aide, le lit en une demi-seconde sur un petit afficheur, et n'y voit jamais une donnée connue comme périmée présentée comme actuelle.

## 2. Périmètre

Inclus : création, édition, affichage plein écran, catalogue de 12 blocs, dont une carte radar de pluie sur une zone choisie par l'utilisateur [D], trois types d'écran.

**Interdit [D] : toucher aux TV gérées par le portail sur Raspberry Pi.** Ne changent pas : `PAGES_AFFICHEUR`, comptes borne, `tv_choix`, en-têtes du mode cadre, `static/css/mur_echelle.css`, gabarits et routes des 8 écrans TV existants. Les comptes borne reçoivent un 403 sur les écrans personnalisés.

Exclus de cette version [P] : partage d'un écran entre utilisateurs, modèles par groupe, autres cartes que le radar, choix d'un autre événement que l'événement en cours, action depuis un écran (prise d'alerte, clôture de fiche), choix de seuils par l'utilisateur.

## 3. Approches

1. Une grille unique qui s'adapte à la taille : rapide, mais trop vide sur une télé et trop chargée sur un petit écran.
2. **Retenue : un catalogue de données commun, avec un rendu par type.** Le type se choisit à la création [D]. Plus de dessin, mais données, droits et seuils en un seul endroit.
3. Outils séparés par type : double maintenance et risque de chiffres différents.

Pour les données, une route dédiée regroupe les sources côté serveur au lieu d'appeler les API des murs : leurs droits et leurs contrats restent ainsi inchangés, et un petit appareil fait moins de requêtes.

## 4. Parcours

**Mes écrans** (`/mes-ecrans`, menu principal, tout utilisateur connecté) : 3 emplacements, occupés ou vides. Page hors de `PAGE_REGISTRY` : l'y ajouter la masquerait aux groupes dont les pages sont déjà restreintes.

**Créer** : nom (40 caractères max.), puis type [D] :

| Type | Lecture | Grille [P] | Rendu |
|---|---|---|---|
| Télé | à distance | 12 x 6 | blocs détaillés, gros caractères, sombre, aucune interaction |
| Écran d'ordinateur | de près, souris | 12 x 8 | blocs détaillés plus denses, clic = détail |
| Petit afficheur | posé devant soi, tactile | au choix 1x1, 2x1, 2x2, 3x2, 4x2 | instruments : cadran, jauge, valeur, voyant |

Les 3 types se mélangent librement. Le type est fixe après la création ; pour en changer, supprimer et recréer.

**Éditer** : catalogue des blocs autorisés, ajout, déplacement, redimensionnement (Télé et Ordinateur), aperçu avec les vraies données au format du type, enregistrement explicite. Sur Petit afficheur, un instrument occupe une case et se déplace par échange. L'édition se fait au poste. Supprimer un écran demande une confirmation dans la page.

**Afficher** (`/mes-ecrans/<id>`) : adresse propre à chaque écran, à ouvrir dans un navigateur connecté au compte de l'utilisateur, sur un écran branché au PC ou un appareil autonome. Bouton plein écran, écran maintenu allumé si le navigateur le permet. Sur Petit afficheur : toucher = détail plein écran, retour par un second toucher ou après 20 s ; glisser = écran suivant de type Petit afficheur.

## 5. Catalogue

Télé et Ordinateur ont un bloc détaillé, Petit afficheur un instrument.

| Bloc | Instrument | Source | Droit exigé | Rythme |
|---|---|---|---|---|
| Météo actuelle | température, picto | `meteo_etat.etat_mur` | bloc `widget-right-1` | 60 s |
| Pluie et vent | cadran de rafale, prochaine pluie | idem | idem | 60 s |
| Radar de pluie | carte animée de la zone choisie | `meteo_grilles` (images déjà collectées) | bloc `widget-right-1` | 60 s |
| Portes | voyants, nombre d'alertes | `portes_etat.etat(vue="tv")` | page `portes` | 60 s |
| Présents sur site | cadran | `presents_etat` | bloc `widget-counters` | 30 s |
| Parkings et campings | jauge du plus rempli, avec son nom et son type | `terrains_fill.remplissage` | page `parkings` | 30 s |
| Temps d'accès | retard du pire axe | `trafic_etat.agreger_terrains` | bloc `widget-parkings` | 30 s |
| Alertes trafic | verdict, accidents en zone | `trafic_etat` | bloc `widget-traffic` | 30 s |
| Fiches en cours | nombre | `pcorg`, même filtre que `/api/pcorg/live` | bloc `widget-comms` + catégories autorisées | 15 s |
| Intrusions | en cours / à traiter | `detection.etat_mur` | manager + page `intrusions_mur` | 10 s |
| Prochains événements | prochain, compte à rebours | `timetable` | bloc `timeline-main` | 60 s |
| Balises GPS | en ligne / engagées | même calcul que `/api/balises/suivi` | page `suivi_gps` + groupes visibles | 10 s |

`remplissage` ne rend aucune vente : ne pas utiliser `calculer`. Son ordre suit pourtant les ventes : retrier par occupation. Lui passer l'année en chaîne, comme à `timetable`. La météo reprend le droit du bloc de l'accueil, déjà ouvert aux simples utilisateurs, et non le rôle manager du mur.

Chaque source ne rend que les champs de son bloc : retirer `presents` de l'état des portes (soumis à `widget-counters`) et le texte des fiches de l'état des balises (soumis aux catégories).

**Radar de pluie [D].** L'utilisateur choisit sa zone dans l'éditeur, en cadrant une carte ou par un raccourci (enceinte, 10, 20 ou 40 km autour du circuit). La zone est propre à l'écran. L'animation enchaîne l'heure passée observée, puis la prévision immédiate ; l'heure de l'image et « observé » ou « prévu » restent toujours affichés, avec un arrêt marqué sur la dernière observation.

Limites des données : une image toutes les 5 minutes (jamais du direct à la seconde), points d'environ 500 m, et couverture limitée à l'emprise collectée, 40 km autour du circuit par défaut. L'éditeur borne la zone à cette emprise. L'élargir demanderait de changer la collecte, hors de cette version. Au-delà de 20 min (`RADAR_FRAICHEUR_MAX_MIN`), la dernière observation est signalée périmée.

## 6. Règles d'affichage

- **Couleurs** : seuils et niveaux déjà calculés par Cockpit, jamais de seuil recopié ou inventé dans l'interface. Pas de seuil existant : teinte neutre. Exception : les seuils des parkings (80 % et 95 % d'occupation) n'existent que dans `terrains.html`, qu'on ne modifie pas ; ils sont repris une seule fois, côté serveur. Un état n'est jamais porté par la couleur seule.
- **Échelle d'un cadran** : maximum connu (capacité, limite du compteur) ; à défaut, valeur seule sans cadran. Exception : la rafale a un cadran de 0 à 100 km/h, butée au-delà, avec les zones 40 / 60 / 80 km/h de `titan_shared.meteo.seuils`.
- **Péremption** : chaque source rend l'heure de sa mesure quand elle existe. Au-delà de sa limite (celle de Cockpit si elle existe, sinon 3 fois le rythme de sa collecte), la valeur est barrée avec son âge. Trafic : la plus ancienne des deux fraîcheurs, routes et alertes.
- **Fraîcheur inconnue** : météo, intrusions, fiches et timeline n'ont pas d'heure de collecte. La météo est libellée « prévision de 14 h » ; les autres indiquent l'heure de lecture (« lu à 14:32 »), jamais « à jour ». Aucun témoin de collecte n'est ajouté dans cette version.
- **Panne** : le bloc concerné affiche « données indisponibles » et l'heure du dernier succès ; les autres continuent. Zéro et indisponible sont toujours distincts.
- **Session expirée ou serveur injoignable** : message en grand sur tout l'écran, avec un bouton de reconnexion si la session a expiré.
- **Droit retiré** : le bloc garde sa place et affiche « non autorisé », sans aucune donnée.

## 7. Technique

**Événement** : `EC.current_event(db)` à chaque lecture. Sans données pour lui (hors contrôle d'accès live par exemple), le bloc le dit. Portes, Présents et Parkings ne montrent des chiffres que si le contrôle d'accès live suit cet événement (`presents_etat.edition_en_direct`) ; sinon « pas de contrôle d'accès en cours », jamais les chiffres d'une autre édition. Hors épreuve, ils sont donc vides, même si l'accueil affiche encore des compteurs. Ils restent au catalogue avec cette mention.

**Stockage** : collection `ecrans_perso`, un document par `user_id`, champ `version` et liste `ecrans` (3 max., contrôlé par le serveur) : `id` aléatoire, `nom`, `type`, `grille`, `blocs: [{bloc, x, y, w, h, options}]` (`options.zone` pour le radar seulement). Un bloc au plus une fois par écran. Écriture conditionnée à `version` : conflit = 409 et rechargement proposé.

**Routes** (rôle user, borne refusée, toujours limitées au propriétaire, admin compris ; écran d'autrui = 404) :

- `GET /api/ecrans` : écrans et catalogue autorisé.
- `POST /api/ecrans`, `PUT` et `DELETE /api/ecrans/<id>` : CSRF actif ; type, blocs, bornes de grille, chevauchements et droits validés.
- `GET /api/ecrans/donnees?sources=a,b` : le client ne demande que les sources dues. Réponse par source : `ok`, `releve_a`, `perime`, `donnees` ou `erreur`. Une source en erreur ne fait pas échouer les autres.

**Droits** : vérifiés à chaque lecture, avant le cache. Cache court en mémoire pour les données communes ; fiches et balises, propres à l'utilisateur, ont une clé qui inclut leur filtre.

**Fichiers** : `ecrans_perso.py` (blueprint, registre des sources), `templates/mes_ecrans.html`, `templates/ecran_perso.html`, JS et CSS dédiés, `docs/claude/ecrans-personnalises.md`, lien dans `_sidebar.html`. Le type Télé charge `mur_echelle.css` sans le modifier ; Petit afficheur dimensionne ses instruments selon leur case, lisible à partir de 480 x 320.

**Session** [D] : reconnexion à chaque prise de poste. Le jeton du portail dure 8 ou 12 h et n'est pas renouvelé par les appels à Cockpit.

## 8. Vérification

- Tests serveur : limite de 3, isolement entre utilisateurs, borne refusée, droit absent puis retiré, conflit de version, source en panne isolée, cache sans fuite entre utilisateurs.
- `tests/test_afficheur_tv.py` passe sans modification.
- Contrôle visuel : 3840 x 2160, 1920 x 1080, 1024 x 600 et 480 x 320, au toucher et à la souris.

## 9. Laissé au constructeur

Mécanique de glisser-déposer, dessin précis des cadrans, contenu exact des blocs détaillés à partir des sources citées, durées de cache.
