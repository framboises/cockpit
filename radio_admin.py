"""
radio_admin.py - Page d'import des lots radio (/admin/radio).

Le lot (zip de ~125 Mo) est envoye par morceaux de 8 Mo sous
`uploads/radio_lots/<token>/<index:05d>.part`, reassemble, verifie
(`radio_lot.open_lot`), simule, puis applique sur demande. Reassemblage,
simulation et application tournent dans un thread (jobs en memoire : Waitress
est un seul processus). Le zip est supprime apres application, abandon ou
erreur ; `sweep` balaye au-dela de 24 h.

Routes admin, CSRF actif sur les POST. Regles : docs/claude/radio.md si present,
sinon contraintes du plan radio (MED SPEC refuse par radio_lot).
"""
import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import threading
import time
from datetime import datetime
from functools import wraps

from flask import Blueprint, jsonify, render_template, request

import pcorg_radio
import radio_lot
from radio_lot import LotError

logger = logging.getLogger(__name__)

radio_admin_bp = Blueprint("radio_admin", __name__)

CHUNK_BYTES = 8 * 1024 * 1024
MAX_TAILLE = 4 * 1024 * 1024 * 1024
MAX_JOBS_VIVANTS = 3
JOB_TTL_S = 24 * 3600
UNFINISHED_MAX_AGE_S = 2 * 3600
MAX_UPLOADS_EN_COURS = 3
CHUNK_IO = 1024 * 1024
UPLOAD_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads", "radio_lots")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{16,40}$")
JOB_RE = TOKEN_RE
ZIP_NAME = "lot.zip"

_JOBS = {}
_JOBS_LOCK = threading.Lock()


def _role_required(role):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            from app import role_required
            return role_required(role)(f)(*args, **kwargs)
        return wrapper
    return deco


# ---------------------------------------------------------------------------
# Fonctions pures

def assemble(token_dir, expected_sha, nb_chunks):
    """Concatene les morceaux dans l'ordre des index, verifie l'empreinte.

    Retourne le chemin du zip. `expected_sha` vide : comparaison sautee
    (fichier > 1 Go, open_lot verifie les empreintes internes).
    """
    parts = []
    for i in range(nb_chunks):
        p = os.path.join(token_dir, "%05d.part" % i)
        if not os.path.isfile(p):
            raise LotError("envoi_incomplet", "morceau %d manquant sur %d" % (i, nb_chunks))
        parts.append(p)
    out = os.path.join(token_dir, ZIP_NAME)
    h = hashlib.sha256()
    with open(out, "wb") as dst:
        for p in parts:
            with open(p, "rb") as src:
                while True:
                    buf = src.read(1024 * 1024)
                    if not buf:
                        break
                    h.update(buf)
                    dst.write(buf)
    if expected_sha and h.hexdigest().lower() != expected_sha.lower():
        os.remove(out)
        raise LotError("empreinte_envoi", "l'empreinte du fichier recu ne correspond pas")
    for p in parts:
        os.remove(p)
    return out


def _is_unfinished(p):
    """Session d'envoi dont meta.json existe et n'est pas marque termine."""
    try:
        with open(os.path.join(p, "meta.json")) as f:
            return not json.load(f).get("finished")
    except (OSError, ValueError):
        return False


def sweep(dir, max_age_s=86400, now=None, live_dirs=(), unfinished_age_s=UNFINISHED_MAX_AGE_S,
          dry_run=False):
    """Supprime les entrees de `dir` trop vieilles. Retourne le nombre.

    Une session d'envoi non terminee expire apres `unfinished_age_s` (2 h), les
    autres entrees apres `max_age_s` (24 h). Jamais le dossier d'un job vivant
    (`live_dirs`). `dry_run` : compte sans supprimer."""
    now = time.time() if now is None else now
    n = 0
    if not os.path.isdir(dir):
        return 0
    live = {os.path.realpath(d) for d in live_dirs if d}
    for name in os.listdir(dir):
        p = os.path.join(dir, name)
        if os.path.realpath(p) in live:
            continue
        try:
            limite = unfinished_age_s if os.path.isdir(p) and _is_unfinished(p) else max_age_s
            if now - os.path.getmtime(p) > limite:
                if dry_run:
                    n += 1
                    continue
                if os.path.isdir(p) and not os.path.islink(p):
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    os.remove(p)
                n += 1
        except OSError:
            continue
    return n


