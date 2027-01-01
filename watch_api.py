"""Blueprint de l'API montre.

Authentifiee par jeton Bearer revocable, en lecture seule a UNE exception pres :
prendre en charge une alerte (/alertes/<id>/prendre), reservee aux jetons qui en
ont recu le droit et soumise au CSRF comme toute ecriture. Aucun acces direct a
Mongo depuis l'exterieur : cette couche est la seule surface exposee.
"""

import hashlib
import logging
import secrets
import time
from datetime import datetime, timedelta, timezone
from functools import wraps

from bson.errors import InvalidId
from bson.objectid import ObjectId
from flask import Blueprint, jsonify, request

import watch_alertes
import watch_guidage
import watch_listes
import watch_meteo
import watch_pages
import watch_peaks
import watch_state
import watch_timeline

logger = logging.getLogger(__name__)

watch_bp = Blueprint("watch", __name__, url_prefix="/api/v1/watch")

# Cache du payload. Meme principe que traffic.py : la charge Mongo est bornee
# quel que soit le rythme de polling, sans process supplementaire.
CACHE_TTL_S = 20

# Fenetre glissante par jeton. La montre consomme 5 requetes (app a 1 min) plus
# 1 (background) : la marge absorbe les reprises reseau sans jamais couvrir une
# boucle folle.
RATE_LIMIT_WINDOW_S = 300
RATE_LIMIT_MAX = 60

# Bride d'ecriture de la telemetrie : sans elle, une montre a 1 min de polling
# produirait 1 440 ecritures par jour pour un seul champ d'horodatage.
LAST_USED_THROTTLE_S = 60

# Le pic d'une edition close ne change plus jamais et watch_peaks a deja son
# cache persistant : cette fenetre-ci ne sert qu'a eviter de reparcourir la
# liste des editions et de relire Mongo a chaque ouverture du menu.
EDITIONS_CACHE_TTL_S = 3600

# La timeline change lentement (des horaires poses a l'avance), mais elle
# doit refleter l'ecoulement du temps : une vignette passee doit disparaitre.
# Soixante secondes tiennent les deux bouts -- le document timetable n'est lu
# qu'une fois par minute quel que soit le nombre de montres, et la liste ne
# retarde jamais de plus d'une minute sur ce que le cockpit affiche.
TIMELINE_CACHE_TTL_S = 60

_cache = {"at": 0.0, "payload": None}
_editions_cache = {"at": 0.0, "payload": None}
_timeline_cache = {"at": 0.0, "payload": None}

# Les previsions changent au rythme des modeles (une heure au mieux).
METEO_CACHE_TTL_S = 300
_meteo_cache = {"at": 0.0, "payload": None}

# Listes a la demande (watch_listes). Les balises bougent : dix secondes. Le
# calcul des portes et des terrains est plus lourd et change moins vite.
LISTES_TTL_S = {"balises": 10, "portes": 30, "parkings": 60, "fiches": 20,
                "alertes": 5, "point": 60}
_listes_cache = {}

# Positions du personnel, textes de main courante, detail des alertes : hors de
# portee d'un jeton tant qu'un administrateur ne lui en a pas donne le droit.
# Une montre se perd et son jeton est compile dans l'application.
LISTES_SENSIBLES = frozenset(("balises", "fiches", "alertes", "point"))
DROITS = ("terrain", "prendre")

# Duree de l'alerte d'essai : deux reveils du service de fond (5 min chacun),
# plus la marge d'un reveil retarde par la montre.
TEST_DUREE = timedelta(minutes=12)

# Apres un echec Waze direct, on n'insiste pas a chaque releve : la montre
# attendrait dix secondes toutes les vingt secondes.
WAZE_DIRECT_PAUSE_S = 60
_waze_direct_echec = {}
_rate_log = {}
_indexes_ready = False


def _db():
    """Base de l'environnement courant. Jamais de nom code en dur."""
    from app import db
    return db


def reset_cache():
    _cache["at"] = 0.0
    _cache["payload"] = None
    _editions_cache["at"] = 0.0
    _editions_cache["payload"] = None
    _timeline_cache["at"] = 0.0
    _timeline_cache["payload"] = None
    _meteo_cache["at"] = 0.0
    _meteo_cache["payload"] = None
    _listes_cache.clear()


def reset_rate_limit():
    _rate_log.clear()


def _ensure_indexes(db):
    global _indexes_ready
    if _indexes_ready:
        return
    db["watch_tokens"].create_index("token_sha256", unique=True)
    _indexes_ready = True


def _client_ip():
    # IP reelle posee par waitress (proxy de confiance IIS, cf. app.py)
    return request.remote_addr or "0.0.0.0"


