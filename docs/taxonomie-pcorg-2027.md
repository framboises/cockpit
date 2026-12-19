# Taxonomie des fiches PC Organisation et PC Sécurité, 2027

Version de travail du 13/12/2026. En vigueur à l'arrêt de Vision / Prysm et de la synchro SQL, le **01/02/2027** : à partir de cette date, toutes les fiches (PC Organisation ET PC Sécurité) sont créées dans Cockpit.

Établie sur l'analyse des 31 561 fiches de `pcorg` (2024-2026). Les chiffres entre parenthèses sont le nombre de fiches historiques qui iront dans la rubrique.

## Trois règles pour l'opérateur

1. **La catégorie dit QUI agit, la sous-classification dit CE QUI SE PASSE.** Une fuite d'eau va en Technique (un technicien intervient), une bagarre en Sécurité.
2. **Rien à envoyer sur le terrain ? C'est une fiche Information.** Ouverture d'une porte, prise de poste, point de situation : on trace, on ne dispatche pas. Dès qu'il faut faire intervenir quelqu'un, c'est une fiche de la catégorie du service qui intervient. (La « main courante », c'est l'ensemble des fiches de toutes les catégories.)
3. **Le lieu ne va jamais dans la sous-classification.** « Ronde », pas « Ronde Bt » ni « Ronde PEC » : le lieu se saisit dans la localisation (carte, carroyage, zone).

Dans le doute entre deux rubriques : la plus grave (Secours > Sécurité > Flux > Technique). « Autre » est permis mais doit rester rare : s'il sert souvent pour la même chose, c'est une rubrique à créer.

Les niveaux d'urgence (EU, UA, UR, IMP) ne changent pas.

## Vue d'ensemble

| PC | Catégorie | Code | Rubriques |
|---|---|---|---|
| Organisation | Secours | `PCO.Secours` | 7 |
| Organisation | Sécurité | `PCO.Securite` | 16 |
| Organisation | Flux | `PCO.Flux` | 12 |
| Organisation | Technique | `PCO.Technique` | 14 |
| Organisation | Fourrière | `PCO.Fourriere` | formulaire dédié, inchangé |
| Organisation | Information | `PCO.Information` | 9 (absorbe PCO.MainCourante) |
| Sécurité | Secours | `PCS.Secours` (nouveau) | 4 |
| Sécurité | Sûreté | `PCS.Surete` | 8 |
| Sécurité | Technique | `PCS.Technique` (nouveau) | 5 |
| Sécurité | Information | `PCS.Information` | 4 |

PCO.MainCourante disparaît (fusionnée dans PCO.Information). Deux codes nouveaux : PCS.Secours et PCS.Technique.

---

## PC Organisation

### Secours (`PCO.Secours`)

Toute personne qui a besoin de soins, et les risques pour les personnes (feu, gaz, eau).

| Rubrique | Quand l'utiliser | Exemples réels |
|---|---|---|
| **Malaise** | Personne qui se sent mal sans chute ni blessure : malaise, perte de connaissance, douleur thoracique, chaleur, alcoolisation avec malaise, diabète | « Malaise femme Zone AMV », « Individu inconscient P10 », « Individu en insuffisance insuline » |
| **Blessure / chute** | Traumatisme : chute, plaie, entorse, brûlure, coupure | « Chute descente passerelle Portail 1 », « Blessure à l'arcade », « Personne brûlée au visage » |
| **Autre secours à personne** | Secours à personne qui ne relève d'aucune des deux, ou nature inconnue à l'appel | « Demande CMS pour une personne n'arrivant pas à se déplacer », « Tentative de suicide » |
| **Incendie / départ de feu** | Feu, fumée, départ de feu | |
| **Accident de circulation** | Accident de véhicule AVEC victime ou risque de victime (sans victime : Flux, Obstacle / accident sur voirie) | |
| **Fuite / inondation** | Fuite de gaz, d'hydrocarbures, inondation | |
| **Levée de doute** | Vérifier une alerte (odeur, fumée, alarme) avant de savoir ce qu'il en est | « Odeur de gaz à l'extérieur du bâtiment PC Org » |

