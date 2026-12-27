# anoloc.py - Blueprint Flask pour l'integration Anoloc GPS
# Lecture MongoDB uniquement (le collecteur anoloc_collector.py alimente les collections)
# Seules exceptions: test-login et anoloc-devices appellent l'API Anoloc directement

from flask import Blueprint, jsonify, request
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    TZ_LOCAL = ZoneInfo("Europe/Paris")
except ImportError:
    import dateutil.tz
    TZ_LOCAL = dateutil.tz.gettz("Europe/Paris")


def _now():
    return datetime.now(TZ_LOCAL)
from pymongo import MongoClient
from bson.objectid import ObjectId
import logging
import os
import random
import re
import requests
import string
import unicodedata

import balises_core as B
import balises_trace as _balises_trace
from base_comptes import base_comptes

anoloc_bp = Blueprint("anoloc", __name__)


def _iso(dt):
    if isinstance(dt, datetime):
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.isoformat()
    return ""

ANOLOC_API_BASE_DEFAULT = "https://app.lemans.anoloc.io/api/v3"
USER_AGENT = "COCKPIT-TITAN/1.0"

# Map route -> block_id pour la protection par bloc
_ROUTE_BLOCK_MAP = {
    "anoloc_live": "widget-right-4",
    "anoloc_status": "widget-right-4",
}

_TITAN_ENV = os.getenv("TITAN_ENV", "dev")
_IS_PROD = _TITAN_ENV.strip().lower() in {"prod", "production"}
_DB_NAME = "titan" if _IS_PROD else "titan_dev"
_CODING = os.getenv("CODING", "").lower() == "true"
_DEBUG_LOG = _TITAN_ENV == "dev" or _CODING
logger = logging.getLogger("anoloc")

# --- MongoDB connexion (lazy) ---
MONGO_URI = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
_mongo_client = None
_mongo_db = None


def _get_mongo_db():
    global _mongo_client, _mongo_db
    if _mongo_db is None:
        _mongo_client = MongoClient(MONGO_URI)
        _mongo_db = _mongo_client[_DB_NAME]
    return _mongo_db


# ---------------------------------------------------------------------------
# Auth & permissions (before_request) - meme pattern que traffic.py
# ---------------------------------------------------------------------------

@anoloc_bp.before_request
def _check_block_permission():
    """Verifie l'auth et les permissions de bloc pour toutes les routes anoloc."""
    from app import get_user_allowed_blocks
    import jwt as pyjwt
    from app import (
        decoder_jeton_portail, CODING, ROLE_HIERARCHY,
        ROLE_ORDER, APP_KEY, SUPER_ADMIN_ROLE,
    )

    if CODING:
        sim_role = request.args.get("as", "admin")
        if sim_role not in ROLE_HIERARCHY:
            sim_role = "admin"
        sim_level = ROLE_HIERARCHY[sim_role]
        sim_roles = [r for r in ROLE_ORDER if ROLE_HIERARCHY[r] <= sim_level]
        request.user_payload = {
            "apps": ["cockpit"],
            "roles_by_app": {"cockpit": sim_role},
            "global_roles": [],
            "roles": sim_roles,
            "app_role": sim_role,
            "is_super_admin": False,
            "firstname": "Bruce",
            "lastname": "WAYNE",
            "email": "bruce@wayneenterprise.com",
        }
    else:
        token = request.cookies.get("access_token")
        if not token:
            return jsonify({"error": "Authentification requise"}), 401
        try:
            payload = decoder_jeton_portail(token)
        except (pyjwt.ExpiredSignatureError, pyjwt.InvalidTokenError):
            return jsonify({"error": "Token invalide ou expire"}), 401

        global_roles = payload.get("global_roles", []) or []
        is_super_admin = SUPER_ADMIN_ROLE in global_roles
        roles_by_app = payload.get("roles_by_app", {}) or {}
        if not isinstance(roles_by_app, dict):
            roles_by_app = {}
        app_role = roles_by_app.get(APP_KEY)
        if not is_super_admin and not app_role:
            return jsonify({"error": "Acces non autorise"}), 403
        effective_role = "admin" if is_super_admin else app_role
        if effective_role in ROLE_HIERARCHY:
            payload["roles"] = [
                r for r in ROLE_ORDER
                if ROLE_HIERARCHY[r] <= ROLE_HIERARCHY[effective_role]
            ]
        else:
            payload["roles"] = []
        payload["app_role"] = effective_role
        payload["is_super_admin"] = is_super_admin
        request.user_payload = payload

    # Verifier la permission de bloc
    block_id = _ROUTE_BLOCK_MAP.get(request.endpoint)
    if block_id:
        allowed = get_user_allowed_blocks(request.user_payload)
        if allowed is not None and block_id not in allowed:
            return jsonify({"error": "Acces non autorise a ce widget"}), 403


