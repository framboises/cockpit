"""Plans interieurs des batiments sur la carte des cameras (docs/claude/cameras.md).

Les plans sont importes, cales et publies dans LOOKER (Atelier > Plans des
batiments). Cockpit les LIT SEULEMENT, dans la meme base :
- `looker_batiments` : un document par fichier d'architecte (etages, calage) ;
- `looker_batiments_objets` : traits et textes de chaque etage, en WGS84 ;
- `batiment` : emprises OSM (un FeatureCollection), lien `emprise_osm`.
Un batiment de Cockpit = une EMPRISE : plusieurs fichiers (un par niveau)
rattaches a la meme emprise forment un seul batiment. Sans emprise liee, le
fichier fait son propre batiment (cle "plan:<id>").

Ecrit par Cockpit : `cameras_groupes_batiments` {_id: groupe de cameras,
batiment: cle, by, at} et le champ `niveau` des cameras (cameras.place_device).
"""
import os
import re
import unicodedata

NIVEAU_MIN, NIVEAU_MAX = -3, 20  # memes bornes que Looker
OBJETS_MAX = 60000
ECART_MAX_M, ECHELLE_TOLERANCE = 2.0, 0.02
LIENS = "cameras_groupes_batiments"

# Familles de calques : memes regles, dans le meme ordre, que
# looker/titan_looker/modules/batiments/familles.py (la premiere qui trouve un
# mot en debut de mot gagne ; "$" = mot entier).
_REGLES = (
    ("autre", "inutile elec eclairage luminaire lum$ chauffage clim vmc fluide reseau resa$ cablage alim$ desenfum "
              "desemfum securite incendie cartouche defpoints trait ele$ aerotherme descente houalet pcv technique "
              "telephone 20kv regard chambre"),
    ("hachure", "hach hac$ pochage remp$ iso$ isol hatch"),
    ("cotation", "cot dim$ dimension nivellement"),
    ("texte", "text tex$ txt titre etiquette numero note legende nom$"),
    ("surface", "surf shon shab zone piece local$ locaux"),
    ("exterieur", "vegeta arbre arbust haie vehic voiture voirie route toitur topo clotur piste chaussee talus bordure "
                  "allee pieton exterieurs$ soutenement jardin pelouse parking gravi marquage site$ dallage glissiere "
                  "voie$ hrc gsp bac$"),
    ("sanitaire", "sanit plomb plb$ wc$ lavabo douche"),
    ("escalier", "esc ascen monte rampe"),
    ("vitrage", "vitr verriere rideau lanterneau vitre"),
    ("cloison", "cloison cls$ doublage"),
    ("ouverture", "port por$ prt$ men fenetre chassis volet ouverture baie mex$ huisserie"),
    ("mur", "mur macon voile bardage beton"),
    ("structure", "struct poteau pot$ poutre linteau charpente arbaletrier axe entraxe trame grille constr sol$ sols$ "
                  "dalle plancher mezzanine auvent sbe$ sme$ metal"),
    ("mobilier", "mob meuble equip eq$ materiel objet faience hand pmr access symbole decor cuisine"),
)


def _motif(mot):
    if mot.endswith("$"):
        return r"(?<![a-z0-9])" + re.escape(mot[:-1]) + r"(?![a-z])"
    return r"(?<![a-z0-9])" + re.escape(mot)


_MOTIFS = tuple((f, re.compile("|".join(_motif(m) for m in mots.split()))) for f, mots in _REGLES)
_STYLO = re.compile(r"[\s_-]*(?:no[\s_]*stylo|stylo[\s_]*no|stylo)[\s_]*\d*\s*$", re.I)

# Famille -> trait dessine. Absente : seulement avec "Tout le dessin" (trait "autre")
ESSENTIEL = {"mur": "mur", "structure": "mur", "cloison": "cloison", "ouverture": "ouverture",
             "vitrage": "ouverture", "escalier": "escalier", "sanitaire": "equipement"}