Historique : « Secours à victime » (1 018 fiches, 96 % de la catégorie) est réparti en Malaise / Blessure / Autre d'après le texte, à titre indicatif.

### Sécurité (`PCO.Securite`)

Atteintes aux personnes et aux biens, comportements, réglementation. Intervention des agents de sécurité ou des forces de l'ordre.

Une seule liste, sans sous-niveau. **Une incivilité n'est pas un acte de malveillance** : la malveillance est un acte volontaire contre un bien, le site ou un dispositif (vol, dégradation, intrusion, fraude) ; l'incivilité est un comportement qui dérange ou enfreint une règle, sans viser un bien ni une personne. Pour la formation, les rubriques se lisent dans cet ordre : biens et site, personnes, comportements.

| Rubrique | Quand l'utiliser |
|---|---|
| **Vol** | Vol constaté ou signalé, tentative comprise |
| **Dégradation** | Bien abîmé volontairement (tags, clôture coupée, matériel cassé) |
| **Intrusion** | Personne dans une zone où elle n'a pas le droit d'être (piste, zone réglementée, enceinte sans billet) |
| **Fraude accréditation / billet** | Faux billet, accréditation prêtée, double usage |
| **Drone non autorisé** | |
| **Autre acte de malveillance** | Acte volontaire qui ne relève d'aucune des rubriques ci-dessus : jets d'objets, sabotage, feu volontaire, véhicule forcé |
| **Agression** | Violence physique d'une ou plusieurs personnes sur une autre |
| **Altercation / rixe** | Dispute, bagarre entre plusieurs personnes |
| **Port d'arme / objet dangereux** | |
| **Incivilité / comportement** | Comportement qui dérange sans victime ni bien touché : exhibition, fumeur en zone interdite, campeurs virulents, insultes |
| **Ivresse / stupéfiants** | Personne alcoolisée ou sous stupéfiants (si elle fait un malaise : Secours, Malaise) |
| **Nuisances sonores** | Tapage |
| **Non-respect de la réglementation** | Règlement du circuit, arrêté préfectoral ou municipal (une seule rubrique) |
| **Colis ou objet suspect** | Objet abandonné, sac suspect |
| **Enfant / personne perdue** | Enfant ou personne vulnérable recherché(e), ou retrouvé(e) |
| **Autre** | |

Sortent de Sécurité vers Flux : Gêne à la circulation, Stationnement, Renfort filtrage. L'historique suit (690 fiches déplacées en Flux, catégorie d'origine conservée), décision du 13/12/2026.

### Flux (`PCO.Flux`)

Circulation des piétons et des véhicules, portes, parkings.

| Rubrique | Quand l'utiliser |
|---|---|
| **Congestion piétons** | Foule dense, file qui s'allonge, passerelle saturée |
| **Congestion véhicules** | Bouchon, file de véhicules |
| **Évacuation de foule** | Faire sortir le public d'une zone |
| **Ouverture de porte supplémentaire** | Porte fermée à ouvrir, couloirs à ajouter |
| **Parking complet / sorties saturées** | |
| **Régulation manuelle** | Demande d'un agent pour réguler un carrefour, un passage |
| **Renfort filtrage / contrôle d'accès** | Besoin d'agents supplémentaires à une entrée (remplace « Renfort filtrage » de Sécurité) |
| **Déviation / balisage** | Mettre en place une déviation, des barrières, du balisage |
| **Passage piéton à sécuriser** | |
| **Stationnement gênant** | Véhicule mal garé, à faire déplacer (enlèvement : fiche Fourrière) |
| **Obstacle / gêne sur voirie** | Obstacle, accident sans victime, véhicule en panne, gêne à la circulation |
| **Voie de secours encombrée** | Priorité : un accès pompiers / SAMU est bouché |

### Technique (`PCO.Technique`)

Une rubrique = un métier : c'est ce qui permettra de proposer la fiche à la bonne tablette (électricien, plombier...).

