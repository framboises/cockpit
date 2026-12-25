"""Ecrans personnalises : registre des sources de donnees.

Une source = un bloc du catalogue (ecrans_perso.BLOCS) :

  Source(id, lire, autorise, rythme_s, cle=None)
    lire(ctx)         -> {"donnees", "releve_a", "limite_s", "mention"}, plus
                         "perime": True quand la peremption ne se deduit pas
                         d'un age. releve_a : heure de la mesure (naive = UTC,
                         comme Mongo) ou None ; limite_s : age maximal.
                         Facultatif : "actualiser"(maintenant) -> cles a
                         remplacer a chaque reponse, pour ce qui vieillit
                         pendant que le resultat est en cache.
    autorise(payload, droits) -> droit de lire, verifie a CHAQUE requete, avant
                         le cache ; `droits` : memo propre a la requete
    rythme_s          duree du cache et rythme de rafraichissement du client ;
                      pendant un recalcul, l'ancienne lecture reste servie aux
                      autres requetes jusqu'a SERVI_MAX_RYTHMES rythmes
    cle(ctx)          part de la cle de cache propre a l'utilisateur (son filtre) ;
                      obligatoire des que le resultat depend de ses droits

Ajouter une source : ecrire lire(ctx) et l'inscrire dans SOURCES. Les calculs et
les seuils sont ceux de Cockpit, jamais recopies ici (seule exception :
TERRAIN_*, qui n'existent que dans un gabarit) ; une donnee absente leve
(« indisponible ») ou vaut None, jamais zero.

Conception : docs/superpowers/specs/2026-12-25-ecrans-personnalises-design.md
"""

import logging
import re
import threading
import time
import unicodedata
import zlib
from array import array
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import anoloc
import balises_mur
import detection
import detection_arming
import event_courant as EC
import meteo
import live_frequentation
import meteo_etat
import meteo_horaire
import portes_etat
import presents_etat
import terrains_fill
import traffic
import trafic_etat
from titan_shared.meteo import seuils

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
# Age au-dela duquel le mur trafic ne sert plus un releve Waze
TRAFIC_LIMITE_S = traffic.MONGO_MAX_AGE_SECONDS
# Attente maximale d'une requete, toutes sources confondues, derriere des calculs
# deja en cours et sans rien a servir : au-dela « indisponible », pour ne pas
# immobiliser les fils Waitress derriere des sources lentes
ATTENTE_REQUETE_S = 3
# Pendant un recalcul, l'ancienne lecture est servie jusqu'a cet age, en rythmes
# de la source. Le navigateur annonce « Non rafraichi » a 3 rythmes + 15 s
# (lectureAncienne, ecrans_moteur.js) : au-dela, elle s'afficherait perimee
SERVI_MAX_RYTHMES = 3
# Age maximal du releve d'un compteur (portes, presents, parkings)
COMPTEUR_LIMITE_S = 600
# Occupation des terrains (%) : valeurs de capColor dans templates/terrains.html,
# qu'on ne modifie pas ; reprises ici et nulle part ailleurs
TERRAIN_VIGILANCE_PCT = 80
TERRAIN_CRITIQUE_PCT = 95
AUCUNE_DONNEE = "aucune donnée pour cet événement"
FICHES_MAX = 10                  # fiches listees (le total, lui, est complet)
TEXTE_MAX = 80                   # texte court d'une fiche, comme le mur GPS
TIMELINE_MAX = 8
URGENCES = ("EU", "UA", "UR", "IMP")   # niveaux de la main courante
HEURE_VIGNETTE = re.compile(r"^(\d{1,2})[:h](\d{2})$", re.IGNORECASE)   # timeline.js


@dataclass
class Contexte:
    db: object
    payload: dict
    event: str
    year: int
    maintenant: datetime                          # UTC conscient
    partage: dict = field(default_factory=dict)   # calculs communs a une requete


@dataclass(frozen=True)
class Source:
    id: str
    lire: Callable
    autorise: Callable
    rythme_s: int
    cle: Callable = None


def _resultat(donnees, releve_a=None, limite_s=None, mention=None, **plus):
    return dict(donnees=donnees, releve_a=releve_a, limite_s=limite_s, mention=mention, **plus)


def _utc(instant):
    """UTC conscient ; un horodatage naif est lu comme ceux de Mongo, en UTC."""
    if instant is None or instant.tzinfo is not None:
        return instant
    return instant.replace(tzinfo=timezone.utc)


def _iso(instant):
    """ISO a la seconde en UTC explicite (suffixe Z), None inchange. Naif = UTC."""
    return meteo._iso_utc(instant.replace(microsecond=0) if instant else None)


def _bloc_accueil(bloc):
    """Droit d'un bloc de l'accueil (Configuration > Groupes)."""
    def autorise(payload, droits):
        if "blocs_accueil" not in droits:
            from app import get_user_allowed_blocks
            droits["blocs_accueil"] = get_user_allowed_blocks(payload)
        autorises = droits["blocs_accueil"]
        return autorises is None or bloc in autorises
    return autorise


def _page(page):
    """Droit d'une page de la barre laterale (Configuration > Groupes)."""
    def autorise(payload, droits):
        if "pages" not in droits:
            from app import _user_allowed_pages
            droits["pages"] = _user_allowed_pages(payload)
        pages = droits["pages"]
        return pages is None or page in pages
    return autorise


# ---------------------------------------------------------------------------
# Meteo
# ---------------------------------------------------------------------------