def _get_api_base():
    """Retourne l'URL de base de l'API Anoloc depuis la config, ou le defaut."""
    db = _get_mongo_db()
    config = db["anoloc_config"].find_one({"_id": "global"}) or {}
    base = (config.get("api_base") or "").rstrip("/")
    return base or ANOLOC_API_BASE_DEFAULT


def _require_admin():
    """Retourne une erreur 403 si l'utilisateur n'est pas admin."""
    payload = getattr(request, "user_payload", {})
    if payload.get("app_role") != "admin" and not payload.get("is_super_admin"):
        return jsonify({"error": "Acces reserve aux administrateurs"}), 403
    return None


# ---------------------------------------------------------------------------
# Helper: visibilite des beacon_groups pour l'utilisateur courant
# ---------------------------------------------------------------------------

def _get_user_visible_groups(config):
    """Retourne la liste des beacon_group IDs visibles pour l'user courant, ou None (tous)."""
    payload = getattr(request, "user_payload", {})
    if payload.get("is_super_admin") or payload.get("app_role") == "admin":
        return None  # admin voit tout

    visibility = config.get("group_visibility") or {}
    if not visibility:
        return None  # pas de restrictions configurees

    # Trouver les groupes cockpit de l'utilisateur
    from app import COL_USER_GROUPS, COL_GROUPS
    email = payload.get("email", "")
    db = _get_mongo_db()
    user_doc = base_comptes(db)["users"].find_one({"email": email}, {"_id": 1})
    if not user_doc:
        return None

    ug = COL_USER_GROUPS.find_one({"user_id": user_doc["_id"]})
    group_ids = (ug.get("groups") or []) if ug else []
    if not group_ids:
        return None

    # Union des beacon_groups visibles pour tous les groupes cockpit de l'user
    visible = set()
    for gid in group_ids:
        gid_str = str(gid)
        grp_vis = visibility.get(gid_str)
        if grp_vis is None:
            return None  # un groupe sans restriction = tout visible
        visible.update(grp_vis)
    return visible if visible else set()


# ---------------------------------------------------------------------------
# Helper: tablettes Field (field_devices) filtrees par event/year
# ---------------------------------------------------------------------------

def _get_field_tablets_by_group(db, event, year):
    """Retourne un dict {beacon_group_id: [tablet_doc, ...]} pour event/year donnes.
    Les tablettes revoquees sont exclues. Un event/year vide retourne {}."""
    if not event or not year:
        return {}
    by_group = {}
    try:
        cursor = db["field_devices"].find({
            "event": event,
            "year": str(year),
            "revoked": {"$ne": True},
        })
    except Exception:
        return {}
    for t in cursor:
        gid = t.get("beacon_group_id")
        if not gid:
            continue
        by_group.setdefault(gid, []).append(t)
    return by_group


def _field_tablets_seeing_pair_by_group(db, event, year):
    """Comme _get_field_tablets_by_group, mais pour les tablettes pouvant
    porter une fiche de event/year (field.devices_seeing_pair_filter), hors
    tablettes d'epreuve terminee pas encore balayees."""
    if not event or not year:
        return {}
    by_group = {}
    try:
        import field as _F
        q = {"revoked": {"$ne": True}}
        q.update(_F.devices_seeing_pair_filter(db, event, year))
        cursor = list(db["field_devices"].find(q))
    except Exception:
        return _get_field_tablets_by_group(db, event, year)
    for t in cursor:
        gid = t.get("beacon_group_id")
        if not gid:
            continue
        try:
            if _F._device_expired(db, t):
                continue
        except Exception:
            pass
        by_group.setdefault(gid, []).append(t)
    return by_group


def _tablet_to_device(tablet):
    """Convertit un field_devices doc en structure compatible anoloc devices."""
    last_pos = tablet.get("last_position") or {}
    last_seen = tablet.get("last_seen")
    if isinstance(last_seen, datetime):
        if last_seen.tzinfo is None:
            last_seen = last_seen.replace(tzinfo=timezone.utc)
    online = False
    age = None
    if last_seen:
        age = (datetime.now(timezone.utc) - last_seen).total_seconds()
        if age < 120:  # 2 min => online
            online = True
    # Meme regle que les balises (balises_core._is_stale) : hors ligne depuis
    # plus de 24 h (ou jamais vue) = plus de pin sur la carte (08/11/2026).
    stale = B._is_stale(online, age)
    bat = last_pos.get("battery")
    try:
        bat_int = int(round(float(bat))) if bat is not None else None
    except (TypeError, ValueError):
        bat_int = None
    patrol_status = tablet.get("status") or "patrouille"
    status_since = tablet.get("status_since")
    if isinstance(status_since, datetime):
        if status_since.tzinfo is None:
            status_since = status_since.replace(tzinfo=timezone.utc)
        status_since_iso = status_since.isoformat()
    else:
        status_since_iso = ""
    return {
        "id": "field:" + str(tablet.get("_id")),
        "label": tablet.get("name") or "?",
        "lat": last_pos.get("lat"),
        "lng": last_pos.get("lng"),
        "speed": last_pos.get("speed") or 0,
        "heading": last_pos.get("heading") or 0,
        "status": "running" if online else "offline",
        "battery_pct": bat_int,
        "gps_fix": 1 if online and last_pos.get("lat") is not None else 0,
        "sent_at": last_seen.isoformat() if last_seen else "",
        "last_real_at": last_seen.isoformat() if last_seen else "",
        "collected_at": last_seen.isoformat() if last_seen else "",
        "online": online,
        "stale": stale,
        "last_at": last_seen.isoformat() if last_seen else None,
        "kind": "tablet",
        "patrol_status": patrol_status,
        "patrol_status_since": status_since_iso,
        "category": tablet.get("category"),
        "active_fiche_id": tablet.get("active_fiche_id"),
        "fin_comment": tablet.get("fin_comment") or "",
    }


