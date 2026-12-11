"""Outil Alfred cockpit_trafic : filtre par axe, par type d'alerte, et evolution dans le temps.

Alfred ne calcule rien : Cockpit rend `resume` (premiere ligne = la reponse directe, chiffres et
heures de Paris exacts) et `donnees` (dict court). Aiguillage dans alfred_tools.t_trafic :
  axe        route ou axe tel que dit (A11, D323, rocade, route de Tours, Mulsanne, Chemin aux Boeufs)
  type       accidents | bouchons | fermetures | travaux | dangers
  evolution  nombre d'heures (1 a 12, defaut 2) : comment le trafic evolue depuis N heures
Sans aucun des trois, alfred_tools.t_trafic (verdict du mur) reste seul utilise.

Sources (lecture seule), toutes ecrites par le collecteur waze_collector.py :
  waze_alerts {_id: "latest"}       alertes Waze courantes (toutes les 2 min), via trafic_etat.lire_alertes
  waze_trafic {_id: "latest"}       itineraires surveilles, `irregularities` (bouchons detectes par
                                    Waze, rue dans `name` "Rue,Ville") et `lengthOfJams`
  waze_trafic_history / waze_alerts_history : un instantane toutes les 16-18 min, MEME `fetched_at`
                                    dans les deux collections (verifie le 11/12/2026)

Pieges verifies en base (11/12/2026, 31 597 alertes distinctes depuis le 15/03/2026) :
  - types reels : HAZARD (sous-types ON_SHOULDER_CAR_STOPPED, ON_ROAD_LANE_CLOSED,
    ON_ROAD_CONSTRUCTION, ON_ROAD_OBJECT, POT_HOLE, WEATHER_FOG...), JAM (STAND_STILL_TRAFFIC,
    HEAVY_TRAFFIC, MODERATE_TRAFFIC ou vide), ROAD_CLOSED (vide, CONSTRUCTION, EVENT, HAZARD),
    ACCIDENT (vide, MAJOR, MINOR). Aucun TRAFFIC_JAM ni WEATHERHAZARD vu, alias gardes quand meme ;
  - `street` absent sur ~8 % des alertes ; les routes portent leur numero seul ("D323", "A28") ou
    une direction ("D323: Tours", "A28: Paris") ; les bretelles de la rocade sont "Sortie 5: Tours"
    (numero 1 a 9) ; aucune alerte sur l'A11, qui passe hors du secteur Waze (seuls des itineraires
    surveilles y menent) ;
  - `lengthOfJams` : metres par niveau 1 a 5. Le niveau 5 (bloque) suit les routes FERMEES (2,8 km
    la nuit avec les fermetures de l'avenue Felix Geneslay) : jamais compte comme bouchon. Bouchons
    = niveaux 2 a 4, le niveau 1 (ralenti leger) est rendu a part ;
  - `traffic_alerts` est vide : aucune source ici.
Le cercle de 3,5 km (trafic_etat.alerte_en_zone) reste celui du mur quand aucun axe n'est donne.
`reportDescription` (texte libre) n'est jamais rendu : il peut contenir n'importe quoi.
"""

import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import trafic_etat as te

logger = logging.getLogger(__name__)

TZ_PARIS = ZoneInfo("Europe/Paris")
FRAICHEUR_MAX_S = 300           # watch_pages.ALERTES_MAX_AGE : au-dela, pas d'etat actuel affirme
EVOLUTION_DEFAUT_H = 2
EVOLUTION_MAX_H = 12
ECART_RELEVE_MAX = timedelta(minutes=40)   # releve historique accepte autour de l'heure visee
SEUIL_BOUCHONS_M = 500
SEUIL_RETARD_S = 120
SEUIL_ALERTES = 3
ALERTES_MAX = 15
BOUCHONS_MAX = 8
VALEURS_MAX = 48
NIVEAUX_BOUCHON = (2, 3, 4)

TYPES = ("accidents", "bouchons", "fermetures", "travaux", "dangers")
SYNONYMES_TYPE = {
    "accident": "accidents", "accidents": "accidents", "accrochage": "accidents", "collision": "accidents",
    "bouchon": "bouchons", "bouchons": "bouchons", "embouteillage": "bouchons", "embouteillages": "bouchons",
    "ralentissement": "bouchons", "ralentissements": "bouchons", "jam": "bouchons", "jams": "bouchons",
    "trafic dense": "bouchons", "fermeture": "fermetures", "fermetures": "fermetures",
    "route fermee": "fermetures", "routes fermees": "fermetures", "coupure": "fermetures",
    "travaux": "travaux", "chantier": "travaux", "chantiers": "travaux",
    "danger": "dangers", "dangers": "dangers", "obstacle": "dangers", "obstacles": "dangers",
    "vehicule arrete": "dangers", "panne": "dangers",
}
NOMS_TYPE = {"accidents": ("accident", "accidents"), "bouchons": ("bouchon", "bouchons"),
             "fermetures": ("route fermée", "routes fermées"),
             "travaux": ("chantier de travaux", "chantiers de travaux"), "dangers": ("danger", "dangers")}
FEMININ = ("fermetures",)
ORDRE_CATEGORIE = {"accidents": 0, "fermetures": 1, "bouchons": 2, "dangers": 3, "travaux": 4}

