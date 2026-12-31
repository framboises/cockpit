"""Listes de la montre : balises, portes, parkings, fiches, alertes, point.

Une seule forme de ligne pour toutes les listes, donc un seul lecteur cote
montre :

    [titre, detail, niveau, lat, lon, id, epoch, texte, prenable]

`niveau` 0 a 3 (couleur ET mot sur la montre), `lat` / `lon` None quand le lieu
est inconnu, `epoch` = instant de la position ou de l'evenement.

LA DISTANCE N'EST PAS CALCULEE ICI : la position du porteur ne quitte jamais
sa montre. C'est elle qui mesure et qui trie.

Fonctions pures : `db` ou l'etat deja calcule en argument, aucun import Flask.
Les calculs sont ceux des murs (balises_mur, portes_etat, terrains_fill).
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone

MAX_LIGNES = 40
MAX_FICHES = 15
TITRE_MAX = 26
TEXTE_MAX = 220

URGENTES = ("EU", "UA")
NIVEAU_URGENCE = {"EU": 3, "UA": 3, "UR": 2, "IMP": 1}
MOT_ACTIVITE = {"libre": "libre", "engagee": "engagee", "sur_place": "sur place",
                "pause": "en pause", "fin": "fin d'inter."}
MOT_PORTE = {"saturation": (3, "SATUREE"), "saturation_prevue": (2, "bientot saturee"),
             "vigilance": (1, "chargee")}

# Un briefing de la veille n'est plus un point de situation.
COL_BRIEFINGS = "situation_briefings"
POINT_MAX_AGE = timedelta(hours=14)
SECTIONS_POINT = (("situation", "Situation"), ("points_chauds", "Points chauds"),
                  ("a_surveiller_6h", "A surveiller"))


def _propre(texte, maxi):
    """Texte court, sur une ligne, sans gras ni puces Markdown."""
    t = re.sub(r"[*_`#]+", "", str(texte or ""))
    t = " ".join(re.sub(r"(^|\n)\s*-\s+", r"\1 . ", t).split()).strip(" .")
    return t if len(t) <= maxi else t[:maxi - 3].rstrip() + "..."


def _epoch(moment):
    if isinstance(moment, str):
        try:
            moment = datetime.fromisoformat(moment.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(moment, datetime):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp())


def _coord(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None, None
    # 0/0 : balise sans fix, pas un point au large du Ghana.
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        return None, None
    return round(lat, 5), round(lon, 5)


def _ligne(titre, detail="", niveau=0, lat=None, lon=None, ident=None,
           epoch=None, texte="", prenable=0):
    lat, lon = _coord(lat, lon)
    return [_propre(titre, TITRE_MAX) or "?", _propre(detail, 40), niveau, lat, lon,
            ident, epoch, _propre(texte, TEXTE_MAX), prenable]


def ident_court(cle):
    """Identifiant stable et court : l'IMEI d'une balise ne part pas au poignet."""
    return hashlib.sha1(str(cle).encode("utf-8")).hexdigest()[:8]


def balises(etat):
    """Balises et tablettes EN LIGNE et situees, depuis balises_mur.etat_mur."""
    vues, sortie = set(), []
    for groupe in etat.get("groupes") or []:
        for b in groupe.get("balises") or []:
            lat, lon = _coord(b.get("lat"), b.get("lng"))
            if not b.get("en_ligne") or lat is None or b["id"] in vues:
                continue
            vues.add(b["id"])
            detail = MOT_ACTIVITE.get(b.get("activite")) or groupe.get("libelle") or "en ligne"
            if not b.get("gps"):
                detail += ", sans GPS"
            sortie.append(_ligne(b.get("label"), detail, 0, lat, lon,
                                 ident_court(b["id"]), _epoch(b.get("vu_a")),
                                 b.get("fiche_texte") or ""))
    sortie.sort(key=lambda l: l[0].lower())
    # Pas de coupe ici : seule la montre sait lesquelles sont proches.
    return sortie


def portes(etat):
    """Portes ouvertes, dans l'ordre du mur : la plus tendue d'abord."""
    if not etat.get("disponible") or not etat.get("direct"):
        return []
    sortie = []
    for p in etat.get("portes") or []:
        if p.get("fermee"):
            continue
        niveau, mot = MOT_PORTE.get(p.get("niveau"), (0, ""))
        debit, charge = p["debit"], p.get("charge") or {}
        sens = charge.get("sens_critique") or (
            "sortie" if debit["sortie"] > debit["entree"] else "entree")
        detail = "%s %d/h" % (sens, debit[sens])
        taux = charge.get(sens)
        if taux is not None:
            detail += " . %d %%" % round(taux * 100)
        texte = "%s. Entree %d/h, sortie %d/h." % (
            mot or "fluide", debit["entree"], debit["sortie"])
        pire = (p.get("prevision") or {}).get("pire")
        if p.get("niveau") == "saturation_prevue" and pire:
            texte += " %d/h attendus dans %d min." % (pire["debit"], pire["dans_min"])
        if p.get("refus_pct") is not None:
            texte += " Refus %d %%." % round(p["refus_pct"])
        sortie.append(_ligne(p["porte"], detail, niveau, texte=texte))
    return sortie[:MAX_LIGNES]


def parkings(groupes):
    """Terrains relies a un compteur, les plus pleins d'abord (terrains_fill)."""
    lignes = []
    for g in groupes or []:
        present, taux = g.get("present"), g.get("taux_capacite")
        if present is None:
            continue
        # Seuils de l'ecran Terrains (templates/terrains.html, capacite).
        niveau = 0 if taux is None else 3 if taux >= 95 else 2 if taux >= 80 else 0
        detail = "%d presents" % present if taux is None else "%d %% . %d / %d" % (
            taux, present, g["capacite"])
        lignes.append((-1 if taux is None else taux, _ligne(
            g["name"], detail, niveau, epoch=_epoch(g.get("timestamp")),
            texte="%s. %s." % (g.get("type") or "terrain", detail))))
    lignes.sort(key=lambda x: -x[0])
    return [l for _t, l in lignes[:MAX_LIGNES]]