| Rubrique | Quand l'utiliser |
|---|---|
| **Électricité** | Coupure, coffret, éclairage en panne |
| **Sanitaire** | Toilettes, WC chimiques, douches |
| **Fluides / eau** | Fuite d'eau, robinet, alimentation en eau |
| **Propreté / déchets** | Poubelles pleines, bennes, nettoyage (nouveau) |
| **Logistique** | Livraison et matériel : eau, chasubles, tonnelles, extincteurs, palettes |
| **Barriérage / clôture / portail** | Barrières, grillages, portails, portillons |
| **Signalétique** | Panneaux, directionnel |
| **Informatique & télécoms** | Informatique, téléphonie, radio, scanners à main |
| **Contrôle d'accès** | Équipements du contrôle d'accès : tourniquets, lecteurs, bornes |
| **Bungalow / structure** | Bungalows, tentes, structures |
| **Serrurerie** | Serrure, clé, porte bloquée |
| **Mécanique / dépannage** | Véhicule à dépanner |
| **Voirie / terrain** | Véhicule embourbé, trou, branche, gravillons, état du sol (nouveau) |
| **Autre** | |

### Fourrière (`PCO.Fourriere`)

Inchangée (formulaire dédié : immatriculation, demande, décision, enlèvement, paiement).

### Information (`PCO.Information`)

Tout ce qui se trace sans faire intervenir quelqu'un. Reprend toutes les fiches de l'ancienne catégorie PCO.MainCourante.

| Rubrique | Quand l'utiliser | Exemples réels |
|---|---|---|
| **Ouverture / fermeture** | Porte, parking, zone, PC ouvert ou fermé | « Ouverture zone nord au public », « Fermeture du Parking Ouest » |
| **Prise de poste / relève** | Mise en place, relève, fin de mission d'agents | « T19/T21 - Mise en place des agents par Proguard » |
| **Accès / autorisation** | Autorisation d'entrée ou de passage accordée ou refusée | « Passage porte nord véhicule PHA », « Autorisation entrée véhicule sécurité piste » |
| **Billetterie / accréditation** | Question sur un billet, un bracelet, une accréditation (fraude : Sécurité) | « Billet ressort en inconnu » |
| **Parking / capacité** | Point sur le remplissage | « Raineries : capacité 100 véhicules » |
| **Point de situation / consigne** | Message radio général, consigne, plan de sortie | « Message radio général de l'activation du PC Org en H24 », « Plan sortie » |
| **Objet trouvé / perdu** | | « Porte-monnaie trouvé avec pièces d'identité » |
| **Renseignement / riverain** | Demande d'information, appel d'un riverain | « Appel riverain - problème de stationnement » |
| **Autre** | | |

---

## PC Sécurité

Mêmes règles et même logique que le PC Organisation (la catégorie dit qui agit), avec des listes plus courtes : le PC Sécurité traite surtout la sûreté du site toute l'année, et peu d'incidents. Deux catégories nouvelles, Secours et Technique.

### Secours (`PCS.Secours`, nouveau)

| Rubrique | Quand l'utiliser |
|---|---|
| **Secours à personne** | Malaise, blessure, chute : toute personne qui a besoin de soins |
| **Incendie / alarme feu** | Feu, fumée, déclenchement d'alarme incendie |
| **Accueil des secours** | Guider ou ouvrir aux pompiers, SAMU, ambulance |
| **Autre** | |

### Sûreté (`PCS.Surete`)

Sûreté du site toute l'année : rondes, accès aux bâtiments, alarmes, entreprises extérieures.

| Rubrique | Quand l'utiliser | Part historique |
|---|---|---|
| **Ronde** | Toute ronde (bâtiment, extérieur, intérieur circuit) : le lieu va dans la localisation | ~52 % |
| **Accès** | Ouverture d'un bâtiment, du site, de la piste, d'un parking pour une personne ou une entreprise | ~19 % |
| **Alarme intrusion / levée de doute** | Déclenchement d'alarme ou de transmetteur, mise en / hors service, test | ~5 % |
| **Prestataire / entreprise extérieure** | Nettoyage, livraison, travaux, permis de feu | ~7 % |
| **Fermeture, clés et cadenas** | Fermeture, mise en sûreté, cadenas, clés | ~5 % |
| **Acte de malveillance** | Vol, dégradation, intrusion, envahissement constatés | |
| **Incivilité / comportement** | Comportement qui dérange, bruit, non-respect des consignes (casque, gants...) | |
| **Autre** | | |