def _maintenant():
    """Naif UTC, coherent avec ce que pymongo rend en lecture sur un client
    non tz_aware (celui de app.py). Comparer ce naif a un datetime conscient
    du fuseau leverait un TypeError des la deuxieme requete dans la fenetre
    de throttle : c'est exactement le bug trouve en verification bout en
    bout. Meme forme que meteo.py (datetime.now(timezone.utc).replace(
    tzinfo=None)), pas datetime.utcnow() qui est deprecie."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_token(db, label, created_by, emis_par_admin=False):
    """Emet un jeton. Le clair est renvoye une seule fois et jamais stocke.

    `emis_par_admin` : seul un administrateur en a vu le clair. C'est la
    condition pour lui donner plus tard des droits (admin_droits_token)."""
    _ensure_indexes(db)
    token = secrets.token_urlsafe(32)
    db["watch_tokens"].insert_one({
        "label": label,
        "token_sha256": hash_token(token),
        "created_at": _maintenant(),
        "created_by": created_by,
        "emis_par_admin": bool(emis_par_admin),
        "revoked": False,
        "revoked_at": None,
        "last_used_at": None,
        "last_ip": None,
        "use_count": 0,
    })
    return token


def verify_token(db, token):
    """Lookup indexe sur le hash : aucune comparaison de secrets."""
    _ensure_indexes(db)
    if not token:
        return None
    doc = db["watch_tokens"].find_one({"token_sha256": hash_token(token)})
    if not doc or doc.get("revoked"):
        return None
    return doc


def revoke_token(db, token_id):
    from bson import ObjectId
    try:
        oid = ObjectId(token_id)
    except Exception:
        return False
    res = db["watch_tokens"].update_one(
        {"_id": oid},
        {"$set": {"revoked": True,
                  "revoked_at": _maintenant()}},
    )
    return bool(getattr(res, "matched_count", 1))


def _touch_token(db, doc):
    """Telemetrie d'usage, bridee a une ecriture par minute."""
    dernier = doc.get("last_used_at")
    maintenant = _maintenant()
    if dernier is not None:
        if (maintenant - dernier).total_seconds() < LAST_USED_THROTTLE_S:
            return
    db["watch_tokens"].update_one(
        {"_id": doc["_id"]},
        {"$set": {"last_used_at": maintenant, "last_ip": _client_ip()},
         "$inc": {"use_count": 1}},
    )


def _rate_limited(cle):
    maintenant = time.time()
    debut = maintenant - RATE_LIMIT_WINDOW_S
    hist = [t for t in _rate_log.get(cle, []) if t > debut]
    if len(hist) >= RATE_LIMIT_MAX:
        _rate_log[cle] = hist
        return True
    hist.append(maintenant)
    _rate_log[cle] = hist
    if len(_rate_log) > 1000:
        mortes = [k for k, v in _rate_log.items()
                  if not any(t > debut for t in v)]
        for k in mortes:
            _rate_log.pop(k, None)
    return False


def bearer_required(f):
    """Auth par jeton. Repond 401 en JSON, jamais 302.

    @role_required redirige vers le portail, ce qui casserait un appel machine.
    """
    @wraps(f)
    def wrapper(*args, **kwargs):
        entete = request.headers.get("Authorization", "")
        if not entete.startswith("Bearer "):
            return jsonify({"ok": False, "error": "unauthorized"}), 401
        token = entete[7:].strip()

        db = _db()
        doc = verify_token(db, token)
        if doc is None:
            logger.info("Jeton montre refuse depuis %s", _client_ip())
            return jsonify({"ok": False, "error": "unauthorized"}), 401

        if _rate_limited(doc["token_sha256"]):
            reponse = jsonify({"ok": False, "error": "rate_limited"})
            reponse.headers["Retry-After"] = str(RATE_LIMIT_WINDOW_S)
            return reponse, 429

        _touch_token(db, doc)
        request.watch_token = doc
        return f(*args, **kwargs)

    return wrapper


EVENT_MODES = ("auto", "pinned")


def validate_config(payload):
    """Valide une configuration montre. Retourne (ok, code_erreur)."""
    mode = payload.get("event_mode", "auto")
    if mode not in EVENT_MODES:
        return False, "event_mode_invalide"

    if mode == "pinned":
        if not payload.get("event"):
            return False, "event_requis"
        try:
            int(payload.get("year"))
        except (TypeError, ValueError):
            return False, "year_requis"

    for regle in payload.get("alerts") or []:
        if not regle.get("slug"):
            return False, "slug_requis"
        try:
            niveau = int(regle.get("level"))
        except (TypeError, ValueError):
            return False, "level_invalide"
        if niveau < 1 or niveau > 3:
            return False, "level_invalide"

    seuils = payload.get("wbgt_levels")
    if seuils is not None:
        if len(seuils) != 3:
            return False, "wbgt_levels_invalides"
        try:
            valeurs = [float(s) for s in seuils]
        except (TypeError, ValueError):
            return False, "wbgt_levels_invalides"
        if valeurs != sorted(valeurs) or len(set(valeurs)) != 3:
            return False, "wbgt_levels_invalides"

    return True, None


