"""Analyse de frequentation pour Alfred (`cockpit_frequentation_analyse`).

Module PUR : aucune lecture de base, aucun reseau. Il recoit des editions deja
chargees (forme de `scan_frequentation.load_editions`, `portes_etat.charger`,
`musee_jours` / `musee_site_jours`) et rend des lignes chiffrees + un `resume`
francais pret a recopier. La lecture vit dans `alfred_frequentation_analyse`.

Conventions (docs/claude/scans.md, presents.md, frequentation-live.md) :

- les editions s'alignent au DECALAGE AU JOUR DE COURSE (J-1, J0...) ;
- toutes les heures sont deja en heure de Paris (series de load_editions,
  tranches de portes_etat, `heure` des agregats musee) ;
- un jour sans mesure n'est pas une frequentation nulle ;
- l'ecart (absolu et %) est TOUJOURS calcule ici, contre l'edition de
  reference (`annee`), et SUPPRIME quand une reserve le rendrait faux
  (fausse journee, mesure tres partielle, compteur non remis a zero, entrees
  non comparables, pic de nuit contre pic de journee, presents a heure fixe
  sur des pas de mesure differents) ;
- aucune projection de fin de journee, aucun montant, aucune donnee
  nominative.
"""

import json
import re
import statistics
import unicodedata
from datetime import date, datetime, timedelta

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]

METRIQUES = ("pic", "presents", "entrees", "entrees_porte", "billets")
GRANULARITES = ("heure", "jour", "semaine", "edition")
AGREGATS = ("aucun", "max", "min", "moyenne", "mediane")
PERIMETRES = ("enceinte", "musee", "visites_libres")

# Fausse journee de fin (ou de debut) de collecte : un solde fige affiche des
# milliers de << presents >> sans passage (24H MOTOS 2026 J+2 : 26 076 pour 9
# entrees ; LMC 2023 J+2 ; GPE 2023 J+1 a 00h00).
SEUIL_FAUSSE_JOURNEE = 0.01
PIC_MIN_FAUSSE_JOURNEE = 1000
# Quelques presents la ou les autres colonnes en comptent des milliers.
SEUIL_PARTIEL = 0.05
# Solde laisse par un compteur non remis a zero : meme seuil que le RETEX.
SEUIL_MAJORATION = 0.02
# Pic de journee atteint avant 06:00 = report de la nuit (24H AUTOS 2026 J+1 a 00:02).
HEURE_FIN_NUIT = "06:00"
# Musee / visites libres : compteur plus de 10 fois au-dessus des passages
# enregistres (couverture complete) = saut de compteur, pas des visiteurs.
COMPTEUR_ABERRANT_FACTEUR = 10

TOP_MAX = 20
LIGNES_MAX = 40
TOP_PORTES_DEFAUT = 10
RESUME_MAX = 3500
RESULTAT_MAX = 4800

SOURCES = {"live_controle": "contrôle d'accès live",
           "scan_import": "import des scans",
           "collecte_temps_reel": "ancienne collecte horaire"}
PAS = {"releve": "relevé toutes les 3 min", "15min": "quart d'heure", "horaire": "série horaire"}
UNITES = {"pic": "personnes présentes", "presents": "personnes présentes",
          "entrees": "entrées", "entrees_porte": "entrées", "visiteurs": "visiteurs"}

# Cellules dont l'ecart serait faux
BLOQUANTS = {"fausse_journee", "mesure_partielle", "compteur_non_remis_a_zero",
             "compteur_aberrant", "heure_pas_different"}
# Valeurs ecartees d'un agregat (une heure decalee reste une valeur juste)
EXCLUS_AGREGAT = BLOQUANTS - {"heure_pas_different"}


# ---------------------------------------------------------------------------
# Mise en forme
# ---------------------------------------------------------------------------

def nombre(n):
    if n is None:
        return "?"
    return "{:,}".format(int(round(n))).replace(",", " ")


def signe(n):
    return ("+" if n >= 0 else "-") + nombre(abs(n))


def pct_txt(p):
    if p is None:
        return None
    return ("+" if p >= 0 else "") + ("%.1f" % p).replace(".", ",") + " %"


def ecart_pct(a, b):
    if a is None or not b:
        return None
    return round((a - b) * 100.0 / b, 1)


def jour_fr(d, annee=True):
    s = "%s %d %s" % (JOURS[d.weekday()], d.day, MOIS[d.month - 1])
    return s + (" %d" % d.year if annee else "")


def libelle_offset(o):
    if o is None:
        return "?"
    if o == 0:
        return "J0 (jour de course)"
    if o == -1:
        return "J-1 (veille)"
    if o == 1:
        return "J+1 (lendemain)"
    return "J%+d" % o


def court_offset(o):
    return "J0" if o == 0 else "J%+d" % o


def _date(s):
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _minutes(hhmm):
    try:
        h, m = str(hhmm).split(":")[:2]
        return int(h) * 60 + int(m)
    except (TypeError, ValueError):
        return None


def norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9+:/-]+", " ", s.lower()).strip()


# ---------------------------------------------------------------------------
# Parametres (mots de l'operateur -> valeurs)
# ---------------------------------------------------------------------------

def lire_metrique(raw, heure=None):
    s = norm(raw)
    if not s:
        return "presents" if heure else "pic"
    if re.search(r"\b(billet|billets|billetterie|vente|ventes|vendu|vendus|ticket)", s):
        return "billets"
    if "porte" in s:
        return "entrees_porte"
    if re.search(r"\b(entree|entrees|passage|passages|visiteur|visiteurs)\b", s):
        return "entrees"
    if re.search(r"\bpic\b|\bmax|record|plus haut", s):
        return "pic"
    if re.search(r"\bpresent|\bmonde\b|\bfoule\b|\baffluence\b", s):
        # Sans heure ni granularite horaire, l'outil le lit comme le pic du jour
        return "presents"
    return None


def lire_granularite(raw):
    s = norm(raw)
    if not s:
        return None
    if re.search(r"\bheure|horaire", s):
        return "heure"
    if re.search(r"\bsemaine|hebdo", s):
        return "semaine"
    if re.search(r"\bjour|quotid|journal", s):
        return "jour"
    if re.search(r"\bedition|total|annee|global|ensemble", s):
        return "edition"
    return None