LIBELLES = {
    ("ACCIDENT", ""): "accident", ("ACCIDENT", "ACCIDENT_MAJOR"): "accident grave",
    ("ACCIDENT", "ACCIDENT_MINOR"): "accident léger",
    ("JAM", ""): "bouchon", ("JAM", "JAM_STAND_STILL_TRAFFIC"): "bouchon, trafic à l'arrêt",
    ("JAM", "JAM_HEAVY_TRAFFIC"): "trafic dense", ("JAM", "JAM_MODERATE_TRAFFIC"): "trafic modéré",
    ("JAM", "JAM_LIGHT_TRAFFIC"): "trafic ralenti",
    ("ROAD_CLOSED", ""): "route fermée", ("ROAD_CLOSED", "ROAD_CLOSED_CONSTRUCTION"): "route fermée pour travaux",
    ("ROAD_CLOSED", "ROAD_CLOSED_EVENT"): "route fermée pour un événement",
    ("ROAD_CLOSED", "ROAD_CLOSED_HAZARD"): "route fermée pour danger",
    ("HAZARD", ""): "danger", ("HAZARD", "HAZARD_ON_ROAD"): "danger sur la route",
    ("HAZARD", "HAZARD_ON_SHOULDER"): "danger sur le bas-côté",
    ("HAZARD", "HAZARD_ON_SHOULDER_CAR_STOPPED"): "véhicule arrêté sur le bas-côté",
    ("HAZARD", "HAZARD_ON_ROAD_CAR_STOPPED"): "véhicule arrêté sur la chaussée",
    ("HAZARD", "HAZARD_ON_ROAD_LANE_CLOSED"): "voie fermée",
    ("HAZARD", "HAZARD_ON_ROAD_CONSTRUCTION"): "travaux",
    ("HAZARD", "HAZARD_ON_ROAD_OBJECT"): "objet sur la chaussée",
    ("HAZARD", "HAZARD_ON_ROAD_POT_HOLE"): "nid-de-poule",
    ("HAZARD", "HAZARD_ON_ROAD_EMERGENCY_VEHICLE"): "véhicule de secours sur la route",
    ("HAZARD", "HAZARD_ON_ROAD_TRAFFIC_LIGHT_FAULT"): "feu tricolore en panne",
    ("HAZARD", "HAZARD_ON_ROAD_ROAD_KILL"): "animal mort sur la chaussée",
    ("HAZARD", "HAZARD_ON_ROAD_ICE"): "verglas",
    ("HAZARD", "HAZARD_ON_SHOULDER_ANIMALS"): "animaux sur le bas-côté",
    ("HAZARD", "HAZARD_WEATHER"): "danger météo", ("HAZARD", "HAZARD_WEATHER_FOG"): "brouillard",
    ("HAZARD", "HAZARD_WEATHER_FLOOD"): "inondation", ("HAZARD", "HAZARD_WEATHER_HEAVY_SNOW"): "neige",
}

# Mots de l'operateur -> regle de rattachement d'une rue Waze. `codes` : numero de route compare au
# premier mot de la rue ("D323: Tours" -> d323) ; `mots` : expression contenue dans la rue ou le nom
# d'itineraire ; `villes` : commune Waze ; `sorties_rocade` : bretelles "Sortie 1..9: ...".
ALIAS_AXES = {
    "rocade": {"libelle": "la rocade (D323)", "codes": ["d323"], "sorties_rocade": True},
    "rocade est": {"libelle": "la rocade (D323)", "codes": ["d323"], "sorties_rocade": True},
    "rocade sud": {"libelle": "la rocade (D323)", "codes": ["d323"], "sorties_rocade": True},
    "route de tours": {"libelle": "la route de Tours (D338)", "codes": ["d338"], "mots": ["route de tours"]},
    "hunaudieres": {"libelle": "les Hunaudières (D338)", "codes": ["d338"], "mots": ["hunaudieres"]},
    "ligne droite des hunaudieres": {"libelle": "les Hunaudières (D338)", "codes": ["d338"],
                                     "mots": ["hunaudieres"]},
    "autoroute": {"libelle": "les autoroutes (A11, A28)", "codes": ["a11", "a28"]},
    "autoroutes": {"libelle": "les autoroutes (A11, A28)", "codes": ["a11", "a28"]},
}
VILLES = ("le mans", "arnage", "mulsanne", "ruaudin", "change", "monce en belin", "brette les pins",
          "yvre l eveque", "allonnes", "laigne en belin")
ARTICLES = ("sur", "la", "le", "les", "l", "de", "du", "des", "d", "a", "au", "vers", "cote", "axe")
CODE_RE = re.compile(r"^(a|d|n|rn|rd|c)\s*(\d+)\s*(bis|ter|b)?$")


# ---------------------------------------------------------------------------
# Forme
# ---------------------------------------------------------------------------