# ---------------------------------------------------------------------------
# Routes: lecture MongoDB
# ---------------------------------------------------------------------------

@anoloc_bp.route("/anoloc/live")
def anoloc_live():
    """Positions live de tous les devices, filtrees par visibilite."""
    db = _get_mongo_db()
    config = db["anoloc_config"].find_one({"_id": "global"})
    if not config or not config.get("enabled"):
        return jsonify({"groups": {}, "enabled": False})

    visible_groups = _get_user_visible_groups(config)

    # Lire anoloc_latest (positions connues, toutes sources)
    latest_docs = {doc["_id"]: doc for doc in db["anoloc_latest"].find()}
    tlt_devices = B.devices_by_id(db)
    tlt_settings = B.get_settings(db)

    # Construire les groupes a partir de la config (pas seulement anoloc_latest)
    # enabled par defaut si le champ est absent (retrocompatibilite)
    # Utiliser enumerate + index comme cle pour gerer les IDs dupliques
    active_groups = [
        g for g in config.get("beacon_groups", []) if g.get("enabled") is not False
    ]

    groups = {}

    for idx, grp_cfg in enumerate(active_groups):
        grp_id = grp_cfg["id"]
        # Si ID duplique, utiliser label slugifie comme cle de sortie
        out_key = grp_id
        if out_key in groups:
            slug = unicodedata.normalize("NFD", grp_cfg.get("label", "")).encode("ascii", "ignore").decode()
            out_key = "grp-" + re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
            suffix = 2
            while out_key in groups:
                out_key = out_key + "-" + str(suffix)
                suffix += 1

        if visible_groups is not None and grp_id not in visible_groups:
            continue

        groups[out_key] = {
            "label": grp_cfg.get("label", grp_id),
            "icon": grp_cfg.get("icon", "location_on"),
            "color": grp_cfg.get("color", "#6366f1"),
            "devices": [],
        }

        for dev_id in grp_cfg.get("anoloc_device_ids", []):
            doc = latest_docs.get(dev_id)
            if doc:
                # En ligne / GPS : une regle par source (balises_core.device_state).
                # Anoloc : statut != offline et vraie trame < 30 min, GPS < 5 min.
                # Teltonika : dernier message < 3 periodes attendues, GPS = fix
                # du dernier message.
                st = B.device_state(doc, device=tlt_devices.get(dev_id), settings=tlt_settings)
                entry = {
                    "id": dev_id,
                    "label": doc.get("label", dev_id),
                    "lat": doc.get("lat"),
                    "lng": doc.get("lng"),
                    "speed": doc.get("speed", 0),
                    "heading": doc.get("heading", 0),
                    "status": doc.get("status", "offline"),
                    "battery_pct": doc.get("battery_pct"),
                    "gps_fix": st["gps_fix"],
                    "sent_at": _iso(doc.get("sent_at")) or str(doc.get("sent_at") or ""),
                    "last_real_at": _iso(doc.get("last_real_at")),
                    "collected_at": _iso(doc.get("collected_at")),
                    "online": st["online"],
                    # Hors ligne depuis > 24 h : plus de pin sur la carte
                    "stale": st["stale"],
                    "last_at": _iso(st["last_at"]),
                    "source": B.source_of(dev_id),
                }
                if not st["online"]:
                    # Valeurs figees du dernier contact : ne pas les presenter
                    # comme actuelles (statut "en mouvement", batterie, vitesse).
                    entry.update({"status": "offline", "speed": 0})
                if B.is_teltonika_id(dev_id):
                    entry.update({
                        "last_msg_at": _iso(doc.get("last_msg_at")),
                        "charging": doc.get("charging"),
                        "battery_voltage": doc.get("battery_voltage"),
                        "gsm_level": doc.get("gsm_level"),
                        "movement": doc.get("movement"),
                    })
                groups[out_key]["devices"].append(entry)
            else:
                # Device configure mais jamais collecte — utiliser le label sauvegarde
                dev_labels = grp_cfg.get("device_labels") or {}
                groups[out_key]["devices"].append({
                    "id": dev_id,
                    "label": dev_labels.get(dev_id, dev_id),
                    "lat": None,
                    "lng": None,
                    "speed": 0,
                    "heading": 0,
                    "status": "offline",
                    "battery_pct": None,
                    "sent_at": "",
                    "collected_at": "",
                    "online": False,
                    "stale": True,
                    "source": B.source_of(dev_id),
                })

    # Fusion des tablettes Field filtrees par event/year (rendering mixte)
    event = request.args.get("event")
    year = request.args.get("year")
    tablets_by_group = _get_field_tablets_by_group(db, event, year)
    for gid, tablets in tablets_by_group.items():
        if gid not in groups:
            continue  # groupe pas visible ou desactive
        for t in tablets:
            groups[gid]["devices"].append(_tablet_to_device(t))

    return jsonify({"groups": groups, "enabled": True})


