"""
intrusion_vlm.py - Deuxieme avis sur une intrusion : Qwen4 (vision) sur la VM d'Alfred.

Le verificateur local (YOLO + SigLIP) juge un carre de 160 px au moins autour
de la cible : un vehicule gare A COTE du cadre orange suffit a confirmer
l'alerte (904, 01/01/2027 : "vehicule 97 %" sur des materiaux poses au sol).
Qwen4 recoit la scene avec le cadre orange dessine ET l'agrandissement du
contenu du cadre, et dit en toutes lettres ce qu'il y a DEDANS.

MODE OBSERVATION : l'avis est note dans `hik_intrusions.vlm` et montre dans la
fiche, il ne retient ni ne declenche aucune alerte. Reglage :
`cockpit_settings` _id "detection_ai_filter", champ `vlm` "observe" | "off".

Modele partage avec Alfred (carte graphique de la VM) : une image a la fois,
seulement les intrusions du planning, pause apres un echec. Ne jamais envoyer
num_ctx (Ollama rechargerait le modele, Alfred bloque pendant ce temps) ;
"think": false obligatoire (Qwen4 reflechit sinon et rend une reponse vide).
Les photos ne quittent pas le reseau interne.
"""
import base64
import json
import logging
import os
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://srv-safe-docker.aco.local:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "alfred").strip()
TIMEOUT_S = 25           # 3 s en general, 15 s pour la premiere image
WAIT_S = 6               # la 2e photo (intrusion_motion) passe d'abord
MAX_AGE_MIN = 10
PAUSE_S = 300            # apres un echec : ne pas bloquer le thread ni insister
CIBLES = ("personne", "vehicule", "velo", "animal", "oiseau", "objet", "rien")
REELLES = ("personne", "vehicule", "velo")

SYSTEM = "Tu analyses des photos de videosurveillance. Tu reponds uniquement par le JSON demande."
PROMPT = (
    "Une camera a signale une cible dans le rectangle ORANGE. Image 1 : la scene autour, avec le rectangle orange. "
    "Image 2 : agrandissement du contenu du rectangle orange (un peu elargi). "
    "Qu'y a-t-il DANS le rectangle orange ? Ignore tout ce qui est a cote : un vehicule gare hors du rectangle ne compte pas. "
    "Si le rectangle montre une partie d'un vehicule (roue, portiere), reponds vehicule. "
    "Reponds en JSON : {\"cible\": \"personne\"|\"vehicule\"|\"velo\"|\"animal\"|\"oiseau\"|\"objet\"|\"rien\", "
    "\"sur\": 0 a 100, \"description\": \"10 mots maximum\"}")

_pause_jusqua = 0.0
_UNE_A_LA_FOIS = threading.Lock()  # thread de fond et bouton
# Bouton : ne jamais empiler des requetes de Cockpit derriere une VM muette
ATTENTE_BOUTON_S = 4     # attente max de la place
PAUSE_BOUTON_S = 30      # apres une panne, refus immediat
_bouton_pause_jusqua = 0.0


class Occupe(Exception):
    """Qwen analyse deja une image, ou vient de ne pas repondre."""


def images(im, rect):
    """-> [scene avec le cadre orange, contenu du cadre agrandi], JPEG base64."""
    import cv2
    H, W = im.shape[:2]
    cx, cy = (rect["x"] + rect["w"] / 2) * W, (rect["y"] + rect["h"] / 2) * H

    def crop(src, half, size):
        half = min(half, W / 2, H / 2)
        x0, y0 = int(min(max(0, cx - half), W - 2 * half)), int(min(max(0, cy - half), H - 2 * half))
        return cv2.resize(src[y0:int(y0 + 2 * half), x0:int(x0 + 2 * half)], (size, size), interpolation=cv2.INTER_CUBIC)
    w, h = rect["w"] * W, rect["h"] * H
    serre = crop(im, max(w * .75, h * .75, 20), 448)
    scene = im.copy()
    cv2.rectangle(scene, (int(rect["x"] * W) - 2, int(rect["y"] * H) - 2),
                  (int((rect["x"] + rect["w"]) * W) + 2, int((rect["y"] + rect["h"]) * H) + 2), (0, 140, 255), 2)
    scene = crop(scene, max(w * 2.5, h * 2.5, 130), 640)
    return [base64.b64encode(cv2.imencode(".jpg", x, [cv2.IMWRITE_JPEG_QUALITY, 90])[1]).decode() for x in (scene, serre)]


def parse(text):
    """Reponse du modele -> {cible, sur, description, reel}. ValueError si inexploitable."""
    d = json.loads(text)
    cible = str(d.get("cible") or "").strip().lower().replace("\u00e9", "e")
    if cible not in CIBLES:
        raise ValueError("cible inattendue : %s" % cible[:40])
    try:
        sur = max(0, min(100, int(float(d.get("sur")))))
    except (TypeError, ValueError):
        sur = None
    return {"cible": cible, "sur": sur, "description": str(d.get("description") or "").strip()[:160], "reel": cible in REELLES}


