# Wiki : revue du 12/12/2026 et propositions de fiches

Revue en lecture seule de `cockpit_wiki_procedures` (61 fiches : 30 publiees, 31 brouillons)
et des 1 361 fiches de main courante creees depuis la derniere revision du wiki (09/10/2026).
Decision du 12/12 : le wiki couvre aussi le PC Securite. Cree le 12/12 par `scripts/wiki_pcs_2026_12.py`
(idempotent) : theme `pcs` « PC Sécurité », fiches S01 a S05 en brouillon, P34 completee (version 3).
A faire valider par le responsable du PC Securite, puis publier dans /admin/wiki (Alfred ne lit que les publiees).
Une question « securite » a Alfred liste desormais les deux themes (Securite et surete, PC Securite).

## Constat

- Depuis le 09/10 : 1 127 fiches SAISON, 84 INTER ECURIES, 76 TTE, 48 IAME, 13 RUGBY, 13 LE MANS FC - LILLE.
- 1 080 fiches sur 1 361 (79 %) viennent du PC Securite permanent (`PCS.Surete`, `PCS.Information`).
  Le wiki est ecrit pour le PC Organisation des epreuves : aucune fiche ne couvre le quotidien du PC Securite.
- Repartition des fiches PCS : rondes 550, prises / fins de service 420, nettoyage et prestations 100,
  ouvertures / fermetures / eclairage 85, mises hors et sous alarme environ 45, acces et accompagnement
  d'entreprises environ 35, cadenas et portails de piste environ 15, jours de match au stade environ 8.
- 8 fiches de test en production (textes « jdijqio... », « cgbfv... », « test », « Test laura », « h<srh<s »,
  « cxqsdqs », « sdqsdsq... », et « la guerre » classee Evacuation de foule). Elles faussent les comptages
  (Alfred, RETEX, precedents) : a supprimer par un admin.
- Les 31 brouillons (C01 a C11, P31 a P50) n'ont pas bouge depuis le 09/10. Alfred ne lit que les fiches
  publiees : P34 (alarmes), P50 (meteo), P39 (vehicule de secours) lui sont invisibles.

## A enrichir plutot que creer

**P34 Alarme de batiment (brouillon)** : c'est la situation atypique la plus frequente. Ajouter :
- sous-cas « Verification SSI, desenfumage ou mise en veille restreinte (entreprise de maintenance) » ;
- detail : « Chaque mise hors alarme se consigne avec le batiment, le demandeur et l'heure ; la remise sous
  alarme se consigne dans la meme fiche, pas dans une nouvelle » (aujourd'hui les deux sont des fiches separees,
  ce qui empeche de voir un batiment reste hors alarme) ;
- piege : « Une alarme feu en dehors de toute prestation se leve sur place, jamais par telephone seul. »

## Fiches a creer (5)

### S01 Ronde de surete et de verification
- Theme : Securite et surete (`securite`)
- Situation : Rondes de surete des batiments (Siege, Module Sportif, PEC, CIK, LE24, Technoparc, Maison Blanche,
  Musee), rondes de verification interieure et exterieure du circuit, ronde perimetrique, ronde de verification
  incendie. C'est la fiche la plus frequente du PC Securite : elle prouve que le site a ete controle.
- Questions : Quel perimetre ou quel batiment ? A quelle heure de debut et de fin ? Constat RAS ou anomalie ?
  L'anomalie releve-t-elle d'une autre procedure ?
- Conduite :
  1. Une fiche par ronde, localisee sur le batiment ou le secteur.
  2. Ecris l'heure de debut et de fin, puis le resultat : « RAS » ou le constat precis.
  3. Une anomalie (porte ouverte, alarme, intrusion, fuite) ouvre sa propre fiche avec la procedure concernee
     (P34, P03, P13...) ; la fiche de ronde la cite.
- Sous-cas : Ronde de surete batiments | Ronde interieure circuit et Technoparc | Ronde exterieure et perimetrique |
  Ronde de verification incendie
- Acteurs : Agents du PC Securite, SSIAP pour la verification incendie.
- Consigner : Perimetre, heures, resultat. Jamais seulement « ronde » sans resultat.
- Pieges : Une fiche « Ronde surete Bt » sans batiment ni resultat ne prouve rien au RETEX. Ne melange pas la
  ronde et l'incident dans la meme fiche : l'incident doit pouvoir etre suivi et clos a part.

### S02 Entreprise exterieure sur site : acces, accompagnement, permis de feu
- Theme : Acces et information (`acces`)
- Situation : Une entreprise exterieure (nettoyage, maintenance SSI ou desenfumage, controle reglementaire,
  travaux, livraison) doit acceder a un batiment, a la piste ou a un local technique. Le PC Securite verifie
  qu'elle est attendue, ouvre, accompagne si besoin, et trace l'entree et la sortie.
- Questions : L'entreprise figure-t-elle sur le listing du jour ? Quel batiment ou quel local ? Faut-il un
  accompagnement ? Des travaux par point chaud imposent-ils un permis de feu ?