def _norm(s):
    s = str(s or "").replace("œ", "oe").replace("Œ", "OE")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def _now_utc(now):
    """None -> maintenant ; naif = heure de Paris (comme alfred_meteo) ; conscient -> UTC."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ_PARIS)
    return now.astimezone(timezone.utc)


def _utc(dt):
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _naif(dt):
    """Datetime conscient -> naif UTC (forme stockee par pymongo)."""
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _heure(dt, now):
    """'14:32', ou '10/12 14:32' si ce n'est pas aujourd'hui (heure de Paris)."""
    u = _utc(dt)
    if u is None:
        return None
    p = u.astimezone(TZ_PARIS)
    if p.date() == now.astimezone(TZ_PARIS).date():
        return p.strftime("%H:%M")
    return p.strftime("%d/%m %H:%M")


def _duree(s):
    s = int(round(s or 0))
    if s < 60:
        return "%d s" % s
    m, s = divmod(s, 60)
    if m < 60:
        return "%d min %02d s" % (m, s)
    h, m = divmod(m, 60)
    return "%d h %02d min" % (h, m)


def _depuis_min(minutes):
    minutes = int(minutes)
    if minutes < 60:
        return "%d min" % minutes
    h, m = divmod(minutes, 60)
    return "%d h %02d" % (h, m) if m else "%d h" % h


def _metres(m):
    m = int(round(m or 0))
    if m >= 1000:
        return ("%.1f km" % (m / 1000.0)).replace(".", ",")
    return "%d m" % m


def _signe(x, fmt):
    if x > 0:
        return "+" + fmt(x)
    if x < 0:
        return "-" + fmt(-x)
    return "0"


def _pluriel(n, nom):
    sing, plur = nom
    return "%d %s" % (n, sing if n == 1 else plur)


# ---------------------------------------------------------------------------
# Parametres
# ---------------------------------------------------------------------------

def _vide(v):
    return v is None or v is False or (isinstance(v, str) and v.strip().lower() in ("", "false", "non", "none"))


def concerne(args):
    """Vrai des qu'un parametre de ce module est fourni : axe, type ou evolution."""
    args = args or {}
    return any(not _vide(args.get(k)) for k in ("axe", "type", "evolution"))


def lire_type(v):
    """Type d'alerte demande -> une valeur de TYPES, None si absent, '?' si incompris."""
    if _vide(v):
        return None
    n = _norm(v)
    if n in TYPES:
        return n
    if n in SYNONYMES_TYPE:
        return SYNONYMES_TYPE[n]
    for mot, t in SYNONYMES_TYPE.items():
        if re.search(r"\b%s\b" % re.escape(mot), n):
            return t
    return "?"


def lire_evolution(v):
    """Heures d'evolution (1 a 12), None si non demandee."""
    if _vide(v):
        return None
    if v is True:
        return EVOLUTION_DEFAUT_H
    if isinstance(v, (int, float)):
        h = int(round(v))
    else:
        n = _norm(v)
        if n in ("true", "oui", "1 h", "evolution"):
            return EVOLUTION_DEFAUT_H if n != "1 h" else 1
        m = re.search(r"\d+", n)
        if not m:
            return EVOLUTION_DEFAUT_H
        h = int(m.group(0))
    return max(1, min(EVOLUTION_MAX_H, h))


def lire_axe(v):
    """Axe tel que dit -> regle de rattachement {libelle, codes, mots, villes, sorties_rocade}."""
    if _vide(v):
        return None
    brut = str(v).strip()
    n = _norm(brut)
    mots = n.split(" ")
    # << sur la D 338 >> -> << d 338 >> ; jamais retirer le << d >> / << a >> d'un numero de route.
    while len(mots) > 1 and mots[0] in ARTICLES and not CODE_RE.match(" ".join(mots)):
        mots = mots[1:]
    n = " ".join(mots)
    if n in ALIAS_AXES:
        spec = dict(ALIAS_AXES[n])
    else:
        m = CODE_RE.match(n)
        if m:
            lettre = {"rn": "n", "rd": "d"}.get(m.group(1), m.group(1))
            code = lettre + m.group(2) + (m.group(3) or "")
            spec = {"libelle": code.upper().replace("BIS", "bis").replace("TER", "ter"), "codes": [code]}
        elif n in VILLES:
            spec = {"libelle": brut, "villes": [n], "mots": [n]}
        else:
            spec = {"libelle": brut, "mots": [n]}
    spec.setdefault("codes", [])
    spec.setdefault("mots", [])
    spec.setdefault("villes", [])
    spec.setdefault("sorties_rocade", False)
    spec["dit"] = brut
    return spec


def _rue_sur_axe(spec, rue, ville=None):
    nr = _norm(rue)
    if nr:
        premier = nr.split(" ")[0]
        if premier in spec["codes"]:
            return True
        if spec["sorties_rocade"] and re.match(r"^sortie [1-9] ", nr + " "):
            return True
        for m in spec["mots"]:
            if m and (" %s " % m) in (" %s " % nr):
                return True
    return bool(ville) and _norm(ville) in spec["villes"]


def _itineraire_sur_axe(spec, nom):
    nn = " %s " % _norm(nom)
    return any((" %s " % c) in nn for c in spec["codes"]) or \
        any(m and (" %s " % m) in nn for m in spec["mots"] + spec["villes"])


# ---------------------------------------------------------------------------
# Alertes
# ---------------------------------------------------------------------------

