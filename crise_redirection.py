# crise_redirection.py - Les exercices de crise ont quitte Cockpit pour Cerebro
# (module « Exercices de crise », https://formation.lemans.org/crise).
#
# /crise, /crise/ et tout /crise/<chemin> repondent 302 vers la page /crise de
# Cerebro. Le chemin et la requete ne sont PAS repris : les adresses de
# l'ancien outil (gpmotos2026/master.html, livefeed.html...) n'ont pas
# d'equivalent dans Cerebro, et une adresse construite a partir de la requete
# ferait de Cockpit une redirection ouverte. Aucune authentification, aucun
# cookie, aucune lecture en base : un ancien lien ou favori mene simplement a
# « Mes exercices » de Cerebro, qui fait ses propres controles d'acces.
#
# Variable d'environnement :
#   - COCKPIT_CEREBRO_CRISE_URL : adresse absolue http(s) de la page /crise de
#     Cerebro (defaut https://formation.lemans.org/crise). Une valeur invalide
#     (schema autre que http / https, sans hote, avec identifiants, espaces ou
#     guillemets) est ignoree au profit du defaut, avec un avertissement.

import logging
import os
from urllib.parse import urlsplit

from flask import Blueprint, redirect

logger = logging.getLogger("crise_redirection")

URL_DEFAUT = "https://formation.lemans.org/crise"
VARIABLE = "COCKPIT_CEREBRO_CRISE_URL"
_INTERDITS = set(" \t\r\n\"'<>\\`")


def url_crise_cerebro(valeur):
    """Adresse de destination validee ; le defaut si `valeur` est vide ou invalide."""
    brut = (valeur or "").strip()
    if not brut:
        return URL_DEFAUT
    try:
        parties = urlsplit(brut)
    except ValueError:
        parties = None
    valide = (
        parties is not None
        and parties.scheme in ("http", "https")
        and bool(parties.hostname)
        and "@" not in parties.netloc
        and not parties.fragment
        and not any(c in _INTERDITS for c in brut)
    )
    if not valide:
        logger.warning("%s invalide : adresse par defaut %s", VARIABLE, URL_DEFAUT)
        return URL_DEFAUT
    return brut.rstrip("/") if parties.path not in ("", "/") else brut


crise_redirection_bp = Blueprint("crise_redirection", __name__)

URL_CRISE = url_crise_cerebro(os.getenv(VARIABLE))


def _vers_cerebro():
    reponse = redirect(URL_CRISE, code=302)
    reponse.headers["Cache-Control"] = "no-store"
    return reponse


@crise_redirection_bp.route("/crise", strict_slashes=False)
def crise_racine():
    return _vers_cerebro()


@crise_redirection_bp.route("/crise/<path:reste>")
def crise_chemin(reste):
    return _vers_cerebro()
