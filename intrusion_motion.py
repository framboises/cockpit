"""
intrusion_motion.py - Le vehicule d'une alerte d'intrusion bouge-t-il ?

L'IA (scripts/intrusion_verifier.py) juge UNE photo : un vehicule gare devant
lequel passe un reflet, la buee ou la bascule jour / nuit est "confirme" et
l'alerte part (Campus ACO, 45 jours : 23 alertes vehicule sur 95 pour un
vehicule a l'arret). Ici, Cockpit reprend une photo du meme canal quelques
secondes apres et compare les deux.

"immobile" = le vehicule ET le cadre signale par la camera sont identiques sur
les deux photos, et aucune personne n'est visible. Tout le reste ("bouge",
"inconnu" : panne, camera orientable, image trop pauvre) ne filtre jamais.

MODE OBSERVATION (01/01/2027) : le resultat est seulement note dans
`hik_intrusions.motion` et montre dans la fiche. Aucune alerte n'est retenue.
Reglage : `cockpit_settings` _id "detection_ai_filter", champ `motion`
"observe" (defaut) | "off".

Appele par le thread existant de detection_snapshot.py : seul le compte de
Cockpit lit les mots de passe des cameras. Jamais de camera de piste
(cameras.make_hik_camera refuse), jamais de canal orientable (PTZ).
"""
import json
import logging
import os
import urllib.request
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

WAIT_S = 2               # attente avant la 2e photo (le thread passe toutes les 2 s)
MAX_AGE_S = 15           # au-dela, la comparaison ne dit plus rien de l'alerte
GRAY_MIN, EDGE_MIN = 0.90, 0.80   # mesure : voir docs/claude/detection.md
SHIFT_PX = 6             # tremblement de la camera tolere (photo de 1600 px)
MIN_PX = 60              # cote minimal compare (24 : un cadre de 20 px ne compare que du bruit)
PERSON_MIN = 0.25        # une personne visible a ce score : jamais "immobile"
VERIFIER_URL = os.environ.get("INTRUSION_VERIFIER_URL", "http://127.0.0.1:4011/verify")


# ---------------------------------------------------------------------------
# Comparaison de deux photos
# ---------------------------------------------------------------------------
def _maps(im):
    """Niveaux de gris et contours (les contours resistent a un changement de lumiere)."""
    import cv2
    import numpy as np
    g = cv2.GaussianBlur(cv2.cvtColor(im, cv2.COLOR_BGR2GRAY), (3, 3), 0).astype(np.float32)
    return g, np.log1p(cv2.magnitude(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)))


def similarity(a, b, rect):
    """Ressemblance (gris, contours) du rectangle normalise entre deux images
    BGR, de -1 a 1. None si le rectangle est inutilisable."""
    import cv2
    H, W = a.shape[:2]
    if b.shape[:2] != (H, W):
        b = cv2.resize(b, (W, H))
    w, h = max(rect["w"] * W, MIN_PX), max(rect["h"] * H, MIN_PX)
    cx, cy = (rect["x"] + rect["w"] / 2) * W, (rect["y"] + rect["h"] / 2) * H
    x0, y0 = int(max(0, cx - w / 2)), int(max(0, cy - h / 2))
    x1, y1 = int(min(W, cx + w / 2)), int(min(H, cy + h / 2))
    if x1 - x0 < 12 or y1 - y0 < 12:
        return None
    X0, Y0, X1, Y1 = max(0, x0 - SHIFT_PX), max(0, y0 - SHIFT_PX), min(W, x1 + SHIFT_PX), min(H, y1 + SHIFT_PX)
    return tuple(round(float(cv2.matchTemplate(mb, ma, cv2.TM_CCOEFF_NORMED).max()), 3)
                 for ma, mb in zip(_maps(a[y0:y1, x0:x1]), _maps(b[Y0:Y1, X0:X1])))


def _person_near(dets):
    return any(d.get("category") == "personne" and (d.get("conf") or 0) >= PERSON_MIN for d in dets or [])


def vehicle_box(pai, rect):
    """Cadre du vehicule qui a valide l'alerte : celui de la cible de la
    camera, sinon le plus sur. None si le detecteur n'en a dessine aucun."""
    import detection as D
    dets = (pai or {}).get("detections") or []
    k = D._target_det(pai, rect)
    if k is not None and dets[k].get("category") == "vehicule":
        return dets[k]["box"]
    vs = [d for d in dets if d.get("category") == "vehicule" and d.get("box")]
    return max(vs, key=lambda d: d.get("conf") or 0)["box"] if vs else None


