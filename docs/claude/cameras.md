# Cameras : configuration unique, identifiants chiffres, usages

Page `/cameras` (`cameras.py`, `templates/cameras.html`, `static/js/cameras.js`,
`static/css/cameras.css`). Acces : admin ou groupe ayant la page "Cameras"
(`app.ADMIN_PAGE_REGISTRY`). C'est la SEULE page de configuration des cameras :
la page LAPI renvoie ici (`/cameras?usage=anpr`).

## Modele de donnees

- `cockpit_cameras` : un document par APPAREIL (cle unique ip + port).
  `name, ip, port, protocol, brand, model, firmware, site, location, notes,
  enabled, vms_server, group_path, credential_profile_id, camera_path,
  channels[], source.seetec`.
  - `channels[]` : `{no, name, enabled, roles[], optics, optics_src, view}`.
    Un canal = une source video (multi-capteurs : 10.34.1.171 a 5 canaux ;
    `/portehoux` = canal 4).
  - `optics` : `mobile` (PTZ) ou `fixe` ; `optics_src` : `presets` (lu sur
    la camera), `modele` (deduit, a verifier : pointilles orange dans la
    fiche), `manuel` (choisi dans la fiche, jamais ecrase). Pre-rempli par
    `scripts/cameras_optics_prefill.py [--apply]` (LECTURE SEULE des presets,
    piste exclue). Regle : presets presents (meme le seul 90 "Wiper" des Hik
    2SF / 2DF) = mobile ; aucun = fixe, sauf canal 1 d'un modele de dome
    (`_PTZ_MODEL_RE`) = mobile d'apres le modele. Pieges verifies le
    17/10/2026 : les Hik DS-2DP multi-capteurs (001, 009, 025, 119, 137, 165,
    178, 901) ont la PTZ sur le canal 1 et 4 fixes ; `_geo_type` (TYPE de la
    couche GPS) se trompe sur elles, il ne lit pas `optics`.
  - `view` : angle de vue dessine sur la carte `{az, fov, range, by, at}`
    (az en degres depuis le nord, sens horaire ; fov ouverture ; range en m).
    Ecrit UNIQUEMENT par `PUT /api/cameras/<id>/channels/<no>/view`
    (`{clear: true}` pour effacer) ; `_clean_channels` le reprend du canal de
    meme numero a chaque enregistrement de fiche (le formulaire ne l'envoie
    pas). Rien n'est envoye aux cameras ni a la couche GPS.
  - `camera_path` : chemin d'URL sur lequel l'appareil pousse ses evenements
    au recepteur (`http://10.24.0.251:8000/<chemin>`, ecoutehik2.py). Unique.
    Chaque evenement porte son `channelID`.
  - `roles[]` : usages du canal, catalogue `cameras.ROLE_TYPES` :
    - `anpr` : LAPI (`forward_role` entry/exit, `lieu` parking Vision,
      `visible`). Miroir automatique vers `anpr_camera_config`
      (`_sync_anpr_config`), toujours lu par `anpr.py` et
      `cockpit_dispatch.py` : ne JAMAIS editer `anpr_camera_config` a la main.
    - `fielddetection` : detection d'intrusion (page IA, mode Intrusions,
      `docs/claude/detection.md`).
    - `capture` : Capture IA (trafic) : paires de photos prises par la tache
      planifiee `capture_ia.py`, reglees dans la page IA, mode Trafic
      (`docs/claude/detection.md`). Pas de chemin d'envoi. Parametre `preset`
      (kind `preset`) : `view_preset_id` n'accepte qu'un preset de VUE 1-300,
      jamais un preset de fonction Hikvision (`HIK_RESERVED_PRESETS`) ; une
      valeur refusee est videe a l'enregistrement, et `capture_ia._preset_of`
      refuse encore au rappel (anciennes saisies) : mesure sans rappel. Avant
      le 24/10/2026, saisir 94 aurait redemarre le dome a chaque mesure.
  - UN SEUL canal LAPI par appareil (`_device_fields` refuse le second) :
    `anpr_camera_config` et le recepteur sont indexes par chemin d'envoi,
    commun a tout l'appareil.
- `cam_credential_profiles` : `{name, user, secret, note}`. `secret` =
  AES-256-GCM (`camera_secrets.py`, format `v1:<nonce>:<chiffre>`, AAD fixe).

## Identifiants (regles non negociables)

- Cle maitre : variable d'environnement UTILISATEUR `COCKPIT_CAMERA_KEY`
  (32 octets base64) du compte qui fait tourner Cockpit (`l.arnault`).
  Generee le 09/10/2026. Perte de la cle = mots de passe a ressaisir dans les
  profils (rien d'autre n'est perdu). Ne jamais la journaliser ni la commiter.
- Le mot de passe n'est JAMAIS renvoye au navigateur : saisie seule, affichage
  "defini". `PUT /api/camera-profiles/<id>` ne le remplace que s'il est saisi.
