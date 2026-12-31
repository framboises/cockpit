"""Blocs des quatre pages operationnelles de la montre.

Fonctions pures et lectures Mongo, `db` toujours passe en argument. Aucun
import de Flask, ni de app, meteo ou traffic : ces trois modules importent
app, et un import en retour ferait un cycle. Le calcul du trafic et de la
meteo vit dans trafic_etat et meteo_etat, sans Flask, precisement pour cela.

Chaque constructeur rend un dictionnaire compact ou None. Il ne leve jamais :
l'appelant met le bloc a null et les autres pages restent servies.
"""

import logging
from datetime import datetime, time, timedelta, timezone

import meteo_etat
import pcorg_summary
import presents_etat
import trafic_etat
import watch_peaks
import watch_state

logger = logging.getLogger(__name__)

# Six axes par sous-page, trois sous-pages : au-dela, le poignet n'est plus
# le bon outil et le detail se lit sur le mur. Aucun releve Waze observe en
# base n'approche ce plafond (13 axes surveilles en aout 2026) ; il n'existe
# que pour qu'une reconfiguration cote operateur ne puisse pas faire enfler
# le payload sans que personne ne s'en apercoive.
MAX_AXES = 18
AXES_PAR_SOUS_PAGE = 6

# Drapeaux d'alerte poses sur un axe, combinables : un meme axe peut porter
# un accident ET un bouchon. Miroir exact de TraficView.mc (FL_*).
FL_ACCIDENT = 1
FL_BOUCHON = 2
FL_DANGER = 4

# Les quatre categories nommees sur la page, et leur cle dans le payload.
CATEGORIES_NOMMEES = (
    ("s", "PCO.Secours"),
    ("sc", "PCO.Securite"),
    ("tq", "PCO.Technique"),
    ("f", "PCO.Flux"),
)

# Repliees sur la ligne << + N (M) >>. Les compter a zero serait faux.
CATEGORIES_AUTRES = ("PCO.Information", "PCO.MainCourante", "PCO.Fourriere")

# Une fiche est close quand status_code vaut 10 (app.py:4808).
STATUT_CLOS = 10

# Niveaux de consigne du mur, replies sur l'echelle 0-3 de la montre.
NIVEAUX_CONSIGNE = {"vigilance": 1, "danger": 2, "critique": 3}

# Borne de la consigne. MeteoView la repartit sur TROIS lignes en FONT_XTINY
# (266, 250 et 225 px de corde au pire cas, vigilance et pluie affichees, soit
# environ 7,8 px par caractere) : la premiere porte les chiffres, les deux
# suivantes l'action. Au-dela de la corde, la vue coupe au mot.
CONSIGNE_MAX = 90

# L'action seule, sur ses deux lignes (250 + 225 px, soit 60 caracteres moins
# ce que perd la coupe au mot). Mesure par testCouperConsigneLongue... .
ACTION_MAX = 55

# Releves Waze perimes au-dela de cette duree : meme convention que
# MONGO_MAX_AGE_SECONDS (traffic.py). Passe ce delai, le MUR interroge Waze en
# direct ; la montre fait pareil par RELEVE_DIRECT, sinon elle rend
# `ac`/`z`/`vd` a None plutot qu'un compte fige qui semblerait a jour.
ALERTES_MAX_AGE = 300

# Repli du mur, pose par watch_api (ce module ne peut pas importer traffic) :
# RELEVE_DIRECT("trafic" | "alertes") -> liste fraiche, ou None.
RELEVE_DIRECT = None


def _releve_direct(flux):
    if RELEVE_DIRECT is None:
        return None
    try:
        return RELEVE_DIRECT(flux)
    except Exception as exc:
        logger.warning("watch_pages : releve Waze direct %s impossible (%s)", flux, exc)
        return None


