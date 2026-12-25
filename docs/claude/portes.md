<!-- Extrait de CLAUDE.md (racine du repo). Charge a la demande. -->

## Portes : page operateur `/doors`, mur TV `/portes-mur` (`portes_etat.py`)

Menu : « Portes » est dans **Surveillance** (outil operateur), « Mur portes » dans **Ecrans TV**. `/doors` est une page Cockpit standard (`_sidebar.html`, `app-header`, `app-footer`, theme clair de `style.css`, `doors.css` limite a `.pt-page`) ; seul `/portes-mur` a le style TV sombre.

Un seul calcul, `portes_etat.py` (pur, `db` en argument, comme `presents_etat.py`), trois usages :

| Usage | Route | Contenu |
|---|---|---|
| Page operateur (user) | `/doors?event=&year=` (obligatoires) (+ `porte`, `jour`, `a`, `vue=bilan` en lien direct) | Direct (60 s), Rejeu (jour + quart d'heure), Bilan RETEX ; analyse detaillee d'UNE porte |
| Mur TV (manager, afficheur) | `/portes-mur?event=&year=` (obligatoires ; + `jour`, `a` pour rejouer) | vue generale + alertes, aucune interaction ; dans `PAGES_AFFICHEUR` avec `/api/portes/etat`. **Meme contrat que `/terrains` et `/general_stat`** : `event` / `year` poses par le portail TITAN sur l'URL de l'afficheur, 400 s'il en manque un, passes tels quels au gabarit (`var EVENT` / `var YEAR`) puis a chaque appel d'API |
| API | `GET /api/portes/etat` (`vue=tv` : sans series ni fiches), `/api/portes/bilan`, `/api/portes/editions` | `etat` et `bilan` : `event` et `year` obligatoires (400 sinon), comme `/api/terrains/fill` |

### Page operateur : navigation et analyse complete (25/10/2026)

- Menu « Portes » : ouvre la page dans l'ONGLET COURANT (`sidebar.js` `ouvrirPage(chemin, memeOnglet)`), les autres raccourcis restent en nouvel onglet.
- Selecteur d'edition dans l'en-tete (`/api/portes/editions` + celle de l'URL, marquee « sans controle live »), commun a Direct / Rejeu / Bilan ; changer recharge `/doors?event=&year=` (+ `vue`). Edition sans archive : carte « Aucune donnee... » avec les editions disponibles en liens.
- Legende des couleurs (modes et charge) en bas de page, toutes vues. « N-1 tous sens » masque par defaut dans le graphe (clic sur la legende).
- ANALYSE COMPLETE d'une porte (`#vue-porte`, `?porte=&focus=1`) : bouton « Analyse complete » du detail (Direct / Rejeu) ou nom de la porte dans le Bilan. Choix de la porte, d'un jour ou de toute l'edition. Contenu : l'etat a l'instant (jour du Direct / Rejeu) + `GET /api/portes/porte?event&year&porte[&jour[&a]]` (`portes_dossier.dossier`) : passages (enfants, accredites, vehicules), familles de statuts HSH (`FAMILLES` : doubles scans 111-124, entrees sans sortie 133, titres refuses, ouvertures manuelles 51/61-66/175 dont forces 63, liberations annulees 134, checkpoint hors ligne 107), motifs exacts par sens, series horaires, tableau par appareil, billets (`utid`) refuses 3 fois ou plus, refus par support (`coding_label`) et profil (`type_scan`), validations hors ligne (`validated=1`). Taux de refus = (doubles + titres) / tous les scans ; 133 et 107 sont des passages. ~0,1-0,3 s (edition entiere).

Sources : `live_frequentation.find_sources` (archive `hsh_archive_tx_*` ou direct `hsh_transactions_agg`, fenetre course −10 j / +3 j pour les DONNEES ; le direct est retenu si le live-controle a ete active entre course −300 j et course +3 j), structure HSH (`live_scan_units.structure_maps` / `classify_gate` : porte = gate de l'Area enceinte), refus (`hsh_erreurs` / `hsh_archive_erreurs_*`), `door_security` (bible + planning), `timetable` (vignettes), `pcorg` (fiches).

### Mesure (archives 2026, 24H MOTOS / GPF / SUPERBIKE)

- **En live, 100 % des passages ont un sens** (Entry/Exit de l'Area traversee). Le sens « Autre » de l'import Excel 2024 n'existe plus.
- **Aucune porte de l'enceinte n'a de mode fixe** : ~50/50 entrees/sorties sur une edition. Le mode bascule dans la journee par **reaffectation des appareils** (Porte Nord pietons, GPF dimanche : 2 % de sorties et 10 appareils en entree a 9 h, 96 % de sorties et 11 appareils en sortie a 14 h). A sens unique : parkings, musee, quelques portes vehicules.
- Debit d'un appareil (p99 par 5 min) : PDA ~790/h en entree, ~1 020/h en sortie ; tripode ~820/h en entree, ~900/h en sortie. Les constantes restent celles du detecteur (tripode 900, PDA 650).
- Refus : 3 a 7 % des scans d'une porte (Porte Nord bis 15 %, Porte Nord vehicules 10 %).

### Regles

- **Mode** sur 15 min glissantes : entree si sorties < 20 %, sortie si > 80 %, mixte entre les deux. Moins de 10 passages : le sens des appareils decide (`calme`). Aucun passage depuis 30 min : `fermee`. Chaque appareil recoit son sens (E, S, ES) sur la fenetre.
- **Capacite par sens** : un appareil compte dans un sens **au prorata de ses passages** dans ce sens. Entree : la charge qui compte est celle de la **securite** (agents prevus × 350/h, `door_security`) quand la porte a des postes, sinon celle des appareils en entree. Sortie : appareils en sortie, jamais la securite.
- **Accueil aux tripodes** (25/10/2026, choix de l'exploitation : AFFICHE, jamais dans la charge) : postes ACCUEIL de la bible positionnes aux tripodes (`door_security._is_tripode_accueil` : « tripode » dans le positionnement / l'affectation ou `mission_tripodes`), HORS chef de poste (« Chef » dans l'affectation), rattaches a la porte par `match_gate`, agents prevus `accueil_surete = "A"` du planning (`staffing_accueil`). Un agent d'accueil tient `ACCUEIL_TRIPODES_PAR_AGENT` = 3 tripodes : `tripodes_sans_accueil` = tripodes ouverts au-dela (badge orange). GPF 2026 : Porte Nord pietons 1203 (le chef 1202 exclu), Nord bis 1204, Panorama 1252, Est 3304. Bilan : colonne « Accueil tripodes max ».
- **Contre-sens** (regle d'exploitation, 25/10/2026) : une porte garde TOUJOURS au moins un appareil dans l'autre sens (en entree, un tripode en sortie, ou un agent PDA sans tripode ; en sortie, un PDA ou un tripode en entree). `contre_sens(p, end, mode, ...)` lit 60 min (`CONTRE_SENS_FENETRE_MIN`) : appareils majoritairement dans l'autre sens, a defaut le plus oriente ; `manquant` si aucun alors que le flux principal depasse 300/h (badge « rien en sortie »). Porte mixte : sans objet. Le tripode garde en sortie N'A PAS besoin d'accueil : `tripodes_flux_principal` = tripodes ouverts moins ceux du contre-sens, base de `tripodes_sans_accueil` (10 tripodes, 3 agents = 9 tenus + 1 en sortie : rien ne manque).
- **Niveau** : seuls les sens autorises par le mode ET au-dessus de 300/h comptent (`sens_critique`) — 3 sorties sur un appareil d'entree donnaient 204 %. Vigilance 80 %, saturation 100 %, `saturation_prevue` si la prevision 60 min atteint 100 % a la capacite PREVUE (fin de vacation).
- **Passages valides** : `compter()` lit `entrees_valides` / `sorties_valides` (collecteur depuis le 25/10/2026, statuts 0, 107, 133) ; sinon refus par sens de l'archive des erreurs (`live_scan_units.valid_counts`), au prorata a defaut. ⚠️ `entrees` / `sorties` des tranches comptent les refus : ne jamais les lire comme des passages.
- **Sorties = borne basse** a l'exode (controle leve) : 24 483 sorties scannees pour 100 951 entrees le dimanche du GPF 2026.
- Creneaux 15 min de ce module **etiquetes a leur DEBUT** (l'import Excel l'est a sa fin, converti a la lecture du N-1). Tout en heure de Paris naive ; `tranche` est deja l'heure de Paris.

### N-1 et prevision

`charger_n1` : la meme porte (`norm_porte`), edition N-1 decalee d'un nombre entier de semaines (`decalage_n1`). Sources dans l'ordre : archive live N-1 (5 min, par sens, des 2027 pour N = 2027), `historique_controle{complet}` (15 min, par sens), `historique_controle{portes}` (horaire, **tous sens confondus** → `portes_total`).

Prevision = debit courant × rapport N-1 futur / maintenant, borne a ×3, N-1 >= 120/h (methode du detecteur). ⚠️ **Aucune prevision sur un N-1 `portes_total`** : sa vague de sortie a l'exode passait pour une ruee a l'entree (27 000/h a 16 h sur la Porte Nord). Le graphe l'affiche a part (« N-1 tous sens »). En 2026, la plupart des editions n'ont donc pas de prevision ; elle arrive avec les archives 2026 comme reference.

### Signaux

`pda_renfort` : un PDA hors UAM scanne sur une porte qui a eu des tripodes dans la journee (debordement). `uam` : appareils vus sur la gate UAM. Fiches : `pcorg` flux / securite du jour dont le texte contient tous les mots distinctifs de la porte (`door_security._tokens`), la porte la plus specifique seulement. Vignettes : celles dont le lieu ou l'activite designe une porte (`match_gate`, ex. « Bascule controlee - Tribune 08 PANORAMA ») et le programme general.

### Bilan RETEX

Par jour et par porte : entrees, sorties, vehicules, pics 15 min, minutes par mode, charge securite max et temps au-dessus de 100 % (seulement au-dessus de 300/h : la nuit, 1 agent de garde donnait 122 % a 1 h), agents max, temps de renfort PDA, refus. ~0,4 s pour une edition.

⚠️ Les charges de securite au-dessus de 200 % (Porte Nord, Porte Est le dimanche matin) viennent du **planning**, qui ne reflete pas les renforts reels (cf. `alertes.md`). Ce n'est pas un defaut de calcul.

### Autres corrections liees (25/10/2026)

- `door_saturation_forecast` (mode scan) : capacite **dans le sens surveille** (appareil au prorata de ses entrees), debits en **passages valides** (live et N-1 archive).
- `/api/live-controle/debit-gates` : la « derniere heure » comparait un vrai UTC a `tranche` (heure de Paris etiquetee UTC) et additionnait 3 h l'ete. `active-checkpoints` : jour a minuit heure de Paris.