- Plus aucun mot de passe en clair dans `cockpit_cameras` (champ `password`
  supprime a l'import et a chaque enregistrement).
- Pour piloter une camera en Python : `cameras.make_hik_camera(doc, canal)`
  (dechiffre le profil ; repli `HIK_PASSWORD` si l'appareil n'a pas de profil).
  Utilise aussi par la capture de la main courante (`/api/pcorg/camera-capture`).

## Pilotes (hik/drivers)

`HikCamera` (nom historique, multi-marques) = `hik/drivers/__init__.py`,
compose d'un socle et d'un module par marque :
- `base.py` : HTTP Digest (`_get` / `_put` / `_delete`), `_onvif`, `_kv`, et
  les REPARTITEURS par `brand` (`get_device_info`, `list_presets`,
  `goto_preset`, `set_preset`, `delete_preset`, `capture_image`, `privacy`).
  `PRIVACY_BRANDS` (masques pilotables) est defini ici, relu par cameras.py.
- `hikvision.py` (ISAPI, Uniview compris : PTZ, essuie-glace, Smart Events...),
  `dahua.py`, `bosch.py` (ONVIF, RCP+ `BOSCH_PRIV_CMD`), `hanwha.py`
  (`_hanwha_get`), `axis.py`.
- Ajouter une marque : un module pilote (mixin) + ses entrees dans les
  repartiteurs de `base.py` + la marque dans `cameras.CONTROLLABLE_BRANDS`.
- `privacy(set_to)` = masques VERIFIES sur le parc (anciennes fonctions
  `_privacy_*` de cameras.py, deplacees a l'identique le 24/10/2026).
  `get_privacy_masks` / `set_privacy_masks_enabled` / `_get_privacy_*` ne
  servent qu'a l'outil en ligne de commande, historiques et FAUX pour Dahua
  (VideoWidget) et Hanwha (media.cgi "Submenu Not Found").
- `hik/hik_control.py` ne contient plus que l'outil en ligne de commande ; il
  reexporte `HikCamera` (`from hik.hik_control import HikCamera` marche
  toujours, y compris lance depuis `hik/`).
- Verrou piste de l'outil en ligne de commande (24/10/2026) : `load_cameras`
  ecarte toute entree de `hik_cameras.json` reconnue par
  `cameras.is_piste_device` (IP 10.34.2.x hors exception, modele lu dans
  `notes`) OU dont l'IP est une camera de piste du referentiel
  `cockpit_cameras` (groupe SeeTec "Pistes" / "Cam Courses", enregistreurs).
  Regle ou base injoignable : l'outil REFUSE de demarrer (code 2), sans mode
  degrade. Les commandes `credential` passent avant (rien n'est envoye aux
  cameras). `--camera N` numerote la liste SANS la piste.
- Tests : `tests/test_camera_drivers.py` (URL par marque, lecture des
  reponses, masques), requests remplace par un double.

## Pilotage

Marques pilotables : `CONTROLLABLE_BRANDS` (hikvision, bosch, dahua, hanwha,
axis ; les thermiques HM-TD sont classees hikvision). Actions exposees :
capture par canal (`/capture?channel=n`, derniere capture servie par
`/snapshot?channel=n` ; une seule capture a la fois par IP et
`CAPTURE_MIN_INTERVAL_S` = 3 s entre deux captures d'un meme canal, sinon
429 ; la fiche capture tous les canaux actifs a la suite). Logique unique
`capture_to(doc, canal, save_path)` partagee avec la capture de la main
courante (reservation, delai, vignette DU canal capture, `CaptureBusy` = 429).
Seules les vignettes `<id>_latest.jpg` / `<id>_ch<N>_latest.jpg` sont ecrites
(fichier `.tmp` puis renommage) : plus de fichiers horodates depuis le
24/10/2026 (`scripts/cameras_purge_snapshots.py [--apply]` purge les anciens), test de connexion (met a jour modele et firmware),
presets (`GET /presets`, `POST /preset {preset, channel}`), essuie-glace
(`WIPER_BRANDS` = hikvision seulement). Vivotek, Uniview et interphones
generiques sont geres (inventaire, identifiants, usages) mais pas pilotes.

- **CAMERAS DE PISTE : JAMAIS RIEN (regle non negociable, securite piste).**
  `is_piste_device()` : groupe SeeTec "Pistes" / "Cam Courses", enregistreurs
  (DH-XVR, DS-72/73/77/96), sous-reseau 10.34.2.x. Verrou dans
  `make_hik_camera` (leve `PisteCameraLocked` avant tout envoi, donc aussi
  pour la capture de la main courante) et dans `_require_control` (403).
  Concerne les 9 XVR Dahua (Bugatti, Grand circuit, MB) et le DVR Hik du
  CIK. 10.34.2.180 (Technoparc Formation) est hors piste : exception du seul
  critere IP (`PISTE_IP_EXCEPTIONS`, valide par l'exploitation). Ne jamais
  assouplir sans demande explicite, ni sonder ces appareils "en lecture".
  Depuis le 19/12/2026 (decision de Ludo) la page ne les AFFICHE plus non
  plus : absentes de `GET /api/cameras`, de la carte, des sites des filtres,
  du test reseau (plus aucune connexion TCP) ; `_get_cam_doc` repond 404
  (fiche, journal, angles de vue, geo, suppression) et l'edition de masse les
  ecarte. Ce 404 empeche aussi de les rendre pilotables en changeant leur
  modele dans la fiche. Les modifier = base ou import SeeTec.
- **Pas de deplacement libre** (fleches, zoom) : decision de l'exploitation,
  la vue ne change QUE par rappel d'un preset deja enregistre sur la camera.
  Le serveur refuse un preset absent de la liste de la camera.
- **Presets de fonction Hikvision** : les domes Hik listent 33-50 et 92-105
  comme des presets ordinaires alors que ce sont des commandes (94 =
  redemarrage, 95 = menu OSD, 92/93 = limites, scans, rondes). Filtres par
  `HIK_RESERVED_PRESETS`, jamais proposes ni rappeles. Noms Hik encodes URL
  par SeeTec (`*+Vue+Nord`), decodes a la lecture.
- **Bosch** (AUTODOME 5000i, MIC 7000i, firmwares 6.41 a 7.90, profil
  "Bosch - service") : tout en Digest. Infos, presets, GotoPreset en ONVIF
  (`/onvif/device_service`, `media_service`, `ptz_service`, premier profil
  media) ; capture `/snap.jpg?JpegCam=<canal>`. Basic est refuse par
  snap.jpg et RCP+ repond en Basic sans authentifier (`<auth>0`). Les
  AUTODOME n'ont pas d'essuie-glace ; le MIC 7000i en a un (commande
  auxiliaire ONVIF `tt:Wiper`), non branche.
- **Dahua** (domes SD6C / SD49 4G, profil "Dahua - admin", Digest) : CGI
  `magicBox.cgi` (infos, `getSoftwareVersion`), `snapshot.cgi?channel=<n>`,
  `ptz.cgi?action=getPresets|start&code=GotoPreset`. Presets avec
  `PresetFunction` autre que `None` ecartes. Noms par defaut ("Preset1",
  "Preposition1") : a renommer sur la camera pour des vues parlantes.
- **Hanwha** (SUNAPI, Digest ; 35 appareils ont le profil nomme
  "Hikvision - admin", identifiants communs) : les erreurs arrivent en HTTP
  200 avec un corps `NG` + `Error Code` (`_hanwha_get`). Presets via
  `ptzconfig.cgi?msubmenu=preset&action=view` (format
  `Channel.0.Preset.1.Name=`), rappel `ptzcontrol.cgi ... action=control`.
  Code 608 = camera fixe (liste vide). Seules les SNP-6320RH sont PTZ.
- **Axis** (VAPIX, Digest) : `param.cgi` (Brand, Properties.Firmware),
  `jpg/image.cgi`, `ptz.cgi?query=presetposall` ("PTZ disabled" sur les
  fixes), rappel `gotoserverpresetno` (204 = succes, "Error" en 200 =
  refus). L'AXIS 221 (10.34.1.101) refuse tous les profils.
- `capture_image` refuse une reponse qui n'est pas une image (Dahua et
  Hanwha repondent parfois 200 avec un texte d'erreur).
- **Cameras 4G** (`is_cellular` = IP publique, routeurs cellulaires : 27
  appareils au 09/10/2026, Hik DS-2DE5425IWG-K/4G et domes Dahua) : le modem
  s'endort sans trafic. `make_hik_camera` leur donne 20 s de connexion / 30 s
  de lecture, et `call_camera` refait UNE tentative si la connexion echoue
  (la premiere sert de reveil) : jusqu'a ~1 min pour une capture. Point
  orange "en veille" dans la liste (test TCP de 3 s au lieu de 1 s).
- "Tester la connexion" sur une Hikvision ajoute les canaux absents
  (`_detect_channels`, `/ISAPI/System/Video/inputs/channels`), nommes
  "<appareil> - canal N" si la camera n'a pas de nom ; jamais de suppression
  ni de renommage (usages conserves). Cas d'origine : 042 - P9C Toit Siege
  remplacee (Bosch -> Hik multi-capteurs 5 canaux, 10.34.1.100).
- Toute action de pilotage passe par `call_camera` + `camera_error` : une
  camera injoignable est journalisee sur UNE ligne (warning), sans trace ;
  seules les erreurs inattendues gardent `logger.exception`.
- **Masques de vie privee** (`GET / POST /api/cameras/<id>/privacy`,
  ligne "Masques de vie privee" de l'Apercu de la fiche, lue a l'ouverture) :
  bascule GLOBALE des masques deja dessines sur la camera, jamais de
  creation / modification de zone. Releve lecture seule du 21/10/2026 :
  - Hikvision : `/ISAPI/System/Video/inputs/channels/<n>/privacyMask` sur
    chaque canal ayant des `PrivacyMaskRegion` (premier `<enabled>` du XML).
    32 cameras ont des masques, TOUS desactives ce jour-la.
  - Hanwha : `image.cgi?msubmenu=privacy&action=view|set&Channel=0&Enable=`
    (interrupteur global ; les zones ne sont listees que masques actifs sur
    certains firmwares : nombre inconnu sinon). `media.cgi
    msubmenu=privacymask` de l'outil hik_control.py repond "Submenu Not Found".
  - Dahua (domes SD) : `configManager.cgi name=PrivacyMasking`, 24
    emplacements `[canal][i]` sans interrupteur global ; seuls les
    emplacements dessines (Rect / Polygon non nuls) sont bascules. Ceux
    sondes (015, 016) n'ont aucun masque. `VideoWidget.EncodeBlend` de
    hik_control.py ne concerne pas ces domes.
  - Bosch : PAS en ONVIF (Media2 n'annonce pas les masques, `GetMasks` =
    "Action Failed" meme avec ConfigurationToken). Par RCP+ en DIGEST :
    `rcp.xml?command=0x0bd8&type=P_OCTET&direction=READ|WRITE&num=1`
    (CONF_PRIV_MSK_POLY, base de connaissances Bosch / Keenfinity). Contenu =
    enregistrements [longueur 2][type 2] : type 0x0002 = un masque (1er octet
    actif, 2e = numero, polygone ensuite ; vide = 12 octets), 0x0003 =
    reglage global des domes, 1er octet 01 = "Disable Masks". On ne reecrit
    QUE cet octet (payload `0x000c0003` + contenu conserve) : l'exemple Bosch
    remet a zero le 3e octet, qui vaut 01 chez nous. Teste le 21/10/2026 sur
    10.34.1.36 (183, AUTODOME 5000i, 7 masques, camera validee par Ludo) :
    bandeau noir disparu puis revenu, configuration identique octet pour
    octet apres retour. Lecture OK en firmwares 6.41 a 7.90 : 12 domes
    masques actifs, 21 inactifs, 8 sans masque. Fixes Bosch sans 0x0003 :
    non pilotees.
  - Axis : pas de groupe PrivacyMask. Non pilotable (message dans la fiche).
  Etat relu apres chaque bascule (`ok` = etat attendu) ; journal
  `cameras_privacy_log` {camera_id, name, ip, enabled, ok, channels, by, at,
  bulk}. Apres une bascule, capture de controle des canaux masques
  (`_privacy_capture`, 1,5 s d'attente, reservation de l'appareil comme la
  capture manuelle) : `captured` dans la reponse, la fiche recharge apercu et
  vignettes. Bascule VERIFIEE (etat relu egal) : la capture de controle est
  aussi gardee comme derniere capture avec masques (`<id>[_chN]_masque.jpg`)
  ou sans (`_sansmasque.jpg`), reprise par les planches du dossier
  videoprotection ; jamais pour une capture ordinaire (etat non releve). Bosch : une relecture faite juste apres l'ecriture a une fois
  differe de l'origine, les lectures suivantes etaient identiques
  (application en cours sur la camera).
  Bascule de TOUTES les cameras : SUPER ADMIN seulement (`_is_super_admin` =
  `SUPER_ADMIN_ROLE` dans `global_roles` ; `meta.super_admin` affiche le
  bouton "Masques" de l'en-tete). `POST /api/cameras/privacy-all {enabled}` :
  toutes les cameras actives des marques pilotables, avec profil, hors piste ;
  8 en parallele dans un thread dedie, une seule bascule de masse a la fois
  (409) ; par camera : lecture, "nomask" / "unchanged" sans ecriture, sinon
  bascule + journal (`bulk`) + capture de controle. `GET` = progression
  (total, done, changed, unchanged, nomask, failed, failures, by), jauge du
  dialogue qui peut etre ferme pendant la manoeuvre.
  Logique par marque : `HikCamera.privacy` (hik/drivers). `hik/hik_control.py`
  (privacy / privacy-all en ligne de commande) n'est pas utilise par Cockpit.
- Rappeler un preset change la vue pour TOUS (operateurs SeeTec compris) :
  confirmation dans la page, puis capture automatique 4 s apres.

## Journal des actions

`cameras_audit` (TTL `AUDIT_RETENTION_DAYS` = 730 j) : `{action, camera_id,
name, ip, by, at, detail}` ; actions `creation`, `modification` (detail =
`{champ: [avant, apres]}`, canaux resumes sans angle de vue), `suppression`
(copie de la fiche), `suppression_masse` / `modification_masse`
(`camera_ids`), `preset`, `essuie_glace`, `profil_creation` /
`profil_modification` / `profil_suppression` (JAMAIS le mot de passe : seul
`mot_de_passe_change`). `_audit` ne fait jamais echouer l'action.
`GET /api/cameras/<id>/journal` fusionne ce journal, `cameras_geo_edits` et
`cameras_privacy_log` (section "Historique" de la fiche, chargee a la demande).

Tests : `tests/test_cameras.py` (regle piste, presets de fonction, un canal
LAPI, capture par canal). A completer a chaque nouvelle regle.

## LAPI par consultation (Axis License Plate Verifier)

`anpr_lpv.py`, lance toutes les 5 min par la tache planifiee Windows
"Cockpit - LAPI Axis" (`scripts/anpr_lpv.bat`, installee par
`scripts/install_anpr_lpv_task.ps1`). JAMAIS dans le process Flask (choix de
l'exploitation : pas de tache cachee dans Cockpit). La tache tourne sous le
COMPTE DE COCKPIT (cle `COCKPIT_CAMERA_KEY` = variable utilisateur ; sous
SYSTEM : "COCKPIT_CAMERA_KEY absente"). Verrou `logs/anpr_lpv.lock`, journal
`logs/anpr_lpv-AAAAMMJJ.log`. Pour les cameras qui n'envoient rien au recepteur : usage
LAPI d'un canal avec le parametre `source = "axis_lpv"` (le chemin d'envoi
n'est alors plus exige, `no_path_sources` dans `ROLE_TYPES`).

- **LAPI Porte Nord (10.34.0.192, Axis P1455-LE) commande la barriere** (la
  decision vient d'un systeme d'acces externe : les listes LPV sont vides).
  NE JAMAIS modifier sa configuration (LPV, regles, destinations) : on lit
  seulement, avec le meme appel que l'interface LPV.
- Premiere consultation d'une camera (aucun `lpv_ts` connu) : base de depart
  = les 10 dernieres lectures (`events.cgi?limit=10`), pas de reprise de
  l'historique. Ensuite : TOUTES les lectures posterieures a la derniere
  connue, `search.cgi?timestampfrom=<lpv_ts+1>&timestampto=...&text=` par
  pages de 100 (`offset`). LPV ne garde que 1000 lectures : une tache arretee
  longtemps perd ce qui a ete ecrase sur la camera.
- Passages ecrits dans `hik_anpr` sous le chemin interne
  `cameras.anpr_lpv_path()` (`/lpv-10-34-0-192`), miroir dans
  `anpr_camera_config` par `_sync_anpr_config`. Dedoublonnage :
  `uuid = axislpv-<ip>-<CAR_ID>` (+ `lpv_car_id`, `lpv_ts` en microsecondes
  = curseur de la consultation suivante, `source`, `lpv_action`).
  Dates UTC naives comme le recepteur Hik.
- Codes LPV (interface fflprapp, `main.js`) : `DIRECTION` 2 = entree
  (forward), 3 = sortie (reverse), autres = inconnu ; `ACTION` dans
  {1,2,4,101,102,201,202} = acceptee -> `vehicle_list_name: allowList`.
  `THRESHOLD` (0-1) -> `confidence` (0-100).
- Images : `tools.cgi?action=getImage&name=...` (plaque `LP_BMP`, vehicule
  `ROI_BMP`), copiees sous `HIK_IMAGE_DIR/AAAA/MM/JJ/lpv-.../`.
- Alertes liste de surveillance et console Hik : `cockpit_dispatch.py` du
  recepteur (hors depot) charge par chemin (`ANPR_DISPATCH_FILE`), memes
  appels que `ecoutehik2.py`.
- Test manuel : `python anpr_lpv.py --dry-run` (interroge, n'ecrit rien) ou
  `python anpr_lpv.py` (TITAN_ENV=prod, sous le compte de Cockpit).
- La configuration LPV (`config.cgi`) expose des mots de passe en clair a
  tout compte de la camera : ne jamais la journaliser ni la copier.

## Carte des cameras

LA PAGE EST LA CARTE (refonte du 19/12/2026, demande de Ludo : trop de
boutons). Disposition :
- En-tete : recherche, mode de la carte en boutons accoles (Consulter /
  Positions = ancien "Deplacer" / Angles de vue, un seul actif, masques sur le
  tableau), bouton Tableau / Carte (`?view=list` ouvre le tableau ; la carte
  est toujours la vue de depart), menu "Ajouter" (camera, camera en projet)
  et menu "Outils" (capturer les cameras affichees, configurateur, dossier
  travaux, dossier cameras admins, modeles, identifiants, masques super
  admin). Les ids des anciens boutons sont gardes sur les entrees de menu.
- Colonne de gauche (REPLIEE a l'ouverture, bouton en haut a gauche de la
  carte pour la deplier) : filtres
  CUMULABLES en pastilles, ET entre familles, OU dans une famille
  (`FAMILIES` / `camFacets` de cameras.js) : etat (en ligne, hors ligne, 4G
  en veille, desactivee, sans identifiants), type de vue (PTZ / fixe : un
  canal actif suffit), liaison (filaire / 4G), angle de vue (dessine / a
  dessiner : un canal sans cone suffit), usage, site, marque. Effectif de
  chaque pastille = cameras qui passent les AUTRES familles. "Afficher" :
  cameras installees, cameras en projet, angles de vue (couches). A
  l'ouverture (demande de Ludo) : aucun filtre, cameras installees + angles
  de vue, cameras en projet masquees (cochees a la demande, ou d'office en
  posant une camera en projet) ; rien n'est memorise d'une visite a l'autre.
  `?usage=anpr` impose ce seul filtre. Memes filtres pour le tableau, la
  capture et le configurateur. La carte ne se recadre qu'a son ouverture et
  quand la recherche change, JAMAIS quand on coche / decoche une pastille.
- Sur la carte, seul un bandeau en haut au centre apparait quand il a quelque
  chose a dire (mode Positions, camera en cours de placement, mode
  Angles de vue, camera en projet a poser, progression de la capture).
- Telephone : filtres en volet plein ecran ("Filtres" de la barre du bas),
  Liste / Carte par la barre du bas.

`GET /api/cameras/map` : appareils ayant une position,
par `detection._device_position` (une IP = un lieu : position manuelle de la
page Detection, sinon couche `titan.cameras` par IP puis nom), `snap_at` =
date du fichier `<id>_latest.jpg`. Survol d'un pin : fiche courte + derniere
capture (chargee au survol) ; clic : fiche de l'appareil. Cadrage sur les
cameras a moins de 30 km du circuit (la boutique de Paris n'ecrase pas la vue).

Correction de position (mode "Positions" de l'en-tete, puis glisser un pin,
confirmation) : `PUT /api/cameras/<id>/geo {lat, lng}` ECRIT DANS LA COUCHE
`titan.cameras` : tous les points de l'IP (un point par canal pour les
multi-capteurs) et efface la position manuelle de la page Detection (qui
suit alors la couche, cache GPS invalide). Historique `cameras_geo_edits`
(anciennes coordonnees par `_id_feature`, nouvelles, auteur, date) : de quoi
revenir en arriere a la main. Logique unique `place_device`, utilisee aussi
par le bouton "Placer" de la page Detection.

Couche `titan.cameras` tenue a jour par Cockpit (conventions de la couche,
partagee avec d'autres outils) :
- Appareil absent de la couche place sur la carte (liste du configurateur ou
  du mode Positions, ou page Detection) : UN POINT PAR CANAL
  cree au meme endroit (`SEETEC NAME` = nom du canal, `NEW ID` / `NEW NAME`
  = numero et reste du nom, `TYPE` FIXE / DOME / DOME 4G / INTERPHONE devine
  : 4G = IP publique, "[F]" = fixe, modele PTZ sur le 1er canal = DOME,
  `_id_feature` = nouvel ObjectId).
- Enregistrement d'une fiche (`PUT /api/cameras/<id>`) : `_sync_layer`
  repercute IP, nom et canaux sur les points de l'ancienne IP. Rapprochement
  par nom de canal, puis points restants aux canaux restants dans l'ordre,
  puis creation pour un canal sans point. JAMAIS de suppression de point
  (suppression d'une camera ou d'un canal : point conserve). Simulation sans
  ecriture : `_sync_layer(doc, doc, dry=True)` ; au 09/10/2026 elle ne
  touchait que 179 (nom de canal) et 042 (4 canaux sans point).

Capture de masse : `POST /api/cameras/capture-all {ids}` (CHAQUE CANAL ACTIF
de chaque appareil actif, pilotable, avec profil, depuis le 11/10/2026 ;
JAMAIS les cameras de piste), `GET` = progression (`total` / `done` en
canaux, `devices`). Une seule a la fois (409), puis `CAPTURE_ALL_COOLDOWN_S`
= 120 s apres la fin avant d'en relancer une (429). Elle partage la reservation
par IP de la capture manuelle (`_device_acquire` / `_device_release`) : elle
attend qu'un appareil occupe se libere (120 s max), la capture manuelle refuse
tout de suite. 8 appareils en parallele dans
un thread dedie (les threads Waitress ne sont pas occupes), les canaux d'un
meme appareil L'UN APRES L'AUTRE (un enregistreur n'est pas sollicite 5 fois
a la fois), `call_camera` (reveil 4G). Vignette par canal :
`<id>_latest.jpg` (canal 1) / `<id>_ch<N>_latest.jpg` ; `/api/cameras/map`
donne `snaps {no: date}` et la bulle de la carte montre une vignette par
canal capture.

Angles de vue (bouton "Angles de vue" de la carte, exclusif avec Deplacer) :
cones enregistres dessines sous les pins (orange = mobile, bleu = fixe,
gris = optique inconnue), pin entoure en pointilles = canal mobile actif sans
cone, compteur "x / y canaux mobiles dessines" dans la barre. Clic sur un pin
: volet du configurateur pour cette camera.

Configurateur (menu "Outils" de l'en-tete, refonte du 01/01/2027, demande de
Ludo : les cameras sans position etaient invisibles) : le volet de gauche
s'ouvre sur une LISTE (`M.list`, `buildListPanel`) de toutes les cameras des
filtres, placees ou non, avec les pastilles de groupe (placees / total, groupe
SeeTec `group_path`) et les onglets Toutes / A placer / Angle a dessiner /
Terminees. Clic sur une ligne = cette camera ; bouton du bas = a la suite
(`startChain`, cameras actives seulement, triees par nom) : etape "placer" si
la position manque, puis ses canaux sans angle (case "Dessiner l'angle de vue
ensuite", memorisee par poste) ; tout est fait : propose de revoir.
- Placement (`M.placeEdit`, `openPlace`) : photo du canal a gauche, clic sur la
  carte = pin orange PROVISOIRE (reclic ou glisser), ecrit seulement par
  "Enregistrer" (`PUT /geo`, sans confirmation). Pendant un placement, un clic
  sur un autre pin pose le pin provisoire la (cameras cote a cote).
- Le bouton "Positions" ouvre la meme liste (mode `edit`, onglets Toutes / A
  placer / Placees, jamais d'angle) ; les pins restent deplacables a la souris.
- Echap ou "Liste" : retour a la liste, puis fermeture. Le volet d'un angle a
  un bouton "Corriger la position" qui revient ensuite a l'angle.
- Filtres "Position" (placee / a placer) et "Groupe" communs a la carte et au
  tableau. Un filtre ne recadre pas la carte ; le debut d'un enchainement, si
  (cameras placees du filtre, sinon celles du meme site).
- Plans interieurs (`cameras_plans.py` / `cameras_plans.js`, 01/01/2027) :
  importes, cales et publies dans LOOKER (Atelier > Plans des batiments),
  LUS SEULEMENT par Cockpit dans la meme base (`looker_batiments`,
  `looker_batiments_objets`, emprises OSM `batiment`). Un batiment = une
  emprise OSM : un fichier par niveau rattache a la meme emprise = un seul
  batiment ; etages non cales ou non publies jamais montres. Pastille du plan en
  haut a droite (zoom >= 16, batiment le plus proche du centre visible) :
  etage, "Tout le dessin" (sinon murs, cloisons, portes, escaliers,
  sanitaires et noms de pieces ; familles de calques recopiees de
  `familles.py` de Looker, a garder alignees), alerte de calage
  (`alerte_calage`) : 3 points ou plus, ecart au-dela de 2 m ; 2 points (ecart
  TOUJOURS nul), echelle a plus de 2 % de 1.
  Visibles par toute personne ayant la page Cameras (choix de Ludo), sans le
  droit "par personne" de Looker.
- Etage d'une camera : champ `niveau` de `cockpit_cameras` (0 = RDC, absent =
  exterieur ou non precise), choisi au placement quand le point est dans un
  batiment qui a un plan (defaut : etage affiche), ecrit par `PUT /geo
  {niveau}` ; cle absente = inchange (glisser d'un pin, page Detection).
  Plan affiche : les cameras d'un AUTRE etage de ce batiment sont masquees,
  celles sans etage restent visibles.
- Batiment d'un groupe de cameras : `cameras_groupes_batiments` (`PUT
  /api/cameras/plans/groupe`), choisi dans la liste du configurateur quand un
  seul groupe est coche ; cocher ce groupe cadre alors la carte sur le
  batiment et ouvre son plan (seule exception au "un filtre ne recadre pas").
- Du placement a l'angle de vue, la carte ne DEZOOME jamais (`frameCone`) :
  a partir du zoom 18, ou si le cone tient deja, la vue reste telle quelle et
  ne bouge que si la camera est cachee. Cone plus grand que l'ecran : ses
  poignees sont ramenees au bord visible (`handleDist`, contour pointille) ;
  tourner garde la portee, rapprocher la poignee la raccourcit.
- Bouton "Comme <camera>" (touche R) : reprend l'ouverture et la portee du
  dernier angle ENREGISTRE (`cockpit-cameras-lastlens`, par navigateur) ; la
  direction est gardee.
Angle de vue : carte cadree sur la camera et son
cone a droite (`fitBounds` avec la largeur du volet en marge). Par canal :
- capture fraiche AUTOMATIQUE (case "Capture auto", memorisee par poste) ;
  la derniere image connue s'affiche grisee en attendant ; cache navigateur
  2 min par canal ; la capture du canal SUIVANT est preparee pendant qu'on
  dessine ; refus 429 du serveur (capture en cours sur l'IP, delai de 3 s)
  : 3 nouvelles tentatives. Piste / non pilotable : derniere image seule.
- optique Fixe / Mobile : un clic = `PUT /channels/<no>/optics` (src "manuel").
- cone : poignee pleine (direction + portee), creuse (ouverture), champs ;
  point de depart = direction d'un autre canal deja dessine de l'appareil.
- "Enregistrer et suivant" (Entree), "Passer" (fleche droite, n'enregistre pas
  le cone), precedent (fleche gauche), F / M optique, C capture, Echap fermer.
But : preparer la position de repos des PTZ et reperer les trous de
couverture ; la remise en position automatique viendra ensuite.

Cameras en projet (bouton "Projet" de la carte, puis clic sur la carte) :
emplacements souhaites pour des travaux a venir. Collection A PART
`cameras_planned` `{name, note, status (souhaitee / validee / commandee),
lat, lng, channels[{no, optics, view}], by, at, updated_by, updatedAt}`
(canaux simules : 1 PTZ + 4 fixes, 1 PTZ + 1 fixe..., 8 au plus ; les
premiers enregistrements avaient optics / view a la racine,
`_planned_channels` les lit encore et la premiere ecriture les convertit) : JAMAIS dans
`cockpit_cameras` ni dans la couche GPS `titan.cameras`, donc invisibles du
pilotage, des captures, du LAPI, de la detection et des autres outils
cartographiques. Routes `GET/POST /api/cameras/planned`,
`PUT/DELETE /api/cameras/planned/<id>` (PUT : name, note, status, lat/lng,
et `ch` + optics / view / clear_view pour un canal),
`POST /api/cameras/planned/<id>/channels {optics, count}`,
`DELETE /api/cameras/planned/<id>/channels/<no>` (un canal minimum). Pin
violet en pointilles, cones violets en pointilles ; affichees quels que
soient les filtres, hors configurateur. Filtre d'etat "En projet
(seulement)" : masque toutes les cameras reelles (liste vide avec renvoi a la
carte), cadrage sur les projets. Le clic ouvre le volet du configurateur
(cote JS : objet `p:<id>`, canaux = `channels`) avec nom / statut / note a la
place de la photo, pastilles de canaux + "Mobile" / "Fixe" (objectif du
modele de l'emplacement pour cette optique, sinon profil par defaut) ; un
nouveau capteur fixe part 90 degres apres le dernier fixe dessine. Champ
"Modele" (`model_id`, catalogue ci-dessous) : applique tout de suite avec les
champs de la fiche, le volet est reconstruit ; multi-capteurs = EXACTEMENT sa
disposition (canal 1 = PTZ..., angles des premiers canaux gardes, canaux en
trop retires), sinon chaque canal d'un autre modele prend l'objectif du
modele de meme optique (`cameras._apply_model`).

Champs de planification d'une camera en projet (volet, sous le nom) :
`priority` (1 = la plus urgente, 1 a 999, vide = a la fin du dossier),
`mount` (`PLANNED_MOUNTS` : mat / angle_mur / mur_plat, vide = a definir),
`mount_height` (m, 0,5 a 60), `replaces` (ids de cameras EXISTANTES
remplacees = a deposer ; choix parmi celles a moins de 500 m, les plus proches
d'abord), `moves_camera_id` (projet = DEPLACEMENT d'une camera existante :
bouton "Planifier le deplacement" du volet d'une camera reelle,
`POST /api/cameras/planned {from_camera_id}` cree le projet a sa position
avec ses canaux, optique et angles de vue ; on glisse ensuite le pin).
Coherence (`_planned_conflict`, 409) : une camera n'est remplacee (deposee)
que par UN projet, reinstallee (deplacee) que par UN projet, et un projet ne
la remplace pas et la deplace a la fois. REEMPLOI admis : remplacee par un
projet ET reinstallee par un autre (`_planned_refs` rend `removed_by` /
`reused_by` sur chaque camera citee). Volet d'un projet sans camera deplacee :
bloc "Reemploi / deplacement" qui propose en tete les cameras deposees par
les autres projets pas encore reinstallees (les plus proches d'abord, bouton
"Reinstaller ici" = `moves_camera_id`), et une recherche (nom, IP) parmi
TOUTES les cameras existantes, placees ou non, les plus proches d'abord. Le
bloc reste affiche quand le projet deplace deja une camera ("Changer la
camera reinstallee ici"). Camera deja reinstallee par un autre projet :
"Imposer ici" (`PUT {moves_camera_id, take_move: true}`), le lien est retire
de l'autre projet (nom rendu dans `released`) : deplacements en chaine
(A chez B, B chez C, C chez D : chaque projet remplace la camera du lieu et
reinstalle la precedente). Apres l'ajout d'un remplacement, un message
rappelle que les cameras deposees seront proposees. Puce d'une camera remplacee :
"reemploi : <projet>".
Sur la carte : trait orange pointille ancienne position -> projet, croix
rouge et trait rouge sur les cameras remplacees. Une camera supprimee depuis
reste citee, marquee "Camera supprimee".

## Dossier de planification des travaux (PDF)

Bouton "Dossier travaux" de la carte : options (titre, sous-titre, indice,
phase, etabli par, fonction, statuts retenus ; memorisees par poste) puis
`GET /api/cameras/planned/dossier.pdf?status=...&indice=...` (nouvel onglet,
journal `cameras_audit` action `dossier_travaux`). `cameras_dossier.py`
(reportlab, dependance de requirements.txt), A4 paysage, charte du dossier
"Porte du Houx indice A" : Barlow + Exo2 BoldItalic (`static/fonts/dossier/`,
OFL), bleu marine #131E41, accent #0971CE, logo ACO blanc sur carre marine
(`static/img/ACO-logo-monochrome-universel-blanc.png`, marge rognee),
cartouche bas droite "n/N PLANCHE" (rendu en DEUX passes pour connaitre N).
- Couverture (chiffres cles, plan reduit, sommaire), plan d'ensemble (carte +
  legende + tableau), UNE planche par projet triee par priorite (repere
  C1..Cn ; sans priorite : a la fin, par nom), recapitulatif paginé (16
  lignes) + points de vigilance + quantitatif.
- Planche emplacement : vue MICRO (cadree sur les cones et les cameras
  reprises a moins de `MICRO_MAX_REF_M` = 120 m ; existantes en gris, autres
  projets en violet pale) et vue MACRO (~600 m), echelle approchee, nord,
  barre d'echelle ; identification (priorite, statut, support + hauteur, GPS
  WGS84 decimal et DMS, Lambert 93 par les formules IGN, verifie sur le point
  de reference du dossier modele) ; canaux (objectif, azimut + cardinal,
  ouverture, portee) ; operation (deplacement : ancienne position et
  distance ; remplacements : distance) ; materiel.
- Objectifs et appareils : catalogue `cameras_models` (ligne "Modele" de
  l'identification, objectif "<reference> - <objectif>" par canal) ;
  multi-capteurs = UN appareil par disposition complete (1 + 4 : 5 canaux =
  1 appareil, 10 = 2) ; un deplacement ne commande rien ; camera deplacee :
  objectif deduit de SON modele, jamais d'objectif par defaut.
- Comptage du materiel (`cameras_models.devices`, aussi rendu par l'API dans
  `devices` et affiche dans la fiche projet "Compte au dossier") : modele
  multi-capteurs de l'emplacement = 1 appareil par disposition ; objectifs
  d'un multi-capteurs groupes ; un PTZ generique (ou sans objectif) avec des
  fixes hors multi-capteurs = UNE "camera multi-capteurs 1 PTZ + n fixes
  (modele a definir)" (saisie canal par canal) ; sinon un appareil par canal.
- Suivi des deplacements (`build_chains`, planche apres le plan d'ensemble
  s'il y a des deplacements) : enchainements D1, D2... dans l'ordre des
  travaux (tete = nouvel appareil ou deplacement simple, puis chaque camera
  deposee reposee a l'etape suivante), un tableau par enchainement : etape,
  emplacement, pose (camera, IP ACTUELLE, modele, provenance), depose (IP
  actuelle), devenir (etape suivante, stock). Permutation (A chez B, B chez
  A) signalee : stockage provisoire. Chaque fiche rappelle "Enchainement Dn -
  etape k sur N" et la planche du suivi ; l'identification porte la camera
  reposee et son IP ; le recapitulatif liste les deplacements avec les IP.
  Ordre et numerotation des planches (`order_by_chains`, dans `collect`) :
  priorite, MAIS un enchainement reste groupe dans l'ordre des travaux (le
  lieu ou une camera est deposee est suivi du lieu ou elle est reposee), au
  rang de son membre le plus prioritaire ; reperes C1..Cn attribues apres ce
  regroupement (renvois removed_by / reused_by mis a jour).
  Sommaire de la couverture : pages relevees a la premiere passe
  (`Doc.new_page(mark)`). Pas de fleche dans les textes : Barlow n'a pas le
  glyphe.
- Reemploi : planche du projet qui remplace "a deposer, reemployee en Cn"
  (sinon "retour au stock") ; planche du projet qui reinstalle "Reemploi
  d'une camera existante deposee par Cn" ; projet hors du dossier cite par
  son nom. Quantitatif : deplacements "dont n reemploi(s)", deposes = retour
  au stock seulement (une camera reemployee n'est pas comptee deux fois).
- Derniere planche avant les annexes : "Cameras neuves a acheter"
  (`purchase_rows` / `pages_purchase`) : une ligne par appareil identique
  (marque, reference, configuration, quantite, emplacements Cn, fiche
  technique), total ; meme comptage que le quantitatif (multi-capteurs = 1
  camera, deplacement / reemploi = rien a acheter).
- `datasheets=1` (case "Joindre en annexe les fiches techniques") : planche
  intercalaire "Annexes" (A1, A2... par ordre d'apparition, pages) puis les
  PDF du constructeur joints tels quels (pypdf, requirements.txt) ; renvoi
  "fiche technique en annexe An" dans le materiel et le quantitatif. PDF
  illisible : ecarte. Les pages jointes ne portent pas de cartouche (N =
  planches du dossier).
- Fonds de carte : orthophoto IGN WMTS (data.geopf.fr, sans cle) telechargee
  par le SERVEUR (8 en parallele, 8 s), cache `uploads/tiles_cache/ign_ortho`
  (180 j, hors git), JPEG dans le PDF (~1,5 Mo pour 5 emplacements). Tuile
  indisponible : fond gris et mention sur la carte, le dossier sort quand meme.
- Tests : `tests/test_cameras_dossier.py` (tuiles remplacees par une image unie).

## Dossier des cameras (releve de l'existant, positions d'origine des PTZ)

Bouton "Dossier cameras" de la carte, ADMINS COCKPIT SEULEMENT
(`_is_cockpit_admin` : role admin ou super admin ; un groupe qui a la page
Cameras n'y a pas droit, bouton absent du gabarit et routes en 403). Demande
de Ludo du 19/12/2026 (d'abord PTZ seules, puis toutes les vues avec filtres).
- Une planche par VUE = canal actif d'un appareil actif hors piste (la plupart
  des appareils ont une vue PTZ et 1 a 4 vues fixes). Tri naturel par nom
  d'appareil puis canal ; repere = numero d'appareil, "appareil.canal" si
  l'appareil a plusieurs canaux (12, 14.2...). Vue micro (angle de vue de la
  vue en orange si PTZ = position d'origine, bleu-vert si fixe ; autres vues du
  meme appareil en pointille ; appareils voisins en gris), vue macro,
  derniere capture du canal (vignette `_latest`, datee), identification (IP,
  modele, site, usages, "1 PTZ + 4 fixes", GPS, DMS, Lambert 93), "Autres
  vues de l'appareil" (canal, optique, fiche ou "hors dossier"), presets de
  vue des PTZ (numero + nom, presets de fonction Hik exclus comme partout).
  Couverture (avec la selection en clair), plan d'ensemble (une pastille par
  appareil a moins de 30 km du circuit), index 26 lignes par planche.
  Charte et outils de `cameras_dossier.py` (Doc, tuiles IGN), rendu dans
  `cameras_releve_dossier.py` (ne contacte jamais une camera). Titre par
  defaut selon la selection (PTZ seules, fixes seules, ou mixte).
- Filtres CUMULABLES (`_rel_facets` / `_rel_targets`) : ET entre familles, OU
  dans une famille, famille sans case cochee = pas de filtre. Familles :
  type de vue (optique du canal mobile / fixe), liaison (4G = IP publique,
  `is_cellular`), site, groupe (group_path sans "ACO -->"), marque, usage du
  canal (LAPI, detection, analyse IA, aucun), angle de vue (dessine / a
  dessiner). `GET ?facets=1` donne les choix avec leur nombre de vues ;
  `POST {dry: true, filters}` le nombre retenu (affiche en direct).
- AUCUNE CAMERA NE BOUGE : decision de Ludo, pas de capture par preset (plus
  de 1 000 mouvements visibles des operateurs SeeTec). Les presets sont LUS
  (`_view_presets`, verrou piste de `make_hik_camera`), memorises dans
  `cameras_ptz_presets` (`_id` = "<camera_id>:<canal>", presets, at, error) :
  camera injoignable = dernier releve, date (etat "stale") ; jamais lue =
  "none" ; marque non pilotable (Uniview) ou sans profil = "nocontrol".
- Option "Nouvelle capture de chaque vue juste avant" (`_rel_capture`) : une
  capture ne fait pas bouger la camera (une PTZ est prise la ou elle est) ;
  un appareil a la fois par thread, ses canaux l'un apres l'autre, reservation
  `_device_acquire` comme la capture de masse. Pour des PTZ en position
  d'origine, rappeler d'abord le preset voulu (le 19/12/2026 Ludo a fait
  rappeler le preset 1 de toutes les PTZ par script, puis capturer).
- Tache de fond : `POST /api/cameras/releve-dossier {filters, capture, title,
  subtitle, indice, author, role}` (409 si deja en cours, 404 si aucune vue),
  `GET` = progression (phases captures / presets / tuiles / pdf, liste des
  echecs), PDF ecrit dans `uploads/camera_dossiers/dossier_cameras.pdf` (hors
  git, .tmp puis renommage), servi par `GET /api/cameras/releve-dossier.pdf`
  (`?dl=1` = telechargement). Un seul dossier garde : le dernier genere.
  Journal `cameras_audit` action `dossier_cameras` (filtres en clair).
- Mesures du 19/12/2026 : 133 PTZ seules = 93 s, 141 planches, 30 Mo ; 469
  presets, 8 a 9 cameras non lues (2 Uniview, 4 injoignables, 4G en veille).
  Toutes les vues : 469 vues sur 319 appareils. Au-dela de 200 planches,
  JPEG plus compresses (`QUALITY_BIG`) ; captures 800 px.
- Noms de presets tronques ("Rue de Laign", "Bretelle 6 &am") : ils le sont SUR
  la camera (SeeTec y ecrit le nom encode URL, la camera limite la longueur).
  Rien a corriger cote Cockpit.

Catalogue des modeles (`cameras_models.py`, collection `cameras_models`,
bouton "Modeles" de l'en-tete) : `{brand, ref, match (motif reconnu dans le
modele des cameras reelles, le plus long l'emporte), multi, note,
lenses[{k, label, optics, fov, range, count}], datasheet{name, size, at, by}}`.
Routes `GET/POST /api/cameras/models`, `PUT/DELETE /api/cameras/models/<id>`
(409 : modele utilise par un projet, ou objectif retire encore utilise),
`POST/GET/DELETE /api/cameras/models/<id>/datasheet` (multipart `file`,
signature %PDF verifiee, 25 Mo, fichier `uploads/camera_models/<id>.pdf`
hors git, ecrit via .tmp). Cle d'objectif `k` unique dans le catalogue,
gardee a la modification (un nouvel objectif recoit `m<hex>`) : c'est elle
que portent les canaux en projet (champ `model`). Catalogue initial pose UNE
fois (marqueur `cameras_meta {_id: "models_seeded"}` : vide par choix, il ne
se remplit pas), cles de l'ancienne table LENSES. Valeurs : ouverture
horizontale et portee DORI "Observer" (63 px/m) des fiches techniques
fournies le 21/10/2026 ; PTZ au grand angle, portee "Observer" ramenee a la
focale mini (tele x focale mini / focale maxi).
- DS-2DP7D836 (1 + 4) : PTZ 59 deg / 48 m ; 4 objectifs fixes 106 deg / 30 m
  (fiche : 22 m ; portee harmonisee a 30 m a la demande de Ludo le
  21/10/2026, aussi appliquee en base aux canaux 2 a 5 deja dessines des
  1 + 4 et aux objectifs "2dp-pano" des cameras en projet).
- DS-2SF8C442 (1 + 1) : PTZ 59 deg / 28 m ; panoramique 190 deg / 31 m.
- iDS-2CD7A87G0 (modele de base de TOUTES les fixes) : 2,8 mm 100 deg / 37 m ;
  12 mm 44 deg / 81 m.
- DS-2CD63C5G1 (360) : plafond 360 deg / 11 m ; mur 180 deg / 11 m.
- PTZ generique : 59 deg / 50 m.
Objectif d'un canal (`lensKeyFor` de cameras.js = `cameras_models.lens_key`) :
choisi (canal en projet : champ `model`), sinon deduit du modele de
l'appareil par le motif du catalogue (rang du canal dans la disposition :
canal 1 = PTZ, autres = objectifs), sinon par l'optique (`FALLBACK` : fixe =
bullet-wide, mobile = ptz, s'ils existent encore). Il donne le cone par defaut. Selecteur "Modele / objectif" du
volet : applique ouverture et portee (direction gardee) ; enregistre pour un
canal en projet, session seulement pour une camera reelle. Verrou (cadenas,
memorise par poste, actif par defaut) : ouverture et portee figees, plus de
poignee d'ouverture, la poignee pleine ne fait que tourner le cone. Le pin se deplace en le glissant pendant que son volet est ouvert.

Telephone (<= 820 px) : barre du bas `.mobile-bottom-nav` de style.css
(Liste, Carte, "+" Ajouter, Filtres avec pastille du nombre de filtres
actifs, Identifiants) ; boutons du haut masques ; seule la recherche reste en
haut, les 4 filtres s'ouvrent en volet ("Filtres", par-dessus la carte en
mode carte) ; la carte prend toute la hauteur.

## Etat reseau

`GET /api/cameras/reachability` : connexion TCP au port de chaque appareil
actif HORS PISTE, sans identifiant, 48 en parallele, resultat garde 60 s par
IP. Meme principe que les voies de la page LAPI (`anpr._reachability`). Une
seule vague de tests a la fois (`_probe_lock`, pris SANS attendre) : une page
qui arrive pendant une vague rend tout de suite le cache, eventuellement
incomplet, au lieu de bloquer un thread Waitress ; `loadReach` de cameras.js
redemande alors les appareils actifs sans resultat (4 s, 5 fois au plus).

Threads Waitress : `threads=16` (app.py, 4 par defaut avant le 19/12/2026).
Capture, presets, test et masques attendent la camera dans le thread de la
requete (4G : jusqu'a ~1 min 40) ; 4 attentes figeaient tout Cockpit.

Ecritures sur les canaux : `_update_channel` (optique, angle de vue) ne
modifie que les champs du canal vise (`channels.$[c]`, filtre sur `no`) ;
le test de connexion n'ajoute que les canaux detectes (`$push`, filtre
`channels.no $nin` contre les doublons). Avant, le tableau entier lu au
debut etait reecrit : deux ecritures proches (F puis Entree dans le
configurateur, test 4G d'une minute) s'effacaient. L'enregistrement de la
fiche (`PUT /api/cameras/<id>`) reecrit tous les canaux, mais SOUS CONDITION
que `channels` soit encore celui lu (sinon relecture et nouvelle fusion, 5
essais, puis 409) ; la fiche n'envoie l'optique d'un canal que si elle a ete
changee dans la fiche (`S.draftOptics`), sinon celle enregistree (par le
configurateur pendant que la fiche etait ouverte) est gardee.

## Etat des cameras (releve historisee, alerte hors ligne)

`cameras_health.py`, lance toutes les 2 min par la tache planifiee "Cockpit -
Etat cameras" (`scripts/cameras_health.bat`, installee par
`scripts/install_cameras_health_task.ps1`), JAMAIS dans le process Flask.
Connexion TCP au port web de chaque appareil ACTIF, sans identifiant ni
requete ; cameras de PISTE exclues (pas meme une connexion, comme l'etat
reseau live de la page depuis le 19/12/2026). Aucun mot de passe lu : la
tache n'a pas besoin de COCKPIT_CAMERA_KEY. Verrou `logs/cameras_health.lock`,
journal `logs/cameras_health-AAAAMMJJ.log`, `--dry-run`.

- Hysteresis (`next_state`) : hors ligne apres `KO_CONFIRM` = 2 releves en
  echec (`KO_CONFIRM_CELL` = 3 pour une 4G, sondee 2 fois avec 8 s de delai),
  `since` = derniere reussite ; en ligne au premier succes. Premiere releve
  d'un appareil = etat pris tel quel, sans changement (pas d'alerte en masse
  a l'installation).
- `cameras_health` (`_id` = camera_id) : `ok`, `since`, `fails`, `raw_ok`,
  `first_seen`, `last_ok_at`, `last_check_at`, `cellular`, `lapi_last_at`
  (derniere plaque de `hik_anpr`, index `camera_path` + `event_dt`). Appareil
  supprime / desactive / reclasse piste : document retire.
- `cameras_health_log` : changements d'etat confirmes (TTL 400 j) ;
  `availability(db, id, heures)` en tire la disponibilite.
- Page Cameras : bulle du point d'etat "hors ligne depuis HH:MM (duree)"
  (`/api/cameras/reachability` ajoute `health_ok` / `since`), et en tete de
  la section Historique de la fiche : etat, disponibilite 24 h / 7 j, nombre de
  coupures sur 7 j, derniere plaque lue (`GET /api/cameras/<id>/health`).
- Centrale d'alerte : type `camera_offline` ("Cameras - camera hors ligne",
  `camera_alerts.py`, branche dans `alert_engine.HANDLERS` comme les balises).
  Ne sonde rien, lit `cameras_health`. Params (JSON, defauts proposes par
  l'admin) : `after_min` 10, `sites`, `camera_ids` ([] = toutes),
  `include_cellular` true, `notify_back` false, `lapi_silence_min` 0 (LAPI
  qui repond sans lire de plaque depuis N min), `stale_min` 10 (releve plus
  vieille = tache arretee : AUCUNE alerte sur un etat perime). Une alerte par
  coupure (etat `cockpit_alert_engine_state._id = "camera:<slug>"`), dedup
  `camera-offline-<id>-<since>`, position depuis la couche `titan.cameras`.
  Mode `banner` conseille.
- Tests : `tests/test_cameras_health.py`.

## Programmation des alertes du nouveau musee

`scripts/cameras_programmer_musee.py` (simulation par defaut, `--apply`,
`--ip`, `--nuit HH:MM-HH:MM`, `--restaurer <ip>`). Site "Musee M24" hors
"Old musee" / "TimeLapse", Hikvision. Choix lu sur la camera :
- intrusion (`/ISAPI/Smart/FieldDetection/<n>` en 200 : iDS-2CD7146G2, canal
  fixe de EXT 20) : cible humain, zone 1 = image entiere, planning camera
  24 h/24, planning REEL dans Cockpit : groupe de detection "Musee", cree EN
  PAUSE. Cote Cockpit AVANT la camera (chemin `/musee-<nom>`, usage
  fielddetection, groupe) : un chemin inconnu du recepteur = canal arme.
- mouvement (bi-spectres HM-TD : `isSupportFieldDetection` false ; canal
  thermique = celui qui repond a `/ISAPI/Thermal/channels/<n>/fireDetection`,
  le 2 sur tout le parc meme quand SeeTec nomme le 1 "Thermique") : grille
  entiere, planning ECRIT SUR LA CAMERA (`--nuit`) car le recepteur
  n'applique les groupes qu'aux intrusions.
- Adresse d'envoi n. 1 -> `192.168.254.35:8000` (adresse des cameras en
  service, 119 / 120 et 037), auth none. Les firmwares recents envoient un
  `heartBeat` impossible a couper (5 a 60 s) : 60 s. Le recepteur ne le
  stocke pas en alerte : `hik_heartbeats` {_id: chemin, last_at} seulement,
  repris par `cameras_health.py` (`hb_last_at`) ; l'alerte camera_offline
  signale son ABSENCE (`heartbeat_silence_min`, 5 par defaut) : "CAMERA
  MUETTE" si la camera repond au TCP, une seule "RECEPTEUR CAMERAS MUET" si
  plus aucune camera en ligne n'en envoie. Thermiques HM-TD et EXT 20 : pas
  de heartBeat, seulement l'alerte hors ligne.
- Programme le 20/12/2026 : 31 canaux en intrusion (groupe "Musee", en
  pause), 38 thermiques en mouvement 22:00-08:00. C07 (DS-2TD1228T) ignoree :
  aucun canal ne repond a `/ISAPI/Thermal/.../fireDetection`.
- Pieges verifies : le `<enabled>` d'une zone d'intrusion reste false a la
  relecture (aussi sur la 120 qui alerte), seul l'interrupteur general compte.
  Sauvegardes XML avant ecriture : `logs/cameras_programmation/<ip>/`.

## Import SeeTec

`scripts/import_cameras_seetec.py <InstallationConfiguration.xlsx> [--apply]`
(TITAN_ENV=prod, COCKPIT_CAMERA_KEY chargee). Une ligne source = un canal,
regroupe par IP ; numero de canal = ordre dans l'export (verifie sur
10.34.1.171 : capture du canal 4 = vue des intrusions /portehoux). Un profil
par couple utilisateur / mot de passe (reconnu par dechiffrement aux imports
suivants), fusion par IP en conservant `_id`, chemin, et tout reglage de canal
saisi dans Cockpit (`fusionner_canaux` : usages, angle de vue, optique ; canal
reconnu par son nom, sinon par son numero ; canal absent de l'export garde).
SeeTec reste maitre de : nom, activation du canal, site, `group_path`, modele,
firmware, profil d'identifiants. Import initial
du 09/10/2026 : 329 appareils / 546 sources, 12 profils, 8 appareils hors
export conserves. L'export contient les mots de passe en clair : ne pas le
laisser trainer.

## Pieges

- `GET /api/cameras` (TABLEAU d'appareils) est reserve aux admins (blueprint
  `cameras_bp`). Capture de la main courante (`/api/pcorg/camera-capture`) :
  `cameras.capturable_doc` (meme filtre que le selecteur, sinon 404) puis
  `cameras.capture_to`. Le selecteur de camera de la main courante (pcorg.js) lit
  `GET /api/pcorg/cameras` (app.py, droits "user" comme la capture) :
  `cameras.capture_camera_list()` = actives, marque pilotable, profil
  d'identifiants, hors piste, avec `lat`/`lon` pris dans la couche carto
  `cameras` (FeatureCollection, propriete `IP`). Vignettes :
  `/api/pcorg/cameras/<id>/snapshot`. Une camera absente de la carte reste
  proposee, apres les autres (ordre alphabetique).
  Avant les plus proches : les cameras dont un canal actif COUVRE la fiche
  (`views` de `capture_camera_list` = angles de vue dessines ; point a moins
  de `range` et dans `fov/2` de `az`, `camCoveringView` de pcorg.js), avec
  la pastille "Couvre la fiche" (+ "position de repos" pour une PTZ) et la
  vignette de CE canal ; le clic capture ce canal (`channel` envoye a
  `/api/pcorg/camera-capture`). Position : couche par IP, sinon position
  manuelle de la page Detection.
- `/api/cameras-list` (centrale d'alertes) ne liste que les appareils qui ont
  un `camera_path` (+ chemins LAPI) : sans chemin, aucun evenement n'arrive.
- Le recepteur (`E:\TITAN\production\PCA\SCRIPTS\ecoutehik2.py`, service
  NSSM `HikRecepteur`) est hors depot ; `cockpit_dispatch.py` y resout les
  noms de cameras via `cockpit_cameras.camera_path`.