def _jsonable(o):
    if isinstance(o, datetime):
        return o.isoformat()
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    return o


def nb_chunks_for(taille):
    return max(1, int(math.ceil(taille / float(CHUNK_BYTES))))


# ---------------------------------------------------------------------------
# Jobs

def _purge_jobs():
    now = time.time()
    with _JOBS_LOCK:
        for jid in [j for j, v in _JOBS.items() if now - v["created"] > JOB_TTL_S
                    and v["statut"] != "en_cours"]:
            _cleanup(_JOBS.pop(jid))


def _live_dirs():
    with _JOBS_LOCK:
        return [v["dir"] for v in _JOBS.values() if v.get("dir") and v["statut"] in ("en_cours", "pret")]


def _sweep_uploads():
    _purge_jobs()  # jobs "pret" de plus de 24 h expires : leur dossier part avec eux
    sweep(UPLOAD_DIR, live_dirs=_live_dirs())


def _nb_uploads_en_cours():
    if not os.path.isdir(UPLOAD_DIR):
        return 0
    return sum(1 for n in os.listdir(UPLOAD_DIR)
               if _is_unfinished(os.path.join(UPLOAD_DIR, n)))


def _cleanup(job):
    d = job.get("dir")
    if d:
        shutil.rmtree(d, ignore_errors=True)
    job["lot"] = None


def _db():
    from app import db
    return db


def _run_open(jid):
    job = _JOBS[jid]
    try:
        zip_path = assemble(job["dir"], job["sha256"], job["nb_chunks"])
        lot = radio_lot.open_lot(zip_path)
        simulation = radio_lot.simulate(_db(), lot, pcorg_radio.audio_root())
        with _JOBS_LOCK:
            job["lot"] = lot
            job["simulation"] = _jsonable(simulation)
            job["statut"] = "pret"
    except LotError as e:
        _fail(job, e.code, e.detail)
    except Exception:
        logger.exception("radio_admin : echec de l'ouverture du lot")
        _fail(job, "erreur_interne", "erreur inattendue, voir le journal du serveur")


def _fail(job, code, detail):
    with _JOBS_LOCK:
        job["statut"] = "erreur"
        job["erreur"] = {"code": code, "detail": detail}
    _cleanup(job)


def _run_apply(jid, by):
    job = _JOBS[jid]
    try:
        rapport = radio_lot.apply(_db(), job["lot"], pcorg_radio.audio_root(), by)
        with _JOBS_LOCK:
            job["rapport"] = _jsonable(rapport)
            job["statut"] = "applique"
        _cleanup(job)
    except LotError as e:
        _fail(job, e.code, e.detail)
    except Exception:
        logger.exception("radio_admin : echec de l'application du lot")
        _fail(job, "erreur_interne", "erreur inattendue, voir le journal du serveur")


# ---------------------------------------------------------------------------
# Routes

@radio_admin_bp.route("/admin/radio")
@_role_required("admin")
def radio_page():
    _sweep_uploads()
    u = getattr(request, "user_payload", None) or {}
    return render_template("admin_radio.html", user=u,
                           audio_configure=bool(pcorg_radio.audio_root()))


