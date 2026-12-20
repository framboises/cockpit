"""Planches des vues du dossier prefecture : une planche par vue (canal) des
cameras du perimetre circuit en service, dans la charte du dossier des
cameras (cameras_dossier.Doc : Barlow + Exo 2, bleu marine, logo, cartouche
"n/N PLANCHE"), demande de Ludo du 20/12/2026.

Chaque planche : vue micro (angle de vue de la vue, autres vues de
l'appareil en pointille, appareils voisins en gris), situation, captures
(derniere capture AVEC masques et derniere SANS masques quand elles
existent, sinon la derniere capture), identification SANS adresse IP, sans
preset ni usage (nom, site, secteur, type, categorie, voie publique dans le
champ, masques, GPS, Lambert 93), angle de vue, autres vues de l'appareil.

AUCUN appel reseau : fonds = orthophotos deja en cache disque
(uploads/tiles_cache/ign_ortho, remplies par le dossier des cameras) ; une
tuile absente laisse un fond gris. Captures = fichiers deja enregistres
(uploads/camera_snapshots). Jamais une vue de piste, meme incluse : sa
planche n'a pas de capture.
"""
import io
import math
import os
from datetime import datetime

from PIL import Image
from reportlab.lib.utils import ImageReader, simpleSplit

import cameras_dossier as CD
from cameras_dossier import (BLUE, GREY_BG, LINE, MARGIN, MONTHS, MUTED, NAVY, ORANGE, PAGE_H, PAGE_W, RED, TEAL,
                             WHITE, Doc, _logo, _poly, cardinal, cone_points, dest_point, dms, fit_view, lambert93,
                             scale_label)

from . import charte as CH
from . import modele as M

MICRO = (468, 250)
MACRO = (276, 150)
SHOT = (228, 128)          # deux captures cote a cote sous la vue micro (16/9)
PX = 1.6                   # pixels de fond de carte par point PDF (environ 115 dpi)
SHOT_MAX_PX = (560, 315)   # capture posee sur 228 x 128 pt : environ 175 dpi
QUALITE = {"shot": 60, "map": 55}
GRIS = (0x94 / 255, 0xA3 / 255, 0xB8 / 255)

CATEGORIES = {"voie_publique": "Voie publique", "exterieure": "Extérieure", "interieure": "Intérieure",
              "a_classer": "À classer"}
VOIE_CHAMP = {"oui": "Oui", "non": "Non", "masquee": "Masquée", "a_verifier": "À vérifier"}
MASQUES = {"a_refaire": "À refaire", "a_verifier": "À vérifier", "conforme": "Conformes", "sans_objet": "Sans objet"}


# ---------------------------------------------------------------- donnees
def _quand(chemin):
    try:
        return datetime.fromtimestamp(os.path.getmtime(chemin))
    except OSError:
        return None


def captures_de(rep_snap, camera_id, canal):
    """Fichiers deja enregistres d'un canal : derniere capture, derniere
    avec masques, derniere sans masques -> {cle: (chemin, datetime)}."""
    base = "%s_ch%d" % (camera_id, canal) if canal and canal != 1 else str(camera_id)
    out = {}
    for cle, suffixe in (("derniere", "_latest.jpg"), ("masque", "_masque.jpg"), ("sansmasque", "_sansmasque.jpg")):
        chemin = os.path.join(rep_snap, base + suffixe)
        if os.path.isfile(chemin):
            out[cle] = (chemin, _quand(chemin))
    return out


def emplacements_captures(caps):
    """Les deux emplacements de capture de la planche, TOUJOURS a gauche sans
    masques, a droite avec masques : [(libelle, chemin, date) ou (libelle,
    None, None)]. Aucune capture classee : la derniere capture a gauche,
    libellee "masques non releves" (son etat des masques est inconnu)."""
    m, s, d = caps.get("masque"), caps.get("sansmasque"), caps.get("derniere")
    gauche = ("Sans masques", s[0], s[1]) if s else ("Sans masques", None, None)
    droite = ("Avec masques", m[0], m[1]) if m else ("Avec masques", None, None)
    if not m and not s and d:
        gauche = (NON_RELEVES, d[0], d[1])
    return [gauche, droite]


