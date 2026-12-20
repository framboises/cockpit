"""Plans du dossier (lot 3) : plan de masse, detail par secteur, zones
couvertes. PDF A3 paysage (reportlab), aucune IP, aucun identifiant.

Fond de plan : tuiles "Plan IGN" de la Geoplateforme lues dans un cache
LOCAL (uploads/videoprotection/fonds), rempli par scripts/vp_fonds.py par
grand secteur (jamais la position ni l'angle d'une camera dans une requete).
Sans cache : plan sur fond blanc, mention en pied de page. Ce module ne fait
AUCUN appel reseau.

Les valeurs dessinees sont celles du tri (proposees ou validees) : une
camera dont la categorie n'est pas validee est dessinee en creux.
"""
import math
import os
import re
from datetime import datetime

from . import charte as CH
from . import modele as M

TUILE = 256
COULEURS = {"voie_publique": (0.80, 0.10, 0.12), "exterieure": (0.04, 0.40, 0.78),
            "interieure": (0.10, 0.55, 0.25), "a_classer": (0.45, 0.45, 0.45)}
CATEGORIES = {"voie_publique": "Voie publique", "exterieure": "Exterieure", "interieure": "Interieure",
              "a_classer": "A classer"}
COUCHE = "planign"
URL_COUCHE = ("https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile"
              "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/png"
              "&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}")
ZOOMS = {"masse": 14, "zones": 15, "secteur": 16}
PLAN_PX = 1.8              # pixels de fond par point PDF, au plus (A3 : environ 130 dpi)
PLAN_QUALITE = 72          # JPEG du fond de plan
TYPES_PLAN = {"masse": "Plan de masse", "secteurs": "Detail par secteur", "zones": "Zones couvertes"}


