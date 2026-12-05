"""
radio_page.py - Page Radio (/radio) et son API de lecture, reservees aux managers.

Lit les collections ecrites par radio_lot.apply : `radio_analyses` (courantes),
`radio_lots`, `radio_transmissions`. Donnee absente = null (indisponible), jamais
zero. Aucun echange MED SPEC n'est servi.
"""
import logging
from datetime import datetime
from functools import wraps

from flask import Blueprint, jsonify, render_template, request

import pcorg_radio
import radio_lot

logger = logging.getLogger(__name__)

radio_page_bp = Blueprint("radio_page", __name__)

MAX_IDS = 50


def _role_required(role):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            from app import role_required
            return role_required(role)(f)(*args, **kwargs)
        return wrapper
    return deco


def _db():
    from app import db
    return db


def _jsonable(o):
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    return o


def edition_view(analyses_docs, lot_doc):
    """Reponse de /api/radio/edition : fichiers absents = None."""
    analyses = {name: None for name in radio_lot.ANALYSIS_FILES}
    for d in analyses_docs or []:
        if d.get("fichier") in analyses:
            analyses[d["fichier"]] = d.get("data")
    lot = None
    if lot_doc:
        lot = dict(lot_doc.get("manifest", {}).get("comptage") or {})
        lot["imported_at"] = lot_doc.get("imported_at")
        lot["expire_at"] = lot_doc.get("expire_at")
    return {"lot": lot, "analyses": analyses}


@radio_page_bp.route("/radio")
@_role_required("manager")
def page():
    u = getattr(request, "user_payload", None) or {}
    return render_template("radio.html", user=u)


@radio_page_bp.route("/api/radio/editions", methods=["GET"])
@_role_required("manager")
def editions():
    out = {}
    for d in _db()["radio_analyses"].find({"courant": True}):
        k = (d.get("event"), d.get("year"))
        cur = out.setdefault(k, {"event": k[0], "year": k[1], "importe_le": None, "expire_at": None})
        if d.get("imported_at") and (cur["importe_le"] is None or d["imported_at"] > cur["importe_le"]):
            cur["importe_le"] = d["imported_at"]
        if d.get("expire_at") and (cur["expire_at"] is None or d["expire_at"] > cur["expire_at"]):
            cur["expire_at"] = d["expire_at"]
    items = sorted(out.values(), key=lambda x: str(x["event"] or ""))
    items.sort(key=lambda x: x["year"] if isinstance(x["year"], int) else 0, reverse=True)
    return jsonify(_jsonable(items))


@radio_page_bp.route("/api/radio/edition", methods=["GET"])
@_role_required("manager")
def edition():
    event = (request.args.get("event") or "").strip()
    try:
        year = int(request.args.get("year", ""))
    except ValueError:
        return jsonify({"ok": False, "error": "annee_invalide"}), 400
    if not event:
        return jsonify({"ok": False, "error": "evenement_requis"}), 400
    db = _db()
    docs = list(db["radio_analyses"].find({"event": event, "year": year, "courant": True}))
    lot = db["radio_lots"].find_one({"event": event, "year": year}, sort=[("imported_at", -1)])
    if not docs and not lot:
        return jsonify({"ok": False, "error": "introuvable"}), 404
    return jsonify(_jsonable(edition_view(docs, lot)))


@radio_page_bp.route("/api/radio/echanges", methods=["GET"])
@_role_required("manager")
def echanges():
    ids = []
    for i in (request.args.get("ids") or "").split(","):
        i = i.strip()
        if i and pcorg_radio.TX_ID_RE.match(i) and i not in ids:
            ids.append(i)
    ids = ids[:MAX_IDS]
    items = []
    if ids:
        db = _db()
        payload = request.user_payload
        for tx in db["radio_transmissions"].find({"_id": {"$in": ids}}):
            if not pcorg_radio.can_read_tx(db, payload, tx["_id"], tx.get("canal")):
                continue
            items.append({
                "id": tx["_id"], "canal": tx.get("canal") or "", "date": tx.get("date") or "",
                "heure": tx.get("heure") or "", "radio_id": tx.get("radio_id") or "",
                "duree": tx.get("duree"),
                "texte": tx.get("texte_corrige") or tx.get("texte") or "",
                "audio": bool(tx.get("audio")), "rattache_fiche": tx.get("rattache_fiche"),
            })
    items.sort(key=lambda x: (x["date"], x["heure"]))
    return jsonify(_jsonable(items))