NON_RELEVES = "Dernière capture, masques non relevés"


def items(cams, sect_de, rep_snap, pistes=()):
    """cams : production.cameras(src) (noms deja epures). -> une entree par
    vue, triee par appareil puis canal, reperee (12, ou 12.2 si l'appareil a
    plusieurs vues)."""
    vus = set()

    def nm(t):
        return M.developper(M.public(t), vus)
    from .plans import numero_court
    out, pris = [], set()
    for c in cams:
        vues = sorted(c["vues"], key=lambda v: (v.get("canal") or 1, M.naturel(v["nom"])))
        multi = len(vues) > 1
        reps = []
        for i, v in enumerate(vues):
            # Repere = numero propre de la vue (SeeTec numerote chaque vue), sinon appareil.rang
            r = numero_court(v["nom"]) if multi else c["numero"]
            if not r or r in pris:
                r = "%s.%d" % (c["numero"], i + 1) if multi else c["numero"]
            pris.add(r)
            reps.append(r)
        for i, v in enumerate(vues):
            piste = v.get("cle") in pistes
            caps = {} if piste else captures_de(rep_snap, c["id"], v.get("canal") or 1)
            out.append({
                "rep": reps[i], "appareil": c["id"], "numero": c["numero"], "camera": nm(c["nom"]),
                "vue": nm(v["nom"]), "multi": multi, "ptz": bool(v["ptz"]), "view": v.get("cone"),
                "lat": c.get("lat"), "lng": c.get("lng"), "site": c.get("site") or "",
                "secteur": nm(sect_de.get(c["id"], "")), "categorie": v["categorie"], "valide": v["valide"],
                "vpc": v.get("vpc"), "masques": v.get("masques"), "captures": emplacements_captures(caps),
                "freres": [{"rep": reps[j], "nom": nm(w["nom"]), "ptz": bool(w["ptz"]), "view": w.get("cone")}
                           for j, w in enumerate(vues) if j != i],
            })
    return out


# ---------------------------------------------------------------- fonds (cache seul)
def _lire_tuile(z, x, y):
    chemin = os.path.join(CD.TILE_DIR, str(z), str(x), "%d.jpg" % y)
    try:
        return Image.open(chemin).convert("RGB") if os.path.isfile(chemin) else None
    except OSError:
        return None


def _tuile_cache(z, x, y):
    """Tuile d'orthophoto du cache (scripts/vp_fonds.py --ortho le remplit),
    aucun telechargement ici. Absente : la tuile d'un zoom inferieur en cache,
    decoupee et agrandie (image moins fine plutot qu'un trou gris)."""
    img = _lire_tuile(z, x, y)
    if img is not None:
        return img
    for k in range(1, 5):
        p = _lire_tuile(z - k, x >> k, y >> k)
        if p is None:
            continue
        n = 1 << k
        cote = 256 / n
        ox, oy = (x % n) * cote, (y % n) * cote
        return p.crop((int(ox), int(oy), int(ox + cote), int(oy + cote))).resize((256, 256), Image.BICUBIC)
    return None


def tuiles_ortho(its):
    """Tuiles d'orthophoto des planches (vue micro, situation) -> {(z, x, y)}."""
    out = set()
    for it in its:
        if it.get("lat") is None:
            continue
        for v in (_vue_micro(it), _vue_macro(it)):
            out.update((z, x % 2 ** z, y) for (z, x, y) in v.tiles())
    return out


