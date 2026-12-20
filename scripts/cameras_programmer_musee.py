"""Programmation en masse des alertes des cameras du NOUVEAU musee (site
"Musee M24", hors "Old musee" et "TimeLapse"), Hikvision seulement.

Deux familles, choisies par la camera elle-meme (capacites relues) :
- INTRUSION (fielddetection, cible humain, zone 1 = toute l'image) sur les
  cameras qui la savent (iDS-2CD7146G2, EXT 20 sur son canal fixe). Planning
  DANS COCKPIT : canaux ajoutes au groupe de detection "Musee", cree EN PAUSE
  (mode off) : on peint ensuite les plages dans la page IA.
- MOUVEMENT (VMD, toute l'image) sur les bi-spectres thermiques (HM-TD /
  DS-2TD : pas d'intrusion, isSupportFieldDetection = false), canal
  thermique. Le recepteur n'applique pas les groupes au VMD : le planning
  (la nuit) est ecrit SUR LA CAMERA (--nuit).

Par appareil : adresse d'envoi n. 1 -> http://<RECEPTEUR>:8000/<chemin>
(chemin /musee-<nom>), detection activee, action "centre de surveillance"
cochee, planning, relecture. Cote Cockpit, AVANT toute ecriture sur la
camera : chemin d'envoi de la fiche, usage "fielddetection" et groupe (sinon
le recepteur ne reconnait pas le chemin et arme le canal 24 h/24).

Chaque XML modifie est sauvegarde avant ecriture dans
logs/cameras_programmation/<ip>/ ; --restaurer <ip> le reecrit tel quel.
Jamais de camera de piste (make_hik_camera leve PisteCameraLocked).

    python scripts/cameras_programmer_musee.py                    # simulation (GET seuls)
    python scripts/cameras_programmer_musee.py --ip 10.34.3.162 --apply
    python scripts/cameras_programmer_musee.py --apply --nuit 19:00-08:00
    python scripts/cameras_programmer_musee.py --restaurer 10.34.3.162

TITAN_ENV=prod, sous le compte de Cockpit (COCKPIT_CAMERA_KEY).
"""
import argparse
import glob
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("TITAN_ENV", "prod")

import requests  # noqa: E402
from pymongo import MongoClient  # noqa: E402

import cameras  # noqa: E402

RECEPTEUR_IP = "192.168.254.35"   # adresse utilisee par les cameras en service (119 / 120, 037)
RECEPTEUR_PORT = 8000
HOST_ID = 1
# Les firmwares recents (iDS-2CD7146G2) envoient un heartBeat sur l'adresse
# d'envoi, impossible a couper (5 a 60 s) : le plus espace possible
HEARTBEAT_S = 60
SITE = "Musée M24"
GROUPE = "Musée"
GROUPE_COULEUR = "#8b5cf6"
CIBLE = "human"
SENSIBILITE_INTRUSION = 50
BACKUP_DIR = os.path.join(ROOT, "logs", "cameras_programmation")
FULL_FRAME = [(0, 0), (0, 1000), (1000, 1000), (1000, 0)]
BY = "script cameras_programmer_musee"


def _db():
    env = os.getenv("TITAN_ENV", "dev").strip().lower()
    client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=10000)
    return client["titan" if env in ("prod", "production") else "titan_dev"]


