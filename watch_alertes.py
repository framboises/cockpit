"""Ce qu'une alerte dit au poignet : genre, titre court, lignes de detail.

Le genre (`k`) decide de l'icone et de la couleur cote montre. Il vient du
TYPE DE DETECTION de la definition, jamais de son slug : une regle creee
demain depuis l'admin s'affiche correctement sans toucher a la montre.

SECURITE. Le payload /state est commun a toutes les montres. Tout ce qui n'est
pas explicitement public (PUBLICS) est range sous la cle privee `_x`, que
`pour()` ouvre aux seuls jetons ayant le droit terrain et retire aux autres.
Un type de detection inconnu est donc sensible par defaut.

Fonctions pures : `db` en argument, aucun import Flask.
"""

import logging
import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from watch_listes import _coord, _epoch, _gps_fiche, _propre

logger = logging.getLogger(__name__)
PARIS = ZoneInfo("Europe/Paris")

TITRE_MAX = 16          # une ligne en gros au centre du cadran
LIGNE_MAX = 64          # la montre coupe entre les mots
LIGNES_MAX = 3

# type de detection -> (genre, titre court)
GENRES = {
    "detection_intrusion": ("int", "INTRUSION"),
    "camera_event": ("int", "CAMERA"),
    "secours_camera": ("med", "PERSONNE AU SOL"),
    "crowd_camera": ("fou", "FOULE DENSE"),
    "traffic_camera": ("trf", "TRAFIC"),
    "parking_camera": ("trf", "STATIONNEMENT"),
    "traffic_cluster": ("trf", "TRAFIC"),
    "meteo_rain_onset": ("plu", "PLUIE"),
    "meteo_threshold": ("ven", "METEO"),
    "door_saturation_forecast": ("prt", "PORTE"),
    "schedule_proximity": ("prt", "HORAIRES"),
    "schedule_transition": ("prt", "HORAIRES"),
    "anpr_watchlist": ("sec", "PLAQUE SIGNALEE"),
    "patrol_not_taken": ("pat", "PATROUILLE"),
    "camera_offline": ("eqp", "CAMERAS"),
}
CATEGORIES = {"Secours": ("med", "SECOURS"), "Securite": ("sec", "SECURITE"),
              "Technique": ("tec", "TECHNIQUE"), "Flux": ("flx", "FLUX")}

# Ni personne, ni lieu surveille, ni texte saisi : lisible par toute montre.
PUBLICS = {"traffic_cluster", "meteo_rain_onset", "meteo_threshold",
           "door_saturation_forecast", "schedule_proximity", "schedule_transition"}

CIBLES = {"human": "Pieton", "vehicle": "Vehicule"}
SOS = {"field_sos", "field-sos"}

# Alerte d'essai : un exemple par genre, pour juger de l'affichage au poignet.
EXEMPLES = {
    "simple": ("tst", "ESSAI", ["Test depuis Cockpit"]),
    "intrusion": ("int", "INTRUSION", ["Essai . Pieton", "Camera d'exemple", "Zone : parking d'exemple"]),
    "pluie": ("plu", "PLUIE", ["Essai . debut 19:00", "1.4 mm/h, faible", "Fin vers 21:00"]),
    "vent": ("ven", "ALERTE VENT", ["Essai . rafales 72 km/h", "prevues a 16:00"]),
    "trafic": ("trf", "TRAFIC", ["Essai . Rue d'exemple", "6 bouchons, 1 accident"]),
    "secours": ("med", "SECOURS", ["Essai . UA . Zone d'exemple", "Texte d'une fiche de main courante"]),
    "sos": ("sos", "SOS", ["Essai . Patrouille d'exemple", "Batterie 64 %"]),
    "porte": ("prt", "PORTE", ["Essai . Porte d'exemple", "1800/h vers 10:05", "Prevoir +2 agents"]),
}