def lire_perimetre(raw):
    s = norm(raw)
    if not s:
        return "enceinte"
    if "visite" in s or "libre" in s:
        return "visites_libres"
    if "musee" in s:
        return "musee"
    if re.search(r"\b(enceinte|site|circuit|general|generale)\b", s):
        return "enceinte"
    return None


def lire_agregat(raw):
    s = norm(raw)
    if not s or s in ("aucun", "non", "none"):
        return "aucun"
    if "median" in s:
        return "mediane"
    if "moy" in s:
        return "moyenne"
    if re.search(r"\bmin|plus bas|plus faible", s):
        return "min"
    if re.search(r"\bmax|plus haut|plus fort|record", s):
        return "max"
    return None


def lire_ordre(raw):
    s = norm(raw)
    if re.search(r"croissant|asc|moins|plus bas|plus faible|plus calme", s) and "decroissant" not in s:
        return "croissant"
    return "decroissant"


def lire_top(raw):
    if raw in (None, "", False):
        return None
    m = re.search(r"\d+", str(raw))
    if not m:
        return None
    return max(1, min(int(m.group(0)), TOP_MAX))


def lire_regroupement(raw):
    s = norm(raw)
    if "porte" in s:
        return "porte"
    if s:
        return "edition"
    return None


def lire_heure(raw, now=None):
    """'HH:MM' (heure de Paris), 'invalide' ou None. << maintenant >> = le
    quart d'heure en cours."""
    s = norm(raw)
    if not s:
        return None
    if re.search(r"maintenant|actuel|en ce moment|cette heure|meme heure", s):
        if now is None:
            return "invalide"
        return "%02d:%02d" % (now.hour, now.minute - now.minute % 15)
    m = re.search(r"\b(\d{1,2}) ?(?:h|:) ?(\d{2})?\b", s) or re.fullmatch(r"(\d{1,2})()", s)
    if not m:
        return "invalide"
    h, mn = int(m.group(1)), int(m.group(2) or 0)
    if h > 23 or mn > 59:
        return "invalide"
    return "%02d:%02d" % (h, mn)


def lire_date(raw, now_date):
    """Date d'un jour dit en mots (aujourd'hui, hier, 2026-10-03, 03/10,
    samedi = le dernier samedi), ou None."""
    s = norm(raw)
    if not s:
        return None
    if re.search(r"aujourd ?hui|ce jour", s):
        return now_date
    if s == "hier":
        return now_date - timedelta(days=1)
    if s == "avant hier" or s == "avant-hier":
        return now_date - timedelta(days=2)
    d = _date(s) if re.match(r"\d{4}-\d{2}-\d{2}", s) else None
    if d:
        return d
    m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", s)
    if m:
        y = int(m.group(3)) if m.group(3) else now_date.year
        y = y + 2000 if y < 100 else y
        try:
            return date(y, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2}) (" + "|".join(norm(x) for x in MOIS) + r")\b(?: (\d{4}))?", s)
    if m:
        mois = [norm(x) for x in MOIS].index(m.group(2)) + 1
        try:
            return date(int(m.group(3) or now_date.year), mois, int(m.group(1)))
        except ValueError:
            return None
    for i, nom in enumerate(JOURS):
        if re.search(r"\b" + nom + r"\b", s):
            delta = (now_date.weekday() - i) % 7
            return now_date - timedelta(days=delta)
    return None


def lire_offset(raw, jours, now_date=None):
    """Decalage au jour de course vise par `raw`, 'hors' (jour hors de
    l'edition) ou None (rien de dit). `jours` = [{date, offset}] de l'edition
    de reference."""
    s = norm(raw)
    if not s:
        return None
    if re.search(r"\b(jour de (la )?course|course|j ?0)\b", s):
        return 0
    if re.search(r"\bveille\b", s) and "avant" not in s:
        return -1
    if re.search(r"\bavant veille\b", s):
        return -2
    if re.search(r"\blendemain\b", s):
        return 1
    m = re.search(r"\bj ?([+-]) ?(\d{1,2})\b", str(raw or "").lower())
    if m:
        return int(m.group(2)) * (1 if m.group(1) == "+" else -1)
    d = None
    if re.search(r"aujourd ?hui|ce jour|\bhier\b|\d", s):
        d = lire_date(raw, now_date or date.today())
    if d:
        hit = next((j for j in jours if j["date"] == d.isoformat()), None)
        return hit["offset"] if hit else "hors"
    for i, nom in enumerate(JOURS):
        if re.search(r"\b" + nom + r"\b", s):
            hits = [j["offset"] for j in jours
                    if _date(j["date"]) and _date(j["date"]).weekday() == i]
            if hits:
                # Le plus proche de la course (un samedi = celui de la course)
                return min(hits, key=lambda o: (abs(o), o))
            return "hors"
    return "invalide"


# ---------------------------------------------------------------------------
# Editions de l'enceinte
# ---------------------------------------------------------------------------

def _pas(ed):
    if (ed.get("source") or "") == "live_controle":
        return "releve"
    return "15min" if ed.get("granularity") == "15min" else "horaire"


def edition_normalisee(ed, label=None, evenement=None, jours_publics=None):
    """Edition de scan_frequentation.load_editions -> forme de travail annotee."""
    serie = {}
    for p in ed.get("hourly") or []:
        o = p.get("offset")
        if o is None or p.get("present") is None:
            continue
        serie.setdefault(o, []).append(("%02d:%02d" % (p["hour"], p["minute"]), int(p["present"])))
    for o in serie:
        serie[o].sort()
    jours = []
    for d in ed.get("days") or []:
        jours.append({"date": d["date"], "offset": d.get("offset"),
                      "pic": d.get("peak_present"), "heure": d.get("peak_hour"),
                      "entrees": d.get("entrees"), "mesure": bool(d.get("measured")),
                      "motif": d.get("unmeasured_reason")})
    ci = ed.get("counter_initial") or {}
    out = {"annee": int(ed["year"]), "label": label or str(ed["year"]),
           "evenement": evenement, "source": ed.get("source") or "collecte_temps_reel",
           "pas": _pas(ed), "course": ed.get("race_date"), "portes": ed.get("doors"),
           "jours": jours, "serie": serie, "solde_initial": ci.get("current"),
           "remise_a_zero": bool(ci.get("reset_in_window")),
           "jours_publics": sorted(jours_publics) if jours_publics else None,
           "en_cours": False}
    return annoter(out)


