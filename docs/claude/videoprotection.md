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
- Champs d'une vue (`modele.CHAMPS`) : `perimetre`, `en_service`, `regime`,
  `voie_publique_champ` (oui / non / masquee / a verifier, DISTINCT du
  regime), `entite`, `permanence`, `enregistrement`. Chaque proposition
  porte `src` (texte), `origine` (inventaire_2025 / nom / site / cockpit /
  saisie) et `faible` ; une proposition sans indice actuel est retiree, une
  valeur validee n'est jamais touchee (`modele.fusionner`).
- Perimetre : `circuit` (campagne ACO, seuls totaux du dossier), `musee`
  (demande separee a la prefecture du 14/05/2024 : campagne musee a part),
  `technoparc_attente` (en attente, responsable a determiner : hors
  totaux), `hors_dossier` (site Stock, noms "Test ..." : a confirmer).
- Inventaire 2025 reporte par le rapprochement (`modele.faits_inventaire`,
  colonne Commentaire de la feuille "Inventaire 2025 (205)") : "Masque pour
  la voie publique" -> voie publique dans le champ "masquee", a verifier,
  regime INCHANGE ; "Uniquement posee pour les epreuves" -> regime voie
  publique, temporaire, sans enregistrement. Ligne rattachee a un appareil
  multi-vues : TOUTES ses vues "a verifier" (et pas de regime). Un
  rapprochement rejete ne reporte rien. L'inventaire prime sur le nom.
- Regime "ouvert au public" deduit du site : `faible` ("a confirmer"),
  validable en lot (plus d'une vue) SEULEMENT avec le filtre site et toutes
  les vues dans ce site (`/vues/lot` ignore et compte les autres). Un nom
  evoquant un bureau, un local technique, un stock, un vestiaire... (`modele
  .NON_PUBLIC_RE`) est signale et ne recoit pas ce regime.
- Angles a dessiner (`ordre_angles`) : perimetre circuit seul ; voie
  publique dans le champ d'abord (masquee / a verifier comprises), puis
  les nouvelles (sans rapprochement 2025), puis le reste.
- Comptes (`/api/videoprotection/comptes`) : passage des vues actives du
  dossier des cameras (469) au tri (479), ligne a ligne
  (`explication_comptes`) ; lignes 2025 sans correspondance avec decision
  `sort_2025` (retiree / renommee / deplacee / jamais posee) ; lignes 2025
  sur la meme vue ou le meme appareil (`doublons_2025`).
- Installateur : `certifie` a confirmer (Cerfa 2025 : "oui" sans numero),
  numero a fournir.
- Nom evoquant la voie publique (`VOIE_RE`) : SEULEMENT "voie publique dans
  le champ : a verifier", jamais de regime (ni voie publique par le nom, ni
  ouvert au public par le site) : le regime reste "a confirmer". Seules les
  4G "posees pour les epreuves" de l'inventaire 2025 gardent la proposition
  de regime voie publique (decision du 19/12/2026).
- Champs de vue ajoutes au lot 2 : `emplacement` (interieure / exterieure,
  sert a la rubrique 4-1) et `masques` (a refaire / a verifier / conforme /
  sans objet). Origine `decision` = proposition venue de `vp_decisions`.
- `vp_decisions` (propositions a valider, `etat` propose / valide / rejete,
  jamais rien supprime dans Cockpit) :
  - `exclusion {camera_id, motif}` -> perimetre "hors dossier" propose ;
    validee, elle valide le perimetre hors dossier des vues de l'appareil ;
  - `remplacement {camera_id, lignes[], travaux termine|prevu, date, devis}`
    (plusieurs lignes 2025 vers un appareil) -> statut "remplacee" et
    masques "a refaire, capture masquee exigee" si termine ; "prevu" reste
    compte en inchange et signale a part ;
  - `remplacement_libre {devis}` : ligne du devis non rapprochee ;
  - `sort_2025 {ligne, sort, ref}` (remplacee, doublon, a_reposer,
    a_retrouver, a_confirmer_terrain...) : validee, elle ecrit `sort_2025`.
  `store.rapprochements_decores` les applique EN MEMOIRE (copie) :
  `vp_rapprochement` n'est jamais reecrit par une proposition.