def _epoch(moment):
    """Epoch UTC d'un datetime naif-UTC, convention pymongo."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp())


def _age_seconds(moment, now_utc):
    """Age en secondes d'un datetime naif-UTC ou conscient. None si `moment`
    est None -- ne jamais confondre << pas de donnee >> et << age zero >>."""
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return (now_utc - moment).total_seconds()


def _horodatage_le_plus_ancien(a, b):
    """Le plus ancien de deux horodatages Mongo (naifs UTC par convention).

    Meme principe que State.worstAgeSec cote montre : un seul horodatage
    connu suffit a dater le bloc, les deux absents rendent None. Prendre le
    PLUS ANCIEN (pas le plus recent) est ce qui garantit qu'un bloc n'est
    montre frais que si ses DEUX moities (routes ET alertes) le sont --
    sinon un flux fige silencieusement laisserait le bloc entier paraitre a
    jour tant que l'AUTRE flux, lui, continue d'arriver.
    """
    if a is None:
        return b
    if b is None:
        return a
    return min(a, b)


def _as_float(valeur):
    """Convertit en flottant avant transport. Rien ne garantit le type cote
    source (meteo_previsions peut porter un entier : vent nul, releve
    arrondi) et MeteoView.mc appelle .format("%.1f"/"%.0f") sur ces champs,
    une methode qui n'existe que sur Float en Monkey C -- un entier ferait
    tomber l'app ENTIERE au premier onUpdate, pas seulement cette page.
    app.py:1596 fait deja la meme conversion pour la meme raison, cote mur."""
    if valeur is None:
        return None
    return float(valeur)


def build_main_courante(db, event, year, now_utc=None):
    """Compteurs [en cours, terminees] par categorie. None si pas d'evenement."""
    if not event or year is None:
        return None
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    pipeline = [
        {"$match": {"event": event, "year": int(year),
                    "category": {"$regex": "^PCO"}}},
        {"$group": {"_id": {"cat": "$category",
                            "clos": {"$eq": ["$status_code", STATUT_CLOS]}},
                    "n": {"$sum": 1}}},
    ]
    comptes = {}
    for ligne in db["pcorg"].aggregate(pipeline):
        cat = (ligne["_id"] or {}).get("cat") or ""
        clos = bool((ligne["_id"] or {}).get("clos"))
        seau = comptes.setdefault(cat, [0, 0])
        seau[1 if clos else 0] = int(ligne.get("n", 0))

    bloc = {"t": _epoch(now_utc)}
    for cle, categorie in CATEGORIES_NOMMEES:
        bloc[cle] = list(comptes.get(categorie, [0, 0]))
    autres = [0, 0]
    for categorie in CATEGORIES_AUTRES:
        paire = comptes.get(categorie, [0, 0])
        autres[0] += paire[0]
        autres[1] += paire[1]
    bloc["o"] = autres
    return bloc