def _heure_de_paris(ctx):
    """La convention de meteo_etat : naif, heure de Paris."""
    return ctx.maintenant.astimezone(PARIS).replace(tzinfo=None)


def _etat_meteo(ctx):
    """Un seul calcul du mur meteo pour les sources d'une meme requete."""
    if "etat_mur" not in ctx.partage:
        ctx.partage["etat_mur"] = meteo_etat.etat_mur(ctx.db, _heure_de_paris(ctx))
    return ctx.partage["etat_mur"]


def _creneau(ctx):
    """(creneau brut affiche, sa date ISO), ou (None, None)."""
    if "creneau" not in ctx.partage:
        maintenant = _heure_de_paris(ctx)
        creneau, _ = meteo_etat.creneaux_horizon(ctx.db, maintenant)
        # Sans _jour : creneau de repli, le dernier du jour
        jour = (creneau.get("_jour") or maintenant.strftime("%Y-%m-%d")) if creneau else None
        ctx.partage["creneau"] = creneau, jour
    return ctx.partage["creneau"]


def _mention_prevision(ctx, actuel):
    """« prévision de 14 h » ; avec le jour quand ce n'est pas aujourd'hui."""
    heure = str((actuel or {}).get("heure") or "").split(":")[0]
    if not heure.isdigit():
        return None
    jour = _creneau(ctx)[1]
    if jour and jour != _heure_de_paris(ctx).strftime("%Y-%m-%d"):
        return "prévision du %s/%s à %d h" % (jour[8:10], jour[5:7], int(heure))
    return "prévision de %d h" % int(heure)


def _ciel(ctx):
    """(pictogramme, jour) du creneau affiche : meteo_horaire, comme l'accueil."""
    creneau, jour = _creneau(ctx)
    if not creneau:
        return None, None
    date = datetime.strptime(jour, "%Y-%m-%d").date()
    heure = str(creneau.get("Heure"))[:5]
    for h in meteo_horaire.jours(ctx.db, date, date)[jour]:
        if h["Heure"] == heure:
            return h["Ciel"], h["Jour"]
    return None, None


def _lire_meteo(ctx):
    etat = _etat_meteo(ctx)
    actuel = etat["actuel"] or {}
    picto, jour = _ciel(ctx)
    bulletin = etat["vigilance"]
    vigilance = {cle: bulletin[cle] for cle in (
        "couleur_jour", "couleur_max", "phenomenes_jour", "phenomenes_max",
        "perime", "retard_collecte")} if bulletin else None
    return _resultat({"temperature_c": actuel.get("temperature_c"), "picto": picto, "jour": jour,
                      "date": _creneau(ctx)[1], "heure": actuel.get("heure"),
                      "vigilance": vigilance},
                     mention=_mention_prevision(ctx, actuel) if etat["actuel"]
                     else "prévision indisponible")


def _pluie(prevue):
    """prochaine_pluie de meteo_etat ; ses heures naives de Paris passent en UTC.
    None = pas de prevision immediate, different de « pas de pluie »."""
    if prevue is None:
        return None
    sortie = {cle: prevue.get(cle) for cle in (
        "en_cours", "attendue", "dans_min", "fin_dans_min", "intensite_mmh", "horizon_min")}
    for cle in ("a", "fin_a"):
        texte = prevue.get(cle)
        sortie[cle] = _iso(datetime.fromisoformat(texte).replace(tzinfo=PARIS)) if texte else None
    return sortie


def _piaf_frais(run_at, maintenant):
    """Le run PIAF calcule a `run_at` est-il encore exploitable ?"""
    return run_at is not None and \
        (maintenant - _utc(run_at)).total_seconds() <= seuils.PIAF_FRAICHEUR_MAX_MIN * 60


def _lire_pluie_vent(ctx):
    etat = _etat_meteo(ctx)
    actuel = etat["actuel"] or {}
    prevision_horaire = etat["actuel"] is not None
    run_at = (etat["prochaine_pluie"] or {}).get("run_at")
    run_at = datetime.fromisoformat(run_at) if run_at else None
    return _resultat({
        "date": _creneau(ctx)[1],
        "heure": actuel.get("heure"),
        "rafale_kmh": actuel.get("vent_rafale_kmh"),
        "vent_kmh": actuel.get("vent_moyen_kmh"),
        "direction": actuel.get("vent_direction"),
        "direction_deg": actuel.get("vent_direction_deg"),
        "prochaine_pluie": _pluie(etat["prochaine_pluie"]),
        "seuils": [seuils.VENT_VIGILANCE_KMH, seuils.VENT_DANGER_KMH, seuils.VENT_CRITIQUE_KMH],
    }, mention=_mention_prevision(ctx, actuel),
        # Comme fraicheur.ok du mur, mais juge a chaque reponse
        actualiser=lambda m: {"perime": not (prevision_horaire and _piaf_frais(run_at, m))})


# Champs des grilles utiles ici et jamais envoyes au navigateur
_CHAMPS_GRILLE = ("_id", "bbox", "fetched_at", "run_at")
_ECART_EMPRISE = 1e-6            # degres : deux ecritures de la meme borne
_couvertures = {}                # (_id, fetched_at) -> couverture, dernier run lu seulement