def edition_compacte(c, label=None, evenement=None):
    """Edition au format alfred_frequentation._compacte / edition_en_base
    (direct pas encore archive : pics par jour seulement, pas de courbe)."""
    out = {"annee": int(c["annee"]), "label": label or str(c["annee"]), "evenement": evenement,
           "source": c.get("source") or "live_controle", "pas": "releve",
           "course": c.get("course"), "portes": c.get("portes"),
           "jours": [dict(j) for j in c.get("jours") or []], "serie": {},
           "solde_initial": c.get("solde_initial"),
           "remise_a_zero": bool(c.get("remise_a_zero")), "jours_publics": None,
           "en_cours": bool(c.get("en_cours"))}
    return annoter(out)


def annoter(ed):
    pubs = set(ed.get("jours_publics") or [])
    for j in ed["jours"]:
        pic = j.get("pic")
        j["fausse"] = bool(j["mesure"] and pic and pic >= PIC_MIN_FAUSSE_JOURNEE
                           and j.get("entrees") is not None
                           and j["entrees"] < SEUIL_FAUSSE_JOURNEE * pic)
        j["apres_minuit"] = bool(j["mesure"] and not j["fausse"] and j.get("heure")
                                 and j["heure"] < HEURE_FIN_NUIT and pic)
        j["non_public"] = bool(pubs) and j["date"] not in pubs
    p = pic_edition(ed)
    s0 = ed.get("solde_initial")
    ed["majoration"] = s0 if (ed["source"] == "live_controle" and s0 and p
                              and not ed.get("remise_a_zero")
                              and s0 > SEUIL_MAJORATION * p["pic"]) else None
    return ed


def pic_edition(ed):
    js = [j for j in ed["jours"] if j["mesure"] and not j.get("fausse") and j.get("pic") is not None]
    return max(js, key=lambda j: j["pic"]) if js else None


def _jour(ed, offset):
    return next((j for j in ed["jours"] if j["offset"] == offset), None)


def cellule(ed, metrique, offset=None, heure=None, bloc=None):
    """Valeur d'une edition. -> {v, heure, date, offset, motif, flags}.

    offset None : edition entiere. heure 'HH:MM' : presents a cette heure.
    bloc (0-23) : heure de la granularite horaire."""
    flags = set()
    if ed.get("majoration") and metrique in ("pic", "presents"):
        flags.add("compteur_non_remis_a_zero")
    if offset is None:
        if metrique == "pic":
            p = pic_edition(ed)
            if not p:
                return {"v": None, "motif": "aucune_mesure", "flags": flags}
            if p["apres_minuit"]:
                flags.add("pic_apres_minuit")
            if p["non_public"]:
                flags.add("jour_non_public")
            return {"v": p["pic"], "heure": p["heure"], "date": p["date"],
                    "offset": p["offset"], "flags": flags}
        if metrique == "entrees":
            js = [j for j in ed["jours"] if j["mesure"] and not j["fausse"]
                  and j.get("entrees") is not None]
            if not js:
                return {"v": None, "motif": "aucune_mesure", "flags": flags}
            return {"v": sum(j["entrees"] for j in js), "jours": len(js), "flags": flags}
        return {"v": None, "motif": "jour_requis", "flags": flags}
    j = _jour(ed, offset)
    if j is None:
        return {"v": None, "motif": "hors_edition", "offset": offset, "flags": flags}
    base = {"date": j["date"], "offset": offset}
    if j["non_public"]:
        flags.add("jour_non_public")
    if not j["mesure"]:
        return dict(base, v=None, motif=j.get("motif") or "aucune_mesure", flags=flags)
    if j["fausse"]:
        flags.add("fausse_journee")
        return dict(base, v=None, motif="fausse_journee", brut=j["pic"],
                    entrees=j["entrees"], heure=j.get("heure"), flags=flags)
    if metrique == "pic" and bloc is None:
        if j["apres_minuit"]:
            flags.add("pic_apres_minuit")
        return dict(base, v=j["pic"], heure=j.get("heure"), flags=flags)
    if metrique == "entrees":
        if bloc is not None:
            return dict(base, v=None, motif="entrees_horaires_indisponibles", flags=flags)
        return dict(base, v=j.get("entrees"), flags=flags)
    pts = ed["serie"].get(offset) or []
    if not pts:
        return dict(base, v=None, motif="sans_courbe", flags=flags)
    if metrique == "pic":
        hh = "%02d" % bloc
        vals = [(p, t) for t, p in pts if t[:2] == hh]
        if not vals:
            return dict(base, v=None, motif="aucune_mesure", flags=flags)
        p, t = max(vals, key=lambda x: (x[0], -_minutes(x[1])))
        return dict(base, v=p, heure=t, flags=flags)
    # presents a une heure donnee : dernier point de la courbe <= heure
    cible = heure or ("%02d:00" % bloc)
    tol = 60 if ed["pas"] == "horaire" else 15
    avant = [(t, p) for t, p in pts if t <= cible]
    if not avant:
        return dict(base, v=None, motif="aucune_mesure", flags=flags)
    t, p = avant[-1]
    if _minutes(cible) - _minutes(t) > tol:
        return dict(base, v=None, motif="aucune_mesure", flags=flags)
    return dict(base, v=p, heure=t, flags=flags)


def offsets_mesures(eds):
    return sorted({j["offset"] for e in eds for j in e["jours"]
                   if j["mesure"] and j["offset"] is not None})


def _jour_semaine(eds, offset, cells=None):
    for c in (cells or {}).values():
        d = _date((c or {}).get("date"))
        if d:
            return JOURS[d.weekday()]
    for e in eds:
        j = _jour(e, offset)
        if j and _date(j["date"]):
            return JOURS[_date(j["date"]).weekday()]
    for e in eds:
        d = _date(e.get("course"))
        if d and offset is not None:
            return JOURS[(d + timedelta(days=offset)).weekday()]
    return None


def table_enceinte(eds, metrique, granularite, offsets=None, heure=None):
    """Lignes [{cle, cells}] pour une ou plusieurs editions (colonnes)."""
    lignes = []
    if granularite == "edition":
        lignes.append({"cle": {}, "cells": {e["label"]: cellule(e, metrique) for e in eds}})
        return lignes
    if granularite == "heure":
        o = offsets[0] if offsets else 0
        heures = sorted({int(t[:2]) for e in eds for t, _p in e["serie"].get(o) or []})
        for h in heures:
            cells = {e["label"]: cellule(e, metrique, o, bloc=h) for e in eds}
            lignes.append({"cle": {"offset": o, "jour_semaine": _jour_semaine(eds, o, cells),
                                   "date": _date_ref(eds, cells), "heure": "%02dh" % h},
                           "cells": cells})
        return lignes
    offs = offsets if offsets is not None else offsets_mesures(eds)
    for o in offs:
        cells = {e["label"]: cellule(e, metrique, o, heure=heure) for e in eds}
        cle = {"offset": o, "jour_semaine": _jour_semaine(eds, o, cells),
               "date": _date_ref(eds, cells)}
        if heure:
            cle["heure"] = heure
        lignes.append({"cle": cle, "cells": cells})
    return lignes