def build_trafic(db, now_utc=None):
    """Verdict global, comptes geofences et terrains les plus charges.

    La severite de chaque terrain est RECALCULEE par trafic_etat.severite_axe
    (double verrou du mur), pas lue depuis agreger_terrains()["severity"] --
    celle-ci vient de classify_congestion (ratio seul), qui n'est pas la
    regle que le mur applique a son panneau << Axes >>. Sans ce recalcul, la
    montre pouvait annoncer une degradation qu'aucun operateur ne voyait sur
    le mur, precisement la fausse alerte que le double verrou existe pour
    ecarter (cf. severite_axe).

    La liste `r` porte desormais TOUS les axes du panneau << Axes >> du mur
    (trafic_etat.axes_mur), un par itineraire Waze, parkings compris, et
    plus les quatre terrains agreges les plus charges. Deux defauts
    disparaissent d'un coup :

      - le verdict pouvait etre eleve sans qu'aucune ligne ne l'explique,
        quand la cause etait un parking -- `agreger_terrains` les exclut,
        `pire_severite_mur` les voyait. Verdict et liste sont maintenant
        calcules sur le MEME ensemble d'axes, par le meme code.
      - la severite affichee venait d'une somme de troncons que le mur ne
        montre nulle part. A itineraire egal, la montre et le mur affichent
        maintenant le meme chiffre.

    Chaque axe porte `fl`, un masque des alertes Waze POSEES DESSUS
    (trafic_etat.rattacher_alertes, seuil de 250 m mesure) : c'est ce qui
    permet de lire << l'accident est sur Panorama >> et plus seulement
    << il y a un accident quelque part dans le cercle >>. `fl` vaut None,
    jamais 0, quand les alertes sont perimees -- meme regle que ac/z/vd
    ci-dessous : un axe sans drapeau doit vouloir dire << rien sur cet
    axe >>, jamais << je ne sais pas >>.

    `ac`/`z`/`vd` dependent des ALERTES (waze_alerts), une collection
    DIFFERENTE de celle qui date le reste du bloc (waze_trafic). Sans garde
    separee, un collecteur d'alertes arrete rendait `ac`/`z` a 0 avec la
    date -- fraiche -- du seul flux routes : verdict FLUIDE affirme alors
    que la montre ignore purement et simplement les accidents. Passe
    `ALERTES_MAX_AGE`, ou si le document d'alertes manque, `ac`/`z`/`vd`
    valent tous `None` -- un verdict qui depend des accidents ne peut pas
    etre affirme quand on ignore les accidents. `t` devient le plus ANCIEN
    des deux horodatages (routes, alertes) : le bloc n'est frais que si SES
    DEUX MOITIES le sont, meme logique que State.worstAgeSec cote montre.
    """
    if now_utc is None:
        now_utc = datetime.now(timezone.utc)

    routes = trafic_etat.lire_routes(db)
    alertes = trafic_etat.lire_alertes(db)
    t_routes = trafic_etat.fraicheur(db)
    t_alertes = trafic_etat.fraicheur_alertes(db)

    def _frais(moment):
        age = _age_seconds(moment, now_utc)
        return age is not None and age <= ALERTES_MAX_AGE

    # Collecteur arrete : le mur continue avec un appel Waze direct, la montre
    # aussi. Sans cela elle restait sur le dernier releve quand le mur avancait.
    if not _frais(t_routes):
        directes = _releve_direct("trafic")
        if directes is not None:
            routes, t_routes = directes, now_utc.replace(tzinfo=None)
    if not _frais(t_alertes):
        directes = _releve_direct("alertes")
        if directes is not None:
            alertes, t_alertes = directes, now_utc.replace(tzinfo=None)

    if not routes and not alertes:
        return None

    # Un seul appel : le verdict et la liste doivent porter sur exactement
    # les memes axes, et `pire_severite_mur(routes)` recalculerait la meme
    # chose une seconde fois pour en rendre le max.
    axes = trafic_etat.axes_mur(routes)
    pire = max([axe["severity"] for axe in axes] or [0])

    alertes_fraiches = _frais(t_alertes)

    if alertes_fraiches:
        comptes = trafic_etat.compter_alertes(alertes)
        ac = comptes.get("ACCIDENT", 0)
        jm = comptes.get("JAM", 0)
        hz = comptes.get("HAZARD", 0)
        z = comptes.get("total", 0)
        # Des temps de parcours perimes ne permettent pas d'affirmer FLUIDE.
        # Un accident en zone, lui, suffit a dire CRITIQUE.
        vd = trafic_etat.verdict_global(comptes, pire)
        if not _frais(t_routes) and not ac:
            vd = None
        trafic_etat.rattacher_alertes(axes, alertes)
    else:
        # Collecteur d'alertes arrete ou document perime : ne JAMAIS rendre
        # un compte fige a zero, qui se lirait comme un calme operationnel
        # avere. C'est LA panne silencieuse que ce projet elimine partout
        # ailleurs -- une page qui parait calme parce qu'elle a cesse de
        # savoir.
        ac = None
        jm = None
        hz = None
        z = None
        vd = None

    # Ordre, du plus urgent au moins urgent :
    #
    #   1. les axes porteurs d'un ACCIDENT
    #   2. les axes porteurs d'une autre alerte (bouchon, danger)
    #   3. la gravite du trafic, decroissante
    #   4. les minutes perdues
    #
    # Un accident qui vient de tomber sur un axe encore fluide passe donc
    # devant un bouchon installe : c'est sur lui qu'on engage des moyens, et
    # il ne doit pas se retrouver en troisieme sous-page. Le second palier
    # existe pour la meme raison a un cran en dessous -- un axe signale par
    # Waze mais dont les temps de parcours n'ont pas encore bouge est plus
    # interessant qu'un axe dont on ne sait rien de particulier.
    #
    # Le tri se fait sur la GRAVITE, pas sur le ratio : deux axes de ratios
    # voisins peuvent tomber dans des paliers differents.
    def _cle_tri(axe):
        alertes_axe = axe.get("alertes") or {}
        accident = 1 if alertes_axe.get("ACCIDENT") else 0
        signale = 1 if any(alertes_axe.get(t) for t in ("JAM", "HAZARD")) else 0
        return (
            accident,
            signale,
            axe["severity"],
            axe.get("deltaSeconds") or 0,
        )

    ordonnes = sorted(axes, key=_cle_tri, reverse=True)

    resume = []
    for axe in ordonnes[:MAX_AXES]:
        if axe["parking"]:
            sens = "p"
        else:
            sens = {"in": "i", "out": "o"}.get(axe["direction"], "-")
        drapeaux = None
        if alertes_fraiches:
            alertes_axe = axe.get("alertes") or {}
            drapeaux = (
                (FL_ACCIDENT if alertes_axe.get("ACCIDENT") else 0)
                | (FL_BOUCHON if alertes_axe.get("JAM") else 0)
                | (FL_DANGER if alertes_axe.get("HAZARD") else 0)
            )
        resume.append([
            axe["nom"],
            sens,
            # SECONDES, pas minutes. La montre reprend le format du bloc
            # << Temps d'acces >> du cockpit (static/js/traffic.js:
            # formatTime/formatDelay) : "4m 20s", "45s", "+1m 30s". Des
            # minutes arrondies interdiraient ce format, et "24'" seul est
            # ambigu -- minutes ou secondes ? -- sur des trajets qui vont de
            # quelques dizaines de secondes a une demi-heure.
            int(axe["currentTime"] or 0),
            axe["severity"],
            drapeaux,
            # Retard en SECONDES, jamais negatif (max(0, ...) dans axes_mur).
            # Le cockpit l'affiche TOUJOURS, "+0s" compris, dans une pastille
            # coloree : sans lui, un axe fluide et un axe dont on ignore le
            # retard se ressemblent.
            int(axe.get("deltaSeconds") or 0),
        ])

    return {
        "t": _epoch(_horodatage_le_plus_ancien(t_routes, t_alertes)),
        "vd": vd,
        "ac": ac,
        "jm": jm,
        "hz": hz,
        "z": z,
        "r": resume,
    }


