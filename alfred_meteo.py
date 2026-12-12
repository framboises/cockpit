"""Outil Alfred cockpit_meteo : meteo d'un jour (passe ou a venir) et sujets pluie / orage / chaleur.

Alfred ne calcule rien : Cockpit rend `resume` (texte pret, chiffres et heures exacts, source et
fiabilite toujours dites) et `donnees` (dict court). Aiguillage dans alfred_tools.t_meteo_ou_vent :
  jour                         meteo d'un jour : observee (hier, dimanche dernier), prevue, tendance
  sujet pluie | orage | chaleur serie horaire sur horizon_h (1 a 96 h), ou le jour si `jour` est donne
Le vent reste a alfred_vent.py, le mur (sans parametre) a alfred_tools.t_meteo.

Donnees : la fusion horaire de meteo_horaire.jours (mesure > prevision AROME / ARPEGE > tendance
ECMWF, MEME calcul que le bandeau de l'accueil), et, pour un jour passe sans heure mesuree (avant
2025), le releve quotidien de donnees_meteo. Les indices de chaleur (WBGT, humidex) et le risque
d'orage (CAPE, foudre, grele) sont ceux du mur (titan_shared.meteo.thermique). Lecture seule.

Pieges verifies en base (11/12/2026) :
  - meteo_observations : 2025-01-01 -> aujourd'hui, un document par jour, quelques heures de retard ;
  - meteo_previsions garde les anciennes previsions des jours passes : un jour passe sans mesure
    n'est jamais donne comme observe ;
  - meteo_tendances : seulement J-2 -> J+15 (les jours passes sont purges) ;
  - donnees_meteo : quotidien 1950 -> J-3, Date en datetime ; sa pluie va de 06 h UTC le jour meme a
    06 h UTC le lendemain (decalee d'un jour par rapport a la somme horaire 0 h - 24 h) : jamais
    melangee avec la serie horaire, seul son drapeau Orage complete un jour observe ;
  - foudre / CAPE / grele : AROME seulement (ARPEGE au-dela de 48 h n'en a pas).
"""

import logging
import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import meteo_horaire as mh

TZ_PARIS = ZoneInfo("Europe/Paris")
SUJETS = ("pluie", "orage", "chaleur")
HORIZON_DEFAUT_H = 24
HORIZON_MAX_H = 96
PLUIE_MIN_MM = 0.1          # meme seuil que meteo_horaire.ciel (heure pluvieuse)
SERIE_MAX = 48
PERIODES_MAX = 4
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout",
        "septembre", "octobre", "novembre", "decembre"]
CIELS = {"clair": "ciel clair", "peu-nuageux": "peu nuageux", "nuageux": "nuageux",
         "couvert": "couvert", "brouillard": "brouillard", "bruine": "bruine", "pluie": "pluie",
         "averses": "averses", "neige": "neige", "orage": "orage"}
POINTS = ["N", "NE", "E", "SE", "S", "SO", "O", "NO"]
LIBELLES_ORIGINE = {
    "observe": "observé (station Météo-France du Mans)",
    "AROME": "prévision Météo-France AROME (fiable sur 48 h)",
    "ARPEGE": "prévision Météo-France ARPEGE (au-delà de 48 h, moins précise qu'AROME)",
    "ECMWF": "tendance ECMWF (indicative, à reconfirmer ; heures et cumuls approximatifs)",
    "ancienne": "ancienne prévision, aucune mesure ce jour-là",
}
NIVEAUX_WBGT = {"danger_extreme": "danger extrême", "danger": "danger", "vigilance_haute": "vigilance haute",
                "vigilance": "vigilance", "normal": "normal"}
INDISPONIBLE = {"disponible": False, "source": "meteo",
                "resume": "Donnée météo indisponible : ne pas l'estimer, le dire."}


# ---------------------------------------------------------------------------
# Outils de forme
# ---------------------------------------------------------------------------