def _admin_guard(strict=False):
    """Renvoie une reponse d'erreur si l'appelant n'est pas admin, sinon None.

    `strict` : la page Montre accordee par un groupe ne suffit pas. Reserve a
    ce qui donne acces a des donnees que ce groupe n'a pas forcement le droit
    de lire (positions du personnel, textes des fiches)."""
    import jwt as pyjwt
    from app import (CODING, decoder_jeton_portail, APP_KEY,
                     SUPER_ADMIN_ROLE)

    if CODING:
        return None

    token = request.cookies.get("access_token")
    if not token:
        return jsonify({"ok": False, "error": "unauthorized"}), 401
    try:
        payload = decoder_jeton_portail(token)
    except pyjwt.InvalidTokenError:
        return jsonify({"ok": False, "error": "unauthorized"}), 401

    # Un afficheur TV est plafonne a user partout (app.role_required), meme si
    # son compte portait par erreur un role plus eleve.
    from app import est_jeton_borne
    if est_jeton_borne(payload):
        return jsonify({"ok": False, "error": "forbidden"}), 403

    # Meme regle que role_required, qui garde la page, et que
    # field.py:admin_required : un super_admin global vaut admin sur chaque
    # application, sans role cockpit explicite. Sans ca, la page s'ouvre mais
    # tous ses appels API echouent en 403.
    is_super_admin = SUPER_ADMIN_ROLE in (payload.get("global_roles") or [])
    role = (payload.get("roles_by_app") or {}).get(APP_KEY)
    if not is_super_admin and role != "admin":
        if strict:
            return jsonify({"ok": False, "error": "forbidden"}), 403
        # Page Montre accordee par un groupe (app.ADMIN_PAGE_REGISTRY).
        # Introuvable (module app reduit, tests) : on ferme.
        import app as _app
        grant = getattr(_app, "request_admin_grant", None)
        if grant is None or not grant(payload):
            return jsonify({"ok": False, "error": "forbidden"}), 403
    return None


def _admin_identity():
    from app import CODING
    if CODING:
        return "dev"
    import jwt as pyjwt
    from app import decoder_jeton_portail
    token = request.cookies.get("access_token") or ""
    try:
        payload = decoder_jeton_portail(token)
    except pyjwt.InvalidTokenError:
        return "inconnu"
    return payload.get("email") or "inconnu"


@watch_bp.route("/admin/tokens", methods=["GET"])
def admin_list_tokens():
    refus = _admin_guard()
    if refus:
        return refus
    db = _db()
    docs = db["watch_tokens"].find({}, {"token_sha256": 0})
    sortie = []
    for doc in docs:
        doc["_id"] = str(doc["_id"])
        for cle in ("created_at", "revoked_at", "last_used_at"):
            valeur = doc.get(cle)
            if hasattr(valeur, "isoformat"):
                doc[cle] = valeur.isoformat()
        sortie.append(doc)
    return jsonify({"ok": True, "tokens": sortie})


@watch_bp.route("/admin/tokens", methods=["POST"])
def admin_create_token():
    refus = _admin_guard()
    if refus:
        return refus
    donnees = request.get_json(silent=True) or {}
    label = (donnees.get("label") or "").strip()
    if not label:
        return jsonify({"ok": False, "error": "label_requis"}), 400
    token = issue_token(_db(), label, _admin_identity(),
                        emis_par_admin=_admin_guard(strict=True) is None)
    # Le clair n'est renvoye qu'ici, une seule fois.
    return jsonify({"ok": True, "token": token})


@watch_bp.route("/admin/tokens/<token_id>/revoke", methods=["POST"])
def admin_revoke_token(token_id):
    refus = _admin_guard()
    if refus:
        return refus
    if not revoke_token(_db(), token_id):
        return jsonify({"ok": False, "error": "introuvable"}), 404
    return jsonify({"ok": True})


@watch_bp.route("/admin/config", methods=["GET"])
def admin_get_config():
    refus = _admin_guard()
    if refus:
        return refus
    db = _db()
    config = watch_state.read_config(db)
    definitions = list(db["cockpit_alert_definitions"].find(
        {}, {"_id": 0, "slug": 1, "name": 1, "enabled": 1}))
    evenements = list(db["evenement"].find({}, {"_id": 0, "nom": 1, "short": 1}))
    return jsonify({"ok": True, "config": config,
                    "definitions": definitions, "evenements": evenements})


@watch_bp.route("/admin/config", methods=["PUT"])
def admin_put_config():
    refus = _admin_guard()
    if refus:
        return refus
    donnees = request.get_json(silent=True) or {}
    ok, erreur = validate_config(donnees)
    if not ok:
        return jsonify({"ok": False, "error": erreur}), 400

    # Les regles cochees disent quelles alertes une montre lit en detail et peut
    # prendre en charge : les changer est un acte d'administrateur, et seulement
    # vers des definitions qui existent.
    def slugs(regles):
        return {r.get("slug") for r in regles or []}
    avant = slugs(watch_state.read_config(_db()).get("alerts"))
    ajouts = slugs(donnees.get("alerts")) - avant
    if ajouts:
        refus = _admin_guard(strict=True)
        if refus:
            return refus
        connus = {d.get("slug") for d in _db()["cockpit_alert_definitions"].find({}, {"slug": 1})}
        if ajouts - connus:
            return jsonify({"ok": False, "error": "alerte_inconnue"}), 400

    maj = {
        "event_mode": donnees.get("event_mode", "auto"),
        "event": donnees.get("event"),
        "year": int(donnees["year"]) if donnees.get("year") else None,
        "alerts": donnees.get("alerts") or [],
        "wbgt_levels": donnees.get("wbgt_levels")
                       or list(watch_state.WBGT_DEFAULT_LEVELS),
        "updated_at": datetime.now(timezone.utc),
        "updated_by": _admin_identity(),
    }
    _db()["watch_config"].update_one({"_id": "watch"}, {"$set": maj},
                                     upsert=True)
    reset_cache()
    return jsonify({"ok": True})