def famille_de(calque):
    n = _STYLO.sub("", str(calque or ""))
    n = "".join(c for c in unicodedata.normalize("NFD", n.lower()) if unicodedata.category(c) != "Mn")
    n = re.sub(r"[^a-z0-9]+", " ", n)
    n = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])", " ", n)
    for famille, motif in _MOTIFS:
        if motif.search(n):
            return famille
    return "autre"


_VALEUR = re.compile(r"^(?:[+-]?\d+([.,]\d+)?\s?(m|cm|mm|m2|%)?|[hHØø]\s?=.*|\d+([.,]\d+)?\s?[x*]\s?\d+.*)$", re.I)


def libelle(texte):
    """Premiere ligne utile d'un texte du dessin ("Boutique · Resine · ..." ->
    "Boutique"), "" pour une cote, un glyphe ou une valeur."""
    for ligne in re.split(r"\r?\n|\\P| · ", str(texte or "")):
        ligne = ligne.strip()
        if sum(c.isalnum() for c in ligne) < 2 or "##" in ligne or _VALEUR.match(ligne):
            continue
        return ligne[:42]
    return ""


def _emprises(db, ids):
    """{id_feature: geometrie} des emprises demandees, sans rapatrier les 700."""
    if not ids:
        return {}
    col = db[os.getenv("LOOKER_BATIMENTS_EMPRISES", "batiment")]
    out = {}
    for d in col.aggregate([
            {"$match": {"features.properties._id_feature": {"$in": ids}}},
            {"$project": {"f": {"$filter": {"input": "$features", "as": "f",
                                            "cond": {"$in": ["$$f.properties._id_feature", ids]}}}}}]):
        for f in d.get("f") or []:
            g = f.get("geometry") or {}
            if g.get("type") in ("Polygon", "MultiPolygon") and g.get("coordinates"):
                out[f["properties"]["_id_feature"]] = g
    return out


def _anneaux(geometrie):
    """Contours exterieurs [[lat, lng], ...] d'un Polygon / MultiPolygon."""
    polys = [geometrie["coordinates"]] if geometrie["type"] == "Polygon" else geometrie["coordinates"]
    return [[[round(p[1], 7), round(p[0], 7)] for p in poly[0]] for poly in polys if poly]


def alerte_calage(cal):
    """Texte d'alerte sur un calage douteux, "" sinon. 3 points ou plus : l'ecart
    mesure fait foi (l'echelle peut etre celle du dessin). 2 points : l'ecart est
    TOUJOURS nul, seule l'echelle peut alerter."""
    n, ech, ecart = len(cal.get("points") or []), cal.get("echelle"), cal.get("ecart")
    if n >= 3:
        if isinstance(ecart, (int, float)) and ecart > ECART_MAX_M:
            return "Calage a verifier : ecart de %s m" % str(round(ecart, 1)).replace(".", ",")
    elif isinstance(ech, (int, float)) and abs(ech - 1) > ECHELLE_TOLERANCE:
        return "Calage a verifier : 2 points, echelle %s" % str(round(ech, 3)).replace(".", ",")
    return ""