def _slug(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    m = re.match(r"^\s*(c\d+|ext\s*\d+|boutique\s*\d+)", s)
    base = m.group(1) if m else s
    return "/musee-" + re.sub(r"[^a-z0-9]+", "", base)


def _status(r):
    m = re.search(r"<subStatusCode>(.*?)</subStatusCode>", r.text or "")
    return "%s %s" % (r.status_code, m.group(1) if m else "")


class Cam:
    """Acces ISAPI d'un appareil, avec sauvegarde avant chaque ecriture."""

    def __init__(self, doc, apply):
        self.doc = doc
        self.cam = cameras.make_hik_camera(doc)
        self.apply = apply
        self.stamp = datetime.now().strftime("%Y%m%dT%H%M%S")

    def get(self, path):
        return requests.get(self.cam._url(path), auth=self.cam.auth, timeout=15)

    def put(self, path, xml, label):
        if not self.apply:
            return True
        d = os.path.join(BACKUP_DIR, self.doc["ip"])
        os.makedirs(d, exist_ok=True)
        old = self.get(path)
        if old.status_code == 200:
            name = "%s_%s.xml" % (self.stamp, label)
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write("<!-- %s -->\n" % path)
                f.write(old.text)
        r = requests.put(self.cam._url(path), auth=self.cam.auth, data=xml.encode("utf-8"),
                         headers={"Content-Type": "application/xml"}, timeout=15)
        if r.status_code != 200:
            raise RuntimeError("PUT %s refuse : %s" % (path, _status(r)))
        return True


def _set(xml, tag, value, count=1):
    return re.sub(r"<%s>.*?</%s>" % (tag, tag), "<%s>%s</%s>" % (tag, value, tag), xml, count=count, flags=re.S)


# ---------------------------------------------------------------------------
# Elements ISAPI
# ---------------------------------------------------------------------------
def http_host(c, chemin):
    p = "/ISAPI/Event/notification/httpHosts/%d" % HOST_ID
    r = c.get(p)
    if r.status_code != 200:
        raise RuntimeError("httpHosts illisible : %s" % _status(r))
    x = r.text
    cur = (re.search(r"<url>(.*?)</url>", x).group(1), re.search(r"<ipAddress>(.*?)</ipAddress>", x).group(1),
           re.search(r"<portNo>(.*?)</portNo>", x).group(1))
    want = (chemin, RECEPTEUR_IP, str(RECEPTEUR_PORT))
    hb = re.search(r"<heartbeat>(\d+)</heartbeat>", x)
    auth = (re.search(r"<httpAuthenticationMethod>(.*?)</httpAuthenticationMethod>", x) or [None, "none"])[1]
    if cur == want and (not hb or hb.group(1) == str(HEARTBEAT_S)) and auth == "none":
        return "deja"
    if cur[1] not in ("0.0.0.0", "", RECEPTEUR_IP):
        raise RuntimeError("adresse d'envoi %d deja utilisee (%s:%s%s) : non ecrasee" % (HOST_ID, cur[1], cur[2], cur[0]))
    x = _set(x, "url", chemin)
    x = _set(x, "ipAddress", RECEPTEUR_IP)
    x = _set(x, "portNo", str(RECEPTEUR_PORT))
    x = _set(x, "protocolType", "HTTP")
    x = _set(x, "parameterFormatType", "XML")
    x = _set(x, "addressingFormatType", "ipaddress")
    x = _set(x, "httpAuthenticationMethod", "none")   # comme 119 / 120 : le recepteur n'authentifie pas
    if hb:
        x = _set(x, "heartbeat", str(HEARTBEAT_S))
    c.put(p, x, "httpHost%d" % HOST_ID)
    return "%s:%s%s -> %s:%s%s%s" % (cur[1], cur[2], cur[0], RECEPTEUR_IP, RECEPTEUR_PORT, chemin,
                                     ", heartBeat %d s" % HEARTBEAT_S if hb else "")


def trigger_center(c, trig_id):
    p = "/ISAPI/Event/triggers/%s" % trig_id
    r = c.get(p)
    if r.status_code != 200:
        raise RuntimeError("declencheur %s illisible : %s" % (trig_id, _status(r)))
    x = r.text
    if re.search(r"<notificationMethod>center</notificationMethod>", x):
        return "deja"
    notif = ("<EventTriggerNotification><id>center</id><notificationMethod>center</notificationMethod>"
             "<notificationRecurrence>beginning</notificationRecurrence></EventTriggerNotification>")
    if "</EventTriggerNotificationList>" in x:
        x = x.replace("</EventTriggerNotificationList>", notif + "</EventTriggerNotificationList>", 1)
    elif "<EventTriggerNotificationList/>" in x:
        x = x.replace("<EventTriggerNotificationList/>",
                      "<EventTriggerNotificationList>" + notif + "</EventTriggerNotificationList>", 1)
    else:
        x = x.replace("</EventTrigger>", "<EventTriggerNotificationList>" + notif
                      + "</EventTriggerNotificationList></EventTrigger>", 1)
    c.put(p, x, "trigger_%s" % trig_id)
    return "center ajoute"


def _ranges_xml(ranges):
    blocks = []
    for day in range(1, 8):
        for a, b in ranges:
            blocks.append("<TimeBlock><dayOfWeek>%d</dayOfWeek><TimeRange><beginTime>%s</beginTime>"
                          "<endTime>%s</endTime></TimeRange></TimeBlock>" % (day, a, b))
    return blocks


def schedule(c, path, ranges, label):
    """Planning de la camera : ranges = [(debut, fin)] chaque jour."""
    r = c.get(path)
    if r.status_code != 200:
        raise RuntimeError("planning illisible : %s" % _status(r))
    x = r.text
    cur = re.findall(r"<beginTime>(.*?)</beginTime>\s*<endTime>(.*?)</endTime>", x)
    norm = sorted({(a[:5], b[:5]) for a, b in cur})
    if norm == sorted(ranges) and len(cur) == 7 * len(ranges):
        return "deja"
    sec = len(cur[0][0]) == 8 if cur else False   # format HH:MM:SS sur certains firmwares
    rs = [(a + ":00", b + ":00") if sec else (a, b) for a, b in ranges]
    body = "".join(_ranges_xml(rs))
    x = re.sub(r"<TimeBlockList[^>]*>.*?</TimeBlockList>", '<TimeBlockList size="8">%s</TimeBlockList>' % body, x, flags=re.S)
    c.put(path, x, label)
    return " + ".join("%s-%s" % rr for rr in ranges)


def field_detection(c, ch):
    p = "/ISAPI/Smart/FieldDetection/%d" % ch
    r = c.get(p)
    if r.status_code != 200:
        raise RuntimeError("intrusion illisible : %s" % _status(r))
    x = r.text
    regs = list(re.finditer(r"<FieldDetectionRegion\b.*?</FieldDetectionRegion>", x, re.S))
    if not regs:
        raise RuntimeError("aucune zone d'intrusion")
    r1 = regs[0].group(0)
    coords = "".join("<RegionCoordinates><positionX>%d</positionX><positionY>%d</positionY></RegionCoordinates>" % pt
                     for pt in FULL_FRAME)
    # Le <enabled> de la zone reste tel quel : le firmware le rend toujours a
    # false (120 / Porte Houx comprise, qui alerte) ; seul l'interrupteur
    # general compte.
    n1 = _set(r1, "sensitivityLevel", str(SENSIBILITE_INTRUSION))
    if re.search(r"<RegionCoordinatesList", n1):
        n1 = re.sub(r"<RegionCoordinatesList[^>]*>.*?</RegionCoordinatesList>|<RegionCoordinatesList[^>]*/>",
                    "<RegionCoordinatesList>%s</RegionCoordinatesList>" % coords, n1, flags=re.S)
    else:
        n1 = n1.replace("</timeThreshold>", "</timeThreshold><RegionCoordinatesList>%s</RegionCoordinatesList>" % coords, 1)
    if "<detectionTarget>" in n1:
        n1 = _set(n1, "detectionTarget", CIBLE)
    def _vals(reg):
        pts = [(int(a), int(b)) for a, b in re.findall(
            r"<positionX>(\d+)</positionX>\s*<positionY>(\d+)</positionY>", reg)]
        tgt = (re.search(r"<detectionTarget>(.*?)</detectionTarget>", reg, re.S) or [None, ""])[1].strip()
        sens = (re.search(r"<sensitivityLevel>(.*?)</sensitivityLevel>", reg) or [None, ""])[1]
        return pts, tgt, sens
    want = (FULL_FRAME, CIBLE if "<detectionTarget>" in r1 else _vals(r1)[1], str(SENSIBILITE_INTRUSION))
    if re.search(r"<enabled>true</enabled>", x[:regs[0].start()]) and _vals(r1) == want:
        return "deja"
    x = x[:regs[0].start()] + n1 + x[regs[0].end():]
    # interrupteur general (premier <enabled>, avant la liste des zones)
    head, tail = x[:regs[0].start()], x[regs[0].start():]
    head = re.sub(r"<enabled>.*?</enabled>", "<enabled>true</enabled>", head, count=1, flags=re.S)
    c.put(p, head + tail, "fieldDetection%d" % ch)
    return "active, zone 1 = image entiere, cible %s" % CIBLE


def motion_detection(c, ch):
    p = "/ISAPI/System/Video/inputs/channels/%d/motionDetection" % ch
    r = c.get(p)
    if r.status_code != 200:
        raise RuntimeError("mouvement illisible : %s" % _status(r))
    x = r.text
    rows = int(re.search(r"<rowGranularity>(\d+)</rowGranularity>", x).group(1))
    cols = int(re.search(r"<columnGranularity>(\d+)</columnGranularity>", x).group(1))
    width = (cols + 7) // 8 * 8          # chaque ligne : bits arrondis a l'octet, en hexa
    row = ("1" * cols).ljust(width, "0")
    grid = "".join("%0*x" % (width // 4, int(row, 2)) for _ in range(rows))
    cur_grid = (re.search(r"<gridMap>(.*?)</gridMap>", x, re.S) or [None, ""])[1].strip().lower()
    enabled = re.search(r"<enabled>(.*?)</enabled>", x).group(1) == "true"
    if enabled and cur_grid == grid:
        return "deja"
    x = re.sub(r"<enabled>.*?</enabled>", "<enabled>true</enabled>", x, count=1, flags=re.S)
    x = re.sub(r"<gridMap>.*?</gridMap>", "<gridMap>%s</gridMap>" % grid, x, count=1, flags=re.S)
    c.put(p, x, "motionDetection%d" % ch)
    return "active, image entiere (%dx%d)" % (cols, rows)


# ---------------------------------------------------------------------------
# Choix des canaux
# ---------------------------------------------------------------------------
def plan_device(c):
    """[(canal, 'intrusion'|'mouvement')] selon les capacites de la camera."""
    out = []
    chans = [ch for ch in (c.doc.get("channels") or []) if ch.get("enabled", True)]
    fd = {ch["no"]: c.get("/ISAPI/Smart/FieldDetection/%d" % ch["no"]).status_code == 200 for ch in chans}
    if any(fd.values()):
        for ch in chans:
            if fd[ch["no"]] and not (len(chans) > 1 and ch.get("optics") == "mobile"):
                out.append((ch["no"], "intrusion"))
        return out
    # bi-spectre thermique : canal qui repond au bloc Thermal
    for ch in chans:
        if c.get("/ISAPI/Thermal/channels/%d/fireDetection" % ch["no"]).status_code == 200:
            out.append((ch["no"], "mouvement"))
    return out


# ---------------------------------------------------------------------------
# Cockpit : fiche et groupe (AVANT la camera)
# ---------------------------------------------------------------------------
def cockpit_side(db, doc, chemin, plan, apply):
    col = db["cockpit_cameras"]
    other = col.find_one({"camera_path": chemin, "_id": {"$ne": doc["_id"]}})
    if other:
        raise RuntimeError("chemin %s deja pris par %s" % (chemin, other.get("name")))
    changes = []
    if (doc.get("camera_path") or "") != chemin:
        changes.append("chemin %r -> %s" % (doc.get("camera_path") or "", chemin))
    intr = [no for no, kind in plan if kind == "intrusion"]
    for ch in doc.get("channels") or []:
        if ch["no"] in intr and not any((r or {}).get("type") == "fielddetection" for r in ch.get("roles") or []):
            changes.append("canal %d : usage intrusion" % ch["no"])
    if not apply:
        return changes
    if changes:
        upd = {"$set": {"camera_path": chemin, "updatedAt": datetime.now(timezone.utc)}}
        col.update_one({"_id": doc["_id"]}, upd)
        for no in intr:
            col.update_one({"_id": doc["_id"], "channels": {"$elemMatch": {"no": no, "roles.type": {"$ne": "fielddetection"}}}},
                           {"$push": {"channels.$.roles": {"type": "fielddetection"}}})
        db["cameras_audit"].insert_one({"action": "modification", "camera_id": str(doc["_id"]), "name": doc.get("name"),
                                        "ip": doc.get("ip"), "by": BY, "at": datetime.now(timezone.utc),
                                        "detail": {"programmation_musee": changes}})
    if intr:
        g = _groupe(db)
        members = {(m["camera_id"], m["channel"]) for m in g.get("members") or []}
        add = [{"camera_id": str(doc["_id"]), "channel": no} for no in intr if (str(doc["_id"]), no) not in members]
        if add:
            db["detection_groups"].update_one({"_id": g["_id"]}, {"$push": {"members": {"$each": add}},
                                                                 "$set": {"updatedAt": datetime.now(timezone.utc)}})
            changes.append("groupe %s : %s" % (GROUPE, ", ".join("canal %d" % a["channel"] for a in add)))
    return changes


def _groupe(db):
    g = db["detection_groups"].find_one({"name": GROUPE})
    if g:
        return g
    now = datetime.now(timezone.utc)
    doc = {"name": GROUPE, "color": GROUPE_COULEUR, "members": [],
           "notes": "Cree en pause par scripts/cameras_programmer_musee.py : peindre les plages dans la page IA",
           "arming": {"mode": "off", "weeks": [{"id": "w1", "name": "Semaine normale", "grid": ["0" * 96] * 7}],
                      "default_week": "w1", "exceptions": [], "holidays": "normal", "override": None},
           "createdAt": now, "updatedAt": now}
    doc["_id"] = db["detection_groups"].insert_one(doc).inserted_id
    print("Groupe de detection %r cree EN PAUSE" % GROUPE)
    return doc


# ---------------------------------------------------------------------------
def _parse_nuit(s):
    m = re.match(r"^(\d{2}):(\d{2})-(\d{2}):(\d{2})$", s or "")
    if not m:
        raise SystemExit("--nuit attendu au format HH:MM-HH:MM (ex. 19:00-08:00)")
    a, b = "%s:%s" % m.group(1, 2), "%s:%s" % m.group(3, 4)
    if a == b:
        raise SystemExit("--nuit : debut = fin")
    return [(a, b)] if a < b else [("00:00", b), (a, "24:00")]


def targets(db, ips):
    q = {"site": SITE, "brand": "hikvision", "enabled": True}
    if ips:
        q["ip"] = {"$in": ips}
    docs = [d for d in db["cockpit_cameras"].find(q)
            if not re.search(r"old|timelapse", d.get("group_path") or "", re.I)]
    return sorted(docs, key=lambda d: d["name"])


def restore(db, ip):
    doc = db["cockpit_cameras"].find_one({"ip": ip})
    if not doc:
        raise SystemExit("IP inconnue")
    cam = cameras.make_hik_camera(doc)
    files = sorted(glob.glob(os.path.join(BACKUP_DIR, ip, "*.xml")))
    if not files:
        raise SystemExit("aucune sauvegarde pour %s" % ip)
    last = os.path.basename(files[-1]).split("_")[0]
    for f in [f for f in files if os.path.basename(f).startswith(last + "_")]:
        with open(f, encoding="utf-8") as fh:
            first = fh.readline()
            body = fh.read()
        path = re.search(r"<!-- (.*?) -->", first).group(1)
        r = requests.put(cam._url(path), auth=cam.auth, data=body.encode("utf-8"),
                         headers={"Content-Type": "application/xml"}, timeout=15)
        print("%s %s -> %s" % (os.path.basename(f), path, _status(r)))
    print("Cote Cockpit (chemin, usage, groupe) : a defaire dans la page Cameras / IA si besoin.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true", help="ecrire (sinon simulation, GET seuls)")
    ap.add_argument("--ip", nargs="*", help="limiter a ces IP")
    ap.add_argument("--nuit", help="plage du mouvement des thermiques, ex. 19:00-08:00 (obligatoire avec --apply s'il y en a)")
    ap.add_argument("--restaurer", metavar="IP", help="reecrire la derniere sauvegarde de cette camera")
    args = ap.parse_args()
    db = _db()
    if args.restaurer:
        return restore(db, args.restaurer)
    nuit = _parse_nuit(args.nuit) if args.nuit else None

    ok = ko = 0
    for doc in targets(db, args.ip):
        chemin = _slug(doc["name"])
        head = "%-26s %-12s %-9s" % (doc["name"][:26], doc["ip"], chemin)
        try:
            c = Cam(doc, args.apply)
            plan = plan_device(c)
            if not plan:
                print(head, "| ni intrusion ni thermique : ignoree")
                continue
            if args.apply and any(k == "mouvement" for _, k in plan) and not nuit:
                print(head, "| thermique : --nuit obligatoire, ignoree")
                continue
            lines = ["cockpit: %s" % ("; ".join(cockpit_side(db, doc, chemin, plan, args.apply)) or "deja")]
            lines.append("envoi: %s" % http_host(c, chemin))
            for no, kind in plan:
                if kind == "intrusion":
                    lines.append("ch%d intrusion: %s" % (no, field_detection(c, no)))
                    lines.append("ch%d centre: %s" % (no, trigger_center(c, "fielddetection-%d" % no)))
                    lines.append("ch%d planning camera: %s" % (no, schedule(
                        c, "/ISAPI/Event/schedules/fieldDetections/fieldDetection_video%d" % no,
                        [("00:00", "24:00")], "schedFD%d" % no)))
                else:
                    lines.append("ch%d mouvement: %s" % (no, motion_detection(c, no)))
                    lines.append("ch%d centre: %s" % (no, trigger_center(c, "VMD-%d" % no)))
                    lines.append("ch%d planning camera: %s" % (no, schedule(
                        c, "/ISAPI/Event/schedules/motionDetections/VMD_video%d" % no,
                        nuit or [("00:00", "24:00")], "schedVMD%d" % no) if nuit else "(--nuit)"))
            print(head, "|", " | ".join(lines))
            ok += 1
        except cameras.PisteCameraLocked:
            print(head, "| PISTE : jamais")
        except Exception as e:
            print(head, "| ERREUR", str(e)[:200])
            ko += 1
    print("\n%s : %d appareils traites, %d en erreur" % ("ECRIT" if args.apply else "SIMULATION", ok, ko))


if __name__ == "__main__":
    main()