def _type_sous_type(a):
    t = str(a.get("type") or "").upper()
    t = te.ALIAS_TYPES.get(t, t)
    return t, str(a.get("subtype") or "").upper()


def categorie(a):
    t, st = _type_sous_type(a)
    if "CONSTRUCTION" in st:
        return "travaux"
    return {"ACCIDENT": "accidents", "JAM": "bouchons", "ROAD_CLOSED": "fermetures",
            "HAZARD": "dangers"}.get(t)


def correspond_type(a, typ):
    """Une route fermee pour travaux repond a la fois a fermetures et a travaux."""
    if typ is None:
        return categorie(a) is not None
    t, st = _type_sous_type(a)
    if typ == "fermetures":
        return t == "ROAD_CLOSED"
    if typ == "travaux":
        return "CONSTRUCTION" in st
    return categorie(a) == typ


def libelle(a):
    t, st = _type_sous_type(a)
    return LIBELLES.get((t, st)) or LIBELLES.get((t, "")) or (st or t).lower().replace("_", " ")


def _pub(a):
    p = a.get("pubMillis")
    if isinstance(p, (int, float)) and p > 0:
        return datetime.fromtimestamp(p / 1000.0, tz=timezone.utc)
    return None


def _distance_km(a):
    loc = a.get("location") or {}
    try:
        return te.haversine_km(te.ZONE_CENTER_LAT, te.ZONE_CENTER_LON, float(loc.get("y")), float(loc.get("x")))
    except (TypeError, ValueError):
        return None


def _selection(alertes, spec, typ):
    """Alertes retenues et alertes du type hors du cercle (sans axe seulement)."""
    retenues, hors_zone = [], []
    for a in alertes or []:
        if not isinstance(a, dict) or not correspond_type(a, typ):
            continue
        if spec is not None:
            if _rue_sur_axe(spec, a.get("street"), a.get("city")):
                retenues.append(a)
        elif te.alerte_en_zone(a):
            retenues.append(a)
        else:
            hors_zone.append(a)
    return retenues, hors_zone


