# Dossier videoprotection (prefecture)

Module de preparation du dossier de demande / modification d'autorisation de
videoprotection depose a la prefecture (Cerfa 13806*04 compris). Page
`/videoprotection` (entree dans le menu Outils de `/cameras`), code dans
`videoprotection/`. Cahier des charges et sources hors depot (donnees
personnelles et de securite) : seul `videoprotection/cerfa_13806.py` en vient.

## Regles non negociables

- **Aucune camera n'est contactee** : ni capture, ni preset, ni PTZ, ni
  ecriture sur un equipement ou le VMS. Le module LIT `cockpit_cameras`
  (sans IP ni identifiants renvoyes au navigateur) et la couche GPS
  `cameras`. Lecture des masques de vie privee (lot ulterieur) : seulement
  `_privacy_run(set_to=None)`, jamais une bascule.
- **Cameras de piste** : jamais interrogees ; leurs fiches en base sont lues
  pour les compter et proposer un motif d'exclusion a valider. Une camera de
  piste qui surveille aussi le public peut etre INCLUSE (onglet Piste) : elle
  entre alors dans le tri, toujours sans aucun contact.
- **Ecritures** : collections `vp_*` seulement. Apres un premier depot, les
  collections `vp_*` ne sont JAMAIS supprimees (retour arriere = revert du
  code, les donnees restent).
- **Rien d'invente** : une donnee absente reste vide et bloquante. Les
  valeurs deduites sont des PROPOSITIONS (`etat: "propose"`, origine dans
  `src`) qui ne comptent qu'une fois validees par une personne ; une
  proposition ne remplace jamais une valeur validee (`modele.fusionner`).
- **Pas d'IP, de modele, d'operateur 4G, de nom de preset ni de courriel**
  dans les pieces prefecture (lots 3-4).
- **Geoplateforme** (fonds, BD TOPO, lots ulterieurs) : interrogation par
  grand secteur ; jamais la position ni le cone d'une camera dans une
  requete.
- Pas de tache de fond dans Cockpit : echeancier et alertes calcules a
  l'affichage (lot 5).

## Modele

- Unite : une **vue** = un canal de `cockpit_cameras` (un dome 1 PTZ + 4
  fixes = 5 vues, 1 appareil). Les deux totaux sont toujours affiches ;
  l'unite retenue pour la prefecture est `vp_campagnes.unite_compte`
  (`vue` par defaut). Appareil sans canal en base : une vue "canal non
  declare" (a completer dans `/cameras`) ; appareil ajoute hors export
  SeeTec : signale, aucune proposition "en service".
- `vp_cameras` : `_id` = UUID permanent ; `cle` = `<camera_id>:<canal>` (lien
  vers Cockpit) ; `champs` = `en_service`, `regime` (ouvert au public, voie
  publique, non ouvert au public), `entite` (ACO, musee, Technoparc,
  autre), `permanence` ; `alias.noms` (noms successifs), `alias.ids_2025`
  (rapprochements confirmes) ; `piste` + `exclusion {motif, etat, inclure}` ;
  `absente_cockpit` (vue disparue : jamais supprimee). Cree / mis a jour par
  `store.synchroniser` (a chaque affichage, propositions seulement).
- `vp_snapshots` : references FIGEES, insertion seule, `sha256` du JSON
  canonique (`modele.empreinte`) verifie a chaque affichage. Une nouvelle
  reference remplace l'ancienne (`vp_autorisations.reference` +
  `references_passees`) sans la modifier. Celle de l'inventaire 2025 est
  "provisoire, non confirmee par la prefecture" (205 lignes pour 203
  autorisees). Statut par defaut d'une nouvelle reference : provisoire.
- `vp_rapprochement` : `_id` `2025:<id>` (ligne de l'inventaire 2025) ou
  `vue:<cle>` (PTZ sans correspondance du fichier) ; `vue_cle`, `statut`,
  `ecart_m`, `source` (fichier PTZ / automatique), `decision`
  (confirme / rejete / null). PTZ : propositions du fichier de
  rapprochement (fait par une personne) ; autres lignes :
  `modele.rapprocher` (nom + distance, un pour un, > 400 m jamais ; une
  ligne 2025 qui nomme l'APPAREIL est marquee "vue a preciser").
- `vp_autorisations`, `vp_campagnes` (donnees du Cerfa, `etats` par champ :
  a_confirmer / a_fournir / calcule / confirme, `provenance`),
  `vp_personnes`, `vp_evenements`, `vp_roles`, `vp_audit` (chaque ecriture).
- Roles : admins de Cockpit = tous ; sinon `vp_roles {email, roles}`
  (lecture, saisie, dpo, signataire), refus par defaut. Ecriture = `saisie`.

## Scripts

- `scripts/vp_copie_test.py` : base de test `titan_vp_*` (jamais `titan` /
  `titan_dev`, jamais une base existante sauf `--rafraichir` qui ne remplace
  que les copies) : `cockpit_cameras` sans identifiants + couche GPS.
- `scripts/vp_import.py <dossier des sources> [--apply]` : premier
  remplissage (donnees_initiales.json "a confirmer", reference 2025,
  rapprochement). Rejouable sans ecrasement. Base : `titan` en prod, sinon
  `COCKPIT_VP_DB` (titan_vp_*), sinon titan_dev. Avant un import en prod :
  mongodump des collections concernees et restauration verifiee.
- `scripts/vp_dev.py` : instance de recette 127.0.0.1:5019 sur
  `titan_vp_test`, sans aucune tache de fond (app importe sans `__main__`),
  toute connexion sortante hors machine refusee dans le processus.

## Cerfa

`videoprotection/cerfa_13806.py` (fourni, non reecrit ; seul changement : le
guillemet typographique remplace par `\u2019`). Gabarit officiel vierge
`videoprotection/cerfa_13806-04_officiel.pdf` (formulaires.service-public,
version 13806*04 verifiee). Recalage teste le 19/12/2026 : ecart <= 1 pt
sur les 3 pages. 8 personnes habilitees pour 4 lignes : liste nominative en
annexe. Signature et cachet jamais remplis.

## Pieges

- 337 appareils en base dont 10 de piste ; 327 hors piste (319 de l'export
  SeeTec + 8 ajoutes a la main, dont "Test Bosch").
- La position est PAR APPAREIL : les vues d'un multi-capteurs partagent le
  meme point (normal, pas une anomalie).
- `source.seetec` (ligne d'export brute) n'est jamais lue : seule son
  existence est testee.