@watch_bp.route("/state", methods=["GET"])
@bearer_required
def state():
    """Etat commun a toutes les montres, plus le guidage propre a celle-ci.

    ⚠️ LE CACHE EST PARTAGE ENTRE TOUTES LES MONTRES. Le point de guidage,
    lui, est adresse a UNE montre : il ne peut donc pas entrer dans le
    payload mis en cache, sinon la premiere montre servie imposerait son
    point a toutes les autres pendant CACHE_TTL_S. Il est ajoute sur une
    COPIE, apres coup, a partir du jeton porteur de la requete -- et le
    payload en cache reste rigoureusement celui de tout le monde.

    La copie est superficielle (`dict(...)`) : on n'ajoute que des cles de
    premier niveau, les blocs imbriques ne sont jamais modifies.
    """
    sortie = _avec_guidage(_payload_commun(), request.watch_token)
    if sortie.get("gs") is not None:
        try:
            watch_guidage.marquer_servi(_db(), request.watch_token.get("_id"),
                                        sortie["gs"])
        except Exception:
            logger.exception("Guidage servi, mais trace impossible")
    return jsonify(sortie)


def _releve_waze_direct(flux):
    """Le releve Waze par le chemin exact du mur circulation, ou None.

    Appele seulement quand le collecteur est en retard. Un releve que
    traffic.py declare STALE n'est pas frais : la montre preferera dire
    qu'elle ne sait pas.
    """
    maintenant = time.time()
    if maintenant - _waze_direct_echec.get(flux, 0.0) < WAZE_DIRECT_PAUSE_S:
        return None
    try:
        import traffic
        if flux == "trafic":
            donnees, statut = traffic._get_waze_trafic_payload()
            donnees = (donnees or {}).get("routes")
        else:
            donnees, statut = traffic._get_waze_alerts_payload()
    except Exception:
        _waze_direct_echec[flux] = maintenant
        raise
    if statut == "STALE" or not isinstance(donnees, list):
        _waze_direct_echec[flux] = maintenant
        return None
    return donnees


watch_pages.RELEVE_DIRECT = _releve_waze_direct


def _payload_commun(frais=False):
    """Le payload commun, en cache CACHE_TTL_S. `frais` force le calcul (page
    d'administration : on y compare a un instant donne)."""
    maintenant = time.time()
    if (not frais and _cache["payload"] is not None
            and maintenant - _cache["at"] < CACHE_TTL_S):
        return _cache["payload"]
    payload = watch_state.build_state(
        _db(), datetime.now(), datetime.now(timezone.utc),
        peaks=watch_peaks, pages=watch_pages)
    _cache["payload"] = payload
    _cache["at"] = maintenant
    return payload


def _avec_guidage(payload, jeton):
    """Copie du payload, enrichie du guidage de CETTE montre.

    Deux champs, volontairement separes :

      - `gd` : le point complet (coordonnees, libelle). Il ne sert qu'a la
        page Guidage, donc il voyage dans les blocs de pages cote montre,
        que la glance et le service de fond ne deserialisent jamais.
      - `gs` : le seul compteur de sequence, dans le NOYAU du payload. C'est
        lui qui declenche la vibration a l'arrivee d'un point, et le service
        de fond ne lit que le noyau -- sans ce scalaire, un point envoye
        pendant que l'app est fermee n'aurait fait vibrer personne.

    Ne leve jamais : un guidage illisible laisse le reste du payload intact,
    meme regle que les quatre blocs de watch_pages.
    """
    sortie = dict(payload or {})
    bloc = None
    try:
        bloc = watch_guidage.read_point(_db(), (jeton or {}).get("_id"))
    except Exception:
        logger.exception("Guidage illisible, payload servi sans")
    # Le payload est commun : le detail sensible n'en sort que pour un jeton qui
    # a le droit terrain. Passage OBLIGE, c'est lui qui retire la cle privee.
    if "al" in sortie:
        sortie["al"] = watch_alertes.pour(
            sortie["al"], _a_droit(jeton, "terrain"), _peut_prendre(jeton))
    sortie["gd"] = bloc
    sortie["gs"] = bloc["s"] if bloc else None
    return sortie