@anoloc_bp.route("/anoloc/trail")
def anoloc_trail():
    """Retourne l'historique des positions d'un device (balise ou tablette).
    Params: device_id (requis), minutes (defaut 60, max 1440 = 24h)."""
    device_id = request.args.get("device_id", "").strip()
    if not device_id:
        return jsonify({"ok": False, "error": "missing_device_id"}), 400

    try:
        minutes = int(request.args.get("minutes", 60))
    except (TypeError, ValueError):
        minutes = 60
    minutes = max(5, min(minutes, 1440))

    db = _get_mongo_db()
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)

    cursor = db["anoloc_positions"].find(
        {"device_id": device_id, "collected_at": {"$gte": since}},
        {"lat": 1, "lng": 1, "speed": 1, "collected_at": 1, "_id": 0},
    ).sort("collected_at", 1)

    points, track = [], []
    for doc in cursor:
        lat = doc.get("lat")
        lng = doc.get("lng")
        if lat is None or lng is None:
            continue
        ts = doc.get("collected_at")
        points.append({
            "lat": lat,
            "lng": lng,
            "speed": doc.get("speed", 0),
            "ts": _iso(ts) if isinstance(ts, datetime) else str(ts or ""),
        })
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            track.append({"lat": lat, "lng": lng, "t": ts.timestamp()})

    # Trace recalee sur les voies (affichage seul) ; les tablettes (pietons
    # possibles) restent en trait direct
    match = not device_id.startswith("field:")
    try:
        segments, matching = _balises_trace.build_segments(track, match=match)
    except Exception:
        logger.exception("recalage de la trace %s", device_id)
        segments, matching = _balises_trace.build_segments(track, match=False)

    return jsonify({"ok": True, "device_id": device_id, "minutes": minutes, "points": points,
                    "segments": segments, "matching": matching})


@anoloc_bp.route("/anoloc/vehicles-by-category")
def anoloc_vehicles_by_category():
    """Retourne {category: [{id, label}, ...]} pour les groupes qui ont des
    categories. Une unite a plusieurs categories (groupe `pco_categories` ou
    tablette `categories`, "*" = toutes) figure dans chacune.
    Inclut aussi les tablettes Field, meme si l integration anoloc est desactivee."""
    import field as _F
    db = _get_mongo_db()
    config = db["anoloc_config"].find_one({"_id": "global"}) or {}
    anoloc_enabled = bool(config.get("enabled"))

    visible_groups = _get_user_visible_groups(config) if config else None
    result = {}
    seen = {}  # category -> set of device ids (deduplicate)

    def _add(cats, key, entry):
        for cat in _F.concrete_categories(cats):
            if cat not in result:
                result[cat] = []
                seen[cat] = set()
            if key in seen[cat]:
                continue
            seen[cat].add(key)
            result[cat].append(dict(entry))

    if anoloc_enabled:
        for grp in config.get("beacon_groups", []):
            if grp.get("enabled") is False:
                continue
            cats = _F.group_categories(grp)
            if not cats:
                continue
            if visible_groups is not None and grp["id"] not in visible_groups:
                continue

            dev_labels = grp.get("device_labels") or {}
            for dev_id in grp.get("anoloc_device_ids", []):
                _add(cats, dev_id, {"id": dev_id, "label": dev_labels.get(dev_id, dev_id)})

    # Fusion tablettes Field qui voient event/year (field.device_pairs : leur
    # appairage + les evenements actifs ; une tablette SAISON est proposee sur
    # une epreuve active) - independante d anoloc enabled
    event = request.args.get("event")
    year = request.args.get("year")
    tablets_by_group = _field_tablets_seeing_pair_by_group(db, event, year)
    cat_by_group = {
        g["id"]: _F.group_categories(g)
        for g in (config.get("beacon_groups", []) or [])
        if g.get("enabled") is not False and _F.group_categories(g)
    }
    declarant_groups = {
        g["id"] for g in (config.get("beacon_groups", []) or [])
        if g.get("id") and g.get("declarant")
    }
    for gid, tablets in tablets_by_group.items():
        if visible_groups is not None and gid not in visible_groups:
            continue
        # Groupe en mode declarant : ses tablettes ne sont jamais engageables
        if gid in declarant_groups:
            continue
        for t in tablets:
            # Categories choisies a l'appairage, a defaut celles du groupe : une
            # tablette n'est proposee que sur les fiches de ses categories.
            cats = _F._device_categories(db, t, cat_by_group)
            if not cats:
                continue
            label = t.get("name") or "?"
            _add(cats, label, {"id": "field:" + str(t.get("_id")), "label": label})

    return jsonify(result)