def _couverture_grille(document):
    """% de points prevus d'une grille PIAF, None si elle est illisible. La
    collecte les marque -1. Le bord d'un point est ignore : la maille de PIAF,
    deux fois plus large, ne l'atteint jamais."""
    try:
        nx, ny = document["nx"], document["ny"]
        points = array("f", zlib.decompress(document["valeurs"]))
        total = (nx - 2) * (ny - 2)
        if len(points) != nx * ny or total <= 0:
            return None
    except (KeyError, TypeError, ValueError, zlib.error):
        return None
    absents = sum(points[y * nx + 1:(y + 1) * nx - 1].count(-1.0) for y in range(1, ny - 1))
    # 100 veut dire complet : jamais par arrondi
    return min(99.9, round(100 * (1 - absents / total), 1)) if absents else 100.0


def _couvertures_previsions(db, previsions):
    """Les grilles ne sont lues qu'une fois par run, pas a chaque rafraichissement."""
    global _couvertures
    connues = _couvertures
    cles = {(i["_id"], i["fetched_at"]) for i in previsions}
    manquantes = [cle[0] for cle in cles if cle not in connues]
    lues = {d["_id"]: _couverture_grille(d) for d in db["meteo_grilles"].find(
        {"_id": {"$in": manquantes}}, {"valeurs": 1, "nx": 1, "ny": 1})} if manquantes else {}
    # Rendre le dict local : une requete concurrente peut deja avoir remplace le global
    propres = {cle: connues[cle] if cle in connues else lues.get(cle[0]) for cle in cles}
    _couvertures = propres
    return propres


def _meme_emprise(a, b):
    return bool(a and b) and all(abs(a[c] - b[c]) <= _ECART_EMPRISE for c in ("west", "south", "east", "north"))


def _lire_radar(ctx):
    images = meteo.radar_images(ctx.db, champs=_CHAMPS_GRILLE + ("couverture_pct",))["images"]
    couvertures = _couvertures_previsions(ctx.db, [i for i in images if i["flux"] == "prevision"])
    for i in images:
        if i["flux"] == "prevision":
            i["couverture_pct"] = couvertures[(i["_id"], i["fetched_at"])]
    # Sans couverture, la collecte ecrit une image vide et un maximum de 0 : une
    # absence de mesure, que l'ecran prendrait pour une absence de pluie
    images = [i for i in images if i["couverture_pct"] != 0 and i["bbox"]]

    # Une seule emprise pour toute l'animation, celle de la derniere grille relevee
    # (pas de la plus lointaine echeance). Posee sur une autre que la sienne, une
    # image montrerait la pluie au mauvais endroit : elle est ecartee
    def releve(i):
        return _utc(i["fetched_at"] or i["run_at"]) or datetime.fromisoformat(i["valid_at"].replace("Z", "+00:00"))

    bbox = max(images, key=releve)["bbox"] if images else None
    images = [i for i in images if _meme_emprise(i["bbox"], bbox)]
    run_at = next((i["run_at"] for i in images if i["flux"] == "prevision"), None)
    images = [{c: v for c, v in i.items() if c not in _CHAMPS_GRILLE} for i in images]
    observations = [i for i in images if i["flux"] == "observation"]
    previsions = [i for i in images if i["flux"] == "prevision"]

    # La derniere observation en base, meme sortie de la fenetre d'animation, mais
    # jamais une que l'emprise vient d'ecarter
    filtre = {"flux": "obs_lame_eau", "couverture_pct": {"$ne": 0}}
    for cote, borne in (bbox or {}).items():
        filtre["bbox." + cote] = {"$gte": borne - _ECART_EMPRISE, "$lte": borne + _ECART_EMPRISE}
    derniere = ctx.db["meteo_grilles"].find_one(filtre, {"valid_at": 1}, sort=[("valid_at", -1)])

    def actualiser(maintenant):
        """Retire la prevision d'un run trop vieux et les echeances passees."""
        frais = _piaf_frais(run_at, maintenant)
        a_venir = [i for i in previsions if frais
                   and datetime.fromisoformat(i["valid_at"].replace("Z", "+00:00")) > maintenant]
        mentions = [] if derniere else ["aucune observation radar"]
        if not a_venir:
            mentions.append("prévision indisponible")
        return {"donnees": {"images": observations + a_venir, "bbox": bbox},
                "mention": " ; ".join(mentions) or None}

    return _resultat(None, releve_a=derniere["valid_at"] if derniere else None,
                     limite_s=seuils.RADAR_FRAICHEUR_MAX_MIN * 60,
                     perime=derniere is None, actualiser=actualiser)


# ---------------------------------------------------------------------------
# Trafic
# ---------------------------------------------------------------------------

def _lire_temps_acces(ctx):
    releve_a = trafic_etat.fraicheur(ctx.db)
    if releve_a is None:
        raise LookupError("aucun releve Waze des itineraires")
    terrains = trafic_etat.agreger_terrains(trafic_etat.lire_routes(ctx.db))
    sortie = [{**{cle: t[cle] for cle in ("terrain", "direction", "currentTime", "historicTime",
                                          "deltaSeconds")},
               "partiel": t["routesSansMesure"] > 0,
               "severity": trafic_etat.severite_axe(t)} for t in terrains]
    sortie.sort(key=lambda t: (t["severity"], t["deltaSeconds"] or 0), reverse=True)
    return _resultat({"terrains": sortie}, releve_a=releve_a, limite_s=TRAFIC_LIMITE_S)


def _accidents(alertes):
    sortie = []
    for alerte in alertes:
        if not trafic_etat.alerte_en_zone(alerte) \
                or str(alerte.get("type") or "").upper() != "ACCIDENT":
            continue
        ms = alerte.get("pubMillis")
        sortie.append({"rue": alerte.get("street"), "ville": alerte.get("city"),
                       "signale_a": _iso(datetime.fromtimestamp(ms / 1000, timezone.utc))
                       if ms else None})
    return sortie