def _fond(vue, qualite):
    tuiles = {}
    for (z, x, y) in vue.tiles():
        k = (z, x % 2 ** z, y)
        if k not in tuiles:
            tuiles[k] = _tuile_cache(*k)
    vue.build(tuiles)
    buf = io.BytesIO()
    vue.image.save(buf, "JPEG", quality=qualite, optimize=True)
    buf.seek(0)
    vue._jpeg = ImageReader(buf)
    vue.image = None
    return vue


def _vue_micro(it):
    pts = [(it["lat"], it["lng"])]
    if it.get("view"):
        pts += cone_points(it["lat"], it["lng"], it["view"], steps=8)
        return fit_view(pts, MICRO[0] * PX, MICRO[1] * PX, min_extent_m=60, pad=0.08)
    return fit_view(pts, MICRO[0] * PX, MICRO[1] * PX, min_extent_m=140, pad=0.08)


def _vue_macro(it, w=MACRO[0], h=MACRO[1]):
    lat, lng = it["lat"], it["lng"]
    return fit_view([dest_point(lat, lng, a, 300) for a in (0, 90, 180, 270)], w * PX, h * PX, pad=0, max_z=17)


# ---------------------------------------------------------------- dessin
def _couleur(ptz):
    return ORANGE if ptz else TEAL


def _cone(d, proj, lat, lng, ptz, view, niveau):
    pts = [proj(a, b) for a, b in cone_points(lat, lng, view)]
    col = _couleur(ptz)
    if niveau == "principal":
        _poly(d.c, pts, col, col, 0.32, 1.2)
    elif niveau == "frere":
        _poly(d.c, pts, col, col, 0.10, 0.7, dash=(3, 2))
    else:
        _poly(d.c, pts, GRIS, GRIS, 0.12, 0.4)


def _pastille(d, proj, lat, lng, label=None, principal=False, sans_angle=False):
    c = d.c
    x, y = proj(lat, lng)
    r = 9 if principal else 4.2
    c.setFillColorRGB(*WHITE)
    c.circle(x, y, r + 1.4, stroke=0, fill=1)
    c.setFillColorRGB(*(NAVY if principal else GRIS))
    c.circle(x, y, r, stroke=0, fill=1)
    if sans_angle:
        c.setStrokeColorRGB(*RED)
        c.setLineWidth(1.2)
        c.circle(x, y, r + 3, stroke=1, fill=0)
    if label:
        from reportlab.pdfbase import pdfmetrics
        taille = 6.5 if principal else 4
        w = pdfmetrics.stringWidth(label, "Barlow-Bold", taille)
        if w > 2 * r - 1:
            taille = max(3.2, taille * (2 * r - 1) / w)
        d.text(x, y - taille * 0.38, label, "Barlow-Bold", taille, WHITE, "center")


def _image(chemin, qualite):
    try:
        img = Image.open(chemin).convert("RGB")
    except OSError:
        return None, None
    img.thumbnail(SHOT_MAX_PX, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=qualite, optimize=True)
    buf.seek(0)
    return ImageReader(buf), img.size


def _date(dt):
    return dt.strftime("%d/%m/%Y %H:%M") if dt else ""