def compare(a, b, rect, box, dets_a=None, dets_b=None):
    """-> {state: immobile | bouge, gray, edge, reason?}. Le cadre de la camera
    ET le vehicule doivent etre inchanges : un animal devant une voiture garee
    change le cadre, l'alerte reste."""
    regions = [r for r in (rect, box) if r]
    sims = [similarity(a, b, r) for r in regions]
    if not sims or any(s is None for s in sims):
        return {"state": "inconnu", "reason": "cadre inutilisable"}
    gray, edge = min(s[0] for s in sims), min(s[1] for s in sims)
    out = {"gray": gray, "edge": edge}
    if _person_near(dets_a) or _person_near(dets_b):
        return dict(out, state="bouge", reason="personne visible")
    return dict(out, state="immobile" if gray >= GRAY_MIN and edge >= EDGE_MIN else "bouge")


# ---------------------------------------------------------------------------
# Controle d'un episode
# ---------------------------------------------------------------------------
def settings_mode(db):
    doc = db["cockpit_settings"].find_one({"_id": "detection_ai_filter"}, {"motion": 1}) or {}
    return "off" if doc.get("motion") == "off" else "observe"


def _detect(photo, rect):
    """Cadres du detecteur sur la 2e photo. None si le service est muet."""
    try:
        req = urllib.request.Request(VERIFIER_URL, data=json.dumps({"photo": photo, "rect": rect}).encode(),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as r:
            return json.load(r).get("detections") or []
    except Exception as e:
        logger.warning("Mouvement : 2e photo %s non analysee (%s)", photo, e)
        return None


def check_episode(db, ep, capture, image_root, now=None):
    """Deuxieme photo et comparaison. `capture(ep, rect)` -> (photo, thumb).
    Retourne le document `motion` (sans l'ecrire)."""
    import cv2
    ai = ep.get("ai") or {}
    p = next((x for x in ep.get("photos") or [] if x.get("photo") and x["photo"] == ai.get("photo")), None)
    if not p or not p.get("rect"):
        return {"state": "inconnu", "reason": "photo de l'alerte sans cadre"}
    cam = db["cockpit_cameras"].find_one({"_id": ep.get("camera_id")}, {"channels": 1}) or {}
    ch = next((c for c in cam.get("channels") or [] if c.get("no") == ep.get("channel")), {})
    if ch.get("optics") == "mobile":
        return {"state": "inconnu", "reason": "canal orientable (PTZ)"}
    photo, thumb = capture(ep, p["rect"])
    delay = ((now or datetime.now(timezone.utc)) - ai["at"].replace(tzinfo=timezone.utc)).total_seconds()
    out = {"photo": photo, "thumb": thumb, "delay_s": round(delay, 1)}
    a, b = (cv2.imread(os.path.join(image_root, *x.split("/"))) for x in (p["photo"], photo))
    if a is None or b is None:
        return dict(out, state="inconnu", reason="photo illisible")
    dets_b = _detect(photo, p["rect"])
    if dets_b is None:
        return dict(out, state="inconnu", reason="verification IA indisponible")
    pai = p.get("ai") or {}
    return dict(out, **compare(a, b, p["rect"], vehicle_box(pai, p["rect"]), pai.get("detections"), dets_b))


def query(now):
    """Alertes vehicule du planning, confirmees, pas encore controlees. L'age
    se compte depuis le verdict (`ai.at`), heure du serveur : l'horloge des
    cameras en est decalee de plus de 30 s."""
    t = now.replace(tzinfo=None)
    return {"created_at": {"$gte": t - timedelta(minutes=10)},  # index
            "ai.at": {"$gte": t - timedelta(seconds=MAX_AGE_S), "$lte": t - timedelta(seconds=WAIT_S)},
            "armed": {"$ne": False}, "ai.status": "confirmed", "ai.label": "vehicule",
            "camera_id": {"$ne": None}, "motion": {"$exists": False}}


def scan(db, capture, image_root):
    """Un passage : reserve chaque episode (`motion.state` pending) puis le
    controle. Aucune alerte n'est retenue (mode observation)."""
    now = datetime.now(timezone.utc)
    if settings_mode(db) == "off":
        return 0
    n = 0
    while True:
        ep = db["hik_intrusions"].find_one_and_update(query(datetime.now(timezone.utc)),
                                                      {"$set": {"motion": {"state": "pending", "at": now}}},
                                                      sort=[("created_at", 1)])
        if not ep:
            return n
        try:
            res = check_episode(db, ep, capture, image_root)
        except Exception as e:
            res = {"state": "inconnu", "reason": "2e photo impossible : %s" % (str(e)[:160] or e.__class__.__name__)}
        import detection as D
        ph = next((x for x in ep.get("photos") or [] if x.get("photo") == (ep.get("ai") or {}).get("photo")), {})
        res.update(at=datetime.now(timezone.utc), mode="observe", hors_cadre=D.hors_cadre(ph.get("ai"), ph.get("rect")))
        db["hik_intrusions"].update_one({"_id": ep["_id"]}, {"$set": {"motion": res}})
        n += 1
        logger.info("Mouvement %s (%s canal %s) : %s %s", ep["_id"], ep.get("camera_name"), ep.get("channel"),
                    res["state"], res.get("reason") or "gris %s contours %s" % (res.get("gray"), res.get("edge")))