@watch_bp.route("/timeline", methods=["GET"])
@bearer_required
def timeline():
    """Les prochaines vignettes de la timeline operationnelle.

    Endpoint PARESSEUX, sur le modele de /editions : la montre ne le
    demande qu'a l'ouverture de sa page Timeline. La liste complete pese
    ~570 octets, que le payload principal ne peut pas porter (il lui reste
    moins de 300 octets sur son budget de 2 Ko) et qu'il serait de toute
    facon absurde de transmettre a chaque releve pour une page consultee
    quelques fois par jour.

    Le payload principal porte, lui, la PROCHAINE vignette seule (`nx`,
    ~70 octets) : la page affiche donc quelque chose des son ouverture,
    depuis le cache, sans attendre cette requete ni meme etre a portee du
    telephone.

    Cache COMMUN a toutes les montres, contrairement au guidage : la
    timeline est la meme pour tout le monde. C'est ce qui permet de ne lire
    le document timetable qu'une fois par minute quel que soit le nombre de
    montres enrolees.
    """
    return jsonify(_timeline_commune())


def _evenement_rapporte(db, now_utc):
    """(event, year) que la montre rapporte, ou (None, None)."""
    config = watch_state.read_config(db)

    # Meme resolution d'evenement que build_state, AVEC les deux memes
    # gardes : le drapeau live ET la fraicheur du releve. Sans elles, la
    # requete remonterait le dernier releve connu quel que soit son age --
    # c'est exactement le defaut qui avait fait afficher a la montre les
    # entrees du 23 avril sous le libelle << 24HM 26 >> pendant des
    # semaines (cf. watch_state.read_counter). Ici, il ferait servir la
    # timeline d'une edition terminee.
    counter = None
    if watch_state.read_live_active(db):
        counter = watch_state.read_counter(
            db, watch_state.read_principal_id(db),
            max_age=watch_state.COUNTER_MAX_AGE, now_utc=now_utc)
    return watch_state.resolve_event(config, counter)


def _timeline_commune():
    maintenant = time.time()
    if (_timeline_cache["payload"] is not None
            and maintenant - _timeline_cache["at"] < TIMELINE_CACHE_TTL_S):
        return _timeline_cache["payload"]

    db = _db()
    now_utc = datetime.now(timezone.utc)
    event, year = _evenement_rapporte(db, now_utc)

    # Hors evenement, `counter` est nul et resolve_event rend (None, None)
    # en mode auto : prochaines() rend alors une liste vide, que la page
    # affiche << rien de prevu >>. C'est l'etat normal, pas une panne.
    payload = {"ok": True,
               "tl": watch_timeline.prochaines(db, event, year,
                                               now_utc=now_utc)}
    _timeline_cache["payload"] = payload
    _timeline_cache["at"] = maintenant
    return payload


@watch_bp.route("/meteo", methods=["GET"])
@bearer_required
def meteo():
    """Previsions des prochaines heures et des prochains jours (watch_meteo).

    Endpoint paresseux comme /timeline : demande a l'ouverture de la page
    meteo, jamais a chaque releve.
    """
    return jsonify(_meteo_commune())


def _meteo_commune():
    maintenant = time.time()
    if (_meteo_cache["payload"] is not None
            and maintenant - _meteo_cache["at"] < METEO_CACHE_TTL_S):
        return _meteo_cache["payload"]
    payload = {"ok": True}
    payload.update(watch_meteo.previsions(_db(), datetime.now()))
    # Une moitie en panne ne se met pas en cache : elle resterait absente cinq
    # minutes apres le retour de la source.
    if payload["h"] is not None and payload["j"] is not None:
        _meteo_cache["payload"] = payload
        _meteo_cache["at"] = maintenant
    return payload


# --- Listes a la demande et prise en charge ----------------------------


def _evenement_liste(db, now_utc):
    """L'evenement rapporte pendant le direct ; sinon celui du cockpit. Une
    montre restee epinglee sur une epreuve close rendrait autrement une main
    courante vide pendant que la SAISON vit."""
    if watch_state.read_live_active(db):
        event, year = _evenement_rapporte(db, now_utc)
        if event and year is not None:
            return event, year
    import event_courant
    event, year = event_courant.current_event(db)
    return event, watch_state._safe_int(year)


def _etat_balises(db, now_utc):
    """L'etat de la page Suivi GPS, tous groupes actifs."""
    import anoloc
    import balises_mur
    import event_courant
    event, year = _evenement_liste(db, now_utc)
    tablettes = {
        gid: [balises_mur.tablette(t) for t in docs]
        for gid, docs in anoloc._field_tablets_seeing_pair_by_group(db, event, year).items()}
    paires = list(event_courant.active_pairs(db))
    if event and year is not None and (event, year) not in paires:
        paires.append((event, year))
    return balises_mur.etat_mur(db, None, tablettes=tablettes, paires=paires,
                                maxi=balises_mur.SUIVI_MAX_GROUPES)


def _slugs_prenables(db):
    """SOS et alertes en mode critique : la regle de app.prendre_alerte."""
    return {"field_sos", "field-sos"} | {
        d.get("slug") for d in db["cockpit_alert_definitions"].find(
            {"display_mode": "critical"}, {"slug": 1})}