class PlDoc(Doc):
    """Charte du dossier des cameras, textes du dossier de demande
    d'autorisation ; filigrane PROJET tant que la campagne n'est pas deposee."""

    def __init__(self, o):
        Doc.__init__(self, o)
        self.c.setSubject("Dossier de demande d'autorisation de vidéoprotection - planches des vues")
        self.c.setAuthor("Cockpit, module vidéoprotection")

    def new_page(self, mark=None):
        Doc.new_page(self, mark)
        if self.o.get("projet"):
            c = self.c
            c.saveState()
            c.setFillColorRGB(0.85, 0.1, 0.1)
            c.setFillAlpha(0.10)
            c.setFont("Barlow-Bold", 120)
            c.translate(PAGE_W / 2, PAGE_H / 2)
            c.rotate(25)
            c.drawCentredString(0, -40, "PROJET")
            c.restoreState()

    def cartouche(self, titre, echelle):
        c = self.c
        x, y, w, h = PAGE_W - MARGIN - 300, 34, 300, 86
        c.setFillColorRGB(*WHITE)
        c.setStrokeColorRGB(*NAVY)
        c.setLineWidth(0.8)
        c.rect(x, y, w, h, stroke=1, fill=1)
        c.drawImage(_logo(), x + 8, y + 12, 60, 60, mask="auto")
        tx = x + 76
        self.text(tx, y + h - 16, self.o["title"].upper()[:58], "Barlow-Bold", 7.6)
        self.text(tx, y + h - 27, self.o["subtitle"][:80], "Barlow-Regular", 5.6, MUTED)
        self.text(tx, y + h - 43, titre.upper()[:40], "Exo2-BoldItalic", 9.5, BLUE)
        self.text(tx, y + h - 57, "Échelle : %s  ·  %s" % (echelle, self.o["date"]), "Barlow-Regular", 6.2)
        self.para(tx, y + h - 70, "Cockpit, module vidéoprotection · angles de vue relevés sur la carte des caméras"
                  + (" · PROJET, non déposé" if self.o.get("projet") else ""),
                  w - 76 - 52, size=5, color=MUTED, leading=6.2, max_lines=2)
        c.setFillColorRGB(*NAVY)
        c.circle(x + w - 28, y + h / 2, 22, stroke=0, fill=1)
        self.text(x + w - 28, y + h / 2 + 1, "%d/%d" % (self.page_no, self.total), "Barlow-Bold", 10.5, WHITE, "center")
        self.text(x + w - 28, y + h / 2 - 9, "PLANCHE", "Barlow-Bold", 4.2, WHITE, "center")

    def cartouche_mini(self, titre):
        """Cartouche reduit (pages d'index) : une bande, sous le tableau."""
        c = self.c
        w, h = 300, MINI_H
        x, y = PAGE_W - MARGIN - w, 34
        c.setFillColorRGB(*NAVY)
        c.roundRect(x, y, w, h, 3, stroke=0, fill=1)
        c.drawImage(_logo(), x + 4, y + 3, h - 6, h - 6, mask="auto")
        self.text(x + h + 4, y + 8, ("%s · %s" % (titre, self.o["short"])).upper()[:60], "Barlow-Bold", 7, WHITE)
        self.text(x + w - 8, y + 8, "%d/%d" % (self.page_no, self.total), "Barlow-Bold", 8, WHITE, "right")


def _stats(its):
    return {"n": len(its), "app": len({i["appareil"] for i in its}), "ptz": sum(1 for i in its if i["ptz"]),
            "angle": sum(1 for i in its if i.get("view")), "pos": sum(1 for i in its if i.get("lat") is not None),
            "cap": sum(1 for i in its if any(x[1] for x in i["captures"])),
            "deux": sum(1 for i in its if all(x[1] for x in i["captures"]) and i["captures"][0][0] == "Sans masques")}