Le champ libre « Motif d'intervention » (2 043 variantes) disparaît au profit de cette liste ; le détail va dans le texte.

### Technique (`PCS.Technique`, nouveau)

| Rubrique | Quand l'utiliser |
|---|---|
| **Électricité / éclairage** | Coupure, panne d'éclairage (l'allumage et l'extinction courants restent en Information) |
| **Eau / sanitaire** | Fuite, inondation, sanitaires |
| **Bâtiment / serrurerie** | Porte, rideau, serrure, chauffage, climatisation |
| **Informatique & télécoms** | Réseau, téléphonie, radio, vidéo |
| **Autre** | |

### Information (`PCS.Information`)

Ce qui se trace au PC Sécurité sans intervention.

| Rubrique | Quand l'utiliser | Part historique |
|---|---|---|
| **Prise / fin de service** | Prise et fin de service des agents | ~85 % |
| **Éclairage** | Allumage et extinction | ~4 % |
| **Point de situation / consigne** | | |
| **Autre** | | |

---

## Correspondance ancien → nouveau (migration de l'historique)

**Toutes les fiches sont reclassées** dans leur nouvelle catégorie et leur nouvelle rubrique, PCS compris (Secours, Sûreté, Technique, Information), par `scripts/migrate_taxonomie_2027.py` (règles : `taxonomie_2027.py`, tests : `tests/test_taxonomie_2027.py`). Simulation par défaut, avec un CSV d'une ligne par fiche pour relecture ; `--apply` refusé avant le 01/02/2027.

- Ancien libellé suffisant : table ci-dessous (méthode `libelle`).
- Libellé fourre-tout ou absent (PCS, Information, « Acte de malveillance », « Autres », « Secours à victime ») : rubrique déduite du titre, du détail et du motif ; pour « Secours à victime », de la chronologie si le titre ne dit rien (méthode `texte`). Un incident consigné en Information part dans la catégorie du service qui intervient ; côté PCS, un incident (secours, panne, malveillance) l'emporte, puis le motif choisi par l'opérateur prime sur le texte.
- Rien trouvé : « Autre » de la catégorie (méthode `defaut`).

L'origine est gardée sur chaque fiche dans `taxo_2027` (`category_origine`, `sous_classification_origine`, `methode`, `regle`, `at`) : rejouable, une fiche déjà migrée est ignorée.

Simulation du 13/12/2026 sur 31 561 fiches : 15 % par la table, 75 % par le texte, 9 % en « Autre », 1 % inchangées (Fourrière). Après migration : PCO.Flux 1 046, PCO.Secours 1 121, PCO.Securite 2 038, PCO.Technique 2 659, PCO.Information 3 108, PCO.Fourriere 220, PCS.Surete 15 603, PCS.Information 5 692, PCS.Secours 31, PCS.Technique 43.