@radio_admin_bp.route("/api/admin/radio/upload/start", methods=["POST"])
@_role_required("admin")
def upload_start():
    data = request.get_json(silent=True) or {}
    taille = data.get("taille")
    nom = str(data.get("nom") or "")
    sha = str(data.get("sha256") or "").strip().lower()
    if not isinstance(taille, int) or isinstance(taille, bool) or taille <= 0 or taille > MAX_TAILLE:
        return jsonify({"error": "taille_invalide"}), 400
    if not nom.lower().endswith(".zip"):
        return jsonify({"error": "nom_invalide", "detail": "fichier .zip attendu"}), 400
    if sha and not re.fullmatch(r"[0-9a-f]{64}", sha):
        return jsonify({"error": "sha256_invalide"}), 400
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    _sweep_uploads()
    with _JOBS_LOCK:
        if _nb_uploads_en_cours() >= MAX_UPLOADS_EN_COURS:
            return jsonify({"error": "trop_d_envois",
                            "detail": "3 envois deja en cours, terminez-les ou attendez 2 h"}), 429
        token = secrets.token_urlsafe(16)
        d = os.path.join(UPLOAD_DIR, token)
        os.makedirs(d)
        with open(os.path.join(d, "meta.json"), "w") as f:
            json.dump({"taille": taille, "sha256": sha, "nom": nom, "finished": False}, f)
    return jsonify({"token": token, "nb_chunks": nb_chunks_for(taille), "chunk": CHUNK_BYTES})


def _token_dir(token):
    if not TOKEN_RE.match(token or ""):
        return None, None
    d = os.path.join(UPLOAD_DIR, token)
    try:
        with open(os.path.join(d, "meta.json")) as f:
            return d, json.load(f)
    except (OSError, ValueError):
        return None, None


@radio_admin_bp.route("/api/admin/radio/upload/<token>/chunk", methods=["POST"])
@_role_required("admin")
def upload_chunk(token):
    d, meta = _token_dir(token)
    if not d:
        return jsonify({"error": "envoi_inconnu"}), 404
    try:
        index = int(request.args.get("index", ""))
    except ValueError:
        return jsonify({"error": "index_invalide"}), 400
    if not 0 <= index < nb_chunks_for(meta["taille"]):
        return jsonify({"error": "index_invalide"}), 400
    if meta.get("finished"):
        return jsonify({"error": "envoi_termine"}), 409
    if request.content_length is None:
        return jsonify({"error": "longueur_requise"}), 411
    if request.content_length > CHUNK_BYTES:
        return jsonify({"error": "morceau_trop_gros"}), 413
    tmp = os.path.join(d, "%05d.tmp" % index)
    total = 0
    try:
        with open(tmp, "wb") as f:
            while True:
                buf = request.stream.read(CHUNK_IO)
                if not buf:
                    break
                total += len(buf)
                if total > CHUNK_BYTES:
                    raise OverflowError
                f.write(buf)
    except OverflowError:
        os.remove(tmp)
        return jsonify({"error": "morceau_trop_gros"}), 413
    with _JOBS_LOCK:
        d2, meta2 = _token_dir(token)
        if not d2 or meta2.get("finished"):
            if os.path.exists(tmp):
                os.remove(tmp)
            return jsonify({"error": "envoi_termine"}), 409
        os.replace(tmp, os.path.join(d, "%05d.part" % index))
    recus = sum(1 for n in os.listdir(d) if n.endswith(".part"))
    return jsonify({"recus": recus})