def _heure_courte(heure):
    """"17:00" -> "17h" ; None si l'heure est absente ou illisible."""
    try:
        return "%02dh" % int(str(heure).split(":")[0])
    except ValueError:
        return None


def _couper_au_mot(texte, maximum):
    """Texte borne, coupe a la derniere espace : un demi-mot ne dit rien."""
    if len(texte) <= maximum:
        return texte
    coupe = texte[:maximum + 1]
    espace = coupe.rfind(" ")
    return (coupe[:espace] if espace > 0 else texte[:maximum]).rstrip(" ,-—")


def _assembler(tete, action):
    """<< tete — action >>, l'action seule cedant a la borne CONSIGNE_MAX."""
    if not action:
        return tete
    prefixe = tete + " — "
    reste = CONSIGNE_MAX - len(prefixe)
    if reste < 12:
        return _couper_au_mot(action, CONSIGNE_MAX)
    return prefixe + _couper_au_mot(action, min(reste, ACTION_MAX))


def _texte_consigne(consigne, heure_actuelle=None):
    """Consigne horaire du mur, precedee de SON heure.

    La montre affichait << Rafales 62 km/h >> sous les rafales de l'heure en
    cours sans dire que les 62 km/h etaient prevus plus tard : les deux
    chiffres paraissaient se contredire.
    """
    texte = (consigne.get("texte") or "").strip()
    if not texte:
        return None
    heure = _heure_courte(consigne.get("heure"))
    if heure is None:
        return _couper_au_mot(texte, CONSIGNE_MAX)
    moment = "En cours" if heure == _heure_courte(heure_actuelle) else heure
    tete, _, action = (moment + " : " + texte).partition(" — ")
    return _assembler(tete, action)