def _n(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if x != x else x


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def _paris(now):
    if now is None:
        return datetime.now(TZ_PARIS)
    if now.tzinfo is None:
        return now.replace(tzinfo=TZ_PARIS)
    return now.astimezone(TZ_PARIS)


def _dec(x, chiffres=1):
    return ("%.*f" % (chiffres, x)).replace(".", ",")


def _hh(heure):
    return "%sh" % str(heure)[:2]


def _point(deg):
    if deg is None:
        return None
    return POINTS[int(((deg % 360) + 22.5) // 45) % 8]


def libelle_jour(d, aujourdhui):
    ecart = (d - aujourdhui).days
    nom = "%s %s" % (JOURS[d.weekday()], d.strftime("%d/%m") + ("" if d.year == aujourdhui.year
                                                                  else "/%d" % d.year))
    return {0: "aujourd'hui (%s)" % nom, 1: "demain (%s)" % nom, -1: "hier (%s)" % nom,
            2: "après-demain (%s)" % nom, -2: "avant-hier (%s)" % nom}.get(ecart, nom)


def _quand(d, heure, aujourdhui):
    """« 14h », « demain 14h », « samedi 12/12 14h »."""
    ecart = (d - aujourdhui).days
    prefixe = {0: "", 1: "demain ", -1: "hier "}.get(ecart, "%s %s " % (JOURS[d.weekday()], d.strftime("%d/%m")))
    return prefixe + _hh(heure)


# ---------------------------------------------------------------------------
# Jour cite en mots d'operateur (passe ou a venir)
# ---------------------------------------------------------------------------

def _plus_proche(candidats, aujourdhui):
    valides = [c for c in candidats if c is not None]
    return min(valides, key=lambda c: abs((c - aujourdhui).days)) if valides else None


def _date_sure(a, m, j):
    try:
        return date(a, m, j)
    except ValueError:
        return None


def jours_demandes(raw, aujourdhui):
    """([dates], avertissement) ; ([], "") si rien n'est compris.

    Sans annee, la date la plus proche d'aujourd'hui (passee ou a venir). Un jour de la semaine seul
    = le prochain (aujourd'hui compris) ; « dernier » / « passe » = le precedent."""
    n = _norm(raw)
    if not n:
        return [], ""
    passe = bool(re.search(r"\b(dernier|derniere|passe|passee|precedent|precedente)\b", n))
    wd = aujourdhui.weekday()
    if re.search(r"\b(week end|weekend|we)\b", n):
        sam = aujourdhui + timedelta(days=5 - wd) if wd < 5 else aujourdhui - timedelta(days=wd - 5)
        if passe:
            sam = aujourdhui - timedelta(days=wd + 2) if wd < 5 else sam - timedelta(days=7)
        return [sam, sam + timedelta(days=1)], ""
    for motif, ecart in ((r"\bavant hier\b", -2), (r"\bapres demain\b", 2), (r"\bhier\b", -1),
                         (r"\bdemain\b", 1),
                         (r"\b(aujourd hui|aujourdhui|ce jour|ce matin|ce soir|cet apres midi|maintenant)\b", 0)):
        if re.search(motif, n):
            return [aujourdhui + timedelta(days=ecart)], ""
    m = re.search(r"\bil y a (\d{1,4}) jours?\b", n)
    if m:
        return [aujourdhui - timedelta(days=int(m.group(1)))], ""
    m = re.search(r"\bdans (\d{1,2}) jours?\b", n)
    if m:
        return [aujourdhui + timedelta(days=int(m.group(1)))], ""
    m = re.search(r"\b(19\d\d|20\d\d) (\d{1,2}) (\d{1,2})\b", n)
    if m:
        d = _date_sure(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return ([d], "") if d else ([], "")
    m = re.search(r"\b(\d{1,2}) (\d{1,2})(?: (19\d\d|20\d\d))?\b", n)
    if m and 1 <= int(m.group(2)) <= 12:
        j, mo = int(m.group(1)), int(m.group(2))
        if m.group(3):
            d = _date_sure(int(m.group(3)), mo, j)
        else:
            d = _plus_proche([_date_sure(aujourdhui.year + k, mo, j) for k in (-1, 0, 1)], aujourdhui)
        return ([d], _alerte(n, d)) if d else ([], "")
    m = re.search(r"\b(\d{1,2}) (%s)(?: (19\d\d|20\d\d))?\b" % "|".join(MOIS), n)
    if m:
        j, mo = int(m.group(1)), MOIS.index(m.group(2)) + 1
        if m.group(3):
            d = _date_sure(int(m.group(3)), mo, j)
        else:
            d = _plus_proche([_date_sure(aujourdhui.year + k, mo, j) for k in (-1, 0, 1)], aujourdhui)
        return ([d], _alerte(n, d)) if d else ([], "")
    m = re.search(r"\b(?:%s) (\d{1,2})\b" % "|".join(JOURS), n)
    if m and 1 <= int(m.group(1)) <= 31:
        j = int(m.group(1))
        candidats = []
        for k in (-1, 0, 1):
            mo, an = aujourdhui.month + k, aujourdhui.year
            if mo < 1:
                mo, an = 12, an - 1
            elif mo > 12:
                mo, an = 1, an + 1
            candidats.append(_date_sure(an, mo, j))
        d = _plus_proche(candidats, aujourdhui)
        return ([d], _alerte(n, d)) if d else ([], "")
    for i, nom in enumerate(JOURS):
        if re.search(r"\b%s\b" % nom, n):
            if passe:
                return [aujourdhui - timedelta(days=((wd - i) % 7) or 7)], ""
            ecart = (i - wd) % 7
            if ecart == 0 and re.search(r"\bprochain\b", n):
                ecart = 7
            return [aujourdhui + timedelta(days=ecart)], ""
    return [], ""


def _alerte(n, d):
    cites = [j for j in JOURS if re.search(r"\b%s\b" % j, n)]
    if len(cites) != 1 or JOURS[d.weekday()] == cites[0]:
        return ""
    return "attention : le %s est un %s, pas un %s" % (d.strftime("%d/%m"), JOURS[d.weekday()], cites[0])


# ---------------------------------------------------------------------------
# Lecture des heures fusionnees
# ---------------------------------------------------------------------------

def _origine(h, d, aujourdhui):
    s = h.get("Source")
    if s == "mesure":
        return "observe"
    if s == "tendance":
        return "ECMWF"
    if d < aujourdhui:
        return "ancienne"
    modele = str(h.get("source") or "").upper()
    return modele if modele in ("AROME", "ARPEGE") else "AROME"


def _heures(db, debut, fin, aujourdhui):
    """[(date, heure dict)] triees, chaque heure portant `_origine`."""
    sortie = []
    for iso, hs in sorted(mh.jours(db, debut, fin).items()):
        d = date.fromisoformat(iso)
        for h in hs:
            h = dict(h, _origine=_origine(h, d, aujourdhui), _date=d)
            sortie.append(h)
    return sortie


def _pluie(h):
    return _n(h.get("Pluviométrie (mm)"))


def _pleut(h):
    return (_pluie(h) or 0) >= PLUIE_MIN_MM


def _orage(h):
    """None, ou {niveau: avere | possible | potentiel, cape, foudre} de l'heure."""
    if h.get("Ciel") == "orage":
        return {"niveau": "orage", "cape": _n(h.get("CAPE (J/kg)")), "foudre": _n(h.get("Foudre (impacts/km2)"))}
    if h.get("Source") != "prevision":
        return None
    try:
        from titan_shared.meteo import thermique
        r = thermique.risque_orage(_n(h.get("CAPE (J/kg)")), _n(h.get("Foudre (impacts/km2)")),
                                   _n(h.get("Grele (kg/m2)")))
    except Exception:
        return None
    if not r or r.get("niveau") not in ("avere", "possible", "potentiel"):
        return None
    return {"niveau": r["niveau"], "cape": r.get("cape"), "foudre": r.get("foudre")}


def _thermique(h):
    t, hr = _n(h.get("Température (°C)")), _n(h.get("Humidité (%)"))
    if t is None or hr is None:
        return None
    try:
        from titan_shared.meteo import thermique
        return thermique.analyser(t, hr, vent_kmh=_n(h.get("Vent moyen (km/h)")), heure=int(str(h["Heure"])[:2]),
                                  rayonnement_jm2=_n(h.get("Rayonnement (J/m2)")),
                                  tw_natif=_n(h.get("Temp humide (°C)")))
    except Exception:
        return None


def _periodes(heures, test):
    """Suites d'heures consecutives qui verifient `test` : [[h, ...], ...]."""
    periodes, courante, precedente = [], [], None
    for h in heures:
        instant = datetime.combine(h["_date"], datetime.min.time()) + timedelta(hours=int(str(h["Heure"])[:2]))
        if test(h):
            if courante and precedente is not None and instant - precedente <= timedelta(hours=1):
                courante.append(h)
            else:
                courante = [h]
                periodes.append(courante)
        else:
            courante = []
        precedente = instant
    return periodes


def _texte_periodes(periodes, aujourdhui, avec_jour):
    morceaux = []
    for p in periodes[:PERIODES_MAX]:
        a = _quand(p[0]["_date"], p[0]["Heure"], aujourdhui) if avec_jour else _hh(p[0]["Heure"])
        fin_h = int(str(p[-1]["Heure"])[:2]) + 1
        b = "%02dh" % (fin_h % 24)
        cumul = sum(_pluie(h) or 0 for h in p)
        morceaux.append("%s à %s (%s mm)" % (a, b, _dec(cumul)))
    reste = len(periodes) - PERIODES_MAX
    if reste > 0:
        morceaux.append("et %d autre(s) période(s)" % reste)
    return ", ".join(morceaux)


ORDRE_ORIGINES = ("observe", "ancienne", "AROME", "ARPEGE", "ECMWF")


def _texte_sources(heures, aujourdhui, avec_jour):
    """Une ligne par origine, nombre d'heures et premiere / derniere heure.

    Au-dela de 48 h, ARPEGE n'a qu'une heure sur trois et la tendance ECMWF bouche les trous : les
    origines s'entrelacent, d'ou un decompte par origine plutot qu'une suite de tranches."""
    groupes = {}
    for h in heures:
        groupes.setdefault(h["_origine"], []).append(h)
    if len(groupes) == 1:
        return LIBELLES_ORIGINE[next(iter(groupes))]
    morceaux = []
    for origine in ORDRE_ORIGINES:
        g = groupes.get(origine)
        if not g:
            continue
        qa = _quand(g[0]["_date"], g[0]["Heure"], aujourdhui) if avec_jour else _hh(g[0]["Heure"])
        qb = _quand(g[-1]["_date"], g[-1]["Heure"], aujourdhui) if avec_jour else _hh(g[-1]["Heure"])
        morceaux.append("%s : %d h, %s" % (LIBELLES_ORIGINE[origine], len(g),
                                          ("à " + qa) if len(g) == 1 else "de %s à %s" % (qa, qb)))
    return " ; ".join(morceaux)


def _de(libelle):
    """« d'hier », « du samedi 12/12 », « de demain »."""
    if libelle.split(" ")[0] in JOURS:
        return "du " + libelle
    return ("d'" if libelle[:1] in "aeiouhé" else "de ") + libelle


def _fiabilite(heures):
    origines = {h["_origine"] for h in heures}
    if origines == {"observe"}:
        return "observe"
    if origines <= {"AROME", "ARPEGE"}:
        return "prevu"
    if origines == {"ECMWF"}:
        return "tendance"
    if origines == {"ancienne"}:
        return "ancienne_prevision"
    return "mixte"


def _couverture(db):
    """(premiere date, derniere date) couvertes par les heures, sinon (None, None)."""
    bornes = []
    for _, col in mh.SOURCES:
        try:
            a = db[col].find_one({}, {"Date": 1}, sort=[("Date", 1)])
            b = db[col].find_one({}, {"Date": 1}, sort=[("Date", -1)])
        except Exception:
            continue
        if a and b:
            bornes.append((a["Date"], b["Date"]))
    if not bornes:
        return None, None
    return min(x[0] for x in bornes), max(x[1] for x in bornes)


def _quotidien(db, d):
    try:
        return db["donnees_meteo"].find_one({"Date": datetime(d.year, d.month, d.day)})
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Vue d'un jour
# ---------------------------------------------------------------------------

def _vue_quotidienne(q, d, aujourdhui):
    tn, tx = _n(q.get("Température min (°C)")), _n(q.get("Température max (°C)"))
    rr, raf = _n(q.get("Précipitations (mm)")), _n(q.get("Rafale max (km/h)"))
    orage = _n(q.get("Orage"))
    debut = datetime(d.year, d.month, d.day, 6, tzinfo=timezone.utc).astimezone(TZ_PARIS).hour
    morceaux = []
    if tn is not None and tx is not None:
        morceaux.append("%s à %s °C" % (_dec(tn), _dec(tx)))
    if rr is not None:
        morceaux.append("pluie %s mm (relevé de %dh ce jour-là à %dh le lendemain)" % (_dec(rr), debut, debut))
    if raf is not None:
        morceaux.append("rafale max %d km/h" % round(raf))
    if orage is not None:
        morceaux.append("orage relevé" if orage >= 1 else "pas d'orage relevé")
    texte = ("Météo %s au Mans, OBSERVÉE : %s. Source : relevé quotidien de la station Météo-France du Mans "
             "(pas de détail heure par heure pour ce jour)." % (_de(libelle_jour(d, aujourdhui)), " ; ".join(morceaux)
                                                               or "valeurs manquantes"))
    return texte, {
        "jour": d.isoformat(), "source": "releve quotidien station Meteo-France du Mans", "fiabilite": "observe",
        "tmin": tn, "tmax": tx, "pluie_mm": rr, "pluie_fenetre": "%dh-%dh le lendemain" % (debut, debut),
        "heures_pluie": None, "rafale_max_kmh": round(raf) if raf is not None else None,
        "orage": (orage >= 1) if orage is not None else None,
    }


def vue_jour(db, d, aujourdhui, sujet=None):
    """(texte, donnees) pour un jour, ou (texte d'absence, None)."""
    heures = _heures(db, d, d, aujourdhui)
    passe = d < aujourdhui
    q = _quotidien(db, d) if passe else None
    if passe and not any(h["_origine"] == "observe" for h in heures):
        if q:
            return _vue_quotidienne(q, d, aujourdhui)
    if not heures:
        _, derniere = _couverture(db)
        borne = ""
        if derniere and d.isoformat() > derniere:
            borne = " : les prévisions vont jusqu'au %s" % date.fromisoformat(derniere).strftime("%d/%m/%Y")
        return "Pas de donnée météo pour %s%s. Ne pas l'estimer." % (libelle_jour(d, aujourdhui), borne), None

    r = mh.resume_jour(d.isoformat(), heures)
    tn, tx = r.get("Température Min (°C)"), r.get("Température Max (°C)")
    temps = [(h, _n(h.get("Température (°C)"))) for h in heures if _n(h.get("Température (°C)")) is not None]
    h_tx = max(temps, key=lambda x: x[1])[0]["Heure"] if temps else None
    pluvieuses = [h for h in heures if _pleut(h)]
    cumul = r.get("Somme Pluviométrie (mm)")
    rafales = [(h, _n(h.get("Vent rafale (km/h)"))) for h in heures if _n(h.get("Vent rafale (km/h)")) is not None]
    h_raf = max(rafales, key=lambda x: x[1])[0]["Heure"] if rafales else None
    orages = [(h, _orage(h)) for h in heures]
    orages = [(h, o) for h, o in orages if o]
    averes = [(h, o) for h, o in orages if o["niveau"] in ("orage", "avere", "possible")]
    potentiels = [(h, o) for h, o in orages if o["niveau"] == "potentiel"]
    flag_orage = _n((q or {}).get("Orage")) if passe else None
    origine = {h["_origine"] for h in heures}
    fiab = _fiabilite(heures)
    n_obs = sum(1 for h in heures if h["_origine"] == "observe")
    sans_mesure = len(heures) - n_obs if passe and n_obs else 0
    if passe and n_obs and sans_mesure <= 3:
        fiab = "observe"   # 00h souvent absente du fichier de la station : completee, et dit

    morceaux = []
    if tn is not None and tx is not None:
        morceaux.append("%d à %d °C (max vers %s)" % (tn, tx, _hh(h_tx)) if h_tx else "%d à %d °C" % (tn, tx))
    if r.get("Ciel") and not (pluvieuses and r["Ciel"] in ("pluie", "bruine", "averses")):
        morceaux.append(CIELS.get(r["Ciel"], r["Ciel"]))
    if cumul is None:
        morceaux.append("pluie : valeur indisponible")
    elif not pluvieuses:
        morceaux.append("pas de pluie%s (%s mm)" % (" mesurée" if fiab == "observe" else " prévue", _dec(cumul)))
    else:
        pic = max(pluvieuses, key=_pluie)
        morceaux.append("pluie %s mm en %d h : %s ; max %s mm/h à %s" % (
            _dec(cumul), len(pluvieuses), _texte_periodes(_periodes(heures, _pleut), aujourdhui, False),
            _dec(_pluie(pic)), _hh(pic["Heure"])))
    probas = [_n(h.get("Probabilité pluie (%)")) for h in heures if h["_origine"] == "ECMWF"]
    probas = [p for p in probas if p is not None]
    if probas:
        morceaux.append("probabilité de pluie max %d %%" % max(probas))
    if r.get("Rafale max (km/h)") is not None:
        direction = _point(r.get("Direction vent (°)"))
        morceaux.append("rafales max %d km/h vers %s%s" % (r["Rafale max (km/h)"], _hh(h_raf),
                                                          (", vent dominant de " + direction) if direction else ""))
    if averes:
        morceaux.append("ORAGE %s à %s" % ("observé" if fiab == "observe" else "prévu",
                                           ", ".join(_hh(h["Heure"]) for h, _ in averes[:6])))
    elif flag_orage is not None and flag_orage >= 1:
        morceaux.append("ORAGE relevé ce jour-là (relevé quotidien Météo-France)")
    elif potentiels:
        cape = max((o.get("cape") or 0) for _, o in potentiels)
        morceaux.append("pas de foudre prévue, mais instabilité (CAPE %d J/kg) de %s à %s" % (
            cape, _hh(potentiels[0][0]["Heure"]), _hh(potentiels[-1][0]["Heure"])))
    elif origine & {"observe", "AROME", "ECMWF"}:
        morceaux.append("pas d'orage %s" % ("observé" if fiab == "observe" else "prévu"))
    else:
        morceaux.append("orage : pas d'indicateur de foudre (ARPEGE)")

    donnees = {
        "jour": d.isoformat(), "source": _texte_sources(heures, aujourdhui, False), "fiabilite": fiab,
        "tmin": tn, "tmax": tx, "pluie_mm": cumul, "heures_pluie": len(pluvieuses),
        "rafale_max_kmh": r.get("Rafale max (km/h)"),
        "orage": bool(averes) or bool(flag_orage and flag_orage >= 1), "ciel": r.get("Ciel"),
        "heures": len(heures),
    }
    if probas:
        donnees["proba_pluie_max_pct"] = max(probas)
    if potentiels and not averes:
        donnees["orage_potentiel"] = True

    if sujet == "chaleur" or (tx is not None and tx >= 25):
        c = _texte_chaleur(heures, aujourdhui, False)
        if c:
            morceaux.append("chaleur : " + c[0])
            donnees.update(c[1])

    partiel = ""
    if len(heures) < 20:
        partiel = " (journée partielle : %d h, de %s à %s)" % (len(heures), _hh(heures[0]["Heure"]),
                                                             _hh(heures[-1]["Heure"]))
    if sans_mesure:
        partiel += " (%d h sur %d sans mesure, complétée(s) par l'ancienne prévision)" % (sans_mesure, len(heures))
        donnees["heures_sans_mesure"] = sans_mesure
    lib = _de(libelle_jour(d, aujourdhui))
    if fiab == "observe":
        tete = "Météo %s au circuit, OBSERVÉE%s" % (lib, partiel)
    elif fiab == "ancienne_prevision":
        tete = "Météo %s au circuit, NON MESURÉE (ancienne prévision)%s" % (lib, partiel)
    else:
        tete = "Météo %s au circuit%s" % (lib, partiel)
    texte = "%s : %s. Source : %s." % (tete, " ; ".join(morceaux), donnees["source"])
    if fiab in ("mixte",) and d == aujourdhui:
        texte += " Les heures déjà passées sont mesurées quand la station les a publiées."
    return texte, donnees


def _texte_chaleur(heures, aujourdhui, avec_jour):
    """(texte, donnees) chaleur : WBGT (mur), humidex, ressenti ECMWF si present."""
    blocs = [(h, _thermique(h)) for h in heures]
    blocs = [(h, b) for h, b in blocs if b and b.get("wbgt_c") is not None]
    ressentis = [(h, _n(h.get("Ressenti (°C)"))) for h in heures if _n(h.get("Ressenti (°C)")) is not None]
    if not blocs and not ressentis:
        return None
    morceaux, donnees = [], {}
    if blocs:
        h, b = max(blocs, key=lambda x: x[1]["wbgt_c"])
        q = _quand(h["_date"], h["Heure"], aujourdhui) if avec_jour else _hh(h["Heure"])
        niveau = NIVEAUX_WBGT.get(b.get("wbgt_niveau") or "normal", b.get("wbgt_niveau"))
        t = "WBGT max %s °C à %s (%s%s)" % (_dec(b["wbgt_c"]), q, niveau,
                                          (" : " + b["wbgt_consigne"]) if b.get("wbgt_consigne") else "")
        if b.get("humidite_pct") is not None:
            t += ", humidité %d %% à cette heure" % round(b["humidite_pct"])
        morceaux.append(t)
        donnees.update({"wbgt_max_c": b["wbgt_c"], "wbgt_niveau": b.get("wbgt_niveau") or "normal",
                        "wbgt_heure": q})
        hx = [(hh, bb["humidex"]) for hh, bb in blocs if bb.get("humidex") is not None]
        if hx:
            hh, v = max(hx, key=lambda x: x[1])
            morceaux.append("humidex max %d" % round(v))
            donnees["humidex_max"] = round(v)
        alerte = [hh for hh, bb in blocs if (bb.get("wbgt_niveau") or "normal") != "normal"]
        if alerte:
            q0 = _quand(alerte[0]["_date"], alerte[0]["Heure"], aujourdhui) if avec_jour else _hh(alerte[0]["Heure"])
            morceaux.append("WBGT au-dessus de 25 °C pendant %d h à partir de %s" % (len(alerte), q0))
            donnees["heures_wbgt_vigilance"] = len(alerte)
    if ressentis:
        h, v = max(ressentis, key=lambda x: x[1])
        morceaux.append("ressenti max %d °C (ECMWF)" % round(v))
        donnees["ressenti_max_c"] = round(v)
    return ", ".join(morceaux) + " (WBGT approché, méthode du mur météo)", donnees


# ---------------------------------------------------------------------------
# Vue sur un horizon (sujet pluie / orage / chaleur)
# ---------------------------------------------------------------------------

def _ligne_serie(h, aujourdhui):
    x = {"heure": _quand(h["_date"], h["Heure"], aujourdhui), "src": h["_origine"]}
    for cle, champ in (("t_c", "Température (°C)"), ("pluie_mm", "Pluviométrie (mm)"),
                       ("rafale_kmh", "Vent rafale (km/h)"), ("humidite_pct", "Humidité (%)")):
        v = _n(h.get(champ))
        if v is not None:
            x[cle] = round(v, 1)
    return x


def vue_horizon(db, maintenant, sujet, horizon_h):
    aujourdhui = maintenant.date()
    debut = maintenant.replace(minute=0, second=0, microsecond=0).replace(tzinfo=None)
    fin = debut + timedelta(hours=horizon_h)
    heures = [h for h in _heures(db, debut.date(), (fin - timedelta(hours=1)).date(), aujourdhui)
              if debut <= datetime.combine(h["_date"], datetime.min.time())
              + timedelta(hours=int(str(h["Heure"])[:2])) < fin]
    if not heures:
        return {"disponible": False, "sujet": sujet,
                "resume": "Prévision météo indisponible pour les %d prochaines heures : ne pas l'estimer." % horizon_h}
    q = lambda h: _quand(h["_date"], h["Heure"], aujourdhui)
    couvre = len(heures)
    entete = "%s au circuit, prochaines %d h (de %s à %s)" % (
        {"pluie": "Pluie", "orage": "Orage", "chaleur": "Chaleur"}[sujet], horizon_h, q(heures[0]), q(heures[-1]))
    if couvre < horizon_h - 1:
        entete += ", %d h seulement disponibles" % couvre
    sources = _texte_sources(heures, aujourdhui, True)
    donnees = {"sujet": sujet, "horizon_h": horizon_h, "debut": q(heures[0]), "fin": q(heures[-1]),
               "source": sources, "fiabilite": _fiabilite(heures)}
    lignes = []

    if sujet == "pluie":
        pluvieuses = [h for h in heures if _pleut(h)]
        cumul = round(sum(_pluie(h) or 0 for h in heures), 1)
        donnees.update({"pluie_mm": cumul, "heures_pluie": len(pluvieuses)})
        if not pluvieuses:
            lignes.append("pas de pluie prévue (cumul %s mm)" % _dec(cumul))
            donnees["debut_pluie"] = None
        else:
            periodes = _periodes(heures, _pleut)
            premiere = periodes[0]
            if premiere[0] is heures[0]:
                lignes.append("pluie dès l'heure en cours (%s), dernière heure pluvieuse de cet épisode : %s"
                              % (q(premiere[0]), q(premiere[-1])))
            else:
                lignes.append("début de la pluie prévu : %s" % q(premiere[0]))
            pic = max(pluvieuses, key=_pluie)
            lignes.append("cumul %s mm en %d h de pluie : %s ; max %s mm/h à %s" % (
                _dec(cumul), len(pluvieuses), _texte_periodes(periodes, aujourdhui, True), _dec(_pluie(pic)), q(pic)))
            donnees.update({"debut_pluie": q(premiere[0]), "pic_mm_h": _pluie(pic), "pic_heure": q(pic)})
        probas = [_n(h.get("Probabilité pluie (%)")) for h in heures if h["_origine"] == "ECMWF"]
        probas = [p for p in probas if p is not None]
        if probas:
            lignes.append("probabilité de pluie max %d %% sur la partie tendance" % max(probas))
        piaf = _piaf(db, maintenant)
        if piaf:
            lignes.append(piaf)
        donnees["serie"] = [_ligne_serie(h, aujourdhui) for h in pluvieuses][:SERIE_MAX]

    elif sujet == "orage":
        orages = [(h, _orage(h)) for h in heures]
        averes = [(h, o) for h, o in orages if o and o["niveau"] in ("orage", "avere", "possible")]
        potentiels = [(h, o) for h, o in orages if o and o["niveau"] == "potentiel"]
        donnees.update({"orage": bool(averes), "orage_potentiel": bool(potentiels)})
        if averes:
            h0 = averes[0][0]
            lignes.append("ORAGE prévu à partir de %s (%d h concernée(s) : %s)" % (
                q(h0), len(averes), ", ".join(q(h) for h, _ in averes[:8])))
            foudre = max((o.get("foudre") or 0) for _, o in averes)
            if foudre:
                lignes.append("foudre max %s impacts/km² (AROME)" % _dec(foudre, 2))
            donnees.update({"debut_orage": q(h0), "foudre_max": foudre or None})
        elif potentiels:
            cape = max((o.get("cape") or 0) for _, o in potentiels)
            lignes.append("pas de foudre prévue ; instabilité (CAPE jusqu'à %d J/kg) de %s à %s, sans déclenchement prévu"
                          % (cape, q(potentiels[0][0]), q(potentiels[-1][0])))
            donnees["cape_max"] = cape
        else:
            lignes.append("pas d'orage prévu")
        sans_indicateur = [h for h in heures if h["_origine"] == "ARPEGE"]
        if sans_indicateur:
            lignes.append("pas d'indicateur de foudre à partir de %s (ARPEGE)" % q(sans_indicateur[0]))
        donnees["serie"] = [dict(_ligne_serie(h, aujourdhui), orage=o["niveau"]) for h, o in averes + potentiels][:SERIE_MAX]

    else:  # chaleur
        temps = [(h, _n(h.get("Température (°C)"))) for h in heures if _n(h.get("Température (°C)")) is not None]
        if temps:
            hmax, tmax = max(temps, key=lambda x: x[1])
            hmin, tmin = min(temps, key=lambda x: x[1])
            lignes.append("température max %d °C à %s, min %d °C à %s" % (round(tmax), q(hmax), round(tmin), q(hmin)))
            donnees.update({"tmax": round(tmax, 1), "tmax_heure": q(hmax), "tmin": round(tmin, 1)})
            chauds = [h for h, t in temps if t >= 30]
            if chauds:
                lignes.append("%d h à 30 °C ou plus, à partir de %s" % (len(chauds), q(chauds[0])))
                donnees["heures_30c"] = len(chauds)
        c = _texte_chaleur(heures, aujourdhui, True)
        if c:
            lignes.append(c[0])
            donnees.update(c[1])
        pas = 3 if len(heures) > 24 else 1
        donnees["serie"] = [_ligne_serie(h, aujourdhui) for i, h in enumerate(heures) if i % pas == 0][:SERIE_MAX]

    resume = "%s : %s. Source : %s." % (entete, " ; ".join(lignes), sources)
    return {"disponible": True, "vue": "horizon", "resume": resume, "donnees": donnees}


def _piaf(db, maintenant):
    """Ligne du radar PIAF (mur meteo) sur la prochaine heure, ou None."""
    try:
        import meteo_etat
        p = meteo_etat.prochaine_pluie_piaf(db, maintenant.replace(tzinfo=None))
    except Exception:
        return None
    if not p:
        return None

    def _a(iso):
        try:
            x = datetime.fromisoformat(str(iso)[:19])
        except ValueError:
            return "?"
        return {0: "", 1: "demain "}.get((x.date() - maintenant.date()).days, x.strftime("%d/%m ")) \
            + x.strftime("%Hh%M")

    if p.get("en_cours"):
        fin = (" jusqu'à %s" % _a(p["fin_a"])) if p.get("fin_a") else ""
        libelle = (" (%s)" % p["intensite_libelle"]) if p.get("intensite_libelle") else ""
        return "radar (PIAF, mur météo, le plus précis sur 2 h) : il pleut maintenant sur le circuit%s%s" % (
            libelle, fin)
    if not p.get("horizon_min"):
        return None   # run PIAF sans echeance a venir : perime, on se tait
    if p.get("attendue") and p.get("a"):
        libelle = (" (%s)" % p["intensite_libelle"]) if p.get("intensite_libelle") else ""
        return "radar (PIAF, mur météo, le plus précis sur 2 h) : pluie attendue sur le circuit à %s%s" % (
            _a(p["a"]), libelle)
    return "radar (PIAF, mur météo) : pas de pluie dans les %d prochaines minutes" % p["horizon_min"]


# ---------------------------------------------------------------------------
# Point d'entree
# ---------------------------------------------------------------------------

def concerne(args):
    """Vrai si cet outil doit repondre (sinon : vent ou mur).

    seuil_rafale_kmh garde l'alerte de rafale d'alfred_vent (sur 42 h a partir de maintenant), meme
    avec un jour ; jour + sujet vent donne le jour (rafale max, heure, direction dominante)."""
    args = args or {}
    if args.get("seuil_rafale_kmh") not in (None, ""):
        return False
    sujet = str(args.get("sujet") or "").strip().lower()
    return str(args.get("jour") or "").strip() != "" or sujet in SUJETS


def t_meteo_jour(db, args, ctx, now=None):
    args = args or {}
    try:
        maintenant = _paris(now)
        aujourdhui = maintenant.date()
        sujet = str(args.get("sujet") or "").strip().lower()
        sujet = sujet if sujet in SUJETS else None
        note_lieu = ""
        if str(args.get("lieu") or "").strip():
            note_lieu = " (Une seule donnée pour tout le circuit : pas de détail par lieu.)"
        raw_jour = str(args.get("jour") or "").strip()

        if raw_jour:
            dates, alerte = jours_demandes(raw_jour, aujourdhui)
            if not dates:
                return {"disponible": False, "vue": "jour",
                        "resume": "Jour « %s » non compris : demander la date (hier, demain, samedi, "
                                  "dimanche dernier, 13/12...)." % raw_jour}
            textes, liste = [], []
            for d in dates:
                texte, donnees = vue_jour(db, d, aujourdhui, sujet)
                textes.append(texte)
                if donnees:
                    liste.append(donnees)
            resume = "\n".join(textes) + (" (%s)" % alerte if alerte else "") + note_lieu
            return {"disponible": bool(liste), "vue": "jour", "resume": resume,
                    "donnees": liste[0] if len(liste) == 1 else {"jours": liste}}

        if not sujet:
            return {"disponible": False, "resume": "Préciser un jour ou un sujet (pluie, orage, chaleur)."}
        brut = args.get("horizon_h")
        try:
            horizon = int(float(brut)) if brut not in (None, "") else HORIZON_DEFAUT_H
        except (TypeError, ValueError):
            horizon = HORIZON_DEFAUT_H
        borne = ""
        if horizon < 1 or horizon > HORIZON_MAX_H:
            horizon = max(1, min(horizon, HORIZON_MAX_H))
            borne = " (Horizon ramené à %d h : de 1 à %d h.)" % (horizon, HORIZON_MAX_H)
        r = vue_horizon(db, maintenant, sujet, horizon)
        r["resume"] += borne + note_lieu
        return r
    except Exception:
        logging.getLogger(__name__).exception("cockpit_meteo jour/sujet")
        return dict(INDISPONIBLE)
