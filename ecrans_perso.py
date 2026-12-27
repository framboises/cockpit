"""Ecrans personnalises : page "Mes ecrans", stockage et API.

  GET    /mes-ecrans       page de gestion (static/js/mes_ecrans.js), hors de
                           PAGE_REGISTRY : ouverte a tout compte humain
  GET    /mes-ecrans/<id>  affichage d'un ecran (static/js/ecrans_moteur.js),
                           404 s'il n'est pas a l'utilisateur
  GET    /api/ecrans       ecrans de l'utilisateur, version et catalogue autorise
                           (liste ordonnee des blocs autorises ayant une source)
  GET    /api/ecrans/donnees?sources=a,b
                           donnees des sources demandees (ecrans_sources.py)
  POST   /api/ecrans       creation (CSRF)
  PUT    /api/ecrans/<id>  modification (CSRF)
  DELETE /api/ecrans/<id>  suppression (CSRF)

Un document par utilisateur dans ecrans_perso : {user_id, version, ecrans}.
Toute ecriture porte la version lue : depassee, elle rend 409 sans rien ecraser.
Chacun n'atteint que ses ecrans (admin compris) ; les comptes borne n'en ont pas.
CSRF active : pas de csrf.exempt sur ce blueprint.

Conception : docs/superpowers/specs/2026-12-25-ecrans-personnalises-design.md
"""

import math
import secrets
import unicodedata
from datetime import datetime, timezone
from functools import wraps

from bson import ObjectId
from flask import Blueprint, jsonify, render_template, request
from pymongo.errors import DuplicateKeyError

import ecrans_sources
import event_courant as EC
import meteo
from base_comptes import base_comptes

ecrans_bp = Blueprint("ecrans_perso", __name__)

COLLECTION = "ecrans_perso"
MAX_ECRANS = 3
NOM_MAX = 40
# Proprietaire des ecrans en CODING quand le compte simule n'a pas de document users
ID_CODING = ObjectId("0" * 23 + "1")


def _bloc(label, icone, min_w=3, min_h=2):
    return {"label": label, "icone": icone, "min_w": min_w, "min_h": min_h}


# Catalogue. min_w / min_h valent pour Tele et Ordinateur ; sur Petit afficheur
# un instrument occupe toujours une case (1 x 1).
BLOCS = {
    "meteo": _bloc("Météo actuelle", "partly_cloudy_day"),
    "pluie_vent": _bloc("Pluie et vent", "air"),
    "radar": _bloc("Radar de pluie", "radar", 4, 3),
    "portes": _bloc("Portes", "door_front"),
    "presents": _bloc("Présents sur site", "groups"),
    "parkings": _bloc("Parkings et campings", "local_parking"),
    "temps_acces": _bloc("Temps d'accès", "schedule"),
    "trafic": _bloc("Alertes trafic", "traffic"),
    "fiches": _bloc("Fiches en cours", "assignment"),
    "intrusions": _bloc("Intrusions", "warning"),
    "timeline": _bloc("Prochains événements", "event"),
    "balises": _bloc("Balises GPS", "my_location"),
}

# Grille = "colonnes x lignes". Tele et Ordinateur n'en ont qu'une.
GRILLES = {
    "tele": ("12x6",),
    "ordinateur": ("12x8",),
    "petit": ("1x1", "2x1", "2x2", "3x2", "4x2"),
}

# Classes Unicode des caracteres qui forcent ou isolent un sens d'ecriture
_SENS_FORCE = {"LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI"}

# Codes d'erreur de valider_ecran qui ne sont pas des 400
_STATUTS = {"bloc_non_autorise": 403}


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def _nom_lisible(nom):
    """Ni demi-paire UTF-16 (impossible a enregistrer), ni caractere de controle
    ou saut de ligne, ni changement force du sens d'ecriture. Le liant sans
    chasse des emojis composes reste admis."""
    return not any(unicodedata.category(c) in ("Cs", "Cc", "Zl", "Zp")
                   or unicodedata.bidirectional(c) in _SENS_FORCE for c in nom)


def _zone(zone):
    """Zone du radar normalisee, None si invalide."""
    if not isinstance(zone, dict):
        return None
    bords = {}
    for cle in ("west", "south", "east", "north"):
        v = zone.get(cle)
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        try:
            v = float(v)
        except OverflowError:
            return None
        if not math.isfinite(v):
            return None
        bords[cle] = v
    if bords["west"] >= bords["east"] or bords["south"] >= bords["north"]:
        return None
    return bords


