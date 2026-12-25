"""Ecrans personnalises : registre des sources de donnees.

Une source = un bloc du catalogue (ecrans_perso.BLOCS) :

  Source(id, lire, autorise, rythme_s, cle=None)
    lire(ctx)         -> {"donnees", "releve_a", "limite_s", "mention"}, plus
                         "perime": True quand la peremption ne se deduit pas
                         d'un age. releve_a : heure de la mesure (naive = UTC,
                         comme Mongo) ou None ; limite_s : age maximal.
    autorise(payload) -> droit de lire, verifie a CHAQUE lecture, avant le cache
    rythme_s          duree du cache et rythme de rafraichissement du client
    cle(ctx)          part de la cle de cache propre a l'utilisateur (son filtre)

Ajouter une source : ecrire lire(ctx) et l'inscrire dans SOURCES. Les calculs et
les seuils sont ceux de Cockpit, jamais recopies ici ; une donnee absente leve
(« indisponible ») ou vaut None, jamais zero.

Conception : docs/superpowers/specs/2026-12-25-ecrans-personnalises-design.md
"""

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

import meteo
import meteo_etat
import meteo_horaire
import trafic_etat
from titan_shared.meteo import seuils

logger = logging.getLogger(__name__)

PARIS = ZoneInfo("Europe/Paris")
# Releves Waze (collecte toutes les 2 min) : 3 fois le rythme de collecte
TRAFIC_LIMITE_S = 360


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
    """ISO en UTC explicite (suffixe Z), None inchange. Naif = UTC."""
    return meteo._iso_utc(instant)


def _bloc_accueil(bloc):
    """Droit d'un bloc de l'accueil (Configuration > Groupes)."""
    def autorise(payload):
        from app import get_user_allowed_blocks
        autorises = get_user_allowed_blocks(payload)
        return autorises is None or bloc in autorises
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


def _mention_prevision(actuel):
    heure = str((actuel or {}).get("heure") or "").split(":")[0]
    return "prévision de %d h" % int(heure) if heure.isdigit() else None


def _ciel(ctx):
    """(pictogramme, jour) du creneau affiche : meteo_horaire, comme l'accueil."""
    maintenant = _heure_de_paris(ctx)
    creneau, _ = meteo_etat.creneaux_horizon(ctx.db, maintenant)
    if not creneau:
        return None, None
    # Sans _jour : creneau de repli, le dernier du jour
    jour = creneau.get("_jour") or maintenant.strftime("%Y-%m-%d")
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
                      "heure": actuel.get("heure"), "vigilance": vigilance},
                     mention=_mention_prevision(actuel))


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


def _lire_pluie_vent(ctx):
    etat = _etat_meteo(ctx)
    actuel = etat["actuel"] or {}
    return _resultat({
        "heure": actuel.get("heure"),
        "rafale_kmh": actuel.get("vent_rafale_kmh"),
        "vent_kmh": actuel.get("vent_moyen_kmh"),
        "direction": actuel.get("vent_direction"),
        "direction_deg": actuel.get("vent_direction_deg"),
        "prochaine_pluie": _pluie(etat["prochaine_pluie"]),
        "seuils": [seuils.VENT_VIGILANCE_KMH, seuils.VENT_DANGER_KMH, seuils.VENT_CRITIQUE_KMH],
    }, mention=_mention_prevision(actuel), perime=not etat["fraicheur"]["ok"])


def _lire_radar(ctx):
    corps = meteo.radar_images(ctx.db)
    # La derniere observation en base, meme sortie de la fenetre d'animation
    derniere = ctx.db["meteo_grilles"].find_one(
        {"flux": "obs_lame_eau"}, {"valid_at": 1}, sort=[("valid_at", -1)])
    return _resultat({"images": corps["images"], "bbox": corps["bbox"]},
                     releve_a=derniere["valid_at"] if derniere else None,
                     limite_s=seuils.RADAR_FRAICHEUR_MAX_MIN * 60,
                     mention=None if derniere else "aucune observation radar",
                     perime=derniere is None)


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
    pire = trafic_etat.pire_severite_mur(trafic_etat.lire_routes(ctx.db))
    return _resultat({"verdict": trafic_etat.verdict_global(comptes, pire), "comptes": comptes,
                      "accidents": _accidents(alertes)},
                     releve_a=min(releves), limite_s=TRAFIC_LIMITE_S)


SOURCES = {s.id: s for s in (
    Source("meteo", _lire_meteo, _bloc_accueil("widget-right-1"), 60),
    Source("pluie_vent", _lire_pluie_vent, _bloc_accueil("widget-right-1"), 60),
    Source("radar", _lire_radar, _bloc_accueil("widget-right-1"), 60),
    Source("temps_acces", _lire_temps_acces, _bloc_accueil("widget-parkings"), 30),
    Source("trafic", _lire_trafic, _bloc_accueil("widget-traffic"), 30),
)}

MAX_SOURCES = 12


def blocs_autorises(payload):
    """Blocs qui ont une source et que l'utilisateur a le droit de lire."""
    return {ident for ident, source in SOURCES.items() if source.autorise(payload)}


# ---------------------------------------------------------------------------
# Lecture et cache
# ---------------------------------------------------------------------------

_cache = {}     # cle -> (echeance monotonic, resultat, instant de lecture)
_verrous = {}   # cle -> verrou : un seul calcul a la fois par cle
_garde = threading.Lock()


def vider_cache():
    with _garde:
        _cache.clear()
        _verrous.clear()


def _en_cache(source, ctx):
    """(resultat, instant de lecture). Une erreur n'est pas mise en cache."""
    cle = (source.id, ctx.event, ctx.year, source.cle(ctx) if source.cle else None)
    with _garde:
        verrou = _verrous.setdefault(cle, threading.Lock())
    with verrou:
        entree = _cache.get(cle)
        if entree and time.monotonic() < entree[0]:
            return entree[1], entree[2]
        resultat = source.lire(ctx)
        _cache[cle] = (time.monotonic() + source.rythme_s, resultat, ctx.maintenant)
        return resultat, ctx.maintenant


def _erreur(code, source=None):
    return {"ok": False, "erreur": code, "releve_a": None, "lu_a": None, "perime": False,
            "mention": None, "rythme_s": source.rythme_s if source else None}


def _une_source(ident, ctx):
    source = SOURCES.get(ident)
    if source is None:
        return _erreur("source_inconnue")
    try:
        if not source.autorise(ctx.payload):
            return _erreur("non_autorise", source)
        resultat, lu_a = _en_cache(source, ctx)
        releve_a = _utc(resultat["releve_a"])
        limite = resultat["limite_s"]
        perime = bool(resultat.get("perime")) or bool(
            releve_a and limite is not None
            and (ctx.maintenant - releve_a).total_seconds() > limite)
        return {"ok": True, "releve_a": _iso(releve_a), "lu_a": _iso(lu_a), "perime": perime,
                "mention": resultat["mention"], "rythme_s": source.rythme_s,
                "donnees": resultat["donnees"]}
    except Exception:
        logger.exception("ecrans : source %s indisponible", ident)
        return _erreur("indisponible", source)


def lire_sources(ids, ctx):
    """{id: reponse} pour les MAX_SOURCES premiers identifiants distincts ; une
    source en panne n'empeche pas les autres."""
    return {ident: _une_source(ident, ctx) for ident in list(dict.fromkeys(ids))[:MAX_SOURCES]}