def _lire_trafic(ctx):
    releves = (trafic_etat.fraicheur(ctx.db), trafic_etat.fraicheur_alertes(ctx.db))
    if None in releves:
        raise LookupError("releve Waze incomplet")
    alertes = trafic_etat.lire_alertes(ctx.db)
    comptes = trafic_etat.compter_alertes(alertes)
    routes = trafic_etat.lire_routes(ctx.db)
    pire = trafic_etat.pire_severite_mur(routes)
    # Un axe sans temps releve ou sans temps habituel compte 0 dans le verdict,
    # comme un axe fluide : dire combien ont vraiment ete evalues
    axes = trafic_etat.axes_mur(routes)
    evalues = sum(1 for a in axes if a["currentTime"] > 0 and a["deltaSeconds"] is not None)
    return _resultat({"verdict": trafic_etat.verdict_global(comptes, pire), "comptes": comptes,
                      "axes": {"suivis": len(axes), "evalues": evalues},
                      "accidents": _accidents(alertes)},
                     releve_a=min(releves), limite_s=TRAFIC_LIMITE_S)


# ---------------------------------------------------------------------------
# Controle d'acces
# ---------------------------------------------------------------------------

def _active_pour_l_edition(ctx, global_doc):
    """Regle de live_frequentation.find_sources. Sans activation lisible ou sans
    course calculable (SAISON, epreuve sans date ni jour public : compteurs
    permanents), seul le nom de l'evenement fait foi."""
    activation = global_doc.get("activation_timestamp")
    if not isinstance(activation, datetime):
        return True
    for nom in live_frequentation.event_names(ctx.db, ctx.event):
        course, _ = live_frequentation.race_moment(ctx.db, nom, ctx.year)
        if course is not None:
            return live_frequentation.activation_de_l_edition(_utc(activation), course)
    return True


def _acces_en_direct(ctx):
    """Document global du live-controle, ou None s'il ne suit pas l'edition en
    cours : jamais les chiffres d'une autre epreuve ni d'une autre annee."""
    if "acces" not in ctx.partage:
        global_doc = presents_etat.read_global(ctx.db)
        ctx.partage["acces"] = global_doc \
            if presents_etat.edition_en_direct(global_doc, ctx.event) \
            and _active_pour_l_edition(ctx, global_doc) else None
    return ctx.partage["acces"]


def _hors_direct():
    return _resultat({"direct": False}, mention="pas de contrôle d'accès en cours")


def _releve_principal(ctx, global_doc):
    """Dernier releve du compteur principal, ou None."""
    if "releve_principal" not in ctx.partage:
        lieu = presents_etat.principal_location(global_doc)
        ctx.partage["releve_principal"] = lieu and ctx.db["data_access"].find_one(
            {"requested_location_id": str(lieu.get("id")),
             "requested_location_type": lieu.get("type") or "Area"},
            sort=[("timestamp", -1)])
    return ctx.partage["releve_principal"]


def _resultat_compteur(donnees, releve_a, mention=None, sans_releve="aucun relevé du compteur"):
    """La fraicheur vient du compteur, pas des passages : une nuit calme n'est
    pas une panne. Sans aucun releve : perime, et dit."""
    if releve_a is None:
        mention = " ; ".join(m for m in (mention, sans_releve) if m)
    return _resultat(donnees, releve_a=releve_a, limite_s=COMPTEUR_LIMITE_S, mention=mention,
                     perime=releve_a is None)


def _porte(p):
    """Les champs du bloc ; la charge est celle qu'affiche le mur des portes."""
    charge = p["charge"]
    if p["fermee"]:
        valeur = None
    elif p["mode"] == "mixte":
        connues = [v for v in (charge["entree"], charge["sortie"]) if v is not None]
        valeur = max(connues) if connues else None
    else:
        valeur = charge["sortie" if p["mode"] == "sortie" else "entree"]
    return {"porte": p["porte"], "mode": p["mode"], "niveau": p["niveau"], "charge": valeur,
            "debit": {sens: p["debit"][sens] for sens in ("entree", "sortie")},
            "fermee": p["fermee"]}


def _lire_portes(ctx):
    global_doc = _acces_en_direct(ctx)
    if global_doc is None:
        return _hors_direct()
    etat = portes_etat.etat(ctx.db, ctx.event, ctx.year, vue="tv", maintenant=_heure_de_paris(ctx))
    releve = _releve_principal(ctx, global_doc) or {}
    # portes_etat ne lit que sa fenetre (course - 10 j) : hors d'elle, pas de
    # donnees, et surtout pas celles d'une archive
    if not (etat["disponible"] and etat["direct"]):
        return _resultat_compteur(
            {"direct": True, "totaux": None, "alertes": None, "portes": None},
            releve.get("timestamp"), mention="données des portes indisponibles")
    return _resultat_compteur(
        {"direct": True, "totaux": etat["totaux"], "alertes": etat["alertes"],
         "portes": [_porte(p) for p in etat["portes"]]}, releve.get("timestamp"))


def _entier_positif(valeur):
    try:
        entier = int(valeur)
    except (TypeError, ValueError):
        return None
    return entier if entier > 0 else None


def _lire_presents(ctx):
    global_doc = _acces_en_direct(ctx)
    if global_doc is None:
        return _hors_direct()
    releve = _releve_principal(ctx, global_doc)
    valeur = presents_etat.presents_principal(ctx.db, releve, global_doc, ctx.maintenant)
    releve = releve or {}
    return _resultat_compteur(
        {"direct": True, "valeur": valeur,
         "maximum": _entier_positif(releve.get("upper_limit"))}, releve.get("timestamp"))


