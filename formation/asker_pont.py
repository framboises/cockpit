"""Client serveur a serveur Cockpit -> Asker : laissez-passer des convoques a la
selection PC Organisation. Contrat : docs/integrations/asker-formation.md.

Authentification double : jeton portail de l'utilisateur connecte, relaye tel quel
(`Authorization: Bearer`), et secret partage `X-Cockpit-Cle`
(COCKPIT_PONT_SECRET_ASKER, 32 caracteres min., sinon pont non configure). La
lecture des etats (`etats`) part avec le secret seul. URL : COCKPIT_PONT_URL_ASKER
(defaut http://127.0.0.1:4007, meme VM). Les deux sont lues a chaque appel.

Delais : connexion 3 s, reponse 8 s (15 s pour le PUT d'une visite) ; reponse
2 Mo max ; redirections non suivies. Ni le secret ni le jeton ne sont jamais
journalises. Aucun appel d'Asker vers Cockpit.
"""
import json
import logging
import os
import re
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

URL_DEFAUT = "http://127.0.0.1:4007"
PREFIXE = "/api/v2/visiteurs/cockpit"
SECRET_MIN = 32
TIMEOUT_LECTURE = (3, 8)
TIMEOUT_ECRITURE = (3, 15)
TAILLE_MAX = 2 * 1024 * 1024
PAQUET_ETATS = 50
REFERENCE_RE = re.compile(r"[a-z0-9:_-]{1,80}")

_AVERTI_HTTP = False


class AskerNonConfigure(Exception):
    """URL invalide ou secret du pont absent / trop court."""


class AskerIndisponible(Exception):
    """Asker injoignable, trop lent, en erreur 5xx, redirection ou reponse illisible / trop grosse."""


class AskerErreur(Exception):
    """Erreur au format Asker `{erreur: {code, message, details?}}`, relayee."""

    def __init__(self, statut, code, message, details=None):
        super().__init__("asker %s %s" % (statut, code))
        self.statut = statut
        self.code = code
        self.message = message
        self.details = details


def _url_base():
    return (os.environ.get("COCKPIT_PONT_URL_ASKER") or "").strip().rstrip("/") or URL_DEFAUT


def _secret():
    return (os.environ.get("COCKPIT_PONT_SECRET_ASKER") or "").strip()


def _url_valide(url):
    """True si l'URL est une base http(s) nue (sans identifiants, chemin, requete ni fragment)."""
    global _AVERTI_HTTP
    try:
        u = urlsplit(url)
        hote = u.hostname
        u.port
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.netloc or not hote:
        return False
    if "@" in u.netloc or u.query or u.fragment or u.path not in ("", "/"):
        return False
    if u.scheme == "http" and hote not in ("127.0.0.1", "::1", "localhost") and not _AVERTI_HTTP:
        _AVERTI_HTTP = True
        logger.warning("Pont Asker en http vers un hote non local (%s) : le jeton circule en clair", hote)
    return True


def configure():
    """True si l'URL est valide et le secret fait 32 caracteres au moins."""
    return _url_valide(_url_base()) and len(_secret()) >= SECRET_MIN


def verifier_reference(reference):
    if not isinstance(reference, str) or not REFERENCE_RE.fullmatch(reference):
        raise ValueError("reference_invalide")
    return reference


def _lire_borne(rep):
    try:
        annonce = int(rep.headers.get("Content-Length") or 0)
    except (TypeError, ValueError):
        annonce = 0
    if annonce > TAILLE_MAX:
        raise AskerIndisponible("reponse Asker trop volumineuse")
    tampon = bytearray()
    try:
        for morceau in rep.iter_content(chunk_size=65536):
            tampon.extend(morceau)
            if len(tampon) > TAILLE_MAX:
                raise AskerIndisponible("reponse Asker trop volumineuse")
    except requests.RequestException as e:
        raise AskerIndisponible("lecture Asker interrompue") from e
    return bytes(tampon)