def page_couverture(d, its):
    c = d.c
    d.new_page()
    p = c.beginPath()
    p.moveTo(0, 0)
    p.lineTo(0, PAGE_H)
    p.lineTo(PAGE_W * 0.5, PAGE_H)
    p.lineTo(PAGE_W * 0.22, 0)
    p.close()
    c.setFillColorRGB(*GREY_BG)
    c.drawPath(p, stroke=0, fill=1)
    c.drawImage(_logo(), 64, PAGE_H - 255, 140, 140, mask="auto")
    y = PAGE_H - 330
    for ln in simpleSplit(d.o["title"].upper(), "Barlow-Bold", 28, 420)[:2]:
        d.text(64, y, ln, "Barlow-Bold", 28)
        y -= 30
    for ln in simpleSplit(d.o["subtitle"], "Exo2-BoldItalic", 13, 420)[:2]:
        d.text(64, y, ln, "Exo2-BoldItalic", 13, BLUE)
        y -= 17
    y -= 12
    s = _stats(its)
    for ln in ("%d vue(s) sur %d caméra(s) : %d PTZ, %d fixe(s)" % (s["n"], s["app"], s["ptz"], s["n"] - s["ptz"]),
               "%d angle(s) de vue dessiné(s), %d vue(s) sans angle" % (s["angle"], s["n"] - s["angle"]),
               "%d vue(s) avec au moins une capture, dont %d avec et sans masques" % (s["cap"], s["deux"])):
        d.text(64, y, ln, "Barlow-Regular", 9.5)
        y -= 15
    y -= 8
    d.para(64, y, "Une planche par vue (canal) des caméras du périmètre du circuit en service. Angle de vue = celui "
           "relevé sur la carte des caméras (position d'origine pour une PTZ). Captures déjà enregistrées : aucune "
           "caméra n'a été sollicitée pour ce document. Fonds : orthophotographie IGN.", 420, size=7, color=MUTED)
    x = PAGE_W * 0.56
    y = PAGE_H - 150
    d.text(x, y, "SOMMAIRE", "Barlow-Bold", 10)
    y -= 26
    for i, (t, pg) in enumerate((("Index des vues", d.o["marks"]["index"]),
                                 ("Planches des %d vues" % s["n"], d.o["marks"]["items"])), 1):
        c.setFillColorRGB(*NAVY)
        c.circle(x + 6, y + 3, 6, stroke=0, fill=1)
        d.text(x + 6, y + 0.8, str(i), "Barlow-Bold", 6.5, WHITE, "center")
        c.setStrokeColorRGB(*TEAL)
        c.setLineWidth(0.8)
        c.line(x + 13, y + 3, x + 38, y + 3)
        d.text(x + 46, y, t, "Barlow-Regular", 8.5)
        d.text(x + 300, y, "planche %d" % pg, "Barlow-Regular", 7, MUTED, "right")
        y -= 20
    d._swoosh()


INDEX_HAUT = PAGE_H - 82
MINI_H = 22                # cartouche reduit des pages d'index
INDEX_BAS = 34 + MINI_H + 10
INDEX_TAILLE, INDEX_RANG = 7, 13


def _cols_index():
    W = PAGE_W - 2 * MARGIN - 12
    fixe = 40 + 40 + 120 + 150 + 80 + 110 + 50
    return [("Rep.", 40, "left"), ("Caméra / vue", W - fixe, "left"), ("Type", 40, "left"), ("Site", 120, "left"),
            ("Secteur", 150, "left"), ("Catégorie", 80, "left"), ("Captures", 110, "left"), ("Planche", 50, "center")]


def _ligne_index(it, page):
    caps = [x for x in it["captures"] if x[1]]
    return (it["rep"], titre_vue(it), "PTZ" if it["ptz"] else "Fixe", it["site"] or "–", it["secteur"] or "–",
            CATEGORIES.get(it["categorie"], "?"),
            " + ".join("dernière" if x[0] == NON_RELEVES else x[0].lower() for x in caps) or "aucune", str(page))


def index_morceaux(its):
    """Decoupe de l'index d'apres la hauteur REELLE des lignes (un nom long
    passe sur deux lignes) : le tableau s'arrete au-dessus du cartouche."""
    cols = _cols_index()
    dispo = INDEX_HAUT - INDEX_BAS - INDEX_RANG
    morceaux, cur, h = [], [], 0
    for it in its:
        row = _ligne_index(it, "000")
        n = max(len(simpleSplit(str(v), "Barlow-Regular", INDEX_TAILLE, w - 8) or [""]) for v, (_, w, _) in zip(row, cols))
        rh = INDEX_RANG + (n - 1) * INDEX_TAILLE * 1.25
        if cur and h + rh > dispo:
            morceaux.append(cur)
            cur, h = [], 0
        cur.append(it)
        h += rh
    return morceaux + [cur] if cur or not morceaux else morceaux