| Ancienne catégorie / sous-classification | Nouvelle | Fiches |
|---|---|---|
| Sécurité / Intrusion, Intrusion (zone reglementee) | Sécurité / Intrusion | 483 |
| Sécurité / Altercation, Altercation-Rixe | Sécurité / Altercation / rixe | 147 |
| Sécurité / Dégradation, Degradation | Sécurité / Dégradation | 90 |
| Sécurité / Ivresse manifeste, Stupefiants | Sécurité / Ivresse / stupéfiants | 11 |
| Sécurité / 6 libellés « Non-respect ... » | Sécurité / Non-respect de la réglementation | 482 |
| Sécurité / Nuisances sonores, (tapage) | Sécurité / Nuisances sonores | 27 |
| Sécurité / Enfant perdu | Sécurité / Enfant / personne perdue | 52 |
| Sécurité / Acte de malveillance | Sécurité / Autre acte de malveillance (ancien fourre-tout, texte conservé, à reprendre à la main si besoin) | 355 |
| Sécurité / Gêne circul, Gene a la circulation | **Flux** / Obstacle / gêne sur voirie | 453 |
| Sécurité / Stationnement, Stationnement genant | **Flux** / Stationnement gênant | 175 |
| Sécurité / Renfort filtrage | **Flux** / Renfort filtrage / contrôle d'accès | 62 |
| Flux / Renfort controle acces | Flux / Renfort filtrage / contrôle d'accès | 18 |
| Flux / Balisage-Barrierage a poser, Deviation a mettre en place | Flux / Déviation / balisage | 17 |
| Flux / Obstacle sur voirie, Accident materiel leger | Flux / Obstacle / gêne sur voirie | 4 |
| Secours / Secours a victime | Secours / Malaise, Blessure / chute, Autre secours à personne (automatique) | 1 018 |
| Secours / Incendie, Départ de Feux | Secours / Incendie / départ de feu | 25 |
| Secours / Fuite de gaz..., Inondation | Secours / Fuite / inondation | 4 |
| Technique / Barrierage, Clôture, Cloture, Portail - Portillon | Technique / Barriérage / clôture / portail | 307 |
| Technique / Informatique, Téléphonie, Radio communication, Scanner a main | Technique / Informatique & télécoms | 244 |
| Technique / Fluide | Technique / Fluides / eau | 35 |
| Technique / Autres | Technique / Propreté / déchets, Voirie / terrain, Fluides / eau, Autre (automatique) | 121 |
| Technique / Mecanique | Technique / Mécanique / dépannage | 9 |
| PCO.Information (toutes) | PCO.Information / rubrique déduite du texte (automatique) | 3 264 |
| PCO.MainCourante (toutes) | **PCO.Information** / rubrique déduite du texte (automatique) | 473 |
| PCS.Information (toutes) | PCS.Information / rubrique déduite du texte (automatique) | 4 869 |
| PCS.Surete / classification « Alerte par transmetteur », « Alerte par tiers » | Sûreté / Alarme intrusion / levée de doute | 562 |
| PCS.Surete / classification « Risque intrusion » | Sûreté / Alarme intrusion / levée de doute | 82 |
| PCS.Surete / autres | Secours, Sûreté, Technique ou Information PCS, rubrique déduite du texte et du motif (automatique) | 15 856 |

Les libellés identiques à l'accent près (Électricité, Signalétique, Sanitaire, Logistique...) gardent leur rubrique.

## Ce qu'il faudra changer dans Cockpit à la bascule

À inventorier en détail avant le 01/02/2027 ; rien n'est modifié tant que la synchro tourne (elle réinjecterait les anciens libellés dans `pcorg_lists`).

- `pcorg_config.pcorg_lists` : nouvelles listes, toutes catégories (PCS compris).
- Création de fiches PCS dans Cockpit (aujourd'hui limitée à PCO) ; nouveaux codes `PCS.Secours` et `PCS.Technique` (urgence, styles, droits des groupes, alertes) ; `PCS_EQUIVALENT` (`app.py`, `pcorg.js`) à revoir.
- Disparition de `PCO.MainCourante` (fusion dans `PCO.Information`) : catégories autorisées des groupes, définitions d'alertes, styles des tablettes, libellés (`alert_engine._CATEGORY_LABELS`), onglets du RETEX et de l'assistant IA, descriptions de `pcorg_assist`, fiches de patrouille (aujourd'hui créées en MainCourante).
- Règles d'intégration : Friday (6 règles Technique → Informatique & télécoms, Contrôle d'accès, Électricité), SignManager (Signalétique, inchangé).
- Migration de l'historique : `scripts/migrate_taxonomie_2027.py --apply` (prêt, testé en simulation ; remplace aussi `pcorg_lists.sous_classifications`). Relancer la simulation juste avant : les règles portent sur les fiches de 2024-2026.
- Arrêt de la synchro (`pcorg_sync.py`, `enrich_pcorg_config`).