def _texte_contrainte(contrainte, heure_actuelle=None):
    """Une contrainte du mur, ramenee a la consigne de la montre.

    Rend None quand il n'y a rien a dire : l'orage en simple << vigilance >>
    porte une consigne VIDE cote mur.

    `pic_heure` est la PREMIERE heure ou le seuil est franchi, pas celle du
    maximum (titan_shared, _premiere_heure) : d'ou << Des 17h : vent max
    45 km/h >>. Ecrire << 45 km/h a 17h >> etait faux une fois sur deux
    (222 heures sur 439 mesurees sur l'ete et l'automne 2026).

    Les CHIFFRES d'abord, l'action ensuite, et c'est l'action qui se coupe.
    """
    action = (contrainte.get("consigne") or "").strip()
    if not action:
        return None

    tete = (contrainte.get("libelle") or "").strip()
    unite = (contrainte.get("unite") or "").strip()
    if contrainte.get("cle") == "sol":
        # Pour le sol, `pic` est un CUMUL de pluie en mm alors que `unite` peut
        # valoir SWI : les accoler donnait << Sol 0.3 SWI >>, un chiffre faux.
        # Le couple coherent est valeur + unite.
        if contrainte.get("valeur") is not None:
            tete += " %g %s" % (contrainte["valeur"], unite)
    elif contrainte.get("pic") is not None:
        # %g plutot que str() : 45.0 s'ecrit "45", 30.5 reste "30.5".
        tete += " max %g" % contrainte["pic"]
        if unite:
            tete += " " + unite
    heure = _heure_courte(contrainte.get("pic_heure"))
    if heure:
        debut = ("En cours" if heure == _heure_courte(heure_actuelle)
                 else "Des " + heure)
        tete = debut + " : " + (tete[:1].lower() + tete[1:])
    return _assembler(tete, action)