def _niveau_terrain(taux):
    if taux is None:
        return None
    if taux >= TERRAIN_CRITIQUE_PCT:
        return "critique"
    return "vigilance" if taux >= TERRAIN_VIGILANCE_PCT else "normal"


def _terrain(t):
    return {**{cle: t[cle] for cle in ("nom", "type", "occupe", "capacite", "taux")},
            "niveau": _niveau_terrain(t["taux"]), "releve_a": _iso(t["releve"])}


def _lire_parkings(ctx):
    global_doc = _acces_en_direct(ctx)
    if global_doc is None:
        return _hors_direct()
    terrains = terrains_fill.remplissage(ctx.db, ctx.event, str(ctx.year), global_doc,
                                         illisible_inconnu=True)
    if not terrains:
        return _resultat({"direct": True, "terrains": []}, mention="aucun parking suivi")
    # remplissage suit l'ordre des ventes : retrier, occupation inconnue en dernier
    terrains.sort(key=lambda t: (t["taux"] is None, -(t["taux"] or 0), t["nom"]))
    sortie = [_terrain(t) for t in terrains]
    releves = [_utc(t["releve"]) for t in terrains]

    def actualiser(maintenant):
        """Chaque terrain a sa fraicheur : un compteur vivant n'en couvre pas un
        arrete. Copies : le resultat en cache reste intact."""
        return {"donnees": {"direct": True, "terrains": [
            {**t, "perime": releve is None
             or (maintenant - releve).total_seconds() > COMPTEUR_LIMITE_S}
            for t, releve in zip(sortie, releves)]}}

    return dict(_resultat_compteur(
        None, max((r for r in releves if r), default=None),
        sans_releve="aucun relevé des parkings"), actualiser=actualiser)


# ---------------------------------------------------------------------------
# Main courante
# ---------------------------------------------------------------------------

def _categories(ctx):
    """Filtre de categories de l'utilisateur, calcule une fois par requete : la
    cle de cache et la lecture portent sur le meme."""
    if "categories" not in ctx.partage:
        from app import _pcorg_cat_query
        filtre = _pcorg_cat_query(ctx.payload, ctx.event)
        if "$in" in filtre:
            filtre = {"$in": sorted(filtre["$in"])}
        ctx.partage["categories"] = filtre
    return ctx.partage["categories"]


def _fiche(doc):
    urgence = doc.get("niveau_urgence")
    texte = doc.get("text") or (doc.get("content_category") or {}).get("sous_classification")
    ts = doc.get("ts")
    return {"id": str(doc["_id"]), "ouverte_a": _iso(ts) if isinstance(ts, datetime) else None,
            "categorie": doc.get("category"), "urgence": urgence if urgence in URGENCES else None,
            "texte": " ".join(str(texte or "").split())[:TEXTE_MAX],
            "zone": (doc.get("area") or {}).get("desc") or ""}


def _lire_fiches(ctx):
    """Les fiches ouvertes de /api/pcorg/live (meme filtre, meme fenetre), et en
    SAISON le nombre des plus anciennes (son older_open)."""
    from app import _pcorg_open_years, _pcorg_ouvertes
    col = ctx.db["pcorg"]
    if not col.find_one({"event": ctx.event, "year": _pcorg_open_years(ctx.event, ctx.year)},
                        {"_id": 1}):
        return _resultat({"total": None, "urgences": None, "fiches": None,
                          "plus_anciennes": None}, mention=AUCUNE_DONNEE)
    filtre, depuis = _pcorg_ouvertes(_categories(ctx), ctx.event, ctx.year)
    plus_anciennes = None
    if depuis:
        plus_anciennes = col.count_documents({**filtre, "ts": {"$not": {"$gte": depuis}}})
        filtre["ts"] = {"$gte": depuis}
    urgences = dict.fromkeys(URGENCES + ("aucune",), 0)
    for groupe in col.aggregate([{"$match": filtre},
                                 {"$group": {"_id": "$niveau_urgence", "n": {"$sum": 1}}}]):
        urgences[groupe["_id"] if groupe["_id"] in URGENCES else "aucune"] += groupe["n"]
    recentes = col.find(filtre, {"ts": 1, "category": 1, "niveau_urgence": 1, "text": 1,
                                 "area.desc": 1, "content_category.sous_classification": 1}
                        ).sort("ts", -1).limit(FICHES_MAX)
    return _resultat({"total": sum(urgences.values()), "urgences": urgences,
                      "fiches": [_fiche(d) for d in recentes],
                      "plus_anciennes": plus_anciennes})


# ---------------------------------------------------------------------------
# Intrusions
# ---------------------------------------------------------------------------

def _droit_intrusions(payload, droits):
    """Comme le mur des intrusions : role manager ET page autorisee."""
    from app import ROLE_HIERARCHY
    return ROLE_HIERARCHY.get(payload.get("app_role"), 0) >= ROLE_HIERARCHY["manager"] \
        and _page("intrusions_mur")(payload, droits)


def _intrusion(item, statut):
    """Ni identifiant ni photo : le bloc n'en montre pas."""
    nature = item.get("nature") or {}
    debut = item["debut"]    # ISO du mur, avec microsecondes : ramene a la seconde
    return {"camera": item["camera"],
            "debut": _iso(datetime.fromisoformat(debut.replace("Z", "+00:00"))) if debut else None,
            "nature": nature.get("mot"),
            "statut": statut}