def _date_ref(eds, cells):
    c = cells.get(eds[0]["label"]) if eds else None
    return (c or {}).get("date")


# ---------------------------------------------------------------------------
# Portes (entrees par porte)
# ---------------------------------------------------------------------------

def portes_depuis_charger(raw, course):
    """portes_etat.charger -> {cle_porte: {nom, jours: {offset: {v, date, h: {heure: v}}}}}.
    Entrees = passages VALIDES de personnes (vehicules et refus exclus), comme
    le bilan de /doors. Tranches etiquetees a leur DEBUT, heure de Paris."""
    import_norm = _norm_porte
    out = {}
    race = _date(course)
    for nom, p in (raw.get("portes") or {}).items():
        if p.get("kind") != "porte":
            continue
        slot = out.setdefault(import_norm(nom), {"nom": nom, "jours": {}})
        for t, v in (p.get("buckets") or {}).items():
            if not v[0]:
                continue
            o = (t.date() - race).days if race else None
            j = slot["jours"].setdefault(o, {"v": 0, "date": t.date().isoformat(), "h": {}})
            j["v"] += v[0]
            j["h"][t.hour] = j["h"].get(t.hour, 0) + v[0]
    return out


def portes_depuis_complet(units, course):
    """historique_controle{complet} (import, 15 min etiquetes a leur FIN) ->
    meme forme que portes_depuis_charger."""
    out = {}
    race = _date(course)
    for u in units or []:
        if u.get("kind") != "porte" or u.get("ignored"):
            continue
        nom = u.get("porte") or u.get("name")
        if not nom:
            continue
        slot = out.setdefault(_norm_porte(nom), {"nom": nom, "jours": {}})
        for r in u.get("data_15min") or []:
            e = int(r.get("entree") or 0)
            if not e:
                continue
            try:
                t = datetime.fromisoformat(str(r.get("date"))[:19]) - timedelta(minutes=15)
            except ValueError:
                continue
            o = (t.date() - race).days if race else None
            j = slot["jours"].setdefault(o, {"v": 0, "date": t.date().isoformat(), "h": {}})
            j["v"] += e
            j["h"][t.hour] = j["h"].get(t.hour, 0) + e
    return out


def _norm_porte(name):
    s = unicodedata.normalize("NFKD", str(name or "")).encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Z0-9]+", " ", s.upper()).strip()
    return " ".join({"PORTAIL": "PORTE", "PIETONS": "PIETON", "VEHICULES": "VEHICULE"}.get(w, w)
                    for w in s.split())


def table_portes(cols, granularite, offsets=None, regroupement="porte"):
    """cols = [{label, portes: {...}}]. Lignes par porte (et jour / heure)."""
    lignes = []
    noms = {}
    for c in cols:
        for k, p in c["portes"].items():
            noms.setdefault(k, p["nom"])

    def valeur(c, k, o=None, h=None):
        p = c["portes"].get(k)
        if not p:
            return None
        if o is None:
            vs = [j["v"] for j in p["jours"].values()]
            return {"v": sum(vs) if vs else None, "flags": set()}
        j = p["jours"].get(o)
        if not j:
            return {"v": None, "motif": "aucun_passage", "flags": set()}
        if h is None:
            return {"v": j["v"], "date": j["date"], "flags": set()}
        return {"v": j["h"].get(h, 0), "date": j["date"], "flags": set()}

    def somme(cells_list):
        vs = [c["v"] for c in cells_list if c and c.get("v") is not None]
        dates = [c.get("date") for c in cells_list if c and c.get("date")]
        return {"v": sum(vs) if vs else None, "date": dates[0] if dates else None, "flags": set()}

    offs_all = sorted({o for c in cols for p in c["portes"].values() for o in p["jours"]
                       if o is not None})
    offs = offsets if offsets is not None else offs_all
    if granularite == "heure":
        offs = offs[:1] if offs else [0]
    cles_portes = sorted(noms) if regroupement == "porte" else [None]
    for k in cles_portes:
        if granularite == "edition":
            cells = {}
            for c in cols:
                cells[c["label"]] = valeur(c, k) if k else somme(
                    [valeur(c, kk) for kk in c["portes"]])
            lignes.append({"cle": {"porte": noms[k]} if k else {}, "cells": cells})
            continue
        for o in offs:
            hs = [None] if granularite != "heure" else sorted(
                {h for c in cols for p in c["portes"].values() for h in (p["jours"].get(o) or {}).get("h", {})})
            for h in hs:
                cells = {}
                for c in cols:
                    cells[c["label"]] = valeur(c, k, o, h) if k else somme(
                        [valeur(c, kk, o, h) for kk in c["portes"]])
                cle = {"offset": o, "date": next((x.get("date") for x in cells.values()
                                                  if x and x.get("date")), None)}
                d = _date(cle["date"])
                cle["jour_semaine"] = JOURS[d.weekday()] if d else None
                if h is not None:
                    cle["heure"] = "%02dh" % h
                if k:
                    cle["porte"] = noms[k]
                if any(x and x.get("v") for x in cells.values()):
                    lignes.append({"cle": cle, "cells": cells})
    return lignes


# ---------------------------------------------------------------------------
# Musee et visites libres
# ---------------------------------------------------------------------------