def _alerte_sortie(a, now):
    pub = _pub(a)
    d = _distance_km(a)
    return {
        "type": libelle(a), "categorie": categorie(a),
        "rue": a.get("street") or None, "ville": a.get("city") or None,
        "depuis": _heure(pub, now) if pub else None,
        "depuis_min": max(0, int((now - pub).total_seconds() // 60)) if pub else None,
        "fiabilite": a.get("reliability"),
        "distance_circuit_km": round(d, 1) if d is not None else None,
        "en_zone": te.alerte_en_zone(a),
        "signalements": 1,
    }


def regrouper(alertes):
    """Une ligne par (type, rue, ville, heure) : Waze pose souvent plusieurs points sur une
    meme fermeture (23 points << route fermee >> avenue Felix Geneslay a la meme minute)."""
    groupes = {}
    for a in alertes:
        cle = (a["type"], a["rue"], a["ville"], a["depuis"])
        if cle in groupes:
            groupes[cle]["signalements"] += 1
        else:
            groupes[cle] = dict(a)
    return list(groupes.values())


def _trier(alertes):
    return sorted(alertes, key=lambda a: (ORDRE_CATEGORIE.get(a["categorie"], 9),
                                          a["depuis_min"] if a["depuis_min"] is not None else 10 ** 9))


def _ligne_alerte(a):
    lieu = a["rue"] or "rue non précisée"
    if a["ville"]:
        lieu += " (%s)" % a["ville"]
    txt = "- %s, %s" % (a["type"], lieu)
    if a["depuis"]:
        if a["depuis_min"] is not None and a["depuis_min"] < 24 * 60:
            txt += ", depuis %s (il y a %s)" % (a["depuis"], _depuis_min(a["depuis_min"]))
        else:
            txt += ", depuis le %s" % a["depuis"]
    if a["signalements"] > 1:
        txt += " (%d signalements)" % a["signalements"]
    return txt


# ---------------------------------------------------------------------------
# Bouchons et itineraires d'un releve waze_trafic
# ---------------------------------------------------------------------------

def _rue_ville_irr(irr):
    nom = str(irr.get("name") or "")
    rue, _, ville = nom.partition(",")
    return rue.strip() or None, ville.strip() or None


def bouchons_releve(data, spec=None):
    """Bouchons detectes par Waze (`irregularities`), filtres par axe si demande."""
    out = []
    for irr in (data or {}).get("irregularities") or []:
        if not isinstance(irr, dict):
            continue
        rue, ville = _rue_ville_irr(irr)
        if spec is not None and not _rue_sur_axe(spec, rue, ville):
            continue
        t = int(irr.get("time") or 0)
        h = int(irr.get("historicTime") or 0)
        out.append({"rue": rue, "ville": ville, "longueur_m": int(irr.get("length") or 0),
                    "niveau": irr.get("jamLevel"), "retard_s": max(0, t - h) if h > 0 else None})
    out.sort(key=lambda b: -b["longueur_m"])
    return out


def longueurs_releve(data):
    """{niveau: metres} de `lengthOfJams`."""
    out = {}
    for x in (data or {}).get("lengthOfJams") or []:
        try:
            out[int(x.get("jamLevel"))] = int(x.get("jamLength") or 0)
        except (TypeError, ValueError):
            continue
    return out


def itineraires_axe(routes, spec):
    """Itineraires surveilles (hors cameras) dont le nom cite l'axe."""
    out = []
    for r in te.sans_routes_camera(routes):
        if not isinstance(r, dict) or not _itineraire_sur_axe(spec, r.get("name")):
            continue
        t = int(r.get("time") or 0)
        h = int(r.get("historicTime") or 0)
        if t <= 0:
            continue
        out.append({"itineraire": re.sub(r"\s+", " ", str(r.get("name") or "")).strip(),
                    "temps_s": t, "habituel_s": h, "retard_s": max(0, t - h) if h > 0 else None})
    return out


def mesures_releve(trafic_doc, alertes_doc, spec, typ):
    """Les trois grandeurs comparees par l'evolution, pour un releve.

    bouchons_m : sans axe, `lengthOfJams` niveaux 2 a 4 (tout le secteur Waze, fermetures exclues) ;
                 avec axe, longueur des bouchons Waze (`irregularities`) sur cet axe.
    retard_s   : sans axe, somme des retards des axes du mur (trafic_etat.axes_mur) ; avec axe,
                 somme des retards des itineraires surveilles qui citent l'axe.
    alertes    : sans axe ni type, le total du mur (accidents + bouchons + dangers dans le cercle,
                 trafic_etat.compter_alertes) ; sinon les alertes du filtre.
    """
    data = (trafic_doc or {}).get("data") or {}
    routes = te.sans_routes_camera(data.get("routes") or [])
    if spec is None:
        lj = longueurs_releve(data)
        bouchons = sum(lj.get(n, 0) for n in NIVEAUX_BOUCHON)
        retard = sum(a["deltaSeconds"] or 0 for a in te.axes_mur(routes))
    else:
        bouchons = sum(b["longueur_m"] for b in bouchons_releve(data, spec))
        retard = sum(i["retard_s"] or 0 for i in itineraires_axe(routes, spec))
    alertes = (alertes_doc or {}).get("data") or []
    if spec is None and typ is None:
        nb = te.compter_alertes(alertes)["total"]
    else:
        nb = len(_selection(alertes, spec, typ)[0])
    return {"bouchons_m": int(bouchons), "retard_s": int(retard), "alertes": nb}


# ---------------------------------------------------------------------------
# Evolution
# ---------------------------------------------------------------------------

PROJ_TRAFIC = {"fetched_at": 1, "data.routes.name": 1, "data.routes.time": 1,
               "data.routes.historicTime": 1, "data.lengthOfJams": 1, "data.irregularities.name": 1,
               "data.irregularities.length": 1, "data.irregularities.jamLevel": 1,
               "data.irregularities.time": 1, "data.irregularities.historicTime": 1}
PROJ_ALERTES = {"fetched_at": 1, "data.type": 1, "data.subtype": 1, "data.street": 1, "data.city": 1,
                "data.location": 1}


def _releve_avant(db, coll, t, proj):
    """Releve historique le plus proche AVANT t (au plus ECART_RELEVE_MAX), sinon le premier apres."""
    t_naif = _naif(t)
    doc = db[coll].find_one({"fetched_at": {"$lte": t_naif, "$gte": _naif(t - ECART_RELEVE_MAX)}},
                            proj, sort=[("fetched_at", -1)])
    if doc is None:
        doc = db[coll].find_one({"fetched_at": {"$gte": t_naif, "$lte": _naif(t + ECART_RELEVE_MAX)}},
                                proj, sort=[("fetched_at", 1)])
    return doc


def _apparier(alertes_docs, t):
    """Releve d'alertes de meme `fetched_at` (a 3 min pres) qu'un releve trafic."""
    u = _utc(t)
    meilleur, ecart = None, None
    for d in alertes_docs:
        du = _utc(d.get("fetched_at"))
        if du is None:
            continue
        e = abs((du - u).total_seconds())
        if e <= 180 and (ecart is None or e < ecart):
            meilleur, ecart = d, e
    return meilleur


def seuils(typ):
    """Grandeurs qui decident du sens, et leur seuil. Un type d'alerte autre que bouchons
    (accidents, fermetures, travaux, dangers) ne se juge que sur son propre compte, au moindre
    ecart : passer de 0 a 1 accident n'est jamais << stable >>."""
    if typ in ("accidents", "fermetures", "travaux", "dangers"):
        return (("alertes", 1),)
    return (("bouchons_m", SEUIL_BOUCHONS_M), ("retard_s", SEUIL_RETARD_S), ("alertes", SEUIL_ALERTES))


def _sens(debut, fin, typ=None):
    """+1 se degrade, -1 s'ameliore, 0 stable, par grandeur, avec les seuils explicites.
    Grandeurs en desaccord (bouchons en hausse, retard en baisse) : << contraste >>."""
    votes = {}
    for cle, seuil in seuils(typ):
        d = fin[cle] - debut[cle]
        votes[cle] = 1 if d >= seuil else (-1 if d <= -seuil else 0)
    total = sum(votes.values())
    if any(v > 0 for v in votes.values()) and any(v < 0 for v in votes.values()):
        sens = "contraste"
    elif total > 0:
        sens = "se degrade"
    elif total < 0:
        sens = "s'ameliore"
    else:
        sens = "stable"
    return sens, votes


def evolution(db, heures, spec, typ, now, latest_trafic, latest_alertes):
    debut_vise = now - timedelta(hours=heures)
    deb_t = _releve_avant(db, "waze_trafic_history", debut_vise, PROJ_TRAFIC)
    if deb_t is None:
        return None
    deb_ts = _utc(deb_t["fetched_at"])
    # Fin : le releve courant s'il est frais (2 min), sinon le dernier historique avant maintenant.
    fin_t, fin_a = latest_trafic, latest_alertes
    fin_ts = _utc((fin_t or {}).get("fetched_at"))
    if fin_ts is None or abs((now - fin_ts).total_seconds()) > FRAICHEUR_MAX_S:
        fin_t = _releve_avant(db, "waze_trafic_history", now, PROJ_TRAFIC)
        fin_ts = _utc((fin_t or {}).get("fetched_at"))
        fin_a = None
    if fin_t is None or fin_ts is None or fin_ts <= deb_ts:
        return None

    serie_t = list(db["waze_trafic_history"].find(
        {"fetched_at": {"$gte": _naif(deb_ts), "$lte": _naif(fin_ts)}}, PROJ_TRAFIC).sort("fetched_at", 1))
    serie_a = list(db["waze_alerts_history"].find(
        {"fetched_at": {"$gte": _naif(deb_ts - timedelta(minutes=3)), "$lte": _naif(fin_ts + timedelta(minutes=3))}},
        PROJ_ALERTES).sort("fetched_at", 1))
    if fin_a is None:
        fin_a = _apparier(serie_a, fin_ts)
    if not serie_t or _utc(serie_t[-1]["fetched_at"]) < fin_ts - timedelta(seconds=1):
        serie_t.append(fin_t)

    valeurs = []
    for d in serie_t:
        ts = _utc(d.get("fetched_at"))
        a = fin_a if ts == fin_ts else _apparier(serie_a, ts)
        if a is None:
            continue
        m = mesures_releve(d, a, spec, typ)
        m["heure"] = _heure(ts, now)
        m["retard"] = _duree(m["retard_s"])
        valeurs.append(m)
    if len(valeurs) < 2:
        return None
    debut, fin = valeurs[0], valeurs[-1]
    sens, votes = _sens(debut, fin, typ)
    pire = max(valeurs, key=lambda v: (v["bouchons_m"], v["retard_s"]))
    if len(valeurs) > VALEURS_MAX:
        pas = len(valeurs) / float(VALEURS_MAX)
        valeurs = [valeurs[int(i * pas)] for i in range(VALEURS_MAX - 1)] + [valeurs[-1]]
    return {"heures": heures, "debut": debut["heure"], "fin": fin["heure"],
            "valeurs_debut": {k: debut[k] for k in ("bouchons_m", "retard_s", "alertes")},
            "valeurs_fin": {k: fin[k] for k in ("bouchons_m", "retard_s", "alertes")},
            "ecarts": {k: fin[k] - debut[k] for k in ("bouchons_m", "retard_s", "alertes")},
            "votes": votes, "sens": sens,
            "pire": {"heure": pire["heure"], "bouchons_m": pire["bouchons_m"], "retard_s": pire["retard_s"]},
            "seuils": dict(seuils(typ)),
            "valeurs": valeurs}


def _maj(s):
    return s[:1].upper() + s[1:]


def _phrase_evolution(ev, sujet, typ, lib_alertes, lib_retard):
    d, f, e = ev["valeurs_debut"], ev["valeurs_fin"], ev["ecarts"]
    periode = "depuis %d h (%s -> %s)" % (ev["heures"], ev["debut"], ev["fin"])
    compte = "%s %d -> %d (%s)" % (lib_alertes, d["alertes"], f["alertes"], _signe(e["alertes"], str))
    contexte = "bouchons %s -> %s (%s), %s %s -> %s (%s)" % (
        _metres(d["bouchons_m"]), _metres(f["bouchons_m"]), _signe(e["bouchons_m"], _metres), lib_retard,
        _duree(d["retard_s"]), _duree(f["retard_s"]), _signe(e["retard_s"], _duree))
    if dict(seuils(typ)).keys() == {"alertes"}:
        sens_txt = {"se degrade": "en hausse", "s'ameliore": "en baisse", "stable": "inchangés"}[ev["sens"]]
        nom = NOMS_TYPE[typ][1]
        if typ in FEMININ and ev["sens"] == "stable":
            sens_txt = "inchangées"
        return "%s : %s %s %s : %s ; pour info %s." % (_maj(sujet), nom, sens_txt, periode, compte, contexte)
    sens_txt = {"se degrade": "le trafic se dégrade", "s'ameliore": "le trafic s'améliore",
                "stable": "le trafic est stable", "contraste": "évolution contrastée"}[ev["sens"]]
    return "%s : %s %s : %s, %s." % (_maj(sujet), sens_txt, periode, contexte, compte)


def _ligne_seuils(ev, typ):
    if dict(seuils(typ)).keys() == {"alertes"}:
        txt = "Sens jugé sur le seul compte des %s, au moindre écart." % NOMS_TYPE[typ][1]
    else:
        txt = ("Seuils : un écart de moins de %d m de bouchons, %d min de retard et %d alertes compte "
               "comme stable ; contrastée = grandeurs en sens opposés." % (
                   SEUIL_BOUCHONS_M, SEUIL_RETARD_S // 60, SEUIL_ALERTES))
    p = ev["pire"]
    if p["bouchons_m"] > 0 or p["retard_s"] > 0:
        txt += " Pire moment : %s (%s de bouchons, retard %s)." % (
            p["heure"], _metres(p["bouchons_m"]), _duree(p["retard_s"]))
    return txt


# ---------------------------------------------------------------------------
# Outil
# ---------------------------------------------------------------------------

def _axe_connu(db, spec, now, alertes, data):
    """L'axe apparait-il dans le flux (alertes ou bouchons courants, itineraires, 24 h d'alertes) ?"""
    if any(_rue_sur_axe(spec, a.get("street"), a.get("city")) for a in alertes if isinstance(a, dict)):
        return True
    if bouchons_releve(data, spec) or itineraires_axe(data.get("routes") or [], spec):
        return True
    for h in db["waze_alerts_history"].find({"fetched_at": {"$gte": _naif(now - timedelta(hours=24))}},
                                            {"data.street": 1, "data.city": 1}):
        if any(_rue_sur_axe(spec, a.get("street"), a.get("city")) for a in h.get("data") or []
               if isinstance(a, dict)):
            return True
    return False


def t_trafic_filtre(db, args, ctx, now=None):
    args = args or {}
    now = _now_utc(now)
    spec = lire_axe(args.get("axe"))
    typ = lire_type(args.get("type"))
    heures = lire_evolution(args.get("evolution"))
    if typ == "?":
        return {"disponible": True, "trouve": False,
                "resume": "Type d'alerte non compris (%s) : accidents, bouchons, fermetures, travaux ou "
                          "dangers." % str(args.get("type"))[:40],
                "donnees": {"types_possibles": list(TYPES)}}
    try:
        latest_a = db["waze_alerts"].find_one({"_id": "latest"}) or {}
        latest_t = db["waze_trafic"].find_one({"_id": "latest"}) or {}
    except Exception as exc:
        logger.warning("alfred_trafic : lecture Waze impossible (%s)", exc)
        latest_a, latest_t = None, None
    if not latest_a or not latest_a.get("fetched_at"):
        return {"disponible": False, "source": "trafic",
                "resume": "Relevé Waze indisponible : ne pas estimer le trafic, le dire."}

    try:
        historique = False
        if _utc(latest_a["fetched_at"]) > now + timedelta(minutes=2):
            # `now` dans le passe (rejeu, tests) : l'etat << courant >> est le releve historique
            # de ce moment-la, jamais le releve d'aujourd'hui.
            latest_a = _releve_avant(db, "waze_alerts_history", now, None)
            latest_t = _releve_avant(db, "waze_trafic_history", now, None) or {}
            historique = True
            if not latest_a:
                return {"disponible": False, "source": "trafic",
                        "resume": "Aucun relevé Waze historique à cette heure : ne pas l'estimer, le dire."}
        return _construire(db, spec, typ, heures, now, latest_a, latest_t, historique)
    except Exception as exc:
        logger.exception("alfred_trafic : %s", exc)
        return {"disponible": False, "source": "trafic",
                "resume": "Calcul du trafic indisponible : ne pas l'estimer, le dire."}


def _construire(db, spec, typ, heures, now, latest_a, latest_t, historique=False):
    alertes = latest_a.get("data") or []     # meme document que trafic_etat.lire_alertes
    data_t = latest_t.get("data") or {}
    releve = _utc(latest_a.get("fetched_at"))
    age_s = int((now - releve).total_seconds())
    perime = age_s > FRAICHEUR_MAX_S and not historique
    h_releve = _heure(releve, now)

    if spec is not None:
        sujet = spec["libelle"]
        perimetre = "sur %s" % sujet
    else:
        sujet = "Autour du circuit"
        perimetre = "dans un rayon de 3,5 km du circuit"

    retenues, hors_zone = _selection(alertes, spec, typ)
    brutes = [_alerte_sortie(a, now) for a in retenues]
    sorties = _trier(regrouper(brutes))
    hors = _trier(regrouper([_alerte_sortie(a, now) for a in hors_zone]))
    nb = len(brutes)
    bouchons = bouchons_releve(data_t, spec) if typ in (None, "bouchons") else []
    itin = itineraires_axe(data_t.get("routes") or [], spec) if spec is not None else []
    lj = longueurs_releve(data_t)

    lignes = []
    # ---- ligne d'etat actuel (filtre axe / type)
    if typ is not None:
        nom = NOMS_TYPE[typ]
        fem = "e" if typ in FEMININ else ""
        if sorties:
            tete = "%s signalé%s%s par Waze %s" % (_pluriel(nb, nom), fem, "s" if nb > 1 else "", perimetre)
        else:
            tete = "Aucun%s %s signalé%s par Waze %s" % (fem, nom[0], fem, perimetre)
        tete += " (relevé de %s)" % h_releve
        if typ == "bouchons" and spec is None:
            tete += " ; bouchons détectés sur le secteur : %s" % _metres(sum(lj.get(n, 0) for n in NIVEAUX_BOUCHON))
        elif typ == "bouchons" and bouchons:
            tete += " ; %s de bouchon détecté (%s)" % (_metres(sum(b["longueur_m"] for b in bouchons)),
                                                       bouchons[0]["rue"] or "rue non précisée")
        ligne_etat = tete + "."
    else:
        par_type = {}
        for a in brutes:
            par_type[a["type"]] = par_type.get(a["type"], 0) + 1
        if sorties:
            detail = ", ".join("%s : %d" % (t, n) for t, n in sorted(par_type.items(), key=lambda kv: -kv[1]))
            tete = "%s : %d alerte%s Waze en cours (%s)" % (_maj(sujet), nb, "s" if nb > 1 else "", detail)
        else:
            tete = "%s : aucune alerte Waze en cours" % _maj(sujet)
        if bouchons:
            tete += " ; %s de bouchon détecté" % _metres(sum(b["longueur_m"] for b in bouchons))
        elif not sorties:
            tete += " ni bouchon détecté"
        ligne_etat = tete + " (relevé de %s)." % h_releve

    connu = True
    if spec is not None and not sorties and not bouchons and not itin:
        connu = _axe_connu(db, spec, now, alertes, data_t)

    # ---- evolution
    ev = None
    if heures is not None:
        ev = evolution(db, heures, spec, typ, now, latest_t, latest_a)
        if spec is None and typ is None:
            lib_alertes = "alertes du mur en zone"
        elif typ is not None:
            lib_alertes = NOMS_TYPE[typ][1]
        else:
            lib_alertes = "alertes"
        if ev is None:
            lignes.append("Évolution sur %d h indisponible : pas de relevé Waze historique à cette heure." % heures)
        else:
            lib_retard = ("retard cumulé des axes du mur" if spec is None
                          else "retard cumulé des itinéraires surveillés")
            lignes.append(_phrase_evolution(ev, sujet, typ, lib_alertes, lib_retard))
            lignes.append(_ligne_seuils(ev, typ))
    if perime:
        lignes.insert(0, "Relevé Waze périmé (dernier à %s, il y a %s) : état actuel non affirmable." % (
            h_releve, _depuis_min(age_s // 60)))
    lignes.append(ligne_etat)
    if spec is not None and not connu:
        lignes.append("%s n'apparaît dans aucune alerte Waze des dernières 24 h ni dans les itinéraires "
                      "surveillés : le secteur Waze ne le couvre peut-être pas." % spec["dit"])
    # Evolution seule (sans axe ni type) : le detail des alertes du cercle (souvent des fermetures
    # installees depuis des semaines) noierait la reponse ; il reste dans `donnees`.
    detail = spec is not None or typ is not None
    for a in sorties[:ALERTES_MAX if detail else 0]:
        lignes.append(_ligne_alerte(a))
    if detail and len(sorties) > ALERTES_MAX:
        lignes.append("- et %d autres." % (len(sorties) - ALERTES_MAX))
    if spec is None and typ is not None and hors:
        lignes.append("Hors de ce rayon, dans le reste du secteur Waze : %s (%s)." % (
            _pluriel(len(hors_zone), NOMS_TYPE[typ]),
            ", ".join("%s depuis %s" % (a["rue"] or "rue non précisée", a["depuis"]) for a in hors[:5])))
    for b in bouchons[:BOUCHONS_MAX if spec is not None or typ == "bouchons" else 0]:
        txt = "- bouchon de %s, %s" % (_metres(b["longueur_m"]), b["rue"] or "rue non précisée")
        if b["ville"]:
            txt += " (%s)" % b["ville"]
        if b["retard_s"]:
            txt += ", +%s" % _duree(b["retard_s"])
        lignes.append(txt)
    for i in itin:
        txt = "Itinéraire %s : %s" % (i["itineraire"], _duree(i["temps_s"]))
        if i["retard_s"] is not None:
            txt += ", +%s sur l'habituel" % _duree(i["retard_s"])
        lignes.append(txt + ".")

    donnees = {
        "axe": spec["libelle"] if spec is not None else None,
        "type": typ,
        "perimetre": perimetre,
        "releve": h_releve, "releve_perime": perime, "releve_historique": historique,
        "nb_alertes": nb,
        "alertes": sorties[:ALERTES_MAX],
        "bouchons": bouchons[:BOUCHONS_MAX],
        "evolution": ev,
    }
    if spec is not None:
        donnees["itineraires"] = itin
        donnees["axe_dans_le_flux"] = connu
    else:
        donnees["longueurs_waze_m"] = {"ralenti_niveau_1": lj.get(1, 0),
                                       "bouchons_niveaux_2_a_4": sum(lj.get(n, 0) for n in NIVEAUX_BOUCHON),
                                       "bloque_niveau_5_fermetures": lj.get(5, 0)}
        if typ is not None:
            donnees["hors_zone"] = hors[:5]
            donnees["nb_hors_zone"] = len(hors_zone)
    return {"disponible": True, "resume": "\n".join(lignes), "donnees": donnees}