def _surveillance(ctx, etat):
    """Cameras de detection actives (au moins un canal dans son planning, regle
    de detection.etat_mur) sur leur total, PLACEES SUR LA CARTE OU NON : le mur
    n'en montre que les placees. None = inconnu : une intrusion sans aucune
    camera connue prouve qu'une autre surveille, sans dire laquelle."""
    groupes = list(ctx.db["detection_groups"].find())
    actifs = {str(g["_id"]) for g in groupes
              if detection_arming.group_state(g, ctx.maintenant, ctx.db)[0]}
    cameras = {}
    for canal in detection._detection_channels(ctx.db):
        if "alerte" not in canal["modes"]:
            continue
        siens = detection_arming.channel_groups(groupes, canal["camera_id"], canal["channel"])
        arme = canal["enabled"] and (not siens or any(str(g["_id"]) in actifs for g in siens))
        cameras[canal["camera_id"]] = cameras.get(canal["camera_id"], False) or bool(arme)
    if not cameras and (etat["totaux"]["intrusions"] or etat["a_traiter"]
                        or any(not i.get("test") for i in etat["en_cours"])):
        return None
    return {"actives": sum(cameras.values()), "total": len(cameras)}


def _lire_intrusions(ctx):
    """Les chiffres du mur, sans ses exercices (« Tester sur le mur TV »)."""
    etat = detection.etat_mur(ctx.db, ctx.maintenant)
    en_cours = [i for i in etat["en_cours"] if not i.get("test")]
    a_traiter = etat["a_traiter"]
    # Le compteur « a traiter » du mur est la somme des cameras de la carte : une
    # camera sans position n'y est pas, la liste (plafonnee) sert de plancher
    total = max(sum(c["a_traiter"] for c in etat["cameras"]), len(a_traiter))
    return _resultat({
        "en_cours": len(en_cours),
        "a_traiter": total,
        "surveillance": _surveillance(ctx, etat),
        "totaux": {cle: etat["totaux"][cle] for cle in (
            "intrusions", "human", "vehicle", "filtrees", "hors_planning")},
        "liste": ([_intrusion(i, "en_cours") for i in en_cours]
                  + [_intrusion(i, "a_traiter") for i in a_traiter])[:detection.MUR_A_TRAITER_MAX],
    })


# ---------------------------------------------------------------------------
# Timeline
# ---------------------------------------------------------------------------

def _heure_vignette(valeur):
    """(heures, minutes) d'une heure de vignette, None sinon (vide, « TBC »)."""
    lue = HEURE_VIGNETTE.match(str(valeur or "").strip())
    if not lue or int(lue[1]) > 23 or int(lue[2]) > 59:
        return None
    return int(lue[1]), int(lue[2])


def _sans_accents(valeur):
    """norm de timeline.js."""
    texte = unicodedata.normalize("NFD", str(valeur or "").lower())
    return "".join(c for c in texte if not unicodedata.combining(c))


def _sens(item):
    """getOpenCloseKind de timeline.js : open, close, switch_control, switch_free,
    ou None si rien ne le dit."""
    phase = str(item.get("phase") or "").lower()
    if phase in ("open", "close", "switch_control", "switch_free"):
        return phase
    texte = _sans_accents(" ".join(str(item.get(c) or "") for c in ("activity", "category", "place")))
    if re.search(r"\bbascule\b.*\bcontrol", texte) \
            or (re.search(r"\bcontrolee?\b", texte) and re.search(r"\bbascule\b", texte)):
        return "switch_control"
    if re.search(r"\bretour\b.*\blibre\b|\bbascule\b.*\blibre\b", texte):
        return "switch_free"
    if re.search(r"\bouverture\b|ouvre(r|t)?|opening|\bopen\b", texte):
        return "open"
    if re.search(r"\bfermeture\b|ferme(r|t)?|closing|\bclose(d)?\b", texte):
        return "close"
    return None


def _types_groupes(db):
    """[(type, debut de libelle)] dans l'ordre de /api/cluster-config, dont
    l'accueil tire ses types (loadClusterConfig de timeline.js)."""
    configs = db["merge_config"].find({"cluster_enabled": True}, {"data_key": 1, "activity_label": 1})
    types = {c.get("data_key"): _sans_accents(
        re.split(r"\s*\{[^}]+\}", str(c.get("activity_label") or ""))[0].strip()) for c in configs}
    return [(ident, debut) for ident, debut in types.items() if debut]


def _sans_paires(items, types):
    """removeRedundantOpenClosePairs de timeline.js (mode « all ») sur un jour :
    une fermeture et une ouverture du meme type, au meme lieu et a la meme heure
    s'annulent, l'accueil les masque. Le retrait se fait par _id."""
    paires = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        sens, activite = _sens(item), _sans_accents(item.get("activity"))
        type_ = next((ident for ident, debut in types if debut in activite), None)
        if type_ is None or sens not in ("open", "close"):
            continue
        # Comparee telle qu'ecrite : « 9h00 » et « 09:00 » ne s'annulent pas
        heure = next((h for h in (item.get(c) for c in (
            ("end", "start") if sens == "close" else ("start", "end")))
            if HEURE_VIGNETTE.match(str(h or "").strip())), None)
        if heure is None:
            continue
        lieu = " ".join(_sans_accents(item.get("place")).split())
        paires.setdefault((type_, lieu, heure), {"open": [], "close": []})[sens].append(item.get("_id"))
    masquees = {str(i) for p in paires.values() if p["open"] and p["close"]
                for i in p["open"] + p["close"] if i}
    return [i for i in items if not (isinstance(i, dict) and str(i.get("_id")) in masquees)]