def jour_musee(doc, perimetre, metrique, today=None, releve_paris=None):
    """Agregat musee_jours / musee_site_jours d'une date -> cellule."""
    if not doc:
        return {"v": None, "motif": "pas_de_donnee", "flags": set()}
    flags = set()
    src = doc.get("source")
    if src in ("compteur_partiel", "transactions_partiel") or doc.get("partiel_depuis"):
        if doc.get("partiel_depuis") and doc.get("partiel_depuis") != "00:00:00":
            flags.add("journee_partielle")
    if today and doc.get("date") == today.isoformat():
        flags.add("journee_en_cours")
    cell = {"date": doc.get("date"), "flags": flags, "partiel_depuis": doc.get("partiel_depuis"),
            "releve": releve_paris}
    # Saut de compteur sans passages (visites libres 19/11/2026 : 34 246 au
    # compteur pour 3 transactions) : ecarte, jamais additionne.
    suffixe = "visiteurs" if perimetre == "musee" else "entrees"
    cpt, tx = doc.get(suffixe + "_compteur"), doc.get(suffixe + "_tx")
    if doc.get("tx_complet") and cpt is not None and tx is not None \
            and cpt > COMPTEUR_ABERRANT_FACTEUR * max(tx, 10):
        flags.add("compteur_aberrant")
        return dict(cell, v=None, motif="compteur_aberrant", brut=cpt, tx=tx)
    if perimetre == "musee":
        if metrique == "pic":
            p = doc.get("pic_heure") or {}
            if p.get("n") is None:
                return dict(cell, v=None, motif="pas_de_donnee")
            return dict(cell, v=p["n"], heure="%sh" % p.get("heure"))
        return dict(cell, v=doc.get("visiteurs"),
                    motif=None if doc.get("visiteurs") is not None else "pas_de_donnee")
    if metrique == "pic":
        p = doc.get("presents_max") or {}
        if p.get("n") is None:
            return dict(cell, v=None, motif="pas_de_donnee")
        return dict(cell, v=p["n"], heure=p.get("heure"))
    return dict(cell, v=doc.get("entrees"),
                motif=None if doc.get("entrees") is not None else "pas_de_donnee")


def heures_musee(doc, perimetre):
    """{heure int: entrees} de l'agregat d'une date."""
    out = {}
    for h, v in ((doc or {}).get("par_heure") or {}).items():
        try:
            hh = int(str(h)[:2])
        except ValueError:
            continue
        out[hh] = int((v.get("entrees") if isinstance(v, dict) else v) or 0)
    return out


def lundi(d):
    return d - timedelta(days=d.weekday())


def decaler_annee(d, delta):
    try:
        return d.replace(year=d.year + delta)
    except ValueError:      # 29 fevrier
        return d.replace(year=d.year + delta, day=28)


def table_musee(cols, perimetre, metrique, granularite, dates, docs, today=None):
    """cols = [{label, annee, delta (annees)}] ; dates = jours de l'edition de
    reference ; docs = {date iso: doc}. Lignes par jour / semaine / heure."""
    lignes = []

    def cell_jour(c, d):
        dd = decaler_annee(d, c["delta"])
        return jour_musee(docs.get(dd.isoformat()), perimetre, metrique, today)

    if granularite == "heure":
        d = dates[-1]
        hs = sorted({h for c in cols
                     for h in heures_musee(docs.get(decaler_annee(d, c["delta"]).isoformat()), perimetre)})
        for h in hs:
            cells = {}
            for c in cols:
                doc = docs.get(decaler_annee(d, c["delta"]).isoformat())
                hm = heures_musee(doc, perimetre)
                cells[c["label"]] = ({"v": hm.get(h, 0), "date": doc.get("date"), "flags": set()}
                                     if doc else {"v": None, "motif": "pas_de_donnee", "flags": set()})
            lignes.append({"cle": {"date": d.isoformat(), "jour_semaine": JOURS[d.weekday()],
                                   "heure": "%02dh" % h}, "cells": cells})
        return lignes
    if granularite == "jour":
        for d in dates:
            cells = {c["label"]: cell_jour(c, d) for c in cols}
            lignes.append({"cle": {"date": d.isoformat(), "jour_semaine": JOURS[d.weekday()]},
                           "cells": cells})
        return lignes
    groupes = {}
    for d in dates:
        k = lundi(d) if granularite == "semaine" else dates[0]
        groupes.setdefault(k, []).append(d)
    for k in sorted(groupes):
        cells = {}
        for c in cols:
            cs = [cell_jour(c, d) for d in groupes[k]]
            vals = [x for x in cs if x.get("v") is not None]
            flags = set()
            for x in cs:
                flags |= x["flags"]
            if not vals:
                cells[c["label"]] = {"v": None, "motif": "pas_de_donnee", "flags": flags}
                continue
            if metrique == "pic":
                best = max(vals, key=lambda x: x["v"])
                cells[c["label"]] = {"v": best["v"], "heure": best.get("heure"),
                                     "date": best.get("date"), "flags": flags,
                                     "jours": len(vals)}
            else:
                cells[c["label"]] = {"v": sum(x["v"] for x in vals), "flags": flags,
                                     "jours": len(vals), "jours_periode": len(groupes[k])}
            if len(vals) < len(groupes[k]):
                flags.add("periode_incomplete")
            ecartes = [x for x in cs if "compteur_aberrant" in x["flags"]]
            if ecartes:
                cells[c["label"]]["ecartes"] = ecartes
        cle = {"date": k.isoformat(), "jour_semaine": JOURS[k.weekday()]}
        if granularite == "semaine":
            g = groupes[k]
            cle["semaine"] = ("%s au %s" % (jour_fr(g[0], False), jour_fr(g[-1], False))
                              if len(g) > 1 else "%s (seul jour de la période)" % jour_fr(g[0], False))
        else:
            cle["periode"] = "%s au %s" % (jour_fr(groupes[k][0], False), jour_fr(groupes[k][-1], True))
        lignes.append({"cle": cle, "cells": cells})
    return lignes


# ---------------------------------------------------------------------------
# Finalisation commune : ecarts, rangs, agregat, reserves, resume
# ---------------------------------------------------------------------------

def _agreger(vals, mode):
    if not vals:
        return None
    if mode == "max":
        return max(vals)
    if mode == "min":
        return min(vals)
    if mode == "moyenne":
        return int(round(sum(vals) / float(len(vals))))
    if mode == "mediane":
        return int(round(statistics.median(vals)))
    return None


AGREGAT_MOT = {"max": "Maximum", "min": "Minimum", "moyenne": "Moyenne", "mediane": "Médiane"}