def _nombre(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _intensite(mm):
    """Vocabulaire Meteo-France, par heure."""
    return "faible" if mm < 4 else "moderee" if mm < 8 else "forte"


def _fin_pluie(db, debut):
    """Premiere heure seche apres `debut` (datetime de Paris), ou None si la
    prevision ne la montre pas. Relue a chaque calcul : elle a pu changer
    depuis l'alerte. Le lendemain compte : une averse de 23 h finit apres
    minuit."""
    for delta in (0, 1):
        jour = debut.date() + timedelta(days=delta)
        doc = db["meteo_previsions"].find_one({"Date": jour.strftime("%Y-%m-%d")}) or {}
        for h in sorted(doc.get("Heures") or [], key=lambda x: x.get("Heure") or ""):
            mm = next((h[c] for c in ("Pluviom\u00e9trie (mm)", "Pluviometrie (mm)")
                       if h.get(c) is not None), None)
            heure = h.get("Heure") or ""
            if (delta or heure > debut.strftime("%H:%M")) and _nombre(mm) is not None and mm < 0.1:
                return heure
    return None


def _pluie(db, doc):
    message = doc.get("message") or ""
    m = re.search(r"prevue a (\d\d):(\d\d) \((\d+(?:\.\d+)?) mm\)", message)
    if not m:
        return [message]
    heure, mm, fin = "%s:%s" % m.group(1, 2), float(m.group(3)), None
    instant = _epoch(doc.get("triggeredAt"))
    if instant:
        leve = datetime.fromtimestamp(instant, PARIS)
        debut = leve.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        # Annoncee a 23 h 30 pour 00 h : c'est le lendemain.
        if debut < leve - timedelta(hours=1):
            debut += timedelta(days=1)
        fin = _fin_pluie(db, debut)
    return ["Debut %s" % heure, "%.1f mm/h, %s" % (mm, _intensite(mm)),
            "Fin vers %s" % fin if fin else ""]


def _seuil_meteo(doc):
    """"Rafales de 72 km/h prevues a 12:00, maximum 90 km/h a 14:00"."""
    quoi, _sep, reste = (doc.get("message") or "").partition(" prevues a ")
    heure, _sep, maximum = reste.partition(", maximum ")
    return [quoi, "prevues a " + heure if heure else "", "Maximum " + maximum if maximum else ""]


def _trafic(doc, action):
    compte, _sep, rue = (doc.get("message") or "").partition(" -- ")
    return [rue, compte.replace("Zone critique : ", "")]


def _porte(doc, action):
    if not action.get("door"):
        return [doc.get("message")]
    agents = action.get("agents_needed")
    return [action["door"],
            "%s/h vers %s" % (action.get("predicted_rate"), action.get("predicted_at")),
            "Prevoir +%s agents" % agents if agents else ""]


def _intrusion(doc, action):
    zones = [str(z) for z in action.get("zones") or [] if z]
    if not action.get("camera_label"):
        return [doc.get("message")]
    return [CIBLES.get(action.get("target_type"), action.get("event_label") or "Cible inconnue"),
            action["camera_label"], "Zone : " + ", ".join(zones) if zones else ""]


def _fiche(doc, action):
    return [" . ".join(x for x in (action.get("niveau_urgence"), action.get("zone")) if x),
            action.get("text") or doc.get("message")]


def _sos(doc, action):
    batterie = _nombre(action.get("battery"))
    return [action.get("device_name") or doc.get("title"),
            "Batterie %d %%" % batterie if batterie is not None else ""]


def _position(db, genre_detection, action):
    """[lat, lon] ou aller, ou None."""
    lat, lon = _coord(action.get("lat"), action.get("lng"))
    if lat is None and action.get("pins"):
        # Le point median : la moyenne tomberait entre deux rues.
        pins = [p for p in action["pins"] if _nombre(p.get("lat")) is not None]
        if pins:
            pin = sorted(pins, key=lambda p: p["lat"])[len(pins) // 2]
            lat, lon = _coord(pin.get("lat"), pin.get("lon"))
    if lat is None and action.get("pcorg_id"):
        lat, lon = _gps_fiche(db["pcorg"].find_one({"_id": action["pcorg_id"]}, {"gps": 1}))
    if lat is None and genre_detection == "detection_intrusion" and action.get("episode_id"):
        from bson import ObjectId
        import detection_calib
        ep = db["hik_intrusions"].find_one({"_id": ObjectId(str(action["episode_id"]))})
        pos = detection_calib.estimate(db, ep) if ep else None
        if pos:
            lat, lon = _coord(pos.get("lat"), pos.get("lng"))
    return None if lat is None or lon is None else [lat, lon]


def habiller(db, doc, definition=None, prenables=()):
    """Champs ajoutes a une alerte du payload : k, h, t, d, et `_x` (prive)."""
    definition = definition or {}
    action = doc.get("actionData") or {}
    slug = doc.get("definition_slug")
    detection = definition.get("detection_type") or ""
    genre, titre = GENRES.get(detection, ("x", definition.get("name") or doc.get("title") or "ALERTE"))

    if slug in SOS:
        genre, titre, lignes = "sos", "SOS", _sos(doc, action)
    elif detection == "pcorg_urgency":
        categorie = str(action.get("category") or "").split(".")[-1]
        genre, titre = CATEGORIES.get(categorie, ("x", "MAIN COURANTE"))
        lignes = _fiche(doc, action)
    elif detection in ("detection_intrusion", "camera_event"):
        lignes = _intrusion(doc, action)
    elif detection == "meteo_rain_onset":
        lignes = _pluie(db, doc)
    elif detection == "meteo_threshold":
        titre = doc.get("title") or titre
        if (definition.get("params") or {}).get("field") == "pluviometrie" or "PLUIE" in titre:
            genre = "plu"
        lignes = _seuil_meteo(doc)
    elif detection == "traffic_cluster":
        lignes = _trafic(doc, action)
    elif detection == "door_saturation_forecast":
        lignes = _porte(doc, action)
    elif detection.startswith("schedule_"):
        titre = doc.get("title") or titre
        lignes = [doc.get("message")]
    else:
        if detection.startswith("beacon_"):
            genre, titre = "bal", "BALISE"
        lignes = [doc.get("message")]

    detail = [l for l in (_propre(x, LIGNE_MAX) for x in lignes) if l][:LIGNES_MAX]
    sortie = {"k": genre, "h": _propre(titre, TITRE_MAX).upper(), "t": _epoch(doc.get("triggeredAt"))}
    prive = {}
    if doc.get("_id") is not None:
        prive["o"] = str(doc["_id"])
        if slug in prenables and not doc.get("taken_at"):
            prive["r"] = 1
    position = None
    try:
        position = _position(db, detection, action)
    except Exception as exc:
        logger.warning("watch_alertes : position illisible (%s)", exc)
    if detection in PUBLICS and slug not in SOS:
        sortie["d"] = detail
        if position:
            sortie["p"] = position
    else:
        # `s` : la montre ne l'ecrit jamais dans sa memoire permanente.
        prive.update({"d": detail, "s": 1})
        if position:
            prive["p"] = position
    sortie["_x"] = prive
    return sortie


def habilleur(db, active):
    """Fonction doc -> champs, definitions lues en une fois. Ne leve jamais :
    une alerte qu'on ne sait pas detailler part quand meme, nue."""
    slugs = {d.get("definition_slug") for d in active or []}
    definitions = {}
    if slugs:
        try:
            definitions = {d.get("slug"): d for d in db["cockpit_alert_definitions"].find(
                {"slug": {"$in": list(slugs)}},
                {"slug": 1, "name": 1, "detection_type": 1, "display_mode": 1, "params": 1})}
        except Exception as exc:
            logger.warning("watch_alertes : definitions illisibles (%s)", exc)
    # Meme regle que app.prendre_alerte.
    prenables = SOS | {s for s, d in definitions.items() if d.get("display_mode") == "critical"}

    def champs(doc):
        try:
            return habiller(db, doc, definitions.get(doc.get("definition_slug")), prenables)
        except Exception as exc:
            logger.warning("watch_alertes : alerte non detaillee (%s)", exc)
            return {}
    return champs


def exemple(nom):
    """Champs de l'alerte d'essai."""
    genre, titre, lignes = EXEMPLES.get(nom) or EXEMPLES["simple"]
    return {"k": genre, "h": titre, "d": list(lignes)}


def pour(alertes, terrain, prendre=False):
    """Les alertes telles que CETTE montre a le droit de les lire. Copie : le
    payload d'origine est partage entre toutes les montres."""
    sortie = []
    for a in alertes or []:
        copie = {c: v for c, v in a.items() if c != "_x"}
        if terrain is True:
            copie.update(a.get("_x") or {})
            if prendre is not True:
                copie.pop("r", None)
        sortie.append(copie)
    return sortie