def _lieu_fiche(doc):
    aire = doc.get("area")
    return (aire.get("desc") if isinstance(aire, dict) else aire) or ""


def _gps_fiche(doc):
    c = ((doc or {}).get("gps") or {}).get("coordinates") or []
    return (c[1], c[0]) if len(c) == 2 else (None, None)


def fiches(db, filtre, depuis=None):
    """Fiches ouvertes : urgences absolues d'abord, puis les plus recentes.

    `filtre` est celui de la main courante (app._pcorg_ouvertes)."""
    q = dict(filtre)
    if depuis is not None:
        q["ts"] = {"$gte": depuis}
    champs = {"ts": 1, "text": 1, "area": 1, "gps": 1, "niveau_urgence": 1, "category": 1}
    urgentes = list(db["pcorg"].find(dict(q, niveau_urgence={"$in": list(URGENTES)}), champs)
                    .sort("ts", -1).limit(MAX_FICHES))
    autres = list(db["pcorg"].find(dict(q, niveau_urgence={"$nin": list(URGENTES)}), champs)
                  .sort("ts", -1).limit(MAX_FICHES - len(urgentes)))
    sortie = []
    for f in urgentes + autres:
        lat, lon = _gps_fiche(f)
        urgence = f.get("niveau_urgence") or ""
        categorie = str(f.get("category") or "").split(".")[-1]
        sortie.append(_ligne(
            f.get("text") or categorie, " ".join(x for x in (urgence, _lieu_fiche(f)) if x) or categorie,
            NIVEAU_URGENCE.get(urgence, 0), lat, lon, epoch=_epoch(f.get("ts")),
            texte=f.get("text")))
    return sortie


def alertes(db, regles, now_utc, prenables=()):
    """Alertes actives des regles cochees, detaillees : qui, ou, depuis quand.

    `prenables` : slugs qu'une prise en charge accepte (vide sans le droit)."""
    par_slug = {r.get("slug"): r for r in regles or [] if r.get("slug")}
    docs = list(db["cockpit_active_alerts"].find(
        {"definition_slug": {"$in": list(par_slug)}, "expiresAt": {"$gt": now_utc}}))
    docs.sort(key=lambda d: (-int(par_slug[d["definition_slug"]].get("level", 1)),
                             -(_epoch(d.get("triggeredAt")) or 0)))
    sortie = []
    for d in docs[:MAX_LIGNES]:
        regle, action = par_slug[d["definition_slug"]], d.get("actionData") or {}
        lat, lon = _coord(action.get("lat"), action.get("lng"))
        if lat is None and action.get("pcorg_id"):
            lat, lon = _gps_fiche(db["pcorg"].find_one({"_id": action["pcorg_id"]}, {"gps": 1}))
        pris = d.get("taken_by_name")
        qui = action.get("device_name") or regle.get("label") or ""
        texte = "%s. %s" % (d.get("title") or qui, d.get("message") or "")
        if pris:
            texte += " Pris en charge par %s." % pris
        sortie.append(_ligne(
            qui or d.get("title"), "pris par " + pris if pris else regle.get("label") or d.get("title"),
            int(regle.get("level", 1)), lat, lon, str(d["_id"]), _epoch(d.get("triggeredAt")),
            texte, 1 if not d.get("taken_at") and d["definition_slug"] in prenables else 0))
    return sortie


def point(db, now_utc):
    """Les trois premieres rubriques du dernier briefing de situation."""
    doc = db[COL_BRIEFINGS].find_one({"sections": {"$ne": None}}, sort=[("ts", -1)])
    instant = _epoch((doc or {}).get("ts"))
    if instant is None or now_utc.timestamp() - instant > POINT_MAX_AGE.total_seconds():
        return []
    sortie = []
    for cle, titre in SECTIONS_POINT:
        contenu = (doc.get("sections") or {}).get(cle)
        if contenu:
            texte = "\n".join(map(str, contenu)) if isinstance(contenu, list) else contenu
            sortie.append(_ligne(titre, _propre(texte, 40), epoch=instant, texte=texte))
    return sortie