def finaliser(cols, lignes, comparable=True, top=None, ordre=None, agregat="aucun",
              tri_par_rang=False):
    """Ecarts contre la premiere colonne, cellules tres partielles, rangs,
    tri, top et agregat. Modifie et rend (lignes, agregat)."""
    ref = cols[0]["label"]
    autres = [c["label"] for c in cols[1:]]
    for l in lignes:
        vals = {k: c["v"] for k, c in l["cells"].items() if c and c.get("v") is not None}
        for k, v in vals.items():
            ailleurs = [x for kk, x in vals.items() if kk != k]
            if ailleurs and max(ailleurs) >= 100 and v < SEUIL_PARTIEL * max(ailleurs):
                l["cells"][k]["flags"].add("mesure_partielle")
    for l in lignes:
        r = l["cells"].get(ref)
        ea, ep = {}, {}
        for k in autres:
            o = l["cells"].get(k)
            if not comparable or not r or not o or r.get("v") is None or o.get("v") is None:
                continue
            if (r["flags"] | o["flags"]) & BLOQUANTS:
                continue
            # Pic de nuit contre pic de journee, jour non public contre jour public
            if ("pic_apres_minuit" in r["flags"]) != ("pic_apres_minuit" in o["flags"]):
                continue
            if ("jour_non_public" in r["flags"]) != ("jour_non_public" in o["flags"]):
                continue
            ea[k] = r["v"] - o["v"]
            ep[k] = ecart_pct(r["v"], o["v"])
        l["ecart_abs"] = ea or None
        l["ecart_pct"] = ep or None
    # Rangs sur la colonne de reference
    desc = (ordre or "decroissant") != "croissant"
    classees = sorted([l for l in lignes if (l["cells"].get(ref) or {}).get("v") is not None],
                      key=lambda l: l["cells"][ref]["v"], reverse=desc)
    for i, l in enumerate(classees):
        l["rang"] = i + 1
    for l in lignes:
        l.setdefault("rang", None)
    if tri_par_rang or top or ordre:
        lignes = classees + [l for l in lignes if l["rang"] is None and not top]
        if top:
            lignes = lignes[:top]
    # Agregat
    ag = None
    if agregat and agregat != "aucun":
        if len(cols) == 1:
            vals = [(l["cells"][ref]["v"], l) for l in lignes
                    if (l["cells"].get(ref) or {}).get("v") is not None
                    and not (l["cells"][ref]["flags"] & EXCLUS_AGREGAT)]
            v = _agreger([x for x, _l in vals], agregat)
            ag = {"valeur": v, "n": len(vals), "sur": "lignes", "mode": agregat}
        elif len(lignes) == 1:
            cs = [(k, c["v"]) for k, c in lignes[0]["cells"].items()
                  if c and c.get("v") is not None and not (c["flags"] & EXCLUS_AGREGAT)]
            v = _agreger([x for _k, x in cs], agregat)
            ag = {"valeur": v, "n": len(cs), "sur": "colonnes", "mode": agregat,
                  "colonnes": [k for k, _x in cs]}
        else:
            for l in lignes:
                cs = [c["v"] for c in l["cells"].values()
                      if c and c.get("v") is not None and not (c["flags"] & EXCLUS_AGREGAT)]
                l["agregat"] = _agreger(cs, agregat)
            ag = {"valeur": None, "n": len(cols), "sur": "chaque_ligne", "mode": agregat}
    return lignes, ag


def reserves(cols, lignes, metrique, granularite, comparable=True, motif_non_comparable=None,
             toutes=None):
    """[(code, texte)] dans l'ordre d'importance. Chaque code n'apparait qu'une fois.
    `toutes` : lignes avant le top -- une valeur ECARTEE (fausse journee,
    compteur aberrant) se dit meme si elle n'est pas affichee, sinon le
    classement semblerait l'oublier."""
    out = []
    multi = len(cols) > 1
    flags_par_col = {c["label"]: set() for c in cols}
    for l in lignes:
        for k, c in l["cells"].items():
            if c:
                flags_par_col.setdefault(k, set()).update(c["flags"])

    def cellules(flag, source=None):
        res = []
        for l in source or lignes:
            for c in cols:
                cell = l["cells"].get(c["label"])
                if cell and flag in cell["flags"]:
                    res.append((l, c, cell))
        return res

    # Compteur non remis a zero
    for c in cols:
        if c.get("majoration") and metrique in ("pic", "presents"):
            out.append(("compteur_non_remis_a_zero",
                        "%s : compteur non remis à zéro avant l'édition (solde de départ %s) : "
                        "ses présents sont majorés d'environ autant%s."
                        % (c["label"], nombre(c["majoration"]),
                           ", aucun écart calculé" if multi else "")))
    if not any(c.get("majoration") for c in cols):
        maj = cellules("compteur_non_remis_a_zero")
        if maj:
            out.append(("compteur_non_remis_a_zero",
                        "Compteur non remis à zéro avant l'édition (présents majorés du solde de "
                        "départ, aucun écart calculé) : %s." % ", ".join(sorted(
                            {"%s %s" % (_tete_courte(l["cle"]), c["label"]) for l, c, _x in maj}))))
    fj = cellules("fausse_journee", toutes)
    if fj:
        out.append(("fausse_journee",
                    "Fausse journée écartée (solde figé en fin de collecte, pas une fréquentation) : "
                    + " ; ".join("%s %s : %s présents pour %s entrées" % (
                        court_offset(cell.get("offset")), c["label"], nombre(cell.get("brut")),
                        nombre(cell.get("entrees"))) for _l, c, cell in fj[:4]) + "."))
    ca = []
    for l, c, cell in cellules("compteur_aberrant", toutes):
        ca += [(l, c, x) for x in cell.get("ecartes") or [cell]]
    if ca:
        out.append(("compteur_aberrant",
                    "Compteur aberrant écarté (saut de compteur sans passages) : "
                    + " ; ".join("%s : %s au compteur pour %s passages enregistrés" % (
                        jour_fr(_date(cell.get("date")), False) if _date(cell.get("date"))
                        else c["label"], nombre(cell.get("brut")), nombre(cell.get("tx")))
                        for _l, c, cell in ca[:4]) + "."))
    am = cellules("pic_apres_minuit")
    if am:
        out.append(("pic_apres_minuit",
                    "Pic après minuit = report de la nuit, pas l'affluence de la journée : "
                    + ", ".join("%s %s à %s" % (court_offset(cell.get("offset")), c["label"],
                                                cell.get("heure")) for _l, c, cell in am[:4])
                    + (" ; pas d'écart face à un pic de journée." if multi else ".")))
    mp = cellules("mesure_partielle")
    if mp:
        out.append(("mesure_partielle",
                    "Mesure très partielle (début ou fin de collecte), sans écart : "
                    + ", ".join("%s %s" % (_tete_courte(l["cle"]), c["label"]) for l, c, _x in mp[:4])
                    + "."))
    np_ = cellules("jour_non_public")
    if np_:
        par = {}
        for _l, c, cell in np_:
            par.setdefault(c["label"], []).append(court_offset(cell.get("offset")))
        out.append(("jour_non_public",
                    "Jours non publics (montage, essais), à ne pas comparer à un jour public : "
                    + " ; ".join("%s %s" % (k, ", ".join(v)) for k, v in par.items()) + "."))
    if not comparable and multi and motif_non_comparable:
        out.append(motif_non_comparable)
    pas = {c["label"]: c.get("pas") for c in cols if c.get("pas")}
    if multi and len(set(pas.values())) > 1 and metrique in ("pic", "presents"):
        fins = [k for k, p in pas.items() if p != "horaire"]
        hor = [k for k, p in pas.items() if p == "horaire"]
        if hor and fins:
            out.append(("pas_mesure_different",
                        "Pas de mesure différent : %s mesuré finement (relevé ou quart d'heure), %s en "
                        "série horaire : heures à ±1 h près, et un pic horaire sort 1 à 3 %% plus bas "
                        "(avantage %s)." % (", ".join(fins), ", ".join(hor), ", ".join(fins))))
    src = {c["label"]: c.get("source") for c in cols if c.get("source")}
    if multi and len(set(src.values())) > 1:
        out.append(("sources_differentes",
                    "Sources différentes (%s) : un écart peut venir de la mesure, pas de la foule."
                    % ", ".join("%s %s" % (k, SOURCES.get(s, s)) for k, s in src.items())))
    sans = any(c and c.get("v") is None and c.get("motif") in (
        "aucune_mesure", "compteur_fige", "compteur_non_remis_a_zero", "pas_de_donnee")
        for l in lignes for c in l["cells"].values())
    if sans:
        out.append(("jour_sans_mesure", "Pas de mesure ou pas de donnée n'est pas une fréquentation nulle."))
    if any("journee_en_cours" in f for f in flags_par_col.values()):
        out.append(("journee_en_cours", "Journée en cours : chiffre arrêté au dernier relevé, "
                                        "aucune projection de fin de journée."))
    if any("journee_partielle" in f for f in flags_par_col.values()):
        out.append(("journee_partielle", "Journée comptée partiellement (collecte commencée en "
                                         "cours de journée) : chiffre minimal."))
    if any("periode_incomplete" in f for f in flags_par_col.values()):
        out.append(("periode_incomplete", "Période incomplète : jours sans donnée non comptés."))
    return out