- Evolutions (`modele.evolutions`, onglet Synthese) : perimetre circuit,
  par statut inchangee / remplacee / ajoutee / retiree / a reposer / a
  decider (+ hors campagne), en lignes 2025, appareils et vues, a cote de
  l'autorise (l'arrete fixe des nombres, pas de detail par statut).
- Unite de compte : `vp_campagnes.unite_compte` = `appareil` depuis le
  19/12/2026 (les deux totaux restent affiches).
- Nombres du Cerfa (`modele.nombres_cerfa`) : valeurs VALIDEES seulement
  (perimetre circuit, en service, regime voie publique sinon emplacement).
  Par appareil : voie publique si une vue l'est, sinon exterieure, sinon
  interieure. Une valeur manquante = nombres vides et manques comptes.
- Campagne (`rubriques.py`, onglet Campagne) : 17 rubriques, liste blanche
  des chemins (`rubriques.CHAMPS`), sauvegarde champ par champ (vide = a
  fournir, saisie = confirme), "Tout est exact" par rubrique, provenance
  affichee jamais reprise dans les documents. Personnes : une ligne par
  personne (ligne collective refusee, `verifier_personne`) ; epreuves
  (`verifier_epreuve`, annee courante minimum) ; pieces jointes PDF / PNG /
  JPEG <= 20 Mo, contenu verifie, sha256, dans
  `uploads/videoprotection/<campagne>/` (gitignore), consultation journalisee.
- Controles (`dossier.controles`, onglet Controles et Cerfa) : bloquants et
  avertissements avec lien "corriger" (filtre du tri ou champ de campagne).
- Cerfa (decision du 19/12/2026, remplace "jamais bloquant" du lot 1 bis) :
  `/cerfa?version=projet` toujours possible, filigrane PROJET sur chaque
  page ; `version=depot` en 409 tant que certification de l'installateur,
  courriel du declarant et nombres de cameras ne sont pas renseignes
  (`dossier.gardes_depot`) ou qu'une erreur du remplisseur subsiste.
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
- Acces : liste NOMINATIVE `vp_roles {email, roles}` (lecture, saisie, dpo,
  signataire), refus par defaut, admins de Cockpit COMPRIS (decision du
  20/12/2026 : le dossier montre l'emplacement des cameras et les zones
  couvertes). Liste geree par `scripts/vp_roles.py --fichier <json> --apply`
  (jamais depuis la page), chaque changement trace. Ecriture = `saisie`.
  Traces dans `vp_audit` : `consultation` (ouverture de la page et tout
  fichier servi : plans, Cerfa, pieces, dossier) et `acces_refuse`.
  Les appels JSON ne sont pas traces un par un. `uploads/videoprotection/`
  n'est servi par aucune route generique.
- Generation du dossier : processus detache en priorite basse (environ 11 s
  pour 83 pages en recette), jamais dans un fil de Waitress.
- Sigles : `modele.SIGLES` (sens CONFIRME seulement, jamais devine : PEC,
  PTZ, VL, LAPI, MB, routes RD / D) ; nom complet suivi du sigle a la
  premiere mention de chaque document (`production._h` par document,
  `plans.rendre` titres et tableaux). `SIGLES_A_PRECISER` (CIK, EPNT, CMP,
  CMS, DSE, DAB, BPO, LMEM, GPX) : laisses tels quels, jamais developpes.
- Codes techniques JAMAIS dans une piece (decision du 20/12/2026) : `[F]`,
  `[F180]`, `FX-`, `TH-`, `QNV-`, marques. `modele.public` les retire dans
  `_h` et dans les plans ; `production.INTERDITS` ("code technique") arrete
  la generation si un code passe quand meme (Cerfa compris). Chaque camera
  garde son repere (numero, sinon `X<n>`) et son nom de lieu. Correspondance
  repere / nom Cockpit : `scripts/vp_correspondance.py` (CSV hors depot,
  jamais joint ni servi ; a refaire a chaque version, `X<n>` depend de la
  source).
- Annexe des faits : VRAIS NOMBRES (`faits.croiser`, decision du
  20/12/2026 : totaux agreges, personne n'est identifiable), ni seuil ni
  regroupement ; `faits.regrouper` (seuil 3) reste pour un usage futur.
- Exploitant a confirmer : decision `exploitant` (`vp_decisions.py`, cle
  `exploitants`) -> entite proposee `a_confirmer`, controle bloquant tant
  qu'une personne n'a pas valide l'entite de la vue (cameras du batiment du
  PEC, `decisions_2026-12-20c.json`). Hors liste des decisions a valider.