def _calculer_liste(db, quoi, droit_prendre):
    now_utc = datetime.now(timezone.utc)
    if quoi == "balises":
        return watch_listes.balises(_etat_balises(db, now_utc))
    if quoi == "alertes":
        return watch_listes.alertes(
            db, watch_state.read_config(db).get("alerts"), now_utc,
            _slugs_prenables(db) if droit_prendre else ())
    if quoi == "point":
        return watch_listes.point(db, now_utc)
    if quoi == "fiches":
        import app
        event, year = _evenement_liste(db, now_utc)
        saison = app.EC.is_saison(event)
        filtre, depuis = app._pcorg_ouvertes(
            {"$regex": "^PC[OS]\\." if saison else "^PCO"}, event, year)
        return watch_listes.fiches(db, filtre, depuis)
    event, year = _evenement_rapporte(db, now_utc)
    if not event or year is None:
        return []           # hors evenement : ni portes ni terrains en direct
    if quoi == "portes":
        import portes_etat
        return watch_listes.portes(portes_etat.etat(db, event, year, vue="tv"))
    import terrains_fill
    donnees = terrains_fill.calculer(db, event, year, illisible_inconnu=True)
    if not donnees["groups"]:
        # `year` est tantot un entier, tantot une chaine selon la collection.
        donnees = terrains_fill.calculer(db, event, str(year), illisible_inconnu=True)
    return watch_listes.parkings(donnees["groups"])


def _liste_commune(quoi, droit_prendre=False):
    cle = (quoi, bool(droit_prendre) and quoi == "alertes")
    maintenant = time.time()
    garde = _listes_cache.get(cle)
    if garde and maintenant - garde[0] < LISTES_TTL_S[quoi]:
        return garde[1]
    payload = {"ok": True, "q": quoi, "t": int(maintenant),
               "l": _calculer_liste(_db(), quoi, droit_prendre)}
    _listes_cache[cle] = (maintenant, payload)
    return payload


def _a_droit(jeton, droit):
    """Vrai seulement si le droit vaut exactement True : absent = refuse."""
    return ((jeton or {}).get("droits") or {}).get(droit) is True


def _peut_prendre(jeton):
    # Prendre en charge suppose de lire l'alerte.
    return _a_droit(jeton, "prendre") and _a_droit(jeton, "terrain")


@watch_bp.route("/liste/<quoi>", methods=["GET"])
@bearer_required
def liste(quoi):
    """Une liste de watch_listes, demandee a l'ouverture de sa page."""
    if quoi not in LISTES_TTL_S:
        return jsonify({"ok": False, "error": "liste_inconnue"}), 404
    # Avant toute lecture du cache, qui est commun a toutes les montres.
    if quoi in LISTES_SENSIBLES and not _a_droit(request.watch_token, "terrain"):
        return jsonify({"ok": False, "error": "droit_absent"}), 403
    return jsonify(_liste_commune(quoi, _peut_prendre(request.watch_token)))


@watch_bp.route("/csrf", methods=["GET"])
@bearer_required
def jeton_ecriture():
    """Jeton CSRF et cookie de session qui le porte, pour l'unique ecriture.

    Flask-WTF compare le jeton de l'en-tete a celui de la session, et la montre
    ne sait pas lire un Set-Cookie. On lui donne donc les deux dans le corps ;
    elle les renvoie tels quels et la verification reste celle de tout Cockpit,
    sans aucune exemption."""
    from flask import current_app, session
    from flask_wtf.csrf import generate_csrf
    if not _peut_prendre(request.watch_token):
        return jsonify({"ok": False, "error": "droit_absent"}), 403
    session.clear()         # une session neuve, qui ne porte que ce jeton
    jeton = generate_csrf()
    signeur = current_app.session_interface.get_signing_serializer(current_app)
    reponse = jsonify({"ok": True, "x": jeton, "c": "%s=%s" % (
        current_app.config["SESSION_COOKIE_NAME"], signeur.dumps(dict(session)))})
    reponse.headers["Cache-Control"] = "no-store"
    return reponse


@watch_bp.route("/alertes/<alert_id>/prendre", methods=["POST"])
@bearer_required
def prendre_alerte(alert_id):
    """<< Je prends >> depuis le poignet : meme effet que sur un poste."""
    if not _peut_prendre(request.watch_token):
        return jsonify({"ok": False, "error": "droit_absent"}), 403
    try:
        oid = ObjectId(alert_id)
    except (InvalidId, TypeError):
        return jsonify({"ok": False, "error": "invalid_id"}), 400
    db = _db()
    doc = db["cockpit_active_alerts"].find_one({"_id": oid}, {"definition_slug": 1})
    slug = (doc or {}).get("definition_slug")
    suivis = {r.get("slug") for r in watch_state.read_config(db).get("alerts") or []}
    if not slug or slug not in suivis:
        return jsonify({"ok": False, "error": "not_found"}), 404
    import app
    jeton = request.watch_token
    # L'auteur est LA MONTRE, pas la personne qui a emis son jeton : elle n'est
    # pas forcement celle qui la porte.
    corps, code = app.prendre_alerte(oid, slug, "%s (montre)" % jeton.get("label"),
                                     "watch:%s" % jeton["_id"])
    reset_cache()
    return jsonify(corps), code