def _tete_courte(cle):
    if cle.get("evenement"):
        return cle["evenement"]
    if cle.get("heure") and cle.get("offset") is not None:
        return "%s %s" % (court_offset(cle["offset"]), cle["heure"])
    if cle.get("offset") is not None:
        return court_offset(cle["offset"])
    if cle.get("date"):
        return cle["date"]
    return "édition"


def tete_ligne(cle, musee=False, sans_jour=False):
    """Libelle d'une ligne. sans_jour : le jour est deja dans l'entete."""
    if sans_jour:
        cle = {k: v for k, v in cle.items() if k not in ("offset", "date")}
    parts = []
    if cle.get("evenement"):
        parts.append(cle["evenement"])
    if cle.get("porte"):
        parts.append(cle["porte"])
    if musee:
        if cle.get("semaine"):
            parts.append("semaine du " + cle["semaine"])
        elif cle.get("periode"):
            parts.append("du " + cle["periode"])
        elif cle.get("date") and not cle.get("heure"):
            parts.append(jour_fr(_date(cle["date"]), False))
    elif cle.get("offset") is not None:
        js = cle.get("jour_semaine")
        parts.append("%s, %s" % (js, libelle_offset(cle["offset"])) if js
                     else libelle_offset(cle["offset"]))
    if cle.get("heure"):
        parts.append(cle["heure"])
    if parts:
        return " ".join(parts)
    return "valeur" if sans_jour else "édition entière"


def texte_cellule(label, cell, avec_label=True, avec_date=False):
    tete = (label + " ") if avec_label else ""
    if not cell:
        return tete + "hors édition"
    if cell.get("v") is None:
        motif = cell.get("motif")
        if motif == "fausse_journee":
            return tete + "écarté (fausse journée)"
        if motif == "compteur_aberrant":
            return tete + "écarté (compteur aberrant)"
        if motif == "hors_edition":
            return tete + "pas ce jour-là"
        if motif == "jour_requis":
            return tete + "jour à préciser"
        return tete + "pas de mesure"
    s = tete + nombre(cell["v"])
    if avec_date and cell.get("date"):
        d = _date(cell["date"])
        s += " le %s" % jour_fr(d, False) if d else ""
        if cell.get("offset") is not None:
            s += " (%s)" % court_offset(cell["offset"])
    if cell.get("heure"):
        s += " à %s" % cell["heure"]
    marques = []
    if "pic_apres_minuit" in cell["flags"]:
        marques.append("nuit")
    if "mesure_partielle" in cell["flags"]:
        marques.append("mesure très partielle")
    if "jour_non_public" in cell["flags"]:
        marques.append("jour non public")
    if "compteur_non_remis_a_zero" in cell["flags"]:
        marques.append("majoré")
    if "journee_en_cours" in cell["flags"]:
        marques.append("en cours" + (" à %s" % cell["releve"] if cell.get("releve") else ""))
    if "journee_partielle" in cell["flags"]:
        marques.append("partiel")
    if cell.get("jours_periode") and cell.get("jours") is not None \
            and cell["jours"] < cell["jours_periode"]:
        marques.append("%d j sur %d" % (cell["jours"], cell["jours_periode"]))
    if marques:
        s += " (%s)" % ", ".join(marques)
    return s


def texte_ecarts(l, ref):
    if not l.get("ecart_abs"):
        return ""
    parts = []
    for k, a in l["ecart_abs"].items():
        p = pct_txt((l.get("ecart_pct") or {}).get(k))
        parts.append("%s%s vs %s" % (signe(a), (" (%s)" % p) if p else "", k))
    return " ; écart %s : %s" % (ref, ", ".join(parts))