def pages_index(d, its, morceaux):
    x = MARGIN + 6
    cols = _cols_index()
    for k, m in enumerate(morceaux):
        d.new_page("index")
        d.frame("Index des vues" + (" (%d/%d)" % (k + 1, len(morceaux)) if len(morceaux) > 1 else ""))
        d.table(x, INDEX_HAUT, cols, [_ligne_index(it, it["page"]) for it in m], size=INDEX_TAILLE, row_h=INDEX_RANG,
                zebra=0)
        d.cartouche_mini("Index des vues")


def titre_vue(it):
    nom = it["vue"] if it["multi"] else it["camera"]
    return nom if nom.startswith(it["rep"]) else "%s · %s" % (it["rep"], nom)


def page_vue(d, it, voisins):
    d.new_page("items")
    d.frame(titre_vue(it)[:70])
    x0, haut = MARGIN + 6, PAGE_H - 82
    q = QUALITE
    echelle = "–"
    place = it.get("lat") is not None
    if place:
        vm = _fond(_vue_micro(it), q["map"])
        proches = [v for v in voisins if v["appareil"] != it["appareil"]
                   and M.distance_m((v["lat"], v["lng"]), (it["lat"], it["lng"])) < 1500]

        def micro(proj, k):
            for v in proches:
                px, py = vm.px(v["lat"], v["lng"])
                if -40 <= px <= vm.w + 40 and -40 <= py <= vm.h + 40:
                    for ptz, view in v["vues"]:
                        _cone(d, proj, v["lat"], v["lng"], ptz, view, "autre")
                    _pastille(d, proj, v["lat"], v["lng"], label=v["numero"])
            for f in it["freres"]:
                if f.get("view"):
                    _cone(d, proj, it["lat"], it["lng"], f["ptz"], f["view"], "frere")
            if it.get("view"):
                _cone(d, proj, it["lat"], it["lng"], it["ptz"], it["view"], "principal")
            _pastille(d, proj, it["lat"], it["lng"], label=it["numero"], principal=True, sans_angle=not it.get("view"))

        def macro(proj, k):
            # Situation : la seule camera de la planche (les voisines la rendaient illisible)
            x, y = proj(it["lat"], it["lng"])
            d.c.setStrokeColorRGB(*RED)
            d.c.setLineWidth(1.4)
            d.c.circle(x, y, 12, stroke=1, fill=0)
            _pastille(d, proj, it["lat"], it["lng"], principal=True)
        d.label(x0, haut, "Vue micro – %s — éch. %s" % ("position et angle de vue d'origine" if it["ptz"]
                                                         else "position et angle de vue", scale_label(vm, MICRO[0])))
        d.map(vm, x0, haut - 8 - MICRO[1], MICRO[0], MICRO[1], micro)
        echelle = scale_label(vm, MICRO[0])
    else:
        d.label(x0, haut, "Vue micro – position et angle de vue")
        d.c.setFillColorRGB(*GREY_BG)
        d.c.rect(x0, haut - 8 - MICRO[1], MICRO[0], MICRO[1], stroke=0, fill=1)
        d.text(x0 + MICRO[0] / 2, haut - 8 - MICRO[1] / 2, "Caméra sans position sur la carte", "Barlow-Medium", 9,
               MUTED, "center")
    # Captures : TOUJOURS sans masques a gauche, avec masques a droite, date de chaque capture
    yb = haut - 8 - MICRO[1] - 18
    for k, (lib, chemin, quand) in enumerate(it["captures"]):
        sx = x0 + k * (SHOT[0] + 12)
        inconnu = lib == NON_RELEVES
        d.label(sx, yb, lib)
        sy = yb - 8 - SHOT[1]
        d.c.setFillColorRGB(*GREY_BG)
        d.c.rect(sx, sy, SHOT[0], SHOT[1], stroke=0, fill=1)
        img, taille = _image(chemin, q["shot"]) if chemin else (None, None)
        if img:
            r = min(SHOT[0] / taille[0], SHOT[1] / taille[1])
            iw, ih = taille[0] * r, taille[1] * r
            d.c.drawImage(img, sx + (SHOT[0] - iw) / 2, sy + (SHOT[1] - ih) / 2, iw, ih)
        else:
            d.text(sx + SHOT[0] / 2, sy + SHOT[1] / 2 + 2, "Aucune capture %s enregistrée" % lib.lower(),
                   "Barlow-Medium", 8, MUTED, "center")
            d.text(sx + SHOT[0] / 2, sy + SHOT[1] / 2 - 9, "Enregistrée à la prochaine bascule des masques "
                   "(page Caméras)", "Barlow-Regular", 6, MUTED, "center")
        # Pastille sur l'image : on voit d'un coup d'oeil de quelle capture il s'agit
        badge = "MASQUES NON RELEVÉS" if inconnu else lib.upper()
        coul = ORANGE if inconnu else (RED if k == 0 else TEAL)
        from reportlab.pdfbase import pdfmetrics
        bw = pdfmetrics.stringWidth(badge, "Barlow-Bold", 6.5) + 10
        d.c.setFillColorRGB(*coul)
        d.c.roundRect(sx + 5, sy + SHOT[1] - 17, bw, 12, 3, stroke=0, fill=1)
        d.text(sx + 10, sy + SHOT[1] - 13.5, badge, "Barlow-Bold", 6.5, WHITE)
        d.c.setStrokeColorRGB(*LINE)
        d.c.setLineWidth(0.6)
        d.c.rect(sx, sy, SHOT[0], SHOT[1], stroke=1, fill=0)
        d.text(sx, sy - 9, ("Capture du %s" % _date(quand).replace(" ", " à ")) if quand else "Pas de capture",
               "Barlow-SemiBold", 7, NAVY)
    if it["ptz"]:
        d.text(x0, yb - 8 - SHOT[1] - 18, "Vue au moment de la capture : une caméra PTZ n'est pas forcément sur sa "
               "position d'origine.", "Barlow-Regular", 5.2, MUTED)
    # Colonne de droite
    rx = x0 + MICRO[0] + 26
    rw = PAGE_W - MARGIN - rx - 6
    ry = d.section(rx, haut, "Identification")
    cat = CATEGORIES.get(it["categorie"], "?") + ("" if it["valide"] else " (à valider)")
    lignes = [("Repère", "%s – vue %s" % (it["rep"], "PTZ" if it["ptz"] else "fixe")), ("Caméra", it["camera"])]
    if it["multi"]:
        lignes.append(("Vue", it["vue"]))
    lignes += [("Site", it["site"] or "–"), ("Secteur", it["secteur"] or "–"), ("Catégorie", cat),
               ("Voie publique", (VOIE_CHAMP[it["vpc"]] + " (dans le champ)") if it.get("vpc") in VOIE_CHAMP
                else "non renseignée"),
               ("Masques", MASQUES.get(it.get("masques"), "–"))]
    if place:
        X, Y = lambert93(it["lat"], it["lng"])
        fmt = lambda v: format(round(v, 1), ",.1f").replace(",", " ").replace(".", ",")
        lignes += [("GPS (WGS84)", "%.6f N  %.6f E" % (it["lat"], it["lng"])),
                   ("", "%s  %s" % (dms(it["lat"], "N", "S"), dms(it["lng"], "E", "O"))),
                   ("Lambert 93", "X %s  Y %s" % (fmt(X), fmt(Y)))]
    else:
        lignes.append(("Position", "non renseignée"))
    ry = d.table(rx, ry, [("", 78, "left"), ("", rw - 78, "left")], lignes, size=7.2, row_h=12.5, head=False)
    ry = d.section(rx, ry - 12, "Position d'origine" if it["ptz"] else "Angle de vue")
    v = it.get("view")
    if v:
        ry = d.table(rx, ry, [("", 78, "left"), ("", rw - 78, "left")],
                     [("Direction", "%d° %s (azimut depuis le nord)" % (round(v["az"]) % 360, cardinal(v["az"]))),
                      ("Ouverture / portée", "%d° – %d m" % (round(v.get("fov", 0)), round(v.get("range", 0))))],
                     size=7.2, row_h=12.5, head=False)
    else:
        ry = d.para(rx, ry, "Angle de vue non dessiné.", rw, size=7.4, color=RED) - 2
    if it["freres"]:
        ry = d.section(rx, ry - 12, "Autres vues de l'appareil")
        for f in it["freres"][:5]:
            col = _couleur(f["ptz"])
            d.c.setFillColorRGB(*col)
            d.c.roundRect(rx, ry - 2.5, 30, 9.5, 2, stroke=0, fill=1)
            d.text(rx + 15, ry, "PTZ" if f["ptz"] else "Fixe", "Barlow-Bold", 6.2, WHITE, "center")
            d.text(rx + 36, ry, (simpleSplit(f["nom"], "Barlow-Regular", 7, rw - 100) or [""])[0], "Barlow-Regular", 7)
            d.text(rx + rw, ry, "planche %s" % f["page"], "Barlow-Regular", 6.6, BLUE, "right")
            ry -= 11
        if len(it["freres"]) > 5:
            d.text(rx, ry, "… et %d autre(s)" % (len(it["freres"]) - 5), "Barlow-Regular", 6.6, MUTED)
            ry -= 11
    # Situation : dans la place libre au-dessus du cartouche
    h = min(MACRO[1], ry - 22 - 130)
    if place and h >= 70:
        w = min(MACRO[0], rw)
        vM = _fond(_vue_macro(it, w, h), q["map"])
        d.label(rx, ry - 10, "Situation — éch. %s" % scale_label(vM, w))
        d.map(vM, rx, ry - 18 - h, w, h, macro, scale=False)
    d.cartouche("Planche %s" % it["rep"], echelle)