def build_meteo(db, now):
    """Condense l'etat du mur. None si la source est injoignable.

    AUCUN SEUIL N'EST REINVENTE ICI. Le mur decide -- rafales, WBGT, orage --
    et redige la consigne en langage d'action ; la montre la repete. C'est ce
    qui garantit que le poignet et le mur ne se contrediront jamais.
    """
    try:
        etat = meteo_etat.etat_mur(db, now)
    except Exception as exc:
        logger.warning("watch_pages : etat meteo indisponible (%s)", exc)
        return None
    if not etat:
        return None

    actuel = etat.get("actuel") or {}
    pluie = etat.get("prochaine_pluie") or {}
    attendue = bool(pluie.get("attendue"))

    # LE MUR PRODUIT DEUX LISTES, ET IL FAUT LES DEUX.
    #
    # `consignes` ne se declenche qu'aux seuils hauts : rafale >= 60 km/h,
    # WBGT danger, orage avere, pluie >= 5 mm. `contraintes` couvre les
    # quatre decisions permanentes (vent, chaleur, orage, sol) et descend
    # jusqu'a la VIGILANCE -- rafale >= 40 km/h notamment.
    #
    # Ne lire que `consignes` creait un trou de 40 a 60 km/h : le mur
    # affichait << Vent -- vigilance -- pic 45 km/h a 17:00 -- surveiller
    # baches, signalisation, chapiteaux >> et la montre ne disait rien.
    # Constate le 17/08/2026 : rafale prevue a 44,8 km/h a 17h00, visible
    # sur le widget et le mur, absente du poignet.
    #
    # C'est exactement la contradiction que le commentaire ci-dessus
    # interdit. Aucun seuil n'etait reinvente -- mais la montre lisait la
    # mauvaise des deux listes que produit le mur.
    consigne = None
    niveau = 0
    for entree in etat.get("consignes") or []:
        rang = NIVEAUX_CONSIGNE.get(entree.get("niveau"), 0)
        if rang > niveau:
            niveau = rang
            consigne = _texte_consigne(entree, actuel.get("heure"))

    for contrainte in etat.get("contraintes") or []:
        rang = NIVEAUX_CONSIGNE.get(contrainte.get("niveau"), 0)
        if rang > niveau:
            texte = _texte_contrainte(contrainte, actuel.get("heure"))
            if texte:
                niveau = rang
                consigne = texte

    vigilance = etat.get("vigilance") or {}
    # `vigilance` fusionne bulletin brut + etat_vigilance() + niveau_vigilance() :
    # aucun des trois ne porte de cle "niveau". La couleur du jour, elle,
    # existe reellement (niveau_vigilance) -- on la reduit sur l'echelle du
    # mur, sans en inventer une pour la montre.
    couleur_jour = vigilance.get("couleur_jour")
    if couleur_jour in meteo_etat.ORDRE_COULEURS:
        vg = meteo_etat.ORDRE_COULEURS.index(couleur_jour)
    else:
        vg = 0

    # `t` doit dater la DONNEE, pas l'instant du calcul -- sinon le bloc parait
    # eternellement frais meme si le flux se fige. Le seul horodatage reel
    # qu'expose etat_mur est le run PIAF (prochaine_pluie.run_at) ; les
    # previsions horaires n'en portent aucun (meteo_etat._fraicheur_mur le dit
    # explicitement). Ce n'est donc qu'une verite partielle -- ca date la
    # pluie a venir, pas la temperature -- mais c'est la meilleure date
    # disponible, et mieux vaut ca qu'une date inventee. Sans elle, `t` reste
    # None : la montre doit pouvoir dire "je ne sais pas dater" plutot que de
    # mentir sur la fraicheur.
    horodatage = None
    run_at = pluie.get("run_at")
    if run_at:
        try:
            horodatage = _epoch(datetime.fromisoformat(str(run_at)))
        except (TypeError, ValueError):
            horodatage = None

    return {
        "t": horodatage,
        # Flottants forces AVANT transport : MeteoView.mc appelle
        # .format("%.1f"/"%.0f") sur tc/v/rf/pm, une methode qui n'existe que
        # sur Float en Monkey C. Rien ne garantit que meteo_previsions porte
        # un flottant (une vitesse de vent entiere y est parfaitement
        # legitime) -- sans cette conversion, un entier fait tomber l'app
        # ENTIERE au premier onUpdate, pas seulement cette page. Voir
        # app.py:1596, qui force deja un type pour la meme raison cote mur.
        "tc": _as_float(actuel.get("temperature_c")),
        "v": _as_float(actuel.get("vent_moyen_kmh")),
        "rf": _as_float(actuel.get("vent_rafale_kmh")),
        "pl": pluie.get("dans_min") if attendue else None,
        # Pluie en cours sans autre averse a l'horizon : pas de pic, on
        # transmet l'intensite mesuree au radar (pl vaut alors 0).
        "pm": _as_float(pluie.get("pic_mmh") if pluie.get("pic_mmh") is not None
                        else pluie.get("intensite_mmh")) if attendue else None,
        "cn": consigne,
        "cl": niveau,
        "vg": vg,
    }