# ---------------------------------------------------------------- geometrie
def px(lat, lng, z):
    """Coordonnees pixel Web Mercator au zoom z."""
    n = TUILE * (2 ** z)
    x = (lng + 180.0) / 360.0 * n
    s = math.sin(math.radians(lat))
    y = (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
    return x, y


def tuiles_bbox(bbox, z):
    """bbox (sud, ouest, nord, est) -> (x0, y0, x1, y1) indices de tuiles."""
    s, w, n, e = bbox
    x0, y0 = px(n, w, z)
    x1, y1 = px(s, e, z)
    return int(x0 // TUILE), int(y0 // TUILE), int(x1 // TUILE), int(y1 // TUILE)


def decaler(lat, lng, dist_m, cap_deg):
    """Point a dist_m metres au cap cap_deg (0 = nord, sens horaire)."""
    b = math.radians(cap_deg)
    return (lat + dist_m * math.cos(b) / 111320.0,
            lng + dist_m * math.sin(b) / (111320.0 * math.cos(math.radians(lat))))


def cone(lat, lng, c, pas=8):
    """Polygone (lat, lng) d'un angle de vue {az, fov, range}."""
    az, fov, r = c.get("az", 0.0), max(1.0, min(c.get("fov", 60.0), 360.0)), max(1.0, c.get("range", 30.0))
    pts = [(lat, lng)]
    n = max(2, int(fov / pas))
    for i in range(n + 1):
        pts.append(decaler(lat, lng, r, az - fov / 2 + fov * i / n))
    return pts


def bbox_points(points, marge_m=80):
    lats = [p[0] for p in points]
    lngs = [p[1] for p in points]
    if not lats:
        return None
    dlat = marge_m / 111320.0
    dlng = marge_m / (111320.0 * math.cos(math.radians(sum(lats) / len(lats))))
    return (min(lats) - dlat, min(lngs) - dlng, max(lats) + dlat, max(lngs) + dlng)


def filtrer_eloignes(cams, rayon_m=12000):
    """Ecarte les points aberrants (position saisie loin du site) : -> (gardes, ecartes)."""
    pts = [c for c in cams if c.get("lat") is not None]
    if not pts:
        return [], []
    lats = sorted(c["lat"] for c in pts)
    lngs = sorted(c["lng"] for c in pts)
    med = (lats[len(lats) // 2], lngs[len(lngs) // 2])
    gard = [c for c in pts if M.distance_m(med, (c["lat"], c["lng"])) <= rayon_m]
    return gard, [c for c in pts if c not in gard]


# ---------------------------------------------------------------- cameras du plan
def numero_court(nom):
    m = re.match(r"\s*(\d+[a-zA-Z]?)\b", nom or "")
    return m.group(1) if m else ""


def cameras_du_plan(dossier, champs_par_cle):
    """Appareils du perimetre circuit en service (valeurs du tri, proposees
    ou validees) -> [{id, numero, nom, site, lat, lng, categorie, valide, vues}]."""
    par_app = {}
    for v in dossier:
        ch = champs_par_cle.get(v["cle"]) or {}
        if M.perimetre_de(ch) != "circuit" or (ch.get("en_service") or {}).get("v") is False:
            continue
        reg, emp = ch.get("regime") or {}, ch.get("emplacement") or {}
        if reg.get("v") == "voie_publique":
            cat, val = "voie_publique", reg.get("etat") == "valide"
        elif emp.get("v") in ("interieure", "exterieure"):
            cat, val = emp["v"], emp.get("etat") == "valide"
        else:
            cat, val = "a_classer", False
        a = par_app.setdefault(v["camera_id"], {"id": v["camera_id"], "nom": v["appareil"], "site": v["site"],
                                                "lat": v.get("lat"), "lng": v.get("lng"), "vues": []})
        a["vues"].append({"nom": v["nom"], "ptz": v["ptz"], "cone": v.get("cone"), "categorie": cat, "valide": val,
                          "cle": v.get("cle"), "canal": v.get("canal") or 1,
                          "vpc": (ch.get("voie_publique_champ") or {}).get("v"),
                          "masques": (ch.get("masques") or {}).get("v")})
    out, vus = [], {}
    for a in sorted(par_app.values(), key=lambda a: M.naturel(a["nom"])):
        cats = [x["categorie"] for x in a["vues"]]
        a["categorie"] = next((k for k in ("voie_publique", "exterieure", "interieure") if k in cats), "a_classer")
        a["valide"] = all(x["valide"] for x in a["vues"] if x["categorie"] == a["categorie"])
        n = numero_court(a["nom"]) or "X%d" % (len(out) + 1)
        vus[n] = vus.get(n, 0) + 1
        a["numero"] = n if vus[n] == 1 else "%s-%d" % (n, vus[n])
        out.append(a)
    return out


# ---------------------------------------------------------------- secteurs
MAX_PAR_SECTEUR = 25      # au-dela, le plan de secteur n'est plus lisible : le secteur est redecoupe


def _kmoyennes(xy, ids, k, iterations=60):
    """k-moyennes deterministe sur les points xy[i], i dans ids.
    -> [(membres, centre)] (groupes vides retires)."""
    k = max(1, min(k, len(ids)))
    # Initialisation deterministe : points regulierement espaces le long de l'axe principal
    ordre = sorted(ids, key=lambda i: (xy[i][1], xy[i][0]))
    centres = [xy[ordre[int((j + 0.5) * len(ids) / k)]] for j in range(k)]
    affect = {}
    for _ in range(iterations):
        affect = {i: min(range(k), key=lambda j: (xy[i][0] - centres[j][0]) ** 2 + (xy[i][1] - centres[j][1]) ** 2)
                  for i in ids}
        nouv = []
        for j in range(k):
            m = [xy[i] for i in ids if affect[i] == j]
            nouv.append((sum(p[0] for p in m) / len(m), sum(p[1] for p in m) / len(m)) if m else centres[j])
        if nouv == centres:
            break
        centres = nouv
    return [([i for i in ids if affect[i] == j], centres[j]) for j in range(k) if any(affect[i] == j for i in ids)]


def _decouper(xy, groupes, maxi):
    """Redecoupe en deux (puis encore) tout groupe de plus de maxi points."""
    out, pile = [], list(groupes)
    while pile:
        membres, centre = pile.pop(0)
        if len(membres) <= maxi:
            out.append((membres, centre))
            continue
        parts = _kmoyennes(xy, membres, math.ceil(len(membres) / maxi))
        if len(parts) < 2:                       # points confondus : coupe dans l'ordre nord-sud
            parts = []
            tri = sorted(membres, key=lambda i: (xy[i][1], xy[i][0]))
            for a in range(0, len(tri), maxi):
                m = tri[a:a + maxi]
                parts.append((m, (sum(xy[i][0] for i in m) / len(m), sum(xy[i][1] for i in m) / len(m))))
            out.extend(parts)
            continue
        pile = parts + pile
    return out


def proposer_secteurs(cams, nombre=None, iterations=60, maxi=MAX_PAR_SECTEUR):
    """Secteurs PROPOSES par regroupement des positions (k-moyennes
    deterministe), nommes d'apres la camera la plus centrale, a renommer et
    valider. Aucun secteur ne depasse `maxi` cameras (plans lisibles).
    -> [{nom, camera_ids, centre}]"""
    pts, _ = filtrer_eloignes(cams)
    if not pts:
        return []
    k = nombre or max(3, min(12, round(len(pts) / 25)))
    lat0 = sum(c["lat"] for c in pts) / len(pts)
    xy = [((c["lng"]) * 111320.0 * math.cos(math.radians(lat0)), c["lat"] * 111320.0) for c in pts]
    groupes_km = _decouper(xy, _kmoyennes(xy, list(range(len(pts))), k, iterations), maxi)
    groupes = []
    for membres, (cx, cy) in groupes_km:
        central = min(membres, key=lambda i: (xy[i][0] - cx) ** 2 + (xy[i][1] - cy) ** 2)
        lib = re.sub(r"^\s*[\d]+[a-zA-Z]?\s*-\s*", "", pts[central]["nom"]).strip() or pts[central]["nom"]
        groupes.append({"camera_ids": [pts[i]["id"] for i in membres], "lib": lib,
                        "centre": (cy / 111320.0, cx / (111320.0 * math.cos(math.radians(lat0))))})
    groupes.sort(key=lambda g: (-g["centre"][0], g["centre"][1]))       # du nord au sud
    return [{"nom": "Secteur %d - %s" % (i + 1, g["lib"]), "camera_ids": g["camera_ids"], "centre": g["centre"]}
            for i, g in enumerate(groupes)]


MARGE_SITE_M = 300        # emprise du site : enveloppe de toutes les cameras elargie de 300 m


def limites_secteurs(cams, secteurs, marge_m=MARGE_SITE_M):
    """Limites geographiques des secteurs, independantes de la densite de
    cameras : partition de Voronoi autour du centre de chaque secteur,
    decoupee sur l'emprise du site. Tout point de l'emprise appartient a un
    et un seul secteur (un fait se rattache a sa zone, pas a la camera la
    plus proche). -> ({secteur_id: [(lat, lng), ...]}, emprise [(lat, lng)])"""
    from shapely.geometry import MultiPoint, Point
    from shapely.ops import voronoi_diagram
    pts, _ = filtrer_eloignes(cams)
    secs = [s for s in secteurs if s.get("centre")]
    if not pts or not secs:
        return {}, []
    lat0 = sum(c["lat"] for c in pts) / len(pts)
    kx = 111320.0 * math.cos(math.radians(lat0))

    def xy(lat, lng):
        return (lng * kx, lat * 111320.0)

    def ll(x, y):
        return (y / 111320.0, x / kx)
    emprise = MultiPoint([xy(c["lat"], c["lng"]) for c in pts]).convex_hull.buffer(marge_m)
    germes = [Point(*xy(*s["centre"])) for s in secs]
    if len(germes) == 1:
        cellules = {secs[0]["id"]: emprise}
    else:
        vd = voronoi_diagram(MultiPoint(germes), envelope=emprise.buffer(5000))
        cellules = {}
        for cel in vd.geoms:
            for s, g in zip(secs, germes):
                if cel.contains(g):
                    cellules[s["id"]] = cel.intersection(emprise)
    out = {}
    for sid, poly in cellules.items():
        if poly.is_empty:
            continue
        poly = max(getattr(poly, "geoms", [poly]), key=lambda p: p.area)
        out[sid] = [ll(x, y) for x, y in poly.exterior.coords]
    return out, [ll(x, y) for x, y in emprise.exterior.coords]


def secteur_du_point(limites, lat, lng):
    """Secteur dont la limite contient le point, sinon None (hors emprise)."""
    from shapely.geometry import Point, Polygon
    p = Point(lng, lat)
    for sid, contour in limites.items():
        if Polygon([(b, a) for a, b in contour]).covers(p):
            return sid
    return None


def repartir(cams, secteurs):
    """Camera -> secteur : appartenance enregistree, sinon le secteur au
    centre le plus proche (rattachement signale). -> {secteur_id: [cams]}, rattachees"""
    par_id = {s["id"]: [] for s in secteurs}
    connu = {cid: s["id"] for s in secteurs for cid in s.get("camera_ids") or []}
    rattachees = []
    for c in cams:
        if c.get("lat") is None:
            continue
        sid = connu.get(c["id"])
        if sid is None and secteurs:
            sid = min(secteurs, key=lambda s: M.distance_m(tuple(s["centre"]), (c["lat"], c["lng"])) or 0)["id"]
            rattachees.append(c["id"])
        if sid is not None:
            par_id[sid].append(c)
    return par_id, rattachees


# ---------------------------------------------------------------- fond de plan
def chemin_tuile(rep, z, x, y):
    return os.path.join(rep, COUCHE, str(z), str(x), "%d.png" % y)


def fond(bbox, z, rep):
    """Image PIL du fond (cache local) couvrant la bbox au zoom z, et son
    origine en pixels Mercator. -> (image | None, (ox, oy), tuiles trouvees, tuiles attendues)"""
    from PIL import Image
    x0, y0, x1, y1 = tuiles_bbox(bbox, z)
    if (x1 - x0 + 1) * (y1 - y0 + 1) > 900:
        return None, (0, 0), 0, 0
    img = Image.new("RGB", ((x1 - x0 + 1) * TUILE, (y1 - y0 + 1) * TUILE), (245, 245, 242))
    trouves = 0
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            p = chemin_tuile(rep, z, x, y)
            if os.path.exists(p):
                try:
                    img.paste(Image.open(p).convert("RGB"), ((x - x0) * TUILE, (y - y0) * TUILE))
                    trouves += 1
                except OSError:
                    pass
    attendu = (x1 - x0 + 1) * (y1 - y0 + 1)
    return (img if trouves else None), (x0 * TUILE, y0 * TUILE), trouves, attendu


# ---------------------------------------------------------------- dessin
class Carte:
    """Cadre de carte : projette (lat, lng) dans un rectangle de la page."""

    def __init__(self, bbox, z, cadre):
        self.z = z
        self.cx, self.cy, self.cw, self.ch = cadre
        s, w, n, e = bbox
        ax, ay = px(n, w, z)
        bx, by = px(s, e, z)
        # Elargit la bbox au rapport du cadre (pas de deformation)
        lw, lh = bx - ax, by - ay
        r = self.cw / self.ch
        if lw / max(lh, 1e-9) < r:
            d = (lh * r - lw) / 2
            ax, bx = ax - d, bx + d
        else:
            d = (lw / r - lh) / 2
            ay, by = ay - d, by + d
        self.ax, self.ay, self.bx, self.by = ax, ay, bx, by
        self.k = self.cw / (bx - ax)

    def p(self, lat, lng):
        x, y = px(lat, lng, self.z)
        return self.cx + (x - self.ax) * self.k, self.cy + self.ch - (y - self.ay) * self.k

    def m_par_point(self, lat):
        """Metres representes par un point de la page."""
        res = 156543.03392 * math.cos(math.radians(lat)) / (2 ** self.z) * (TUILE / 256.0)
        return res / self.k

    def bbox_vue(self):
        """bbox (sud, ouest, nord, est) reellement visible."""
        n = TUILE * (2 ** self.z)

        def inv(x, y):
            lng = x / n * 360.0 - 180.0
            lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
            return lat, lng
        nlat, wlng = inv(self.ax, self.ay)
        slat, elng = inv(self.bx, self.by)
        return slat, wlng, nlat, elng


def _fond_carte(c, carte, rep):
    img, (ox, oy), trouves, attendu = fond(carte.bbox_vue(), carte.z, rep)
    if img is None:
        c.setFillColorRGB(0.97, 0.97, 0.96)
        c.rect(carte.cx, carte.cy, carte.cw, carte.ch, stroke=0, fill=1)
        return False
    # Decoupe exacte de la zone visible puis pose dans le cadre
    l, t = carte.ax - ox, carte.ay - oy
    r, b = carte.bx - ox, carte.by - oy
    img = img.crop((int(l), int(t), int(math.ceil(r)), int(math.ceil(b))))
    # JPEG, au plus PLAN_PX pixels par point (environ 130 dpi) : noms de rues lisibles
    c.drawImage(CH.jpeg(img, PLAN_QUALITE, (int(carte.cw * PLAN_PX), int(carte.ch * PLAN_PX))),
                carte.cx, carte.cy, carte.cw, carte.ch)
    c.setFillColorRGB(1, 1, 1)
    c.setFillAlpha(0.25)
    c.rect(carte.cx, carte.cy, carte.cw, carte.ch, stroke=0, fill=1)
    c.setFillAlpha(1)
    return trouves == attendu


def _clip(c, carte):
    p = c.beginPath()
    p.rect(carte.cx, carte.cy, carte.cw, carte.ch)
    c.clipPath(p, stroke=0, fill=0)


def _poly(c, pts, fill=True, stroke=True):
    p = c.beginPath()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    p.close()
    c.drawPath(p, stroke=1 if stroke else 0, fill=1 if fill else 0)


def _zones_fusionnees(c, carte, cams, alpha=0.32):
    """Zones couvertes : angles des vues FIXES fusionnes par categorie
    (shapely), PTZ en cercle de portee avec le trait du prereglage."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    par_cat = {}
    for a in cams:
        if a.get("lat") is None:
            continue
        for v in a["vues"]:
            if v.get("cone") and not v["ptz"]:
                pg = Polygon([carte.p(*q) for q in cone(a["lat"], a["lng"], v["cone"])])
                if pg.is_valid and pg.area > 0:
                    par_cat.setdefault(v["categorie"], []).append(pg)
    for cat in ("a_classer", "interieure", "exterieure", "voie_publique"):
        if cat not in par_cat:
            continue
        u = unary_union(par_cat[cat])
        col = COULEURS[cat]
        c.setFillColorRGB(*col)
        c.setStrokeColorRGB(*col)
        c.setFillAlpha(alpha)
        c.setLineWidth(0.6)
        for g in getattr(u, "geoms", [u]):
            if g.is_empty:
                continue
            p = c.beginPath()
            for ring in [g.exterior] + list(g.interiors):
                xy = list(ring.coords)
                p.moveTo(*xy[0])
                for q in xy[1:]:
                    p.lineTo(*q)
                p.close()
            c.drawPath(p, stroke=1, fill=1, fillMode=0)
        c.setFillAlpha(1)
    _cones(c, carte, [dict(a, vues=[v for v in a["vues"] if v["ptz"]]) for a in cams])


def _cones(c, carte, cams, alpha=0.28):
    for a in cams:
        if a.get("lat") is None:
            continue
        for v in a["vues"]:
            if not v.get("cone"):
                continue
            col = COULEURS[v["categorie"]]
            if v["ptz"]:
                # PTZ : zone atteignable (cercle de portee), angle du prereglage en trait
                x, y = carte.p(a["lat"], a["lng"])
                rr = v["cone"].get("range", 30.0) / carte.m_par_point(a["lat"])
                c.setStrokeColorRGB(*col)
                c.setLineWidth(0.5)
                c.setDash(2, 2)
                c.setFillColorRGB(*col)
                c.setFillAlpha(alpha * 0.35)
                c.circle(x, y, rr, stroke=1, fill=1)
                c.setDash()
            pts = [carte.p(*q) for q in cone(a["lat"], a["lng"], v["cone"])]
            c.setFillColorRGB(*col)
            c.setFillAlpha(alpha)
            c.setStrokeColorRGB(*col)
            c.setStrokeAlpha(0.7)
            c.setLineWidth(0.4)
            _poly(c, pts)
            c.setFillAlpha(1)
            c.setStrokeAlpha(1)


def _points(c, carte, cams, taille=2.6, police=4.8, etiquettes=True):
    for a in cams:
        if a.get("lat") is None:
            continue
        x, y = carte.p(a["lat"], a["lng"])
        col = COULEURS[a["categorie"]]
        c.setStrokeColorRGB(*col)
        c.setLineWidth(1.0)
        if a["valide"]:
            c.setFillColorRGB(*col)
        else:
            c.setFillColorRGB(1, 1, 1)
        c.circle(x, y, taille, stroke=1, fill=1)
        if etiquettes:
            c.setFont(CH.BOLD, police)
            w = c.stringWidth(a["numero"], CH.BOLD, police)
            c.setFillColorRGB(1, 1, 1)
            c.setFillAlpha(0.8)
            c.rect(x + taille + 0.6, y - police * 0.35, w + 1.2, police * 1.05, stroke=0, fill=1)
            c.setFillAlpha(1)
            c.setFillColorRGB(0.1, 0.1, 0.15)
            c.drawString(x + taille + 1.2, y - police * 0.2, a["numero"])


def _enveloppe(c, carte, contour, nom, police=8):
    """Limite d'un secteur (limites_secteurs), contour en (lat, lng)."""
    from shapely.geometry import Polygon
    if not contour:
        return
    h = Polygon([carte.p(a, b) for a, b in contour])
    xy = list(h.exterior.coords)
    c.setStrokeColorRGB(0.35, 0.2, 0.55)
    c.setLineWidth(0.9)
    c.setDash(4, 2)
    c.setFillAlpha(0)
    _poly(c, xy, fill=False)
    c.setDash()
    c.setFillAlpha(1)
    cx, cy = h.centroid.x, max(y for _, y in xy) + 2
    c.setFont(CH.BOLD, police)
    w = c.stringWidth(nom, CH.BOLD, police)
    c.setFillColorRGB(1, 1, 1)
    c.rect(cx - w / 2 - 2, cy - 2, w + 4, police + 2, stroke=0, fill=1)
    c.setFillColorRGB(0.35, 0.2, 0.55)
    c.drawCentredString(cx, cy, nom)


def _echelle(c, carte, x, y):
    lat = (carte.bbox_vue()[0] + carte.bbox_vue()[2]) / 2
    mpp = carte.m_par_point(lat)
    cible = mpp * 120
    pas = [10, 20, 50, 100, 200, 250, 500, 1000, 2000, 5000]
    m = max(p for p in pas if p <= cible) if cible >= 10 else 10
    long = m / mpp
    c.setStrokeColorRGB(0, 0, 0)
    c.setFillColorRGB(0, 0, 0)
    c.setLineWidth(1.2)
    c.line(x, y, x + long, y)
    c.line(x, y - 2, x, y + 2)
    c.line(x + long, y - 2, x + long, y + 2)
    c.setFont(CH.REG, 7)
    c.drawString(x + long + 4, y - 2.5, "%d m" % m)
    # Nord
    c.line(x + long + 50, y - 4, x + long + 50, y + 10)
    c.drawCentredString(x + long + 50, y + 12, "N")


def _legende(c, x, y, avec_cones=False):
    c.setFont(CH.BOLD, 7.5)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(x, y, "Legende")
    yy = y - 11
    for k, lib in CATEGORIES.items():
        col = COULEURS[k]
        c.setStrokeColorRGB(*col)
        c.setFillColorRGB(*col)
        c.circle(x + 4, yy + 2.5, 2.6, stroke=1, fill=1)
        c.setFillColorRGB(0, 0, 0)
        c.setFont(CH.REG, 7)
        c.drawString(x + 11, yy, lib)
        yy -= 10
    c.setStrokeColorRGB(0.3, 0.3, 0.3)
    c.setFillColorRGB(1, 1, 1)
    c.circle(x + 4, yy + 2.5, 2.6, stroke=1, fill=1)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(x + 11, yy, "Point creux : categorie proposee, non validee")
    yy -= 10
    if avec_cones:
        c.drawString(x, yy, "Triangle : angle de vue dessine (azimut, ouverture, portee)")
        yy -= 10
        c.drawString(x, yy, "Cercle pointille : camera orientable (PTZ), zone atteignable")
        yy -= 10
    return yy


def _cartouche(c, page, titre, sous_titre, projet, pied):
    # Charte du dossier des cameras : bandeau bleu marine avec le logo,
    # titre en capitales, bandeau oblique en bas a droite
    W, H = page
    c.setFillColorRGB(*CH.NAVY)
    c.rect(0, H - 40, W, 40, stroke=0, fill=1)
    c.drawImage(CH._logo(), 14, H - 37, 34, 34, mask="auto")
    c.setFillColorRGB(1, 1, 1)
    c.setFont(CH.BOLD, 15)
    c.drawString(58, H - 26, titre.upper())
    c.setFont(CH.TITRE, 10)
    c.drawRightString(W - 24, H - 26, sous_titre)
    c.setFillColorRGB(*CH.MUTED)
    c.setFont(CH.REG, 6.5)
    c.drawString(24, 10, pied)
    CH.bandeau(c, W)
    if projet:
        CH.filigrane(c, W, H, taille=150, angle=30)


def rendre(type_plan, cams, secteurs, rep_fonds, entete, sortie, projet=True):
    """type_plan : masse | secteurs | zones. entete : {titre, site, numero}.
    -> {pages, sans_position, rattachees, fond_complet, angles {dessines, total}}"""
    from reportlab.lib.pagesizes import A3, landscape
    from reportlab.pdfgen import canvas
    CH.polices()
    page = landscape(A3)
    W, H = page
    c = canvas.Canvas(sortie, pagesize=page)
    c.setTitle("%s - %s" % (TYPES_PLAN[type_plan], entete.get("titre", "")))
    c.setAuthor("Cockpit, module videoprotection")
    gard, ecartes = filtrer_eloignes(cams)
    sans_pos = [a for a in cams if a.get("lat") is None] + ecartes
    par_sect, rattachees = repartir(gard, secteurs)
    limites, _ = limites_secteurs(cams, secteurs) if secteurs else ({}, [])
    dessines = sum(1 for a in cams for v in a["vues"] if v.get("cone"))
    total_vues = sum(len(a["vues"]) for a in cams)
    quand = datetime.now().strftime("%d/%m/%Y %H:%M")
    base_pied = ("Source : Cockpit, module videoprotection (valeurs du tri). Fond : Plan IGN, Geoplateforme IGN (cache local). "
                 "Genere le %s.%s" % (quand, " PROJET : document de travail, non depose." if projet else ""))
    complet = True
    pages = 0
    cadre = (24, 30, W - 250, H - 74)
    vus = set()                  # sigles : nom complet a la premiere mention du document

    def nm(t):
        # Piece du dossier : codes techniques retires, sigles developpes
        return M.developper(M.public(t), vus)

    def page_carte(titre, sous, cams_page, z, etiquettes, cones, enveloppes, info):
        nonlocal complet, pages
        bb = bbox_points([(a["lat"], a["lng"]) for a in cams_page], 120 if cones else 200)
        if bb is None:
            return
        carte = Carte(bb, z, cadre)
        c.saveState()
        _clip(c, carte)
        complet = _fond_carte(c, carte, rep_fonds) and complet
        if cones == "fusion":
            _zones_fusionnees(c, carte, cams_page)
        elif cones:
            _cones(c, carte, cams_page)
        if enveloppes:
            for s in secteurs:
                _enveloppe(c, carte, limites.get(s["id"]), nm(s["nom"]))
        _points(c, carte, cams_page, taille=2.2 if not cones else 2.8, police=4.4 if not cones else 6,
                etiquettes=etiquettes)
        c.restoreState()
        c.setStrokeColorRGB(0.2, 0.2, 0.2)
        c.setLineWidth(0.6)
        c.rect(*cadre, stroke=1, fill=0)
        _echelle(c, carte, cadre[0] + 10, cadre[1] + 10)
        x = W - 216
        y = _legende(c, x, H - 60, avec_cones=cones)
        y -= 6
        c.setFont(CH.REG, 7)
        for t in info:
            for ligne in _couper(t, 52):
                if y < 40:
                    break
                c.drawString(x, y, ligne)
                y -= 9
        _cartouche(c, page, titre, sous, projet, base_pied)
        c.showPage()
        pages += 1
        return y

    entete_txt = "%s%s" % (entete.get("site", ""), (" - autorisation %s" % entete["numero"]) if entete.get("numero") else "")
    if type_plan == "masse":
        info = ["%d cameras (appareils) du perimetre circuit en service, %d secteurs." % (len(cams), len(secteurs)),
                "Numero = numero de l'appareil dans Cockpit."]
        if sans_pos:
            info.append("Sans position sur le plan (%d) : %s" % (len(sans_pos), ", ".join(a["numero"] for a in sans_pos)))
        if rattachees:
            info.append("%d camera(s) rattachee(s) au secteur le plus proche (secteurs a mettre a jour)." % len(rattachees))
        page_carte("Plan de masse du systeme de videoprotection", entete_txt, gard, ZOOMS["masse"], True, False, True, info)
    elif type_plan == "zones":
        info = ["Angles de vue dessines : %d vue(s) sur %d." % (dessines, total_vues),
                "Une vue sans angle n'apparait pas : la zone couverte reelle est plus large que ce plan.",
                "Voie publique : en rouge. Masques non representes."]
        page_carte("Zones couvertes", entete_txt, gard, ZOOMS["zones"], False, "fusion", False, info)
        for s in secteurs:
            cs = par_sect.get(s["id"], [])
            if cs:
                n = sum(1 for a in cs for v in a["vues"] if v.get("cone"))
                page_carte(nm("Zones couvertes - %s" % s["nom"]), entete_txt, cs, ZOOMS["secteur"], True, "fusion", False,
                           ["Angles dessines : %d vue(s) sur %d." % (n, sum(len(a["vues"]) for a in cs))])
    else:
        for s in secteurs:
            cs = par_sect.get(s["id"], [])
            if not cs:
                continue
            # Colonne de droite : numero et nom de chaque camera du plan
            page_carte(nm("Detail par secteur - %s" % s["nom"]), entete_txt, cs, ZOOMS["secteur"], True, True, False,
                       ["%d camera(s) sur ce plan, detail dans le tableau suivant :" % len(cs)] +
                       ["%s  %s" % (a["numero"], nm(re.sub(r"^\s*\d+[a-zA-Z]?\s*-\s*", "", a["nom"])))
                        for a in sorted(cs, key=lambda a: M.naturel(a["numero"]))])
            _tableau(c, page, cs, nm("Detail par secteur - %s (tableau)" % s["nom"]), entete_txt, projet, base_pied, nm)
            pages += 1
    if not pages:
        c.setFont(CH.REG, 12)
        c.drawString(40, H / 2, "Aucune camera positionnee dans le perimetre circuit.")
        _cartouche(c, page, TYPES_PLAN[type_plan], entete_txt, projet, base_pied)
        c.showPage()
        pages = 1
    c.save()
    return {"pages": pages, "sans_position": [a["numero"] + " " + a["nom"] for a in sans_pos],
            "rattachees": len(rattachees), "fond_complet": complet,
            "angles": {"dessines": dessines, "total": total_vues}}


VPC = dict(M.VOIE_CHAMP)
MSQ = {"a_refaire": "A refaire", "a_verifier": "A verifier", "conforme": "Conformes", "sans_objet": "Sans objet"}


def lignes_tableau(cams):
    """Lignes du tableau de secteur : une par appareil."""
    out = []
    for a in cams:
        fixes = sum(1 for v in a["vues"] if not v["ptz"])
        ptz = len(a["vues"]) - fixes
        vpc = sorted({VPC.get(v.get("vpc"), "?") for v in a["vues"]})
        msq = sorted({MSQ.get(v.get("masques"), "?") for v in a["vues"]})
        out.append([a["numero"], re.sub(r"^\s*\d+[a-zA-Z]?\s*-\s*", "", a["nom"])[:48],
                    ", ".join(x for x in ("%d fixe%s" % (fixes, "s" if fixes > 1 else "") if fixes else "",
                                          "%d PTZ" % ptz if ptz else "") if x),
                    CATEGORIES[a["categorie"]], " / ".join(vpc), " / ".join(msq)[:30],
                    "Oui" if a["valide"] else "Non",
                    "%d/%d" % (sum(1 for v in a["vues"] if v.get("cone")), len(a["vues"]))])
    return out


def _tableau(c, page, cams, titre, sous, projet, pied, nm=lambda t: t):
    from reportlab.platypus import Table, TableStyle
    W, H = page
    entete = ["N", "Nom", "Vues", "Categorie", "Voie publique dans le champ", "Masques", "Categorie validee",
              "Angles dessines"]
    lignes = [[l[0], nm(l[1])] + l[2:] for l in lignes_tableau(cams)]
    par_page = 38
    for i in range(0, len(lignes), par_page):
        t = Table([entete] + lignes[i:i + par_page],
                  colWidths=[40, 300, 90, 90, 150, 140, 80, 80], repeatRows=1)
        t.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, 0), CH.BOLD, 7.5), ("FONT", (0, 1), (-1, -1), CH.REG, 7.5),
            ("BACKGROUND", (0, 0), (-1, 0), CH.NAVY), ("TEXTCOLOR", (0, 0), (-1, 0), CH.WHITE),
            ("TEXTCOLOR", (0, 1), (-1, -1), CH.NAVY), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [CH.GREY_ROW, CH.WHITE]),
            ("LINEBELOW", (0, 0), (-1, -1), 0.3, CH.LINE),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 2),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        _, h = t.wrap(W - 48, H)
        t.drawOn(c, 24, H - 50 - h)
        _cartouche(c, page, titre, sous, projet, pied)
        c.showPage()


def _couper(t, n):
    mots, lignes, cur = t.split(), [], ""
    for m in mots:
        if len(cur) + len(m) + 1 > n and cur:
            lignes.append(cur)
            cur = m
        else:
            cur = (cur + " " + m).strip()
    if cur:
        lignes.append(cur)
    return lignes