def ask(im, rect):
    body = {"model": OLLAMA_MODEL, "system": SYSTEM, "prompt": PROMPT, "images": images(im, rect), "stream": False,
            "think": False, "format": "json", "options": {"temperature": 0, "num_predict": 90}}
    req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return parse(json.load(r).get("response") or "")


def juger(ep, image_root):
    """Avis sur la photo qui a decide du verdict (sinon la derniere avec un
    cadre). Ne leve pas ; `panne` = la VM n'a pas repondu. L'appelant tient
    _UNE_A_LA_FOIS."""
    import cv2
    photos = [x for x in ep.get("photos") or [] if x.get("photo") and (x.get("rect") or {}).get("w") and x["rect"].get("h")]
    decide = (ep.get("ai") or {}).get("photo")
    p = next((x for x in photos if x["photo"] == decide), photos[-1] if photos else None)
    if not p:
        return {"state": "erreur", "reason": "photo sans cadre"}
    t0 = time.monotonic()
    im = cv2.imread(os.path.join(image_root, *p["photo"].split("/")))
    if im is None:
        return {"state": "erreur", "reason": "photo illisible", "photo": p["photo"]}
    try:
        res = dict(ask(im, p["rect"]), state="ok")
    except ValueError as e:  # reponse inexploitable : le service marche
        res = {"state": "erreur", "reason": "reponse inexploitable (%s)" % str(e)[:80]}
    except Exception as e:
        res = {"state": "erreur", "reason": "Qwen indisponible (%s)" % (str(e)[:80] or e.__class__.__name__), "panne": True}
    return dict(res, photo=p["photo"], ms=round((time.monotonic() - t0) * 1000))


def sur_demande(db, ep, image_root, by):
    """Bouton "Demander l'avis de Qwen" : toute intrusion, meme ancienne ou
    hors planning. Un avis deja rendu est garde. Leve Occupe plutot que de
    faire attendre (VM muette, plusieurs operateurs)."""
    global _bouton_pause_jusqua
    if (ep.get("vlm") or {}).get("state") == "ok":
        return ep["vlm"]
    if time.monotonic() < _bouton_pause_jusqua:
        raise Occupe("Qwen ne repond pas, reessayez dans une minute")
    if not _UNE_A_LA_FOIS.acquire(timeout=ATTENTE_BOUTON_S):
        raise Occupe("Qwen analyse deja une autre image, reessayez dans quelques secondes")
    try:
        # Rendu entre-temps (double clic, autre operateur, thread de fond) ?
        frais = (db["hik_intrusions"].find_one({"_id": ep["_id"]}, {"vlm": 1}) or {}).get("vlm") or {}
        if frais.get("state") == "ok":
            return frais
        if time.monotonic() < _bouton_pause_jusqua:
            raise Occupe("Qwen ne repond pas, reessayez dans une minute")
        res = juger(ep, image_root)
        if res.pop("panne", False):
            _bouton_pause_jusqua = time.monotonic() + PAUSE_BOUTON_S
        res["by"] = by
        _ranger(db, ep, res)
        return res
    finally:
        _UNE_A_LA_FOIS.release()


def scan(db, image_root):
    """UN avis au plus par passage (le thread reprend vite les 2es photos)."""
    if time.monotonic() < _pause_jusqua:
        return False
    if (db["cockpit_settings"].find_one({"_id": "detection_ai_filter"}, {"vlm": 1}) or {}).get("vlm") == "off":
        return False
    if not _UNE_A_LA_FOIS.acquire(blocking=False):
        return False  # un operateur s'en sert : au prochain passage, sans bloquer les 2es photos
    try:
        return _scan(db, image_root)
    finally:
        _UNE_A_LA_FOIS.release()


def _scan(db, image_root):
    global _pause_jusqua
    now = datetime.now(timezone.utc)
    t = now.replace(tzinfo=None)
    ep = db["hik_intrusions"].find_one_and_update(
        {"created_at": {"$gte": t - timedelta(minutes=MAX_AGE_MIN)}, "ai.at": {"$lte": t - timedelta(seconds=WAIT_S)},
         "armed": {"$ne": False}, "ai.status": {"$in": ["confirmed", "filtered"]}, "vlm": {"$exists": False}},
        {"$set": {"vlm": {"state": "pending", "at": now}}}, sort=[("created_at", 1)])
    if not ep:
        return False
    res = juger(ep, image_root)
    if res.pop("panne", False):
        _pause_jusqua = time.monotonic() + PAUSE_S
    _ranger(db, ep, res)
    return True


def _ranger(db, ep, res):
    # La photo jugee est gardee : le verdict peut passer a une autre photo ensuite
    res.update(at=datetime.now(timezone.utc), model=OLLAMA_MODEL, mode="observe")
    db["hik_intrusions"].update_one({"_id": ep["_id"]}, {"$set": {"vlm": res}})
    (logger.info if res["state"] == "ok" else logger.warning)(
        "Avis Qwen %s (%s canal %s) : %s", ep["_id"], ep.get("camera_name"), ep.get("channel"), res.get("cible") or res.get("reason"))