def valider_ecran(data, autorises, existants=frozenset()):
    """(ecran normalise, None) ou (None, code d'erreur). L'ecran rendu n'a pas
    d'id. `existants` : blocs deja poses, conserves meme si leur droit a ete
    retire depuis."""
    nom = data.get("nom")
    nom = nom.strip() if isinstance(nom, str) else ""
    if not 1 <= len(nom) <= NOM_MAX or not _nom_lisible(nom):
        return None, "nom_invalide"
    type_ = data.get("type")
    if not isinstance(type_, str) or type_ not in GRILLES:
        return None, "type_invalide"
    grille = data.get("grille")
    if grille is None and len(GRILLES[type_]) == 1:
        grille = GRILLES[type_][0]
    if grille not in GRILLES[type_]:
        return None, "grille_invalide"
    colonnes, lignes = (int(n) for n in grille.split("x"))

    blocs = data.get("blocs", [])
    if not isinstance(blocs, list):
        return None, "bloc_inconnu"
    poses, occupees = {}, set()
    for b in blocs:
        ident = b.get("bloc") if isinstance(b, dict) else None
        if not isinstance(ident, str) or ident not in BLOCS:
            return None, "bloc_inconnu"
        if ident in poses:
            return None, "bloc_en_double"
        if ident not in autorises and ident not in existants:
            return None, "bloc_non_autorise"
        x, y, w, h = (b.get(cle) for cle in ("x", "y", "w", "h"))
        # type() et non isinstance : True n'est pas une position
        if not all(type(v) is int for v in (x, y, w, h)):
            return None, "hors_grille"
        if x < 0 or y < 0 or x + w > colonnes or y + h > lignes:
            return None, "hors_grille"
        petit = type_ == "petit"
        if w < (1 if petit else BLOCS[ident]["min_w"]) or h < (1 if petit else BLOCS[ident]["min_h"]):
            return None, "trop_petit"
        if petit and (w, h) != (1, 1):
            return None, "grille_invalide"
        options = b.get("options", {})
        if not isinstance(options, dict):
            return None, "zone_invalide"
        gardees = {}
        if options.get("zone") is not None:
            zone = _zone(options["zone"]) if ident == "radar" else None
            if zone is None:
                return None, "zone_invalide"
            gardees["zone"] = zone
        cases = {(i, j) for i in range(x, x + w) for j in range(y, y + h)}
        if cases & occupees:
            return None, "chevauchement"
        occupees |= cases
        poses[ident] = {"bloc": ident, "x": x, "y": y, "w": w, "h": h, "options": gardees}
    return {"nom": nom, "type": type_, "grille": grille, "blocs": list(poses.values())}, None


# ---------------------------------------------------------------------------
# Acces
# ---------------------------------------------------------------------------

def _db():
    from app import db
    return db


def _erreur(statut, code):
    return jsonify({"ok": False, "erreur": code}), statut


def _blocs_autorises(payload):
    return ecrans_sources.blocs_autorises(payload)


def _proprietaire(f):
    """role_required("user") d'app.py (resolu a l'appel), borne refusee, puis
    passe a la route l'_id du compte connecte (ID_CODING a defaut, en CODING
    seulement)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        from app import CODING, est_jeton_borne, role_required

        @role_required("user")
        def garde():
            payload = request.user_payload
            if est_jeton_borne(payload):
                return _erreur(403, "borne_refusee")
            email = payload.get("email")
            user = base_comptes(_db())["users"].find_one({"email": email}, {"_id": 1}) if email else None
            if not user and not CODING:
                return _erreur(404, "utilisateur_inconnu")
            return f(user["_id"] if user else ID_CODING, *args, **kwargs)

        return garde()
    return wrapper


# ---------------------------------------------------------------------------
# Stockage
# ---------------------------------------------------------------------------

def _charger(user_id):
    doc = _db()[COLLECTION].find_one({"user_id": user_id})
    return (doc["version"], doc["ecrans"]) if doc else (0, [])


def _enregistrer(user_id, version, ecrans, ecran):
    """Ecriture atomique, conditionnee a la version lue. A la premiere (version
    0, upsert), l'index unique sur user_id refuse un second document."""
    col = _db()[COLLECTION]
    col.create_index("user_id", unique=True)  # sans effet s'il existe deja
    try:
        res = col.update_one({"user_id": user_id, "version": version},
                             {"$set": {"ecrans": ecrans, "version": version + 1}},
                             upsert=version == 0)
    except DuplicateKeyError:
        return _erreur(409, "version_perimee")
    if not res.modified_count and res.upserted_id is None:
        return _erreur(409, "version_perimee")
    return jsonify({"ok": True, "version": version + 1, "ecran": ecran})