def _epoch_du_pic(jour, heure_str):
    """Epoch UTC du releve qui a produit le pic du jour, pas l'instant du calcul.

    `_max_current_in_snapshots` ne rend que l'heure Paris formattee ("14h15"),
    pas le datetime brut du releve. On la recombine avec `jour` pour obtenir
    un horodatage reel : c'est precisement ce qui date LA DONNEE (le moment
    ou le compteur a fourni cette valeur), et pas simplement << maintenant >>.
    Si le compteur se fige, cet horodatage cesse d'avancer alors que `now`
    continuerait de tourner -- c'est l'ecueil deja rencontre sur le bloc
    meteo (tache 5).
    """
    if not heure_str:
        return None
    try:
        heures, minutes = heure_str.split("h")
        instant_paris = datetime.combine(
            jour, time(int(heures), int(minutes)), tzinfo=pcorg_summary.TZ_PARIS)
    except (TypeError, ValueError):
        return None
    return _epoch(instant_paris)


def _pic_multi_source(db, jour, location_id):
    """Plus haut pic de presents d'un jour donne, toutes sources balayees.

    Le direct (`data_access`) ne porte que les jours pas encore archives :
    un jour clos, dont l'admin a purge le direct, n'y laisse plus rien. Sans
    balayer aussi les archives, interroger un jour passe rendrait un pic
    absent alors que la donnee existe bel et bien -- ailleurs. Meme principe
    que `watch_peaks.peak_for_edition`, qui refuse deja de deviner depuis le
    nom de la collection : on regarde toutes les sources, sans a priori.
    """
    pic = None
    heure = None
    for collection in watch_peaks.snapshot_collections(db):
        valeur, h = pcorg_summary._max_current_in_snapshots(
            db, collection, jour, location_id)
        if valeur is not None and (pic is None or valeur > pic):
            pic = valeur
            heure = h
    return pic, heure


def _jour_semaine_aligne(jour_n1, jour_semaine_cible):
    """Recale une date de course N-1 sur le jour de semaine de la course N.

    `globalHoraires.race` (que `resolve_race_dt` privilegie) ne designe pas
    toujours la meme chose d'un millesime a l'autre : certaines editions y
    portent le DEPART, d'autres l'ARRIVEE -- documente dans CLAUDE.md pour
    24H MOTOS 2025 (arrivee, dimanche) contre 2026 (depart, samedi), et
    constate aussi sur 24H AUTOS. Comparer les dates telles quelles decale
    tout l'alignement d'un jour, de la pire maniere : le resultat reste
    plausible a l'oeil (un dimanche succede a un samedi sans rien
    d'absurde), donc l'erreur ne se voit pas.

    Le seul invariant qui ne depende pas de la convention de saisie est
    qu'un evenement annuel revient chaque annee le meme jour de semaine
    (meme principe que `scan_frequentation._normalize_race_dates`, qui
    resout le meme probleme pour la vue Frequentation du rapport scans).
    On ne corrige donc pas la date elle-meme, seulement son jour de
    semaine, au plus proche (ecart signe ramene dans [-3, +3] jours) --
    jamais de saut de plus de trois jours, qui trahirait autre chose qu'une
    simple confusion depart/arrivee.

    `resolve_race_dt` n'est PAS touchee : elle resout une edition a la
    fois et ne peut pas connaitre le jour de semaine de sa voisine, la
    normalisation est par nature une operation de paire. Ses fenetres de
    balayage de pic (+/-10 et +3 jours) tolerent de toute facon un ecart
    d'un jour sans consequence : rien n'a besoin d'etre elargi.
    """
    delta = (jour_n1.weekday() - jour_semaine_cible) % 7
    if delta == 0:
        return jour_n1
    decalage = delta if delta <= 3 else delta - 7
    return jour_n1 - timedelta(days=decalage)