def _vignette(jour, item):
    """(debut UTC, element), ou None sans aucune heure exploitable. L'heure est
    celle qui range la vignette sur l'accueil (getItemSortMinute) : la fin pour
    une fermeture, sinon le debut, a defaut la fin."""
    if not isinstance(item, dict):
        return None
    debut_lu, fin = _heure_vignette(item.get("start")), _heure_vignette(item.get("end"))
    # Rangee a sa fin : c'est une fermeture, et la fin n'est pas repetee
    a_la_fin = fin is not None and (debut_lu is None or _sens(item) == "close")
    heure = fin if a_la_fin else debut_lu
    if not heure:
        return None
    try:
        debut = datetime.strptime(jour, "%Y-%m-%d").replace(
            hour=heure[0], minute=heure[1], tzinfo=PARIS).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None
    texte = lambda cle: str(item.get(cle) or "").split("/")[0].strip()   # comme l'accueil
    return debut, {"date": jour, "heure": "%02d:%02d" % heure, "debut": _iso(debut),
                   "fin": "%02d:%02d" % fin if fin and not a_la_fin else None,
                   "fermeture": a_la_fin,
                   "titre": texte("activity"), "lieu": texte("place"),
                   "categorie": str(item.get("category") or "")}


def _jours_timeline(ctx):
    """Jours des documents de l'edition ; en SAISON (un document par annee),
    aussi ceux de l'annee suivante, pour la fin decembre."""
    annees = [ctx.year, ctx.year + 1] if EC.is_saison(ctx.event) else [ctx.year]
    jours = []
    for annee in annees:
        doc = ctx.db["timetable"].find_one({"event": ctx.event, "year": str(annee)}, {"data": 1})
        data = (doc or {}).get("data")
        if isinstance(data, dict):
            jours.extend(data.items())
    return jours


def _lire_timeline(ctx):
    jours = _jours_timeline(ctx)
    if not jours:
        return _resultat({"elements": None}, mention=AUCUNE_DONNEE)
    types = _types_groupes(ctx.db)
    vignettes = sorted(
        (v for jour, items in jours if isinstance(items, list)
         for v in (_vignette(jour, item) for item in _sans_paires(items, types)) if v),
        key=lambda v: (v[0], v[1]["titre"]))

    def actualiser(maintenant):
        """Les prochaines a partir de la minute en cours : une vignette passee
        pendant la duree du cache disparait."""
        minute = maintenant.replace(second=0, microsecond=0)
        return {"donnees": {"elements":
                            [e for debut, e in vignettes if debut >= minute][:TIMELINE_MAX]}}

    return _resultat(None, actualiser=actualiser)


# ---------------------------------------------------------------------------
# Balises GPS
# ---------------------------------------------------------------------------

def _groupes_visibles(ctx):
    """Cle de cache : les groupes que la visibilite ouvre a l'utilisateur, relue
    a chaque requete (un retrait prend effet aussitot). Lit la requete en cours,
    comme le suivi GPS."""
    config = ctx.db["anoloc_config"].find_one({"_id": "global"}) or {}
    visibles = anoloc._get_user_visible_groups(config)
    cle = None if visibles is None else tuple(sorted(visibles))
    ctx.partage["groupes_visibles"] = cle
    return cle


def _lire_balises(ctx):
    """Le calcul du suivi GPS operateur, sans position, trace ni fiche. L'edition
    vient du serveur : l'adresse de la requete ne l'influence pas."""
    from app import _balises_etat
    etat = _balises_etat(None, balises_mur.SUIVI_MAX_GROUPES, event=ctx.event, year=ctx.year)
    if not etat["actif"]:
        return _resultat({"groupes": None}, mention="balises GPS désactivées")
    # La visibilite est relue par le calcul : rien hors de celle de la cle
    visibles = ctx.partage["groupes_visibles"]
    # Numero d'ordre propre a la reponse : l'identifiant contient l'IMEI
    refs = {}
    groupes = [{
        "nom": g["libelle"], "couleur": g["couleur"], "icone": g["icone"], "total": g["total"],
        "en_ligne": g["en_ligne"], "engagees": g["engagees"], "libres": g["libres"],
        "unites": [{"ref": refs.setdefault(b["id"], len(refs) + 1), "nom": b["label"], "en_ligne": b["en_ligne"], "activite": b["activite"]}
                   for b in g["balises"]],
    } for g in etat["groupes"] if visibles is None or g["id"] in visibles]
    return _resultat({"groupes": groupes},
                     mention=None if groupes else "aucun groupe de balises visible")


SOURCES = {s.id: s for s in (
    Source("meteo", _lire_meteo, _bloc_accueil("widget-right-1"), 60),
    Source("pluie_vent", _lire_pluie_vent, _bloc_accueil("widget-right-1"), 60),
    Source("radar", _lire_radar, _bloc_accueil("widget-right-1"), 60),
    Source("portes", _lire_portes, _page("portes"), 60),
    Source("presents", _lire_presents, _bloc_accueil("widget-counters"), 30),
    Source("parkings", _lire_parkings, _page("parkings"), 30),
    Source("temps_acces", _lire_temps_acces, _bloc_accueil("widget-parkings"), 30),
    Source("trafic", _lire_trafic, _bloc_accueil("widget-traffic"), 30),
    Source("fiches", _lire_fiches, _bloc_accueil("widget-comms"), 15,
           cle=lambda ctx: repr(_categories(ctx))),
    Source("intrusions", _lire_intrusions, _droit_intrusions, 10),
    Source("timeline", _lire_timeline, _bloc_accueil("timeline-main"), 60),
    Source("balises", _lire_balises, _page("suivi_gps"), 10, cle=_groupes_visibles),
)}