def batiments(db):
    """Batiments ayant au moins un etage publie ET cale :
    [{cle, nom, contour, etages: [{niveau, nom, alerte, sources: [(bid, eid)]}], version}]."""
    docs = list(db["looker_batiments"].find({"etat": "publie"}, {"calques": 0, "coupes": 0}))
    lies = {(d.get("emprise_osm") or {}).get("id_feature") for d in docs} - {None, ""}
    geo = _emprises(db, sorted(lies))
    par = {}
    for d in docs:
        osm = d.get("emprise_osm") or {}
        fid = osm.get("id_feature") if osm.get("id_feature") in geo else None
        cle = fid or "plan:%s" % d["_id"]
        for e in d.get("etages") or []:
            cal, niv = e.get("calage") or {}, e.get("niveau")
            if not cal.get("mode") or not isinstance(niv, int) or isinstance(niv, bool):
                continue
            b = par.setdefault(cle, {"cle": cle, "nom": (osm.get("nom") if fid else "") or d.get("nom") or "Batiment",
                                     "contour": _anneaux(geo[fid]) if fid else [], "etages": {}, "version": []})
            if not fid:
                box = e.get("emprise_wgs84") or []
                if len(box) != 4:
                    continue
                o, s, est, n = box
                b["contour"].append([[s, o], [s, est], [n, est], [n, o]])
            x = b["etages"].setdefault(niv, {"niveau": niv, "nom": e.get("nom") or "Niveau %d" % niv,
                                             "alerte": "", "sources": []})
            x["sources"].append((d["_id"], e["id"]))
            x["alerte"] = x["alerte"] or alerte_calage(cal)
            b["version"].append("%s:%s:%s" % (d["_id"], e["id"], d.get("version")))
    out = []
    for b in par.values():
        if not b["etages"] or not b["contour"]:
            continue
        b["etages"] = [b["etages"][n] for n in sorted(b["etages"])]
        b["version"] = "|".join(sorted(b["version"]))
        out.append(b)
    return sorted(out, key=lambda b: b["nom"].lower())


def public(b):
    return {"cle": b["cle"], "nom": b["nom"], "contour": b["contour"],
            "etages": [{"niveau": e["niveau"], "nom": e["nom"], "alerte": e["alerte"]} for e in b["etages"]]}


def liens(db):
    return {d["_id"]: d.get("batiment") for d in db[LIENS].find()}


def _lignes(g):
    """Polylignes (coordonnees lng, lat) d'une geometrie ; points ignores."""
    t, c = g.get("type"), g.get("coordinates") or []
    if t == "LineString":
        return [c]
    if t in ("MultiLineString", "Polygon"):
        return c
    if t == "MultiPolygon":
        return [r for p in c for r in p]
    return []


def trace(db, batiment, niveau, tout=False):
    """Dessin d'un etage : {traits: {style: [[[lat, lng], ...], ...]}, textes:
    [{lat, lng, t, p}], tronque}. Essentiel par defaut (murs, cloisons,
    portes, escaliers, sanitaires, noms de pieces) ; `tout` : chaque calque."""
    etage = next((e for e in batiment["etages"] if e["niveau"] == niveau), None)
    if etage is None:
        return None
    traits, textes, familles, n, tronque = {}, [], {}, 0, False
    for bid, eid in etage["sources"]:
        if tronque:
            break
        for o in db["looker_batiments_objets"].find({"batiment": bid, "etage": eid, "publie": True},
                                                    {"calque": 1, "texte": 1, "geometry": 1}):
            calque = o.get("calque") or ""
            if calque not in familles:
                familles[calque] = famille_de(calque)
            f, g = familles[calque], o.get("geometry") or {}
            if o.get("texte"):
                t = libelle(o["texte"]) if f != "cotation" and (tout or f in ("surface", "texte")) else ""
                if t and g.get("type") == "Point":
                    textes.append({"lat": round(g["coordinates"][1], 7), "lng": round(g["coordinates"][0], 7), "t": t,
                                   "p": {"surface": 0, "texte": 1}.get(f, 2)})
                continue
            style = ESSENTIEL.get(f) or ("autre" if tout else None)
            if not style:
                continue
            for ligne in _lignes(g):
                pts = [[round(p[1], 7), round(p[0], 7)] for p in ligne]
                if len(pts) > 1:
                    traits.setdefault(style, []).append(pts)
            n += 1
            if n >= OBJETS_MAX:
                tronque = True
                break
    return {"traits": traits, "textes": textes, "tronque": tronque}


def niveau_valide(v):
    """(ok, niveau) : entier de NIVEAU_MIN a NIVEAU_MAX, ou None (non precise)."""
    if v is None:
        return True, None
    if isinstance(v, bool) or not isinstance(v, int) or not NIVEAU_MIN <= v <= NIVEAU_MAX:
        return False, None
    return True, v