@anoloc_bp.route("/anoloc/status")
def anoloc_status():
    """Resume: nombre de devices online/offline par groupe."""
    db = _get_mongo_db()
    config = db["anoloc_config"].find_one({"_id": "global"})
    if not config or not config.get("enabled"):
        return jsonify({"enabled": False, "groups": {}})

    visible_groups = _get_user_visible_groups(config)
    docs = list(db["anoloc_latest"].find())
    tlt_devices = B.devices_by_id(db)
    tlt_settings = B.get_settings(db)
    beacon_groups_map = {
        g["id"]: g for g in config.get("beacon_groups", []) if g.get("enabled") is not False
    }

    groups = {}
    for doc in docs:
        grp_id = doc.get("beacon_group")
        if not grp_id or grp_id not in beacon_groups_map:
            continue
        if visible_groups is not None and grp_id not in visible_groups:
            continue

        if grp_id not in groups:
            grp_cfg = beacon_groups_map[grp_id]
            groups[grp_id] = {
                "label": grp_cfg.get("label", grp_id),
                "icon": grp_cfg.get("icon", "location_on"),
                "color": grp_cfg.get("color", "#6366f1"),
                "online": 0,
                "offline": 0,
                "total": 0,
            }

        is_online = B.device_state(doc, device=tlt_devices.get(doc.get("_id")),
                                   settings=tlt_settings)["online"]
        if is_online:
            groups[grp_id]["online"] += 1
        else:
            groups[grp_id]["offline"] += 1
        groups[grp_id]["total"] += 1

    # Fusion tablettes Field
    event = request.args.get("event")
    year = request.args.get("year")
    tablets_by_group = _get_field_tablets_by_group(db, event, year)
    for gid, tablets in tablets_by_group.items():
        if gid not in beacon_groups_map:
            continue
        if visible_groups is not None and gid not in visible_groups:
            continue
        if gid not in groups:
            grp_cfg = beacon_groups_map[gid]
            groups[gid] = {
                "label": grp_cfg.get("label", gid),
                "icon": grp_cfg.get("icon", "location_on"),
                "color": grp_cfg.get("color", "#6366f1"),
                "online": 0,
                "offline": 0,
                "total": 0,
            }
        for t in tablets:
            dev = _tablet_to_device(t)
            if dev["online"]:
                groups[gid]["online"] += 1
            else:
                groups[gid]["offline"] += 1
            groups[gid]["total"] += 1

    return jsonify({"enabled": True, "groups": groups})


# ---------------------------------------------------------------------------
# Routes: live-control (activation collecte)
# ---------------------------------------------------------------------------

LIVE_CONTROL_ID = "live-control"

@anoloc_bp.route("/anoloc/live-control", methods=["GET"])
def anoloc_live_control_get():
    """Retourne l'etat du live-control."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    doc = db["anoloc_config"].find_one({"_id": LIVE_CONTROL_ID}) or {}
    doc.pop("_id", None)
    # Convertir les dates en string
    for k in ("last_run",):
        if isinstance(doc.get(k), datetime):
            doc[k] = doc[k].isoformat()
    return jsonify(doc)


@anoloc_bp.route("/anoloc/live-control", methods=["POST"])
def anoloc_live_control_set():
    """Active ou desactive la collecte et/ou le logging."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    data = request.get_json(force=True)
    update = {"updatedAt": _now()}
    if "collecting" in data:
        update["collecting"] = bool(data["collecting"])
    if "logging" in data:
        update["logging"] = bool(data["logging"])
    db["anoloc_config"].update_one(
        {"_id": LIVE_CONTROL_ID},
        {"$set": update},
        upsert=True,
    )
    return jsonify({"ok": True})


