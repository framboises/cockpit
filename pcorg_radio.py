"""
pcorg_radio.py - Echanges radio rattaches aux fiches de main courante.

Les enregistrements radio d'une epreuve (un fichier audio par prise de
parole, avec canal, heure, identifiant radio et transcription) sont importes
par `scripts/import_radio_transmissions.py` dans la collection
`radio_transmissions`. Une fiche porte la liste de ses echanges dans le champ
de premier niveau `radio_links` : la synchro Prysm ne le connait pas et ne le
reecrit jamais (detail : docs/claude/main-courante.md).

Routes (role user, categories du groupe appliquees sur la fiche) :
  GET /api/pcorg/radio/<fiche_id>       echanges rattaches a la fiche
  GET /api/pcorg/radio/audio/<tx_id>    audio d'un echange (Range, lecture)

Regles :
  - le canal medical (MED SPEC) n'est jamais importe ni servi ;
  - l'audio est servi s'il est rattache a une fiche que l'utilisateur peut
    lire, ou a un manager (can_read_tx) ;
  - les fichiers vivent hors du depot, sous RADIO_AUDIO_ROOT.
"""
import logging
import os
import re
from functools import wraps

from flask import Blueprint, jsonify, request, send_file

logger = logging.getLogger(__name__)

pcorg_radio_bp = Blueprint("pcorg_radio", __name__)

# Canaux jamais importes ni servis (comparaison sans casse ni espaces).
EXCLUDED_CHANNELS = {"medspec", "medspecs"}

AUDIO_MIMETYPES = {".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".ogg": "audio/ogg",
                   ".opus": "audio/ogg", ".wav": "audio/wav"}

TX_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,80}$")
MAX_LINKS = 50


def channel_excluded(name):
    """Vrai si le canal ne doit jamais etre importe ni servi (MED SPEC)."""
    key = re.sub(r"[^a-z]", "", (name or "").lower())
    return key in EXCLUDED_CHANNELS


def audio_root():
    """Dossier racine des fichiers audio (hors depot), None si non configure."""
    root = os.getenv("RADIO_AUDIO_ROOT", "").strip()
    return os.path.realpath(root) if root else None


def safe_audio_path(root, rel):
    """Chemin absolu du fichier audio sous `root`, None si invalide.

    Refuse les chemins absolus, les remontees (..), les extensions inconnues
    et tout ce qui sort de la racine apres resolution des liens.
    """
    if not root or not rel or not isinstance(rel, str):
        return None
    rel = rel.replace("\\", "/")
    if rel.startswith("/") or ".." in rel.split("/"):
        return None
    if os.path.splitext(rel)[1].lower() not in AUDIO_MIMETYPES:
        return None
    path = os.path.realpath(os.path.join(root, rel))
    if not path.startswith(root + os.sep):
        return None
    return path


# ---------------------------------------------------------------------------
# Acces application (import tardif : app.py importe ce module)
# ---------------------------------------------------------------------------
def _db():
    from app import db
    return db


def _cat_allowed(payload, category):
    try:
        from app import _pcorg_cat_allowed
        return _pcorg_cat_allowed(payload, category)
    except Exception as e:  # pragma: no cover - dependance app
        logger.warning("pcorg_radio : controle de categorie indisponible (%s)", e)
        return False


def _role_required(role):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            from app import role_required
            return role_required(role)(f)(*args, **kwargs)
        return wrapper
    return deco


def _link_ids(doc):
    out = []
    for link in (doc.get("radio_links") or [])[:MAX_LINKS]:
        tx = link.get("tx_id") if isinstance(link, dict) else link
        if isinstance(tx, str) and TX_ID_RE.match(tx):
            out.append(tx)
    return out