- Texte des risques : `{N_AJOUTEES}` remplace au rendu par le nombre de
  cameras ajoutees depuis l'arrete (`production.variables`), fige au verrou.
- Rejeu : `vp_decisions.py` accepte `"etat"` par champ de campagne
  (a_confirmer par defaut, confirme, a_fournir). Fichiers hors depot dans
  `uploads/videoprotection/imports/` : decisions_*, textes_*, saisies_*,
  faits_2024_2026.csv, roles_*.

## Lot 3 : versions, plans, affiche, faits constates

- Evolutions depuis 2025 (`modele.evolutions`) : chaque ligne 2025 recoit
  UN statut et un seul (total = nombre de lignes, doublons d'ID compris :
  `numeroter_lignes` donne 70002, 70003, 70004 aux 3 lignes CMP qui
  repetent l'ID 700, affichees "700 (2/4)"). Inchangee seulement si une
  ligne pour une camera, meme type (FIXE / DOME / DOME 4G), position a 20 m
  pres, meme regime ; sinon modifiee avec ses motifs (deplacee,
  position_inconnue, type, fusion, regime). Les constats du fichier de
  rapprochement ("position differente", "declaree en fixe, PTZ") priment.
- Exclusions "a confirmer une par une" (`unitaire`) : jamais en lot ; un
  appareil ACTIF en base (canaux actifs) ne se valide qu'avec un motif saisi
  (8 car.), sinon 400 `motif_requis`.
- Versions (`vp_versions`, insertion seule, SHA-256) : `store.contenu_version`
  photographie toute la campagne. Verrouiller (signataire) cree une version
  "deposee" ; dossier incomplet = motif obligatoire. Campagne verrouillee :
  tout POST du module refuse en 423 (`routes_versions._refus_si_verrouillee`)
  sauf deverrouiller (motif) et campagne suivante. Campagne suivante :
  l'ancienne est archivee (jamais supprimee), donnees et personnes reprises
  "a confirmer", epreuves sans dates, la version deposee devient la
  reference `depose_non_confirme`.
- Plans (`plans.py`, PDF A3 reportlab) : masse (points numerotes par
  categorie, creux = non validee, enveloppes des secteurs), detail par
  secteur (carte + tableau), zones couvertes (angles fixes fusionnes par
  categorie avec shapely, PTZ en cercle de portee). PROJET tant que la
  campagne n'est pas verrouillee. Secteurs `vp_secteurs` : proposition
  k-moyennes deterministe (points a plus de 12 km de la mediane ecartes),
  a renommer et valider ; un secteur valide n'est jamais recalcule.
  Fond : tuiles Plan IGN en CACHE LOCAL `uploads/videoprotection/fonds`
  (gitignore), remplies par `scripts/vp_fonds.py --telecharger` sur un seul
  grand rectangle autour du circuit ; le serveur ne fait aucun appel reseau.
- Affiche et droit d'acces (`textes.py`) : modeles en code, remplis depuis
  la campagne ; donnee absente = "[a completer : ...]" en rouge, jamais
  inventee. Relecture `vp_textes` liee a l'empreinte du modele : changer le
  texte annule la relecture. Fondements verifies sur Legifrance le
  20/12/2026 : CSI R. 253-6 (information par affiche avec pictogramme,
  droits, refus, pas d'opposition), L. 252-5 (un mois au plus), L. 253-5
  (commission departementale). ATTENTION : depuis 2023, L. 251-3 et L. 253-5
  ne portent plus l'information du public ni le droit d'acces.
- Faits constates (`faits.py`) : FACULTATIFS (avertissement si absents,
  jamais bloquant). Import CSV / XLSX de 4 colonnes exactement (mois,
  secteur, type de fait, nombre) ; toute autre colonne refuse le fichier,
  libelle long / courriel / numero refuse la ligne. Import "a valider" par
  une personne. pcorg n'est jamais lu. Le texte des risques du rapport de
  presentation (`rapport_presentation.risques`) est, lui, BLOQUANT, et le
  reste tant qu'il contient "[A COMPLETER]".

## Lot 4 : dossier complet (`production.py`)

- SOURCE UNIQUE : `production.source(d, camp)`. Campagne verrouillee : la
  version deposee (SHA-256 verifie), JAMAIS l'etat courant du tri ; sinon
  `store.contenu_version` de l'etat courant, par le meme chemin. Le contenu
  d'une version est au format 2 (`store.FORMAT_VERSION`) : positions et
  angles, secteurs, relectures, faits valides, statut de chaque camera et
  lignes de l'arrete sans suite. Une version de format 1 est refusee (409) :
  deverrouiller avec un motif puis verrouiller de nouveau.
- Plans, Cerfa (campagne verrouillee), affiche, droit d'acces passent par
  `production.document`. Conservation (`vp_productions` + fichier sous
  `uploads/videoprotection/productions/<campagne>/`, SHA-256 verifie a la
  relecture) : le dossier complet toujours, tout document d'une campagne
  verrouillee (servi ensuite tel quel, memes octets). Un PDF PROJET unitaire
  n'est pas conserve. Cerfa d'une campagne verrouillee incomplete : produit
  avec la mention INCOMPLET, jamais vide.
- Dossier complet (`production.assembler`, 12 etapes) : bordereau R. 252-3
  (1 a 12, AIPD "facultative, non jointe" : toutes les pieces produites ;
  4 et 12 "sans objet" tant que la finalite abords immediats n'est pas
  cochee ; statut present / incomplet / manquant / sans objet), Cerfa,
  rapport de presentation (sections 1 a 12) et changements depuis l'arrete,
  plans, fiches (cameras ajoutees / modifiees / remplacees et toute camera
  voyant la voie publique), affiche, droit d'acces, attestations de
  l'installateur (`vp_documents`), annexes (faits agreges, epreuves).
  PROJET (filigrane + pied de page) tant que la campagne n'est pas
  verrouillee.
- Tache de fond : PAS de fil dans Cockpit. `POST /api/videoprotection/dossier`
  cree un `vp_jobs` et lance `scripts/vp_dossier.py --job <id>` en processus
  detache (meme Python, meme environnement : meme base) ; avancement dans
  `vp_jobs` (i / n, etape), lu par la page toutes les 2 s. Une generation a
  la fois par campagne (15 min). Journal : `productions/vp_dossier.log`.
  Le script refuse toute connexion hors machine. A la main :
  `scripts/vp_dossier.py --campagne`.
- CONFIDENTIALITE (`production.INTERDITS`, verifie sur le texte de chaque
  PDF produit par le module ; un motif trouve ARRETE la generation, rien
  n'est produit) : adresse IP ou MAC, UUID, identifiant Mongo, flux video,
  numero de fiche, immatriculation, patrouille / ronde / itineraire /
  effectif, "hors couverture" / "sans camera" / "non couvert". Le Cerfa
  officiel (texte du formulaire) n'est controle que sur les motifs
  techniques. Les noms d'appareils sont epures des IP des la source
  (`production.cameras`). Attention aux intitules : "Lignes de l'arrete sans
  camera correspondante" a ete refuse par le controle, d'ou "sans
  equivalent dans le systeme actuel".
- Annexe des faits : deux tableaux sur toute la periode, `faits.croiser`
  (type x annee, type x secteur). Dans chaque colonne, types sous 3 regroupes
  en "Autres types", reste encore sous 3 affiche "< 3", case vide "-".
  `faits.regrouper` (mensuel) n'est plus utilise par le PDF.
- Limites de secteurs : `plans.limites_secteurs` (Voronoi des centres dans
  l'enveloppe des cameras + 300 m), dessinees sur le plan des secteurs ;
  `plans.secteur_du_point` rattache un fait a un secteur par ces limites,
  jamais par la camera la plus proche (biais vers les secteurs equipes).
- Bordereau : 4° et 12° "sans objet" motives (commercants ; autorites
  publiques), confirme le 20/12/2026.
- Liste a traiter (`GET /api/videoprotection/a-traiter`) : vues sans angle
  (non classees d'abord, libellees "voie publique : inconnu", puis voie
  publique ; lien `/cameras?q=<nom>`), cameras sans position ou
  eloignees, ecart entre les vues du perimetre circuit et celles des plans
  (vues hors service). Plan des zones incomplet = PROJET.
- Secteurs : `plans.MAX_PAR_SECTEUR = 25`, un groupe plus grand est
  redecoupe (k-moyennes, puis coupe nord-sud si points confondus).
- Statut "remplacee" : seulement si une ligne de l'arrete est rattachee a la
  camera ; un remplacement "termine" sans ligne = "ajoutee".
- Texte des risques : analyse de la main courante faite HORS module (lecture
  seule en production, exception du 20/12/2026 limitee a ce besoin) ; seuls
  des totaux agreges entrent dans la campagne, jamais une fiche.

## Scripts

- `scripts/vp_copie_test.py` : base de test `titan_vp_*` (jamais `titan` /
  `titan_dev`, jamais une base existante sauf `--rafraichir` qui ne remplace
  que les copies) : `cockpit_cameras` sans identifiants + couche GPS.
- `scripts/vp_import.py <dossier des sources> [--apply]` : premier
  remplissage (donnees_initiales.json "a confirmer", reference 2025,
  rapprochement). Rejouable sans ecrasement. Base : `titan` en prod, sinon
  `COCKPIT_VP_DB` (titan_vp_*), sinon titan_dev. Avant un import en prod :
  mongodump des collections concernees et restauration verifiee.
- `scripts/vp_campagne.py --set chemin=valeur --etat ETAT [--note] [--apply]` :
  renseigne un champ de la campagne (etats et provenance en cles plates
  `installateur.certifie`), a blanc sans `--apply`, trace dans `vp_audit`.
- `scripts/vp_decisions.py <json> [--apply]` : enregistre des decisions
  PROPOSEES (exclusions, remplacements, sorts de lignes 2025,
  rapprochements, unite de compte) depuis un JSON hors depot (les noms
  d'appareils sont resolus hors piste et doivent etre uniques, sinon refus
  sans rien ecrire). Idempotent, a blanc sans `--apply`, audite. Le JSON du
  19/12/2026 vit dans `uploads/videoprotection/imports/` (gitignore).
  `retraits_par_motif` retire toutes les propositions d'un type et d'un
  motif (prefixe) sur un site (ex. les 27 exclusions du musee, 20/12/2026).
- `scripts/vp_dossier.py --job <id> | --campagne` : dossier complet (lot 4).
- `scripts/vp_fonds.py [--telecharger]` : cache du fond de plan (compte
  les tuiles sans rien telecharger par defaut).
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

## Emplacement a confirmer et comparaison des nombres (20/12/2026)

- Decision `emplacement` (`vp_decisions.py`, cle `emplacements`) : propose une valeur "interieure, a confirmer" sur la fiche ; jamais validee par le script, jamais ecrasant une valeur validee.
- `declaration_precedente` (cle du meme script) : chiffres de la declaration precedente, portes par l'autorisation courante. Onglet Synthese : Cerfa precedent, arrete, module (valeurs validees) et module (propositions comprises), en comparaison seulement. Le Cerfa ne reprend que les valeurs validees (`nombres_cerfa`, `avec_propositions=False`).

## Classement par secteur (20/12/2026)

- `modele.indice_emplacement` : "exterieure, a confirmer" (proposition faible, origine nom) SEULEMENT sans indice d'interieur (INTERIEUR_RE), de voie publique (VOIE_RE, VOIE_INDICE_RE), sans masque ni epreuves 2025, hors 4G. Sinon aucune proposition : la vue reste a classer, motif affiche, en tete de liste. Jamais sur une vue a regime voie publique.
- Masque 2025 ("Masque pour la voie publique") : `voie_publique_champ` = masquee, "a verifier", appareil multi-vues compris (vue a verifier).
- Onglet "Classement par secteur" : GET `/api/videoprotection/classement`, POST `/api/videoprotection/classement/valider` (role saisie ; seulement les propositions cochees du secteur, jamais un cas douteux, trace `classement_lot`), GET `/api/videoprotection/vues/<uuid>/capture` = derniere capture DEJA enregistree (`uploads/camera_snapshots`), jamais la piste, aucune camera contactee.
- Tri des vues : clic sur la ligne = selection, Maj + clic = plage ; icone de capture a cote du nom (`/etat` porte `capture` = date ou null, `routes_documents.date_capture`), apercu au survol. La zone `.vp-main` defile (la page de Cockpit a une hauteur fixe sans defilement).

## Planches des vues et charte (20/12/2026)

- Decisions de Ludo : toutes les vues (perimetre circuit, en service, piste exclue) ont une planche ; toutes les captures, telles quelles ; identification SANS IP, sans preset ni usage.
- `planches.py` : partie "Planches des vues" du dossier complet (apres les fiches, partie 5), A4 paysage, charte de `cameras_dossier.Doc` : couverture, index, une planche par vue (vue micro, captures, identification, angle, autres vues, situation). Repere = numero propre de la vue (SeeTec numerote chaque vue), sinon appareil.rang.
- AUCUN appel reseau : orthophotos lues dans le cache du dossier des cameras (`uploads/tiles_cache/ign_ortho`, `_tuile_cache`, jamais `_tile` qui telecharge) ; tuile absente = fond gris. Captures = fichiers deja la. Vue de piste (`vp_cameras.piste`) : jamais de capture.
- Captures avec / sans masques : `cameras._privacy_capture(doc, state, masked)` garde la capture de controle d'une bascule des masques VERIFIEE (relue egale) dans `<id>[_chN]_masque.jpg` ou `_sansmasque.jpg`. Une capture ordinaire n'est jamais classee (etat des masques non releve). Planche : avec + sans masques s'ils existent ; sinon la capture classee et la derniere capture si elle est plus recente ; sinon la derniere capture.
- Charte commune (`charte.py`) : Barlow + Exo 2, bleu marine, logo, bandeau oblique, sur couverture, bordereau, rapport, fiches, annexes, plans (bandeau de titre), affiche et droit d'acces. Le Cerfa reste le formulaire officiel. Numero "Page n / N" en blanc sur les pages paysage.
- Plans (20/12/2026, demande de Ludo) : plan de masse sur fond OpenStreetMap, secteurs en couleur (PALETTE) avec legende des secteurs ; plan des zones couvertes = une seule page d'ensemble ; UNE page par secteur (orthophoto, tableau des cameras en haut de la colonne de droite, legende en bas, police reduite si besoin, suite du tableau sur une page de plus pour un secteur tres dense). Zoom choisi par `zoom_auto` (fond net).
- Caches de fonds (AUCUN telechargement pendant la generation, vp_dossier.py refuse toute connexion sortante) : `scripts/vp_fonds.py --ortho --telecharger` remplit orthophotos (planches + secteurs, cache du dossier des cameras) et OSM (plan de masse, `uploads/videoprotection/fonds/osm`). Tuile absente : zoom inferieur agrandi (planches, secteurs).
- Planches : captures TOUJOURS sans masques a gauche, avec masques a droite, pastille de couleur et "Capture du ..." ; sans capture classee, la derniere capture a gauche libellee "masques non releves". Situation : la seule camera de la planche. Index decoupe a la hauteur reelle des lignes, cartouche reduit.
- Onglet "Affichette" (atelier) : apercu PNG en direct (POST `/api/videoprotection/affiche/apercu`, rien d'enregistre), textes par bloc et lignes du panneau gauche enregistres dans `donnees.affiche_perso` (POST `/api/videoprotection/affiche`, role saisie, refuse sur campagne deposee, vp_audit). Vide ou egal au modele = texte du modele. Les textes modifies entrent dans `empreinte_modele("affiche", don)` : l'affichette redevient a relire.
- Affiche d'information : A4 paysage (panneau bleu marine, pictogramme, texte ajuste). Annexes : liste nominative complete des personnes habilitees. Personnes : action `supprimer` (ligne effacee, fiche complete dans vp_audit, refusee sur campagne deposee), en plus de `retirer` (fin d'habilitation, ligne gardee).
- Mesure recette du 20/12/2026 : 309 vues, dossier de 393 pages, 70 Mo, 58 s ; apres compression 25 Mo, 28 s.
- Poids du dossier (`charte.compact` / `charte.jpeg`) : images sans ASCII85 (`rl_config.useA85 = 0`), fonds de plan en JPEG 72 au plus 1,8 px/pt (ils etaient en RGB brut), planches 1,6 px/pt JPEG 55, captures 560 x 315 JPEG 60, assemblage `garbage=4` (flux identiques gardes une fois), carte de situation sans les pastilles hors cadre.