@anoloc_bp.route("/anoloc/logs", methods=["GET"])
def anoloc_logs_get():
    """Retourne les derniers logs du collecteur."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    limit = min(int(request.args.get("limit", 50)), 200)
    docs = list(db["anoloc_logs"].find().sort("ts", -1).limit(limit))
    logs = []
    for doc in docs:
        doc.pop("_id", None)
        if isinstance(doc.get("ts"), datetime):
            doc["ts"] = doc["ts"].isoformat()
        logs.append(doc)
    return jsonify({"logs": logs})


@anoloc_bp.route("/anoloc/logs", methods=["DELETE"])
def anoloc_logs_clear():
    """Vide les logs."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    db["anoloc_logs"].delete_many({})
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Routes: config admin
# ---------------------------------------------------------------------------

@anoloc_bp.route("/anoloc/config", methods=["GET"])
def anoloc_config_get():
    """Retourne la configuration Anoloc (password masque)."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    config = db["anoloc_config"].find_one({"_id": "global"}) or {}

    # Auto-correction des IDs dupliques dans beacon_groups
    raw_groups = config.get("beacon_groups", [])
    seen_ids = set()
    has_dupes = False
    fixed_groups = []
    for g in raw_groups:
        gid = g.get("id", "")
        if gid in seen_ids:
            has_dupes = True
            slug = unicodedata.normalize("NFD", g.get("label", "")).encode("ascii", "ignore").decode()
            new_id = "grp-" + re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
            while new_id in seen_ids:
                new_id += "-" + "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
            g = {**g, "id": new_id}
            gid = new_id
        seen_ids.add(gid)
        fixed_groups.append(g)
    if has_dupes:
        db["anoloc_config"].update_one(
            {"_id": "global"},
            {"$set": {"beacon_groups": fixed_groups, "updatedAt": _now()}},
        )
        config["beacon_groups"] = fixed_groups

    config.pop("_id", None)
    # Masquer le password
    if config.get("password"):
        config["password"] = "********"
    return jsonify(config)


@anoloc_bp.route("/anoloc/config", methods=["POST"])
def anoloc_config_save():
    """Sauvegarder la configuration Anoloc."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    data = request.get_json(force=True)

    existing = db["anoloc_config"].find_one({"_id": "global"}) or {}

    # Dedupliquer les IDs de beacon_groups (corrige les doublons existants)
    raw_groups = data.get("beacon_groups", existing.get("beacon_groups", []))
    seen_ids = set()
    deduped_groups = []
    for g in raw_groups:
        gid = g.get("id", "")
        if gid in seen_ids:
            # Generer un nouvel ID unique a partir du label
            slug = unicodedata.normalize("NFD", g.get("label", "")).encode("ascii", "ignore").decode()
            slug = re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")
            new_id = "grp-" + slug
            while new_id in seen_ids:
                new_id += "-" + "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
            g = {**g, "id": new_id}
            gid = new_id
        seen_ids.add(gid)
        deduped_groups.append(g)

    # Balises Teltonika : libelle de reference = parc (balises_devices), recopie
    # dans device_labels (main courante, collisions de noms Field)
    tlt = B.devices_by_id(db)
    import field as _F
    for g in deduped_groups:
        # Categories du groupe (liste, "*" = toutes) : valeurs inconnues
        # ecartees, ancien `pco_category` tenu a jour (premiere categorie)
        brut = g.get("pco_categories") if isinstance(g.get("pco_categories"), list) else g.get("pco_category")
        brut = brut if isinstance(brut, list) else [brut]
        cats = _F.clean_categories([c for c in brut if _F.clean_categories(c) is not False])
        g.update(_F.group_category_fields(cats or []))
        labels = dict(g.get("device_labels") or {})
        for did in g.get("anoloc_device_ids") or []:
            if B.is_teltonika_id(did) and did in tlt:
                labels[did] = tlt[did].get("label") or did
        g["device_labels"] = labels

    update = {
        "api_base": data.get("api_base", existing.get("api_base", "")),
        "login": data.get("login", existing.get("login", "")),
        "enabled": bool(data.get("enabled", False)),
        "beacon_groups": deduped_groups,
        "group_visibility": data.get("group_visibility", existing.get("group_visibility", {})),
        "updatedAt": _now(),
    }

    # Ne pas ecraser le password si "********" ou absent
    pwd = data.get("password", "")
    if pwd and pwd != "********":
        update["password"] = pwd
    else:
        update["password"] = existing.get("password", "")

    db["anoloc_config"].replace_one(
        {"_id": "global"},
        {**update, "_id": "global"},
        upsert=True,
    )
    # Liste des groupes proposee par le portail pour le mur de suivi GPS
    try:
        import balises_mur
        balises_mur.publier_choix_tv(db, force=True)
    except Exception:
        logger.exception("publication tv_choix des groupes de balises")
    return jsonify({"ok": True})