def rendre(its, sortie, titre, sous_titre, projet):
    """Planches des vues dans sortie (PDF A4 paysage). -> {pages}"""
    CH.polices()
    now = datetime.now()
    morceaux = index_morceaux(its)
    n_index = len(morceaux)
    o = {"title": titre[:90], "subtitle": sous_titre[:120], "indice": "A", "phase": "Dossier",
         "date": now.strftime("%d/%m/%Y"), "month": "%s %d" % (MONTHS[now.month - 1], now.year),
         "author_line": "Cockpit, module vidéoprotection", "short": "Planches des vues", "projet": projet,
         "marks": {"index": 2, "items": 2 + n_index}}
    page_de = {}
    for i, it in enumerate(its):
        it["page"] = 2 + n_index + i
        page_de[(it["appareil"], it["rep"])] = it["page"]
    for it in its:
        for f in it["freres"]:
            f["page"] = page_de.get((it["appareil"], f["rep"]), "")
    voisins = {}
    for it in its:
        if it.get("lat") is None:
            continue
        v = voisins.setdefault(it["appareil"], {"appareil": it["appareil"], "numero": it["numero"], "lat": it["lat"],
                                                "lng": it["lng"], "vues": []})
        if it.get("view"):
            v["vues"].append((it["ptz"], it["view"]))
    d = PlDoc(o)
    d.total = 1 + n_index + len(its)
    page_couverture(d, its)
    pages_index(d, its, morceaux)
    for it in its:
        page_vue(d, it, list(voisins.values()))
    d.c.showPage()
    d.c.save()
    with open(sortie, "wb") as s:
        s.write(d.buf.getvalue())
    return {"pages": d.total}