def _tx_view(tx, link):
    return {
        "id": tx["_id"],
        "canal": tx.get("canal") or "",
        "date": tx.get("date") or "",
        "heure": tx.get("heure") or "",
        "radio_id": tx.get("radio_id") or "",
        "intercom": tx.get("radio_id") == "100000",
        "duree": tx.get("duree"),
        "texte": tx.get("texte_corrige") or tx.get("texte") or "",
        "audio": bool(tx.get("audio")),
        "score": (link or {}).get("score"),
        "ecart_min": (link or {}).get("ecart_min"),
    }


def _radio_page_allowed():
    try:
        from app import _page_allowed_for_request
        return bool(_page_allowed_for_request("radio"))
    except Exception as e:  # pragma: no cover - dependance app
        logger.warning("pcorg_radio : droit de page radio indisponible (%s)", e)
        return False


def can_read_tx(db, payload, tx_id, canal=None):
    """Vrai si l'utilisateur peut lire l'audio / le texte de l'echange.

    Jamais pour MED SPEC. Echange lie a une fiche : au moins une fiche liee
    lisible (categorie du groupe), quel que soit le role. Echange sans fiche :
    manager dont le groupe ouvre la page Radio.
    """
    if canal is None:
        tx = db["radio_transmissions"].find_one({"_id": tx_id}, {"canal": 1})
        canal = (tx or {}).get("canal")
    if channel_excluded(canal):
        return False
    fiches = list(db["pcorg"].find({"radio_links.tx_id": tx_id}, {"category": 1}).limit(20))
    if fiches:
        return any(_cat_allowed(payload, f.get("category")) for f in fiches)
    return "manager" in ((payload or {}).get("roles") or []) and _radio_page_allowed()


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@pcorg_radio_bp.route("/api/pcorg/radio/<fiche_id>", methods=["GET"])
@_role_required("user")
def radio_for_fiche(fiche_id):
    db = _db()
    doc = db["pcorg"].find_one({"_id": fiche_id}, {"category": 1, "radio_links": 1})
    if not doc:
        return jsonify({"ok": False, "error": "introuvable"}), 404
    if not _cat_allowed(request.user_payload, doc.get("category")):
        return jsonify({"ok": False, "error": "categorie non autorisee"}), 403
    links = {}
    for link in (doc.get("radio_links") or [])[:MAX_LINKS]:
        if isinstance(link, dict) and link.get("tx_id"):
            links[link["tx_id"]] = link
    ids = _link_ids(doc)
    items = []
    if ids:
        for tx in db["radio_transmissions"].find({"_id": {"$in": ids}}):
            if channel_excluded(tx.get("canal")):
                continue
            items.append(_tx_view(tx, links.get(tx["_id"])))
    items.sort(key=lambda x: (x["date"], x["heure"]))
    return jsonify({"ok": True, "items": items})


@pcorg_radio_bp.route("/api/pcorg/radio/audio/<tx_id>", methods=["GET"])
@_role_required("user")
def radio_audio(tx_id):
    if not TX_ID_RE.match(tx_id or ""):
        return jsonify({"ok": False, "error": "introuvable"}), 404
    root = audio_root()
    if not root:
        return jsonify({"ok": False, "error": "audio_non_configure"}), 503
    db = _db()
    tx = db["radio_transmissions"].find_one({"_id": tx_id}, {"canal": 1, "audio": 1})
    if not tx or channel_excluded(tx.get("canal")) or not tx.get("audio"):
        return jsonify({"ok": False, "error": "introuvable"}), 404
    # Audio servi si une fiche liee est lisible, ou pour un manager (page Radio)
    if not can_read_tx(db, request.user_payload, tx_id, tx.get("canal")):
        return jsonify({"ok": False, "error": "introuvable"}), 404
    path = safe_audio_path(root, tx["audio"])
    if not path or not os.path.isfile(path):
        return jsonify({"ok": False, "error": "fichier_absent"}), 404
    mimetype = AUDIO_MIMETYPES[os.path.splitext(path)[1].lower()]
    resp = send_file(path, mimetype=mimetype, conditional=True, max_age=0)
    resp.headers["Cache-Control"] = "private, max-age=3600"
    return resp