def texte_ligne(l, cols, musee=False, avec_date=False, sans_jour=False):
    ref = cols[0]["label"]
    multi = len(cols) > 1
    parts = [texte_cellule(c["label"], l["cells"].get(c["label"]), multi, avec_date) for c in cols]
    s = "- %s%s : %s" % (("%d. " % l["rang"]) if l.get("_numero") and l.get("rang") else "",
                         tete_ligne(l["cle"], musee, sans_jour), " | ".join(parts))
    s += texte_ecarts(l, ref)
    if l.get("agregat") is not None:
        s += " ; %s" % nombre(l["agregat"])
    return s


def texte_agregat(ag, cols, unite):
    if not ag or ag.get("valeur") is None and ag.get("sur") != "chaque_ligne":
        return None
    mot = AGREGAT_MOT.get(ag["mode"], ag["mode"])
    if ag["sur"] == "chaque_ligne":
        return "%s des éditions donnée en fin de chaque ligne." % mot
    if ag["sur"] == "colonnes":
        return "%s sur %d édition(s) (%s) : %s %s." % (
            mot, ag["n"], ", ".join(ag.get("colonnes") or []), nombre(ag["valeur"]), unite)
    return "%s sur %d ligne(s) : %s %s." % (mot, ag["n"], nombre(ag["valeur"]), unite)


def lignes_sortie(lignes, cols):
    out = []
    for l in lignes:
        cle = {k: v for k, v in l["cle"].items() if v is not None}
        vals = {c["label"]: (l["cells"].get(c["label"]) or {}).get("v") for c in cols}
        hp = {c["label"]: (l["cells"].get(c["label"]) or {}).get("heure") for c in cols
              if (l["cells"].get(c["label"]) or {}).get("heure")}
        row = {"cle": cle, "valeurs": vals}
        if hp:
            row["heures_pic"] = hp
        if l.get("ecart_abs"):
            row["ecart_abs"] = l["ecart_abs"]
            row["ecart_pct"] = l["ecart_pct"]
        if l.get("rang"):
            row["rang"] = l["rang"]
        if l.get("agregat") is not None:
            row["agregat"] = l["agregat"]
        out.append(row)
    return out


# Reserve en quelques mots, portee sur la PREMIERE ligne du resume (la reponse
# courte ne doit jamais perdre la reserve qui supprime l'ecart ou rend la
# valeur douteuse). Ordre = importance.
RESERVE_COURTE = [
    ("compteur_non_remis_a_zero", "majoré : compteur non remis à zéro"),
    ("fausse_journee", "fausse journée écartée"),
    ("compteur_aberrant", "compteur aberrant écarté"),
    ("pic_apres_minuit", "pic de nuit, pas l'affluence de la journée"),
    ("mesure_partielle", "mesure très partielle, sans écart"),
    ("heure_pas_different", "pas de mesure différent, sans écart"),
    ("jour_non_public", "jour non public"),
    ("journee_en_cours", "journée en cours, sans projection"),
    ("journee_partielle", "journée comptée partiellement"),
]
MOTIF_COURT = {
    "entrees_non_comparables": "entrées non comparables entre éditions, sans écart",
    "entrees_porte_non_comparables": "entrées par porte non comparables entre éditions, sans écart",
    "heure_pas_different": "pas de mesure différent à heure fixe, sans écart",
}


def sans_tiret(t):
    return t[2:] if t.startswith("- ") else t


def reponse(texte, lignes, cols, motif=None):
    """Premiere ligne du resume : `texte` + les reserves qui comptent pour les
    `lignes` qu'il resume, en quelques mots."""
    par_flag = {}
    ecart = False
    for l in lignes:
        for k, c in l["cells"].items():
            for f in (c or {}).get("flags") or ():
                par_flag.setdefault(f, [])
                if k not in par_flag[f]:
                    par_flag[f].append(k)
        ecart = ecart or bool(l.get("ecart_abs"))
    multi = len(cols) > 1
    parts = []
    for code, mot in RESERVE_COURTE:
        if code in par_flag:
            # Plusieurs colonnes : dire laquelle (<< 2026 majore >>, pas << majore >>)
            if multi and code not in ("heure_pas_different",):
                mot = "%s %s" % (", ".join(par_flag[code]), mot)
            if multi and code == "compteur_non_remis_a_zero":
                mot += ", sans écart"
            parts.append(mot)
    if motif and len(cols) > 1:
        mot = MOTIF_COURT.get(motif[0])
        if mot and mot not in parts:
            parts.append(mot)
    if ecart:
        pas = {c.get("pas") == "horaire" for c in cols if c.get("pas")}
        if len(pas) > 1:
            parts.append("série horaire contre mesure fine : 1 à 3 % d'avantage à la mesure fine")
    texte = sans_tiret(texte)
    if parts:
        texte = texte.rstrip(".")
    return texte + (" (%s)" % " ; ".join(parts) if parts else "")


def meilleure(lignes):
    """Ligne de rang 1 (valeur de reference la plus forte), ou None."""
    return next((l for l in lignes if l.get("rang") == 1), None)


def assembler_resume(entete, lignes_txt, fin, maximum=RESUME_MAX):
    """Entete + lignes + fin (reserves) sous `maximum` caracteres : les lignes
    cedent d'abord, jamais les reserves."""
    fixe = "\n".join([entete] + fin)
    budget = maximum - len(fixe) - 80
    gardees = []
    total = 0
    for t in lignes_txt:
        if total + len(t) + 1 > budget:
            break
        gardees.append(t)
        total += len(t) + 1
    corps = list(gardees)
    if len(gardees) < len(lignes_txt):
        corps.append("[%d ligne(s) de plus : préciser un jour, une heure ou un top]"
                     % (len(lignes_txt) - len(gardees)))
    s = "\n".join([entete] + corps + fin)
    return s[:maximum]


def borner_resultat(res, maximum=RESULTAT_MAX):
    """Garde le resultat sous `maximum` caracteres JSON en reduisant les
    lignes (jamais le resume)."""
    def taille(o):
        return len(json.dumps(o, ensure_ascii=False, default=str))
    don = res.get("donnees") or {}
    lignes = don.get("lignes") or []
    while taille(res) > maximum and len(lignes) > 1:
        lignes = lignes[: max(1, len(lignes) * 2 // 3)]
        don["lignes"] = lignes
        don["lignes_tronquees"] = True
    if taille(res) > maximum:
        for l in lignes:
            l.pop("heures_pic", None)
            l.pop("ecart_pct", None)
    if taille(res) > maximum:
        don.pop("lignes", None)
        don["lignes_tronquees"] = True
    return res