MAX_SOURCES = 12


def blocs_autorises(payload):
    """Blocs qui ont une source et que l'utilisateur a le droit de lire."""
    droits = {}
    return {ident for ident, source in SOURCES.items() if source.autorise(payload, droits)}


# ---------------------------------------------------------------------------
# Lecture et cache
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class _Entree:
    resultat: dict
    lu_a: datetime
    echeance: float     # monotonic : au-dela, a recalculer
    limite: float       # monotonic : au-dela, plus servie et purgee


_cache = {}     # cle -> _Entree
_verrous = {}   # cle -> [verrou, nombre de fils qui le detiennent ou l'attendent]
_garde = threading.Lock()


def vider_cache():
    with _garde:
        _cache.clear()
        _verrous.clear()


def _purger():
    """Sous _garde. Un verrou detenu ou attendu reste : sinon une autre requete
    en creerait un second et le calcul se ferait deux fois."""
    maintenant = time.monotonic()
    for cle in [k for k, entree in _cache.items() if entree.limite <= maintenant]:
        del _cache[cle]
    for cle in [k for k, v in _verrous.items() if not v[1] and k not in _cache]:
        del _verrous[cle]


def _attendre(verrou, ctx):
    """Prend le verrou dans ce qu'il reste du delai de la requete, commun a
    toutes ses sources."""
    reste = ctx.partage.get("attente_restante_s", ATTENTE_REQUETE_S)
    debut = time.monotonic()
    pris = verrou.acquire(timeout=reste)
    ctx.partage["attente_restante_s"] = max(0, reste - (time.monotonic() - debut))
    return pris


def _calculer(source, ctx, cle):
    """Sous le verrou de la cle. Un echec retire l'ancienne entree : une source
    en panne ne doit pas paraitre saine aux autres requetes."""
    debut = time.monotonic()
    try:
        resultat = source.lire(ctx)
    except Exception:
        with _garde:
            _cache.pop(cle, None)
        raise
    echeance = time.monotonic() + source.rythme_s
    entree = _Entree(resultat, ctx.maintenant, echeance,
                     max(echeance, debut + SERVI_MAX_RYTHMES * source.rythme_s))
    with _garde:
        _cache[cle] = entree
    return entree


def _en_cache(source, ctx):
    """Entree a servir ; le droit a deja ete verifie. Une seule requete recalcule
    une entree expiree : pendant ce temps les autres recoivent l'ancienne, sans
    attendre. Une erreur n'est pas mise en cache ; TimeoutError si rien n'est
    servable et que le calcul en cours depasse le delai de la requete."""
    cle = (source.id, ctx.event, ctx.year, source.cle(ctx) if source.cle else None)
    with _garde:
        _purger()
        entree = _cache.get(cle)
        if entree and time.monotonic() < entree.echeance:
            return entree
        verrou = _verrous.setdefault(cle, [threading.Lock(), 0])
        verrou[1] += 1
    try:
        if not verrou[0].acquire(blocking=False):
            if entree:
                return entree
            if not _attendre(verrou[0], ctx):
                raise TimeoutError("calcul de %s toujours en cours" % source.id)
        try:
            entree = _cache.get(cle)      # calculee pendant l'attente ?
            if entree and time.monotonic() < entree.echeance:
                return entree
            return _calculer(source, ctx, cle)
        finally:
            verrou[0].release()
    finally:
        with _garde:
            verrou[1] -= 1


def _erreur(code, source=None):
    return {"ok": False, "erreur": code, "releve_a": None, "lu_a": None, "limite_s": None,
            "perime": False, "mention": None, "rythme_s": source.rythme_s if source else None}


def _une_source(ident, ctx, droits):
    source = SOURCES.get(ident)
    if source is None:
        return _erreur("source_inconnue")
    try:
        if not source.autorise(ctx.payload, droits):
            return _erreur("non_autorise", source)
        entree = _en_cache(source, ctx)
        resultat = entree.resultat
        if "actualiser" in resultat:
            resultat = {**resultat, **resultat["actualiser"](ctx.maintenant)}
        releve_a = _utc(resultat["releve_a"])
        limite = resultat["limite_s"]
        perime = bool(resultat.get("perime")) or bool(
            releve_a and limite is not None
            and (ctx.maintenant - releve_a).total_seconds() > limite)
        return {"ok": True, "releve_a": _iso(releve_a), "lu_a": _iso(entree.lu_a), "limite_s": limite,
                "perime": perime, "mention": resultat["mention"], "rythme_s": source.rythme_s,
                "donnees": resultat["donnees"]}
    except Exception:
        logger.exception("ecrans : source %s indisponible", ident)
        return _erreur("indisponible", source)


def lire_sources(ids, ctx):
    """{id: reponse} pour les MAX_SOURCES premiers identifiants distincts ; une
    source en panne n'empeche pas les autres."""
    droits = {}   # relus a chaque requete, une seule fois pour toutes ses sources
    return {ident: _une_source(ident, ctx, droits)
            for ident in list(dict.fromkeys(ids))[:MAX_SOURCES]}