def build_frequentation(db, event, year, now, location_id=None):
    """Pic de presents du jour, son heure, et le pic N-1 au jour EQUIVALENT.

    L'alignement N-1 se fait au decalage au jour de course, jamais a la date
    calendaire : c'est la convention de tout le cockpit (cf. CLAUDE.md,
    bloc affluence), et une edition ne tombe pas le meme jour du mois d'une
    annee sur l'autre. `resolve_race_dt` porte deja la garde sur l'annee et
    les alias historique_controle -- on ne la contourne pas.

    La date de course N-1 est en plus recalee sur le jour de semaine de la
    course N avant d'appliquer le decalage (voir `_jour_semaine_aligne`) :
    sans cela, une edition dont `globalHoraires.race` change de convention
    (depart / arrivee) d'un millesime a l'autre fausserait l'alignement
    d'un jour entier, silencieusement.

    `location_id` par defaut n'est PAS une constante figee : c'est le
    compteur PRINCIPAL choisi par l'exploitation dans le live-controle
    (`watch_state.read_principal_id`), le meme que celui que lit la page 1
    de la montre. Repli sur `watch_peaks.DEFAULT_LOCATION_ID` seulement si
    le document global ne le precise pas. Sans cet alignement, le jour ou
    l'exploitation bascule le compteur principal (panne d'un boitier,
    passage sur un secours), cette page continuerait de lire l'ancien
    appareil en dur -- deux pages de la meme montre montrant deux
    compteurs physiques differents pour le meme instant, sans que rien ne
    le signale. `pj`/`ph` ET `n1` utilisent le meme `location_id` : ce sont
    deux chiffres affiches cote a cote comme une comparaison, ils doivent
    venir du meme appareil ou l'ecart ne veut rien dire. Si le principal
    est repointe vers un boitier sans historique N-1, `n1` tombe
    naturellement a `None` -- jamais un chiffre invente.
    """
    if not event or year is None:
        return None
    if location_id is None:
        location_id = watch_state.read_principal_id(db) or watch_peaks.DEFAULT_LOCATION_ID

    jour = now.date()

    # Pic du jour : les PRESENTS du cockpit (correction et vehicules
    # deduits), meme calcul et meme decoupage 15 min que le << Pic du jour >>
    # de la TV general-stats. Repli sur le max brut du compteur seulement si
    # le live-controle ne compte pas cette edition (aucun solde vehicules).
    pic, heure = None, None
    global_doc = presents_etat.read_global(db)
    loc = presents_etat.principal_location(global_doc)
    if (presents_etat.edition_en_direct(global_doc, event)
            and loc is not None and str(loc.get("id")) == str(location_id)):
        debut, fin = presents_etat.paris_day_bounds_utc(jour)
        pic, bucket = presents_etat.pic_presents(db, loc, debut, fin, global_doc)
        if bucket is not None:
            h = presents_etat.to_tranche_label(bucket)
            heure = "%02dh%02d" % (h.hour, h.minute)
    else:
        pic, heure = _pic_multi_source(db, jour, location_id)

    # N-1 : historique_controle{frequentation}, la source de la TV. Les
    # releves bruts du compteur N-1 n'existent pas pour toutes les editions
    # (24H CAMIONS 2025 : aucun), et quand ils existent ils ne deduisent pas
    # les vehicules -- la comparaison serait fausse. Repli sur l'ancienne
    # lecture seulement si l'historique ne sait pas repondre.
    pic_n1 = presents_etat.pic_n1_historique(
        db, event, year, jour, aliases=watch_peaks.event_aliases(db, event))
    if pic_n1 is None:
        course = watch_peaks.resolve_race_dt(db, event, int(year))
        course_n1 = watch_peaks.resolve_race_dt(db, event, int(year) - 1)
        if course is not None and course_n1 is not None:
            course_n1_jour = _jour_semaine_aligne(course_n1.date(), course.weekday())
            decalage = jour - course.date()
            jour_n1 = course_n1_jour + decalage
            pic_n1, _ = _pic_multi_source(db, jour_n1, location_id)

    return {
        "t": _epoch_du_pic(jour, heure),
        "pj": pic,
        "ph": heure,
        "n1": pic_n1,
    }