@watch_bp.route("/admin/tokens/<token_id>/droits", methods=["POST"])
def admin_droits_token(token_id):
    """Donne ou retire un droit a une montre. Administrateur seulement : un
    groupe qui n'a que la page Montre ne doit pas pouvoir s'ouvrir par un jeton
    ce que ses propres droits lui refusent."""
    refus = _admin_guard(strict=True)
    if refus:
        return refus
    corps = request.get_json(silent=True) or {}
    droit, valeur = corps.get("droit"), corps.get("valeur") is True
    if droit not in DROITS:
        return jsonify({"ok": False, "error": "droit_inconnu"}), 400
    try:
        cible = ObjectId(token_id)
    except (InvalidId, TypeError):
        return jsonify({"ok": False, "error": "introuvable"}), 404
    db = _db()
    doc = db["watch_tokens"].find_one({"_id": cible})
    # Un jeton cree par un compte du groupe Montre est connu de ce compte : lui
    # donner un droit reviendrait a le donner a cette personne. Ceux d'avant ce
    # champ passent si c'est leur propre auteur, administrateur, qui les ouvre.
    if (valeur and doc and doc.get("emis_par_admin") is not True
            and doc.get("created_by") != _admin_identity()):
        return jsonify({"ok": False, "error": "jeton_a_reemettre_par_un_admin"}), 409
    res = db["watch_tokens"].update_one(
        {"_id": cible, "revoked": {"$ne": True}}, {"$set": {"droits." + droit: valeur}})
    if not res.matched_count:
        return jsonify({"ok": False, "error": "introuvable"}), 404
    logger.warning("Montre %s : droit %s %s par %s", token_id, droit,
                   "donne" if valeur else "retire", _admin_identity())
    return jsonify({"ok": True, "droit": droit, "valeur": valeur})


@watch_bp.route("/admin/listes", methods=["GET"])
def admin_listes():
    """Les listes que recoit la montre choisie, pour la simulation. Une source
    en panne rend None, sans masquer les autres."""
    refus = _admin_guard()
    if refus:
        return refus
    db, jeton = _db(), None
    try:
        jeton = db["watch_tokens"].find_one({"_id": ObjectId(str(request.args.get("montre")))})
    except (InvalidId, TypeError):
        pass
    sortie, complet = {}, _admin_guard(strict=True) is None
    for quoi in LISTES_TTL_S:
        # Ce que CETTE montre recevrait, et jamais plus que ce que la personne
        # qui regarde a le droit de lire.
        if quoi in LISTES_SENSIBLES and not (complet and _a_droit(jeton, "terrain")):
            sortie[quoi] = "droit"
            continue
        try:
            sortie[quoi] = _liste_commune(quoi, _peut_prendre(jeton))["l"]
        except Exception:
            logger.exception("Liste montre %s illisible", quoi)
            sortie[quoi] = None
    return jsonify({"ok": True, "listes": sortie})


# --- Apercu et essai : page d'administration --------------------------


@watch_bp.route("/admin/apercu", methods=["GET"])
def admin_apercu():
    """Ce que la montre recoit, pour la simulation et le controle.

    Memes fonctions que /state, /timeline et /meteo : la simulation ne peut pas
    montrer autre chose que ce qui part au poignet. Les valeurs des murs ne
    sont PAS calculees ici : la page les lit sur les API des murs eux-memes,
    sinon le controle comparerait le serveur a lui-meme.
    """
    refus = _admin_guard()
    if refus:
        return refus
    db = _db()
    now_utc = datetime.now(timezone.utc)
    jeton = None
    try:
        montre = ObjectId(str(request.args.get("montre")))
        jeton = db["watch_tokens"].find_one({"_id": montre}) or {"_id": montre}
    except (InvalidId, TypeError):
        pass        # pas de montre choisie : page Guidage vide
    if jeton and _admin_guard(strict=True) is not None:
        # Jamais plus que ce que la personne qui regarde a le droit de lire.
        jeton = {"_id": jeton["_id"]}

    etat = _avec_guidage(_payload_commun(frais=True), jeton)
    event, year = _evenement_rapporte(db, now_utc)
    courant = None
    try:
        import event_courant
        courant = event_courant.current_event(db)
    except Exception as exc:
        logger.warning("watch_api : evenement courant illisible (%s)", exc)
    return jsonify({
        "ok": True,
        "maintenant": int(now_utc.timestamp()),
        "state": etat,
        "tl": _timeline_commune()["tl"],
        "meteo": _meteo_commune(),
        "event": event, "year": year,
        "cockpit_event": courant[0] if courant else None,
        "cockpit_year": courant[1] if courant else None,
    })