@anoloc_bp.route("/anoloc/visibility", methods=["POST"])
def anoloc_visibility_save():
    """Sauvegarder la visibilite des beacon_groups par groupe cockpit."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    data = request.get_json(force=True)
    # data = { "<cockpit_group_id>": ["grp-id1", "grp-id2"] | null, ... }
    db["anoloc_config"].update_one(
        {"_id": "global"},
        {"$set": {"group_visibility": data, "updatedAt": _now()}},
        upsert=True,
    )
    return jsonify({"ok": True})


@anoloc_bp.route("/anoloc/test-login", methods=["POST"])
def anoloc_test_login():
    """Tester les credentials Anoloc (appel direct API)."""
    err = _require_admin()
    if err:
        return err
    data = request.get_json(force=True)
    login = data.get("login", "")
    password = data.get("password", "")

    # Si password masque, relire depuis la config
    if password == "********":
        db = _get_mongo_db()
        config = db["anoloc_config"].find_one({"_id": "global"}) or {}
        password = config.get("password", "")

    if not login or not password:
        return jsonify({"ok": False, "error": "Login et password requis"}), 400

    try:
        resp = requests.post(
            f"{_get_api_base()}/login",
            json={"login": login, "password": password, "remember_me": True},
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        result = resp.json()
        return jsonify({"ok": True, "user": result.get("data", {}).get("user", {})})
    except requests.exceptions.HTTPError as e:
        status = e.response.status_code if e.response is not None else 0
        return jsonify({"ok": False, "error": f"HTTP {status}"}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@anoloc_bp.route("/anoloc/anoloc-devices", methods=["GET"])
def anoloc_remote_devices():
    """Liste les devices depuis l'API Anoloc (appel direct, admin only)."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    config = db["anoloc_config"].find_one({"_id": "global"}) or {}
    login = config.get("login", "")
    password = config.get("password", "")

    if not login or not password:
        return jsonify({"ok": False, "error": "Credentials Anoloc non configures"}), 400

    try:
        # Login
        api_base = _get_api_base()
        resp = requests.post(
            f"{api_base}/login",
            json={"login": login, "password": password, "remember_me": True},
            headers={"User-Agent": USER_AGENT},
            timeout=15,
        )
        resp.raise_for_status()
        login_data = resp.json()
        token = (login_data.get("data") or {}).get("token") or login_data.get("token")
        if not token:
            return jsonify({"ok": False, "error": "Token non trouve dans la reponse login", "raw": str(login_data)[:500]}), 400

        # Get devices
        resp2 = requests.get(
            f"{api_base}/devices",
            headers={"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT},
            timeout=15,
        )
        resp2.raise_for_status()
        devices_data = resp2.json()
        devices = devices_data.get("data", [])
        if not isinstance(devices, list):
            devices = []
        return jsonify({"ok": True, "devices": devices})
    except requests.exceptions.HTTPError as e:
        status = e.response.status_code if e.response is not None else 0
        body = ""
        try:
            body = e.response.text[:500] if e.response is not None else ""
        except Exception:
            pass
        return jsonify({"ok": False, "error": f"HTTP {status}", "detail": body}), 400
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


# ---------------------------------------------------------------------------
# Balises Teltonika (parc, reglages, sources) - admin
# Plan : docs/claude/balises.md. Ingestion : balises_core / balises_api.
# ---------------------------------------------------------------------------

def _pub_tlt_device(d, latest, settings, groups_by_dev):
    st = B.device_state(latest, device=d, settings=settings) if latest else None
    stop_s, move_s = B.device_periods(d, settings)
    return {
        "id": d["_id"],
        "imei": d.get("imei"),
        "label": d.get("label"),
        "model": d.get("model") or "",
        "enabled": bool(d.get("enabled")),
        "commissioned_at": _iso(d.get("commissioned_at")),
        "period_stop_s": d.get("period_stop_s"),
        "period_move_s": d.get("period_move_s"),
        "effective_period_stop_s": stop_s,
        "effective_period_move_s": move_s,
        "notes": d.get("notes") or "",
        "groups": groups_by_dev.get(d["_id"], []),
        "online": bool(st and st["online"]),
        "gps_fix": (st or {}).get("gps_fix", 0),
        "last_msg_at": _iso((latest or {}).get("last_msg_at")),
        "last_pos_at": _iso((latest or {}).get("last_pos_at")),
        "battery_pct": (latest or {}).get("battery_pct"),
        "charging": (latest or {}).get("charging"),
        "movement": (latest or {}).get("movement"),
        "ingest_source": (latest or {}).get("ingest_source"),
    }


@anoloc_bp.route("/anoloc/teltonika", methods=["GET"])
def teltonika_overview():
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    settings = B.get_settings(db)
    latest = {d["_id"]: d for d in db[B.COL_LATEST].find({"_id": {"$regex": "^tlt:"}})}
    cfg = db["anoloc_config"].find_one({"_id": "global"}, {"beacon_groups": 1}) or {}
    groups_by_dev = {}
    for g in cfg.get("beacon_groups") or []:
        for did in g.get("anoloc_device_ids") or []:
            groups_by_dev.setdefault(did, []).append(g.get("label") or g.get("id"))
    devices = [_pub_tlt_device(d, latest.get(d["_id"]), settings, groups_by_dev)
               for d in B.list_devices(db)]
    fl = db[B.COL_CONFIG].find_one({"_id": "flespi"}) or {}
    rx = db[B.COL_CONFIG].find_one({"_id": "ingest:teltonika-tcp"}) or {}
    unknown = [{"imei": u["_id"], "count": u.get("count"), "source": u.get("source"),
                "last_seen": _iso(u.get("last_seen"))}
               for u in db[B.COL_UNKNOWN].find({}).sort("last_seen", -1).limit(20)]
    return jsonify({
        "devices": devices,
        "settings": settings,
        "flespi": {
            "enabled": bool(fl.get("enabled")),
            "channel_id": fl.get("channel_id") or "",
            "token_present": bool(os.getenv("FLESPI_TOKEN", "").strip()),
            "last_run": _iso(fl.get("last_run")),
            "last_error": fl.get("last_error"),
            "last_stats": fl.get("last_stats"),
        },
        "receiver": {
            "secret_present": len(os.getenv("BALISES_INGEST_SECRET", "") or "") >= 32,
            "last_post_at": _iso(rx.get("last_post_at")),
            "last_stats": rx.get("last_stats"),
        },
        "unknown": unknown,
    })


@anoloc_bp.route("/anoloc/teltonika/device", methods=["POST"])
def teltonika_device_save():
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    doc, error = B.save_device(db, request.get_json(force=True) or {})
    if error:
        return jsonify({"ok": False, "error": error}), 400
    return jsonify({"ok": True, "id": doc["_id"]})


@anoloc_bp.route("/anoloc/teltonika/device/<imei>", methods=["DELETE"])
def teltonika_device_delete(imei):
    err = _require_admin()
    if err:
        return err
    imei = B.clean_imei(imei)
    if not imei:
        return jsonify({"ok": False, "error": "imei_invalide"}), 400
    B.delete_device(_get_mongo_db(), imei)
    return jsonify({"ok": True})


@anoloc_bp.route("/anoloc/teltonika/settings", methods=["POST"])
def teltonika_settings_save():
    """Periodes d'emission par defaut et source flespi (transitoire). Le
    jeton flespi reste dans l'environnement (FLESPI_TOKEN), jamais ici."""
    err = _require_admin()
    if err:
        return err
    db = _get_mongo_db()
    data = request.get_json(force=True) or {}
    upd = {}
    for k in ("period_stop_s", "period_move_s"):
        if k in data:
            try:
                upd[k] = max(10, min(int(data[k]), 24 * 3600))
            except (TypeError, ValueError):
                return jsonify({"ok": False, "error": "periode_invalide"}), 400
    if upd:
        db[B.COL_CONFIG].update_one({"_id": "teltonika"}, {"$set": upd}, upsert=True)
    fl = {}
    if "flespi_enabled" in data:
        fl["enabled"] = bool(data["flespi_enabled"])
    if "flespi_channel_id" in data:
        ch = str(data["flespi_channel_id"] or "").strip()
        if ch and not ch.isdigit():
            return jsonify({"ok": False, "error": "canal_invalide"}), 400
        fl["channel_id"] = ch
    if fl:
        db[B.COL_CONFIG].update_one({"_id": "flespi"}, {"$set": fl}, upsert=True)
    return jsonify({"ok": True})


@anoloc_bp.route("/anoloc/teltonika/messages", methods=["GET"])
def teltonika_messages():
    """Derniers messages recus d'une balise (diagnostic : cadence reelle a
    l'arret / en mouvement, fix, batterie, source)."""
    err = _require_admin()
    if err:
        return err
    imei = B.clean_imei(request.args.get("imei"))
    if not imei:
        return jsonify({"ok": False, "error": "imei_invalide"}), 400
    try:
        limit = max(1, min(int(request.args.get("limit", 50)), 500))
    except (TypeError, ValueError):
        limit = 50
    db = _get_mongo_db()
    docs = list(db[B.COL_MESSAGES].find({"imei": imei}).sort("ts", -1).limit(limit))
    out = []
    for i, d in enumerate(docs):
        prev = docs[i + 1]["ts"] if i + 1 < len(docs) else None
        out.append({
            "ts": _iso(d.get("ts")), "received_at": _iso(d.get("received_at")),
            "ts_valid": d.get("ts_valid"), "source": d.get("source"),
            "position_valid": d.get("position_valid"), "lat": d.get("lat"), "lng": d.get("lng"),
            "speed": d.get("speed"), "battery_pct": d.get("battery_pct"),
            "movement": d.get("movement"),
            "interval_s": (d["ts"] - prev).total_seconds() if prev else None,
        })
    return jsonify({"ok": True, "imei": imei, "messages": out})