@radio_admin_bp.route("/api/admin/radio/upload/<token>/finish", methods=["POST"])
@_role_required("admin")
def upload_finish(token):
    d, meta = _token_dir(token)
    if not d:
        return jsonify({"error": "envoi_inconnu"}), 404
    if meta.get("finished"):
        return jsonify({"error": "envoi_termine",
                        "detail": "cet envoi est deja termine"}), 409
    nb = nb_chunks_for(meta["taille"])
    manquants = [i for i in range(nb) if not os.path.isfile(os.path.join(d, "%05d.part" % i))]
    if manquants:
        return jsonify({"error": "envoi_incomplet",
                        "detail": "%d morceau(x) manquant(s) sur %d" % (len(manquants), nb)}), 400
    _purge_jobs()
    with _JOBS_LOCK:
        vivants = sum(1 for v in _JOBS.values() if v["statut"] in ("en_cours", "pret"))
        if vivants >= MAX_JOBS_VIVANTS:
            return jsonify({"error": "trop_de_jobs",
                            "detail": "3 lots deja en cours ou en attente, appliquez ou abandonnez-en un"}), 429
        d3, meta3 = _token_dir(token)
        if not d3 or meta3.get("finished"):
            return jsonify({"error": "envoi_termine"}), 409
        meta3["finished"] = True
        with open(os.path.join(d3, "meta.json"), "w") as f:
            json.dump(meta3, f)
        jid = secrets.token_urlsafe(16)
        _JOBS[jid] = {"statut": "en_cours", "created": time.time(), "dir": d,
                      "sha256": meta["sha256"], "nb_chunks": nb, "lot": None}
    threading.Thread(target=_run_open, args=(jid,), daemon=True).start()
    return jsonify({"job": jid})


def _job_or_404(job):
    if not JOB_RE.match(job or ""):
        return None
    return _JOBS.get(job)


@radio_admin_bp.route("/api/admin/radio/job/<job>", methods=["GET"])
@_role_required("admin")
def job_status(job):
    j = _job_or_404(job)
    if not j:
        return jsonify({"error": "job_inconnu"}), 404
    out = {"statut": j["statut"]}
    for k in ("simulation", "erreur", "rapport"):
        if k in j:
            out[k] = j[k]
    return jsonify(out)


@radio_admin_bp.route("/api/admin/radio/job/<job>/apply", methods=["POST"])
@_role_required("admin")
def job_apply(job):
    j = _job_or_404(job)
    if not j:
        return jsonify({"error": "job_inconnu"}), 404
    if not pcorg_radio.audio_root():
        return jsonify({"error": "audio_non_configure",
                        "detail": "RADIO_AUDIO_ROOT non defini sur le serveur"}), 409
    with _JOBS_LOCK:
        if j["statut"] != "pret" or j["lot"] is None:
            return jsonify({"error": "job_non_pret"}), 409
        if time.time() - j["created"] > JOB_TTL_S:
            # son dossier peut avoir ete balaye : redeposer le lot
            return jsonify({"error": "lot_expire_redeposer"}), 409
        j["statut"] = "en_cours"
    by = (getattr(request, "user_payload", None) or {}).get("email") or ""
    threading.Thread(target=_run_apply, args=(job, by), daemon=True).start()
    return jsonify({"job": job})


@radio_admin_bp.route("/api/admin/radio/job/<job>/abandon", methods=["POST"])
@_role_required("admin")
def job_abandon(job):
    j = _job_or_404(job)
    if not j:
        return jsonify({"error": "job_inconnu"}), 404
    with _JOBS_LOCK:
        if j["statut"] == "en_cours":
            return jsonify({"error": "job_en_cours"}), 409
        _JOBS.pop(job, None)
    _cleanup(j)
    return jsonify({"ok": True})


@radio_admin_bp.route("/api/admin/radio/lots", methods=["GET"])
@_role_required("admin")
def lots_list():
    _sweep_uploads()
    db = _db()
    lots = []
    for d in db["radio_lots"].find({}).sort("imported_at", -1).limit(100):
        m = dict(d.get("manifest") or {})
        m.pop("comptage", None)
        sim = d.get("simulation") or {}
        lots.append(_jsonable({
            "id": d["_id"], "event": d.get("event"), "year": d.get("year"),
            "version": d.get("version"), "imported_at": d.get("imported_at"),
            "imported_by": d.get("imported_by"), "expire_at": d.get("expire_at"),
            "periode": m.get("periode"),
            "echanges": (sim.get("echanges") or {}).get("total"),
        }))
    return jsonify({"lots": lots,
                    "sans_echeance": db["radio_transmissions"].count_documents({"expire_at": None})})