- Conduite :
  1. Verifie l'entreprise sur le listing des entreprises (porte Sud).
  2. Ouvre l'acces ; si le batiment est sous alarme, applique P34 (mise hors alarme, puis remise).
  3. Accompagne quand l'intervention touche un systeme de securite (SSI, desenfumage, incendie) ou la piste.
  4. Travaux par point chaud : permis de feu signe avant le debut, passage de controle pendant le chantier.
  5. Consigne le depart de l'entreprise et la refermeture.
- Sous-cas : Prestation de nettoyage recurrente | Maintenance ou essai de systeme de securite | Controle
  reglementaire | Travaux avec permis de feu | Acces piste pour une entreprise
- Acteurs : PC Securite, entreprise intervenante, service technique ou SERI selon le local.
- Consigner : Entreprise, local, heure d'arrivee et de depart, alarme coupee puis remise, permis de feu.
- Pieges : Une entreprise absente du listing ne rentre pas sans validation. L'essai d'un SSI peut declencher
  des alarmes ailleurs : previens le PC avant l'essai.

### S03 Cadenas et portails de piste
- Theme : Securite et surete (`securite`)
- Situation : Pose, changement ou remplacement de cadenas sur les portails de piste (Bugatti, Hunaudieres,
  Tertre Rouge, portails P), passage des cadenas « 90 » aux cadenas securises et inversement selon l'activite.
  Un portail de piste mal ferme est une intrusion possible sur une piste en roulage.
- Questions : Quel portail ? Quel type de cadenas pose, lequel retire ? Pour quelle activite (roulage, match,
  travaux) ? Qui detient les cles ?
- Conduite :
  1. Une fiche par operation, localisee sur le portail.
  2. Ecris le cadenas retire, le cadenas pose et la raison.
  3. Verifie la fermeture effective (camera ou passage) avant de clore.
  4. Si le changement est temporaire (match, travaux), prevois sa remise et passe-la a la vacation suivante.
- Sous-cas : Remplacement d'un cadenas de piste | Passage en cadenas securises | Cadenas temporaire pour un
  evenement | Barrieres et cadenas au Tertre Rouge
- Acteurs : PC Securite, PS Nord, service piste.
- Consigner : Portail, cadenas, raison, remise prevue.
- Pieges : Un cadenas temporaire oublie laisse la piste ouverte ou bloque une sortie de secours. Ne jamais
  laisser une cle de cadenas securise a une entreprise sans la tracer (voir P21).

### S04 Jour de match au stade voisin (football, rugby)
- Theme : Flux et fourriere (`flux`)
- Situation : Un match au stade (Le Mans FC, rugby) se tient alors que le circuit est en SAISON ou en epreuve.
  Le PC Securite met en place le cheminement pietons, change les cadenas des portails concernes (Hunaudieres,
  M1 bis), puis remet tout en place apres le match.
- Questions : Quel match et a quelle heure ? Quels portails et cheminements sont concernes ? Une epreuve se
  deroule-t-elle en meme temps sur le circuit ?
- Conduite :
  1. Avant le match : cheminement pietons en place, cadenas des portails passes en mode match (S03).
  2. Pendant : surveille les parkings et les acces du circuit voisins du stade.
  3. Apres : remise en place du cheminement et des cadenas, consignee dans la meme fiche.
- Sous-cas : Mise en place du cheminement pietons | Cadenas des portails pour le match | Remise en place apres
  le match | Match pendant une epreuve
- Acteurs : PC Securite, PS Nord, appui flux si une epreuve se deroule.
- Consigner : Heures de mise en place et de remise, portails concernes.
- Pieges : La remise apres match se fait tard le soir : c'est la qu'elle s'oublie. Le calendrier des matchs est
  dans les evenements voisins de Cockpit.

### S05 Prise et fin de service des agents du PC Securite
- Theme : Securite et surete (`securite`)
- Situation : Chaque poste du PC Securite (PS Nord, portes Nord et Sud, PEC, Campus 24, ADS, SSIAP) est tenu
  par un agent dont la prise et la fin de service sont tracees. Le PC doit savoir a tout moment quels postes
  sont tenus.
- Questions : Quel poste ? Debut ou fin ? Le poste suivant est-il tenu ?
- Conduite :
  1. Une ligne par prise de service : poste et heure.
  2. A la fin de service, consigne la fermeture de l'acces si le poste ferme.
  3. Un poste non tenu a l'heure prevue : relance le prestataire (voir P46).
- Sous-cas : Prise de service | Fin de service et fermeture de l'acces | Poste non tenu
- Acteurs : Agents des postes, PC Securite, prestataire de surete.
- Consigner : Poste et heure ; le nom de l'agent seulement si la consigne interne l'exige.
- Pieges : Une prise de service saisie en retard brouille la chronologie : corrige l'heure plutot que de saisir
  l'heure de saisie.

## A decider

- Le wiki doit-il couvrir le PC Securite (S01 a S05) ou rester celui du PC Organisation ? Si oui, un theme
  « PC Securite » distinct eviterait de melanger les fiches d'epreuve et celles du quotidien.
- Publier les brouillons relus (en priorite P34, P50, P39), pour qu'Alfred et les operateurs les voient.
