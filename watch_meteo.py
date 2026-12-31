"""Previsions meteo de la montre : prochaines heures et prochains jours.

Servies par /api/v1/watch/meteo, a la demande (le payload principal n'a pas la
place). Deux sources, celles que les ecrans du cockpit affichent deja :

  - les heures : `prochaines` de meteo_etat.etat_mur, la frise du mur meteo ;
  - les jours  : meteo_horaire, le bandeau de previsions de l'accueil.

Aucun import Flask ni app, `db` toujours passe en argument. Seuils : ceux de
titan_shared, jamais reecrits ici.
"""

import logging
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import meteo_etat
import meteo_horaire
from titan_shared.meteo import seuils

logger = logging.getLogger(__name__)

TZ_PARIS = ZoneInfo("Europe/Paris")

NB_HEURES = 12
NB_JOURS = 8

# Un jour dont il manque la moitie des heures donnerait un minimum, un maximum
# et un cumul de pluie faux : mieux vaut ne pas l'afficher.
HEURES_MIN_PAR_JOUR = 12


def _flottant(valeur):
    """Flottant ou None : .format() n'existe que sur Float en Monkey C."""
    return None if valeur is None else float(valeur)


def _epoch(jour, heure):
    instant = datetime.combine(jour, time(heure), tzinfo=TZ_PARIS)
    return int(instant.astimezone(timezone.utc).timestamp())


def niveau_rafale(kmh):
    """Echelle 0-3 de la montre, sur les seuils du mur."""
    if kmh is None:
        return 0
    paliers = (seuils.VENT_VIGILANCE_KMH, seuils.VENT_DANGER_KMH, seuils.VENT_CRITIQUE_KMH)
    return sum(1 for palier in paliers if kmh >= palier)


def niveau_pluie(mm):
    if mm is None:
        return 0
    return sum(1 for palier in (seuils.PLUIE_VIGILANCE_MM, seuils.PLUIE_ALERTE_MM) if mm >= palier)


def heures(db, now):
    """[[epoch, temperature, pluie mm, vent, rafale, niveau rafale, niveau pluie]]."""
    sortie = []
    jour = now.date()
    precedente = None
    for bloc in (meteo_etat.etat_mur(db, now) or {}).get("prochaines") or []:
        try:
            heure = int(str((bloc or {}).get("heure")).split(":")[0])
        except ValueError:
            continue
        if precedente is not None and heure <= precedente:
            jour += timedelta(days=1)       # la frise franchit minuit
        elif precedente is None and heure < now.hour:
            jour += timedelta(days=1)       # premiere heure deja le lendemain
        precedente = heure
        pluie, rafale = bloc.get("pluie_mm"), bloc.get("vent_rafale_kmh")
        sortie.append([_epoch(jour, heure), _flottant(bloc.get("temperature_c")), _flottant(pluie),
                       _flottant(bloc.get("vent_moyen_kmh")), _flottant(rafale),
                       niveau_rafale(rafale), niveau_pluie(pluie)])
    return sortie[:NB_HEURES]


def jours(db, now):
    """[[epoch de midi, min, max, pluie mm, rafale, niveau rafale, ciel, tendance 0/1]]
    a partir de DEMAIN : aujourd'hui est deja porte par les heures."""
    debut = now.date() + timedelta(days=1)
    fusion = meteo_horaire.jours(db, debut, debut + timedelta(days=NB_JOURS - 1))
    sortie = []
    for iso in sorted(fusion):
        entrees = fusion[iso]
        if len(entrees) < HEURES_MIN_PAR_JOUR:
            continue
        resume = meteo_horaire.resume_jour(iso, entrees)
        rafale = resume.get("Rafale max (km/h)")
        sortie.append([_epoch(datetime.strptime(iso, "%Y-%m-%d").date(), 12),
                       resume.get("Température Min (°C)"), resume.get("Température Max (°C)"),
                       _flottant(resume.get("Somme Pluviométrie (mm)")), _flottant(rafale),
                       niveau_rafale(rafale), resume.get("Ciel"),
                       1 if resume.get("Source") == "tendance" else 0])
    return sortie


def previsions(db, now):
    """{h, j}. Une moitie en panne vaut None, l'autre reste servie ; une liste
    vide veut dire << aucune prevision en base >>, pas << panne >>."""
    sortie = {}
    for cle, lire in (("h", heures), ("j", jours)):
        try:
            sortie[cle] = lire(db, now)
        except Exception as exc:
            logger.warning("watch_meteo : %s indisponible (%s)", cle, exc)
            sortie[cle] = None
    return sortie