def _decoder(contenu):
    try:
        return json.loads(contenu.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def _appel(methode, chemin, jeton=None, params=None, corps=None, timeout=TIMEOUT_LECTURE, jeton_requis=True):
    """Un appel ; rend le JSON (dict) d'une reponse 2xx ou leve."""
    if not configure():
        raise AskerNonConfigure("pont Asker non configure")
    if jeton_requis and not jeton:
        raise ValueError("jeton_portail_absent")
    # X-Real-IP : Asker refuse un appel sans adresse cliente (regle W4-07) ; Cockpit l'appelle
    # directement sur la meme VM, comme le script des jobs d'Asker.
    entetes = {"X-Cockpit-Cle": _secret(), "Accept": "application/json", "X-Real-IP": "127.0.0.1"}
    if jeton:
        entetes["Authorization"] = "Bearer " + jeton
    kw = {"headers": entetes, "timeout": timeout, "allow_redirects": False, "stream": True}
    if params:
        kw["params"] = params
    if corps is not None:
        kw["json"] = corps
    try:
        rep = requests.request(methode, _url_base() + PREFIXE + chemin, **kw)
    except requests.RequestException as e:
        logger.warning("Asker injoignable (%s %s) : %s", methode, chemin, type(e).__name__)
        raise AskerIndisponible("Asker injoignable") from e
    try:
        statut = rep.status_code
        if 300 <= statut < 400:
            logger.warning("Asker a repondu %s (%s %s) : redirection non suivie", statut, methode, chemin)
            raise AskerIndisponible("Asker a repondu %s" % statut)
        contenu = _lire_borne(rep)
    finally:
        try:
            rep.close()
        except Exception:
            pass
    donnees = _decoder(contenu)
    if statut >= 400:
        err = donnees.get("erreur") if isinstance(donnees, dict) else None
        if isinstance(err, dict) and (statut < 500 or statut == 503):
            code = str(err.get("code") or "")[:60]
            logger.warning("Asker %s %s -> %s %s", methode, chemin, statut, code)
            raise AskerErreur(statut, code, str(err.get("message") or "")[:300], err.get("details"))
        logger.warning("Asker a repondu %s (%s %s)", statut, methode, chemin)
        raise AskerIndisponible("Asker a repondu %s" % statut)
    if not isinstance(donnees, dict):
        raise AskerIndisponible("reponse Asker illisible")
    return donnees


def referentiel(jeton):
    """Sites, postes et lieux (avec parkings) que l'utilisateur du jeton peut choisir."""
    return _appel("GET", "/referentiel", jeton=jeton)


def synchroniser_visite(jeton, reference, corps):
    """PUT idempotent d'une visite (un creneau = une visite) ; rend {visiteId, statut, visiteurs}."""
    verifier_reference(reference)
    return _appel("PUT", "/visites/" + reference, jeton=jeton, corps=corps, timeout=TIMEOUT_ECRITURE)


def lire_visite(jeton, reference):
    """Etat courant d'une visite (meme forme que le PUT), sans rien modifier."""
    verifier_reference(reference)
    return _appel("GET", "/visites/" + reference, jeton=jeton)


def etats(references):
    """Etats de plusieurs visites, secret seul, par paquets de 50 :
    {"visites": {reference: {visiteId, statut, visiteurs: [{reference, etat, maj}]}}}."""
    refs = []
    for r in references or []:
        verifier_reference(r)
        if r not in refs:
            refs.append(r)
    out = {}
    for i in range(0, len(refs), PAQUET_ETATS):
        d = _appel("GET", "/etats", params={"references": ",".join(refs[i:i + PAQUET_ETATS])},
                   jeton_requis=False)
        visites = d.get("visites")
        if isinstance(visites, dict):
            out.update({k: v for k, v in visites.items() if isinstance(v, dict)})
    return {"visites": out}