def _corps():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _version_a_jour(data, version):
    return type(data.get("version")) is int and data["version"] == version


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@ecrans_bp.route("/mes-ecrans", methods=["GET"])
@_proprietaire
def page_mes_ecrans(_user_id):
    return render_template("mes_ecrans.html", user=request.user_payload,
                           max_ecrans=MAX_ECRANS, nom_max=NOM_MAX, grilles_petit=GRILLES["petit"],
                           blocs=BLOCS, enceinte=meteo.BBOX_SITE_DEFAUT)


@ecrans_bp.route("/mes-ecrans/<ident>", methods=["GET"])
@_proprietaire
def page_ecran(user_id, ident):
    ecrans = _charger(user_id)[1]
    ecran = next((e for e in ecrans if e["id"] == ident), None)
    return render_template("ecran_perso.html", ecran=ecran, blocs=BLOCS,
                           petits=[e for e in ecrans if e["type"] == "petit"]), 200 if ecran else 404


@ecrans_bp.route("/api/ecrans", methods=["GET"])
@_proprietaire
def api_lister(user_id):
    version, ecrans = _charger(user_id)
    autorises = _blocs_autorises(request.user_payload)
    # Liste et non objet : Flask trierait les cles, l'ordre de BLOCS se perdrait
    return jsonify({"version": version, "ecrans": ecrans,
                    "catalogue": [{"id": i, **b} for i, b in BLOCS.items() if i in autorises]})


@ecrans_bp.route("/api/ecrans/donnees", methods=["GET"])
@_proprietaire
def api_donnees(_user_id):
    db = _db()
    maintenant = datetime.now(timezone.utc)
    event, year = EC.current_event(db, maintenant)
    ctx = ecrans_sources.Contexte(db, request.user_payload, event, year, maintenant)
    ids = [i for i in request.args.get("sources", "").split(",") if i]
    return jsonify({"event": event, "year": year,
                    "maintenant": maintenant.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "sources": ecrans_sources.lire_sources(ids, ctx)})


@ecrans_bp.route("/api/ecrans", methods=["POST"])
@_proprietaire
def api_creer(user_id):
    data = _corps()
    version, ecrans = _charger(user_id)
    if not _version_a_jour(data, version):
        return _erreur(409, "version_perimee")
    if len(ecrans) >= MAX_ECRANS:
        return _erreur(409, "limite_atteinte")
    ecran, code = valider_ecran(data, _blocs_autorises(request.user_payload))
    if code:
        return _erreur(_STATUTS.get(code, 400), code)
    ecran = {"id": secrets.token_urlsafe(9), **ecran}
    return _enregistrer(user_id, version, ecrans + [ecran], ecran)


@ecrans_bp.route("/api/ecrans/<ident>", methods=["PUT"])
@_proprietaire
def api_modifier(user_id, ident):
    """Les champs absents du corps gardent leur valeur ; le type est fixe."""
    data = _corps()
    version, ecrans = _charger(user_id)
    actuel = next((e for e in ecrans if e["id"] == ident), None)
    if actuel is None:
        return _erreur(404, "ecran_inconnu")
    if not _version_a_jour(data, version):
        return _erreur(409, "version_perimee")
    voulu = {**actuel, **data}
    if voulu["type"] != actuel["type"]:
        return _erreur(400, "type_invalide")
    ecran, code = valider_ecran(voulu, _blocs_autorises(request.user_payload),
                                {b["bloc"] for b in actuel["blocs"]})
    if code:
        return _erreur(_STATUTS.get(code, 400), code)
    ecran = {"id": ident, **ecran}
    return _enregistrer(user_id, version,
                        [ecran if e["id"] == ident else e for e in ecrans], ecran)


@ecrans_bp.route("/api/ecrans/<ident>", methods=["DELETE"])
@_proprietaire
def api_supprimer(user_id, ident):
    data = _corps()
    version, ecrans = _charger(user_id)
    actuel = next((e for e in ecrans if e["id"] == ident), None)
    if actuel is None:
        return _erreur(404, "ecran_inconnu")
    if not _version_a_jour(data, version):
        return _erreur(409, "version_perimee")
    return _enregistrer(user_id, version, [e for e in ecrans if e["id"] != ident], actuel)