@watch_bp.route("/admin/test", methods=["POST"])
def admin_alerte_test():
    """Lance une alerte d'essai, visible de la seule montre, pour TEST_DUREE."""
    refus = _admin_guard()
    if refus:
        return refus
    corps = request.get_json(silent=True) or {}
    try:
        niveau = int(corps.get("level", 2))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "level_invalide"}), 400
    if niveau < 1 or niveau > 3:
        return jsonify({"ok": False, "error": "level_invalide"}), 400
    genre = corps.get("type") or "simple"
    if genre not in watch_alertes.EXEMPLES:
        return jsonify({"ok": False, "error": "type_invalide"}), 400
    fin = _maintenant() + TEST_DUREE
    # Identifiant neuf a chaque essai : deux essais de suite vibrent tous deux.
    _db()["watch_config"].update_one(
        {"_id": "watch"},
        {"$set": {"test": {"id": secrets.token_hex(3), "level": niveau, "type": genre,
                           "until": fin, "by": _admin_identity()}}},
        upsert=True)
    reset_cache()
    return jsonify({"ok": True, "minutes": int(TEST_DUREE.total_seconds() // 60)})


# --- Guidage : routes d'administration --------------------------------
#
# Envoyer un point sur la montre de quelqu'un est une DIRECTIVE, pas une
# consultation : meme garde admin que la gestion des jetons, et on trace qui
# a envoye quoi (`sent_by`).


@watch_bp.route("/admin/guidage", methods=["GET"])
def admin_list_guidage():
    refus = _admin_guard()
    if refus:
        return refus
    return jsonify({"ok": True, "guidage": watch_guidage.list_points(_db())})


@watch_bp.route("/admin/guidage", methods=["POST"])
def admin_set_guidage():
    refus = _admin_guard()
    if refus:
        return refus
    corps = request.get_json(silent=True) or {}
    token_id = corps.get("token_id")
    if not token_id:
        return jsonify({"ok": False, "error": "montre_absente"}), 400

    db = _db()
    try:
        cible = ObjectId(str(token_id))
    except (InvalidId, TypeError):
        return jsonify({"ok": False, "error": "montre_inconnue"}), 400
    # La montre doit exister ET ne pas etre revoquee : ecrire un point pour
    # un jeton revoque le laisserait en base sans que rien ne le lise
    # jamais, et l'operateur croirait avoir envoye quelque chose.
    #
    # Le drapeau lu est `revoked`, exactement celui que verify_token teste --
    # PAS `revoked_at`, qui l'accompagne mais qu'aucune autre garde de ce
    # fichier ne consulte. Deux gardes qui ne lisent pas le meme champ
    # finissent toujours par diverger.
    doc = db["watch_tokens"].find_one({"_id": cible})
    if doc is None or doc.get("revoked"):
        return jsonify({"ok": False, "error": "montre_inconnue"}), 404

    try:
        point = watch_guidage.set_point(
            db, cible, corps.get("lat"), corps.get("lon"),
            corps.get("label"), sent_by=_admin_identity())
    except ValueError as erreur:
        return jsonify({"ok": False, "error": str(erreur)}), 400

    logger.info("Guidage envoye vers la montre %s par %s : %s",
                token_id, _admin_identity(), point.get("label"))
    return jsonify({"ok": True, "seq": point.get("seq"),
                    "label": point.get("label")})


@watch_bp.route("/admin/guidage/<token_id>", methods=["DELETE"])
def admin_clear_guidage(token_id):
    refus = _admin_guard()
    if refus:
        return refus
    try:
        cible = ObjectId(str(token_id))
    except (InvalidId, TypeError):
        return jsonify({"ok": False, "error": "montre_inconnue"}), 400
    efface = watch_guidage.clear_point(_db(), cible)
    return jsonify({"ok": True, "efface": efface})


@watch_bp.route("/editions", methods=["GET"])
@bearer_required
def editions():
    """Editions consultables avec leur pic, en une seule requete.

    Une requete donne la liste ET tous les pics : la montre n'a pas a demander
    edition par edition, et le plafond de 60 requetes / 300 s n'est jamais
    menace par l'ouverture du menu.

    Les editions sans pic exploitable sont OMISES, pas renvoyees avec un pic
    nul. Une ligne vide dans une liste se lit comme une edition sans public,
    alors qu'elle ne dit que l'absence de mesure -- et la montre n'a pas la
    place d'expliquer la nuance.
    """
    maintenant = time.time()
    if (_editions_cache["payload"] is not None
            and maintenant - _editions_cache["at"] < EDITIONS_CACHE_TTL_S):
        return jsonify(_editions_cache["payload"])

    db = _db()
    now_utc = datetime.now(timezone.utc)
    liste = []
    # Le compteur principal, comme le pic de la page 1 : sinon la meme edition
    # pouvait porter deux pics differents sur la meme montre.
    location_id = (watch_state.read_principal_id(db)
                   or getattr(watch_peaks, "DEFAULT_LOCATION_ID", "628"))
    for edition in watch_peaks.list_editions(db, now_utc=now_utc):
        pic, instant = watch_peaks.cached_peak(
            db, edition["event"], edition["year"],
            location_id=location_id, now_utc=now_utc)
        if pic is None:
            continue
        liste.append({
            "n": edition["label"],
            "ev": edition["event"],
            "y": edition["year"],
            "pk": pic,
            "pkt": int(instant.timestamp()) if instant else None,
        })

    payload = {"ok": True, "ed": liste}
    _editions_cache["payload"] = payload
    _editions_cache["at"] = maintenant
    return jsonify(payload)
