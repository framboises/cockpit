# cameras_releve_dossier.py -- Dossier des cameras existantes (releve des vues)
#
# PDF A4 paysage, charte du dossier de planification des travaux
# (cameras_dossier.py : Barlow + Exo2, bleu marine, cartouche numerote) :
# couverture (avec les filtres retenus), plan d'ensemble, index, puis une
# planche par VUE (canal) : la plupart des appareils ont une vue PTZ et 1 a 4
# vues fixes. Chaque planche : vue micro (angle de vue dessine sur la carte de
# la page Cameras, les autres vues de l'appareil en clair), situation,
# derniere capture du canal, identification (IP, modele, GPS, Lambert 93) et,
# pour une vue PTZ, ses presets de vue (numero et nom, lus sans la faire
# bouger).
#
# Donnees preparees par cameras.py (_run_rel_job) : ce module ne contacte
# jamais une camera. Regles : docs/claude/cameras.md, section "Dossier des
# cameras".
import io
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from PIL import Image
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfbase import pdfmetrics

from cameras_dossier import (
    BLUE, GREY_BG, LINE, MARGIN, MONTHS, MUTED, NAVY, ORANGE, PAGE_H, PAGE_W, PARIS, RED, TEAL, WHITE,
    TILE_WORKERS, Doc, _logo, _poly, _register_fonts, _tile, cardinal, cone_points, dest_point, distance_m,
    dms, fit_view, lambert93, scale_label,
)

MICRO = (468, 262)    # vue micro (points PDF)
MACRO = (163, 165)    # vue macro, a cote de la capture
SHOT = (293, 165)     # derniere capture (16/9)
OVERVIEW = (470, 418)
COVER_MAP = (360, 220)
PX = 2.0              # pixels de fond de carte par point PDF
SITE_CENTER = (47.938561, 0.224318)  # circuit : cadrage du plan d'ensemble (comme la carte de la page)
SITE_RADIUS_M = 30000
INDEX_ROWS = 26       # lignes de l'index par planche
SHOT_MAX_PX = (800, 450)
# Qualite JPEG (captures, fonds de carte) : un peu plus compresse au-dela de
# BIG_DOSSIER planches (toutes les vues : pres de 500)
QUALITY = {"shot": 72, "map": 68}
QUALITY_BIG = {"shot": 64, "map": 60}
BIG_DOSSIER = 200
GREY_PIN = (0x94 / 255, 0xA3 / 255, 0xB8 / 255)

PRESET_STATE = {
    "ok": "Lus sur la caméra le %s",
    "stale": "Caméra injoignable : dernier relevé du %s",
    "none": "Caméra injoignable, aucun relevé antérieur",
    "nocontrol": "Non lus : %s",
}
OPTICS_LABEL = {"mobile": "PTZ", "fixe": "Fixe"}


def _color(optics):
    return ORANGE if optics == "mobile" else TEAL


class RelDoc(Doc):
    def __init__(self, opts):
        Doc.__init__(self, opts)
        self.c.setSubject("Relevé des vues des caméras")

    def cartouche(self, planche_title, scale):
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
        self.text(tx, y + h - 43, planche_title.upper()[:40], "Exo2-BoldItalic", 9.5, BLUE)
        self.text(tx, y + h - 57, "Échelle : %s  ·  %s  ·  Indice %s" % (scale, self.o["date"], self.o["indice"]),
                  "Barlow-Regular", 6.2)
        self.para(tx, y + h - 70, "Établi par %s · relevé Cockpit (angles de vue de la carte de la page Caméras, "
                  "presets lus sur les caméras)" % self.o["author_line"],
                  w - 76 - 52, size=5, color=MUTED, leading=6.2, max_lines=2)
        c.setFillColorRGB(*NAVY)
        c.circle(x + w - 28, y + h / 2, 22, stroke=0, fill=1)
        self.text(x + w - 28, y + h / 2 + 1, "%d/%d" % (self.page_no, self.total), "Barlow-Bold", 10.5, WHITE, "center")
        self.text(x + w - 28, y + h / 2 - 9, "PLANCHE", "Barlow-Bold", 4.2, WHITE, "center")


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------
def _fmt_dt(dt):
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(PARIS).strftime("%d/%m/%Y %H:%M")


def _plural(n, word, suffix="s"):
    return "%d %s%s" % (n, word, suffix if n > 1 else "")


def _on_site(it):
    return it.get("lat") is not None and distance_m(it["lat"], it["lng"], *SITE_CENTER) < SITE_RADIUS_M


def _devices(items):
    """Appareils du dossier (une pastille par appareil sur les cartes) et
    toutes leurs vues dessinees, dans le dossier ou non."""
    out = {}
    for it in items:
        dv = out.get(it["cam_id"])
        if dv is None:
            views = [(it["optics"], it["view"])] + [(s["optics"], s["view"]) for s in it["siblings"]]
            dv = out[it["cam_id"]] = {"cam_id": it["cam_id"], "dev": it["dev"], "lat": it["lat"], "lng": it["lng"],
                                      "views": [(o, v) for o, v in views if v], "items": []}
        dv["items"].append(it)
    return list(out.values())


def _shot_reader(path, quality):
    """Derniere capture reduite (JPEG) : le PDF reste raisonnable sur des
    centaines de planches."""
    try:
        img = Image.open(path).convert("RGB")
    except OSError:
        return None, None
    img.thumbnail(SHOT_MAX_PX, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    buf.seek(0)
    return ImageReader(buf), img.size


def _micro_view(it):
    lat, lng = it["lat"], it["lng"]
    ext = [(lat, lng)]
    if it.get("view"):
        ext += cone_points(lat, lng, it["view"], steps=8)
        return fit_view(ext, MICRO[0] * PX, MICRO[1] * PX, min_extent_m=60, pad=0.08)
    return fit_view(ext, MICRO[0] * PX, MICRO[1] * PX, min_extent_m=140, pad=0.08)


def _macro_view(it):
    lat, lng = it["lat"], it["lng"]
    return fit_view([dest_point(lat, lng, 0, 300), dest_point(lat, lng, 180, 300),
                     dest_point(lat, lng, 90, 300), dest_point(lat, lng, 270, 300)],
                    MACRO[0] * PX, MACRO[1] * PX, pad=0, max_z=17)


def _build(view, quality):
    """Fond de carte d'une vue (tuiles relues dans le cache disque), en JPEG
    plus compresse que le dossier travaux."""
    tiles = {}
    for (z, x, y) in view.tiles():
        k = (z, x % 2 ** z, y)
        tiles[k] = _tile(*k)
    view.build(tiles)
    buf = io.BytesIO()
    view.image.save(buf, "JPEG", quality=quality, optimize=True)
    buf.seek(0)
    view._jpeg = ImageReader(buf)
    view.image = None
    return view


def prefetch_tiles(items, overview_pts, progress=None):
    """Telecharge en parallele toutes les tuiles du dossier dans le cache
    disque (sans les garder en memoire)."""
    views = []
    if overview_pts:
        views += [fit_view(overview_pts, OVERVIEW[0] * PX, OVERVIEW[1] * PX, min_extent_m=200, max_z=18),
                  fit_view(overview_pts, COVER_MAP[0] * PX, COVER_MAP[1] * PX, min_extent_m=200, max_z=18)]
    for it in items:
        if it.get("lat") is not None:
            views += [_micro_view(it), _macro_view(it)]
    keys = sorted({(z, x % 2 ** z, y) for v in views for (z, x, y) in v.tiles()})
    done = [0]

    def one(k):
        _tile(*k)
        done[0] += 1
        if progress and done[0] % 50 == 0:
            progress(done[0], len(keys))
    with ThreadPoolExecutor(max_workers=TILE_WORKERS) as pool:
        list(pool.map(one, keys))
    return len(keys)


def draw_cone(d, proj, lat, lng, optics, view, level):
    """level : main (vue de la planche), sib (autre vue du meme appareil),
    other (autre appareil), plan (plan d'ensemble)."""
    pts = [proj(a, b) for a, b in cone_points(lat, lng, view)]
    col = _color(optics)
    if level == "main":
        _poly(d.c, pts, col, col, 0.32, 1.2)
    elif level == "sib":
        _poly(d.c, pts, col, col, 0.10, 0.7, dash=(3, 2))
    elif level == "plan":
        _poly(d.c, pts, col, col, 0.22, 0.4)
    else:
        _poly(d.c, pts, GREY_PIN, GREY_PIN, 0.12, 0.4)


def draw_pin(d, proj, lat, lng, label=None, kind="other", todo=False):
    """Pastille d'un appareil : main (planche), strong (plans d'ensemble),
    other (voisin, gris). Anneau rouge : angle de vue pas encore dessine."""
    c = d.c
    x, y = proj(lat, lng)
    r = {"main": 9, "strong": 5}.get(kind, 4.2)
    c.setFillColorRGB(*WHITE)
    c.circle(x, y, r + 1.4, stroke=0, fill=1)
    c.setFillColorRGB(*(NAVY if kind in ("main", "strong") else GREY_PIN))
    c.circle(x, y, r, stroke=0, fill=1)
    if todo:
        c.setStrokeColorRGB(*RED)
        c.setLineWidth(1.2 if kind == "main" else 0.8)
        c.circle(x, y, r + 3, stroke=1, fill=0)
    if label:
        size = {"main": 6.5, "strong": 4.6}.get(kind, 4)
        if pdfmetrics.stringWidth(label, "Barlow-Bold", size) > 2 * r - 1:
            size = max(3.2, size * (2 * r - 1) / pdfmetrics.stringWidth(label, "Barlow-Bold", size))
        d.text(x, y - size * 0.38, label, "Barlow-Bold", size, WHITE, "center")


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def _stats(items):
    n = len(items)
    n_ptz = sum(1 for it in items if it["mobile"])
    n_fix = sum(1 for it in items if it["optics"] == "fixe")
    return {
        "n": n, "ptz": n_ptz, "fixe": n_fix, "devices": len({it["cam_id"] for it in items}),
        "view": sum(1 for it in items if it.get("view")),
        "pos": sum(1 for it in items if it.get("lat") is not None),
        "presets": sum(len(it["presets"]) for it in items),
        "read": sum(1 for it in items if it["mobile"] and it["presets_state"] == "ok"),
        "shot": sum(1 for it in items if it.get("snap_path")),
        "fresh": sum(1 for it in items if it.get("snap_fresh")),
    }


def page_cover(d, items, ov, devs):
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
    c.drawImage(_logo(), MARGIN, PAGE_H - 70, 40, 40, mask="auto")
    c.setStrokeColorRGB(*NAVY)
    c.setLineWidth(0.8)
    c.line(MARGIN + 50, PAGE_H - 50, MARGIN + 75, PAGE_H - 50)
    d.text(MARGIN + 82, PAGE_H - 54, "DOSSIER DES CAMÉRAS", "Barlow-Bold", 11)
    sub = "RELEVÉ · INDICE %s · %s" % (d.o["indice"], d.o["month"].upper())
    d.text(MARGIN + 270, PAGE_H - 54, sub, "Barlow-Regular", 6.5, MUTED)
    c.line(MARGIN + 270 + pdfmetrics.stringWidth(sub, "Barlow-Regular", 6.5) + 12, PAGE_H - 50, PAGE_W - MARGIN - 10, PAGE_H - 50)
    c.drawImage(_logo(), 64, PAGE_H - 255, 140, 140, mask="auto")
    y = PAGE_H - 330
    for ln in simpleSplit(d.o["title"].upper(), "Barlow-Bold", 30, 380)[:2]:
        d.text(64, y, ln, "Barlow-Bold", 30)
        y -= 32
    y -= 2
    for ln in simpleSplit(d.o["subtitle"], "Exo2-BoldItalic", 13, 380)[:2]:
        d.text(64, y, ln, "Exo2-BoldItalic", 13, BLUE)
        y -= 17
    y -= 10
    s = _stats(items)
    lines = ["%s sur %s (fiches 1 à %d)" % (_plural(s["n"], "vue"), _plural(s["devices"], "appareil"), s["devices"]),
             "%d PTZ, %s" % (s["ptz"], _plural(s["fixe"], "fixe")),
             "%d angle%s de vue dessiné%s, %d sans angle de vue" % (s["view"], "s" if s["view"] > 1 else "",
                                                                   "s" if s["view"] > 1 else "", s["n"] - s["view"])]
    if s["ptz"]:
        lines.append("%s de vue au total ; %d PTZ lue%s ce jour" % (_plural(s["presets"], "preset"), s["read"],
                                                                  "s" if s["read"] > 1 else ""))
    lines.append("%d vue%s avec une capture%s" % (s["shot"], "s" if s["shot"] > 1 else "",
                                                 " (%d prise%s pour ce dossier)" % (s["fresh"], "s" if s["fresh"] > 1 else "")
                                                 if s["fresh"] else ""))
    for ln in lines:
        d.text(64, y, ln, "Barlow-Regular", 9.5)
        y -= 15
    y -= 4
    y = d.para(64, y, "Sélection : %s" % d.o["filters_text"], 380, size=7.4, color=BLUE, max_lines=4)
    y -= 12
    d.text(64, y, "Établi par %s" % d.o["author_line"], "Barlow-Regular", 8)
    d.para(64, y - 12, "Angle de vue = celui dessiné sur la carte de la page Caméras (position d'origine pour une PTZ). "
           "Presets lus sur les caméras sans les faire bouger ; jamais les caméras de piste.", 380,
           size=5.6, color=MUTED, max_lines=2)
    mx, mw, mh = PAGE_W * 0.53, COVER_MAP[0], COVER_MAP[1]
    my = PAGE_H - 110 - mh
    if ov is not None:
        v = _build(ov["cover"], d.o["q"]["map"])
        d.map(v, mx, my, mw, mh, lambda proj, k: [draw_pin(d, proj, dv["lat"], dv["lng"], kind="strong")
                                                  for dv in devs if _on_site(dv)],
              north=False, scale=False)
        d.text(mx + 4, my + mh - 11, "PLAN D'ENSEMBLE – CAMÉRAS", "Barlow-Bold", 5.8, WHITE)
        d.text(mx, my - 12, "Appareils du dossier – orthophoto IGN", "Barlow-Regular", 5.6, MUTED)
    y = my - 50
    d.text(mx, y, "SOMMAIRE", "Barlow-Bold", 10)
    y -= 26
    mk = d.o["marks"]
    toc = [("Plan d'ensemble", mk["overview"]), ("Index des vues", mk["index"]),
           ("Fiches des %s" % _plural(s["n"], "vue"), mk["items"])]
    for i, (t, pg) in enumerate(toc, 1):
        c.setFillColorRGB(*NAVY)
        c.circle(mx + 6, y + 3, 6, stroke=0, fill=1)
        d.text(mx + 6, y + 0.8, str(i), "Barlow-Bold", 6.5, WHITE, "center")
        c.setStrokeColorRGB(*TEAL)
        c.setLineWidth(0.8)
        c.line(mx + 13, y + 3, mx + 38, y + 3)
        d.text(mx + 46, y, t, "Barlow-Regular", 8.5)
        d.text(mx + 330, y, "planche %d" % pg, "Barlow-Regular", 7, MUTED, "right")
        y -= 20
    d._swoosh()


def legend(d, x, y):
    c = d.c
    y = d.section(x, y, "Légende")
    rows = [("pin", "appareil (numéro de fiche ; vue n° appareil.canal)"),
            ("ptz", "vue PTZ : position d'origine (direction, ouverture, portée)"),
            ("fixe", "vue fixe : angle de vue"),
            ("sib", "autre vue du même appareil (fiches)"),
            ("todo", "angle de vue pas encore dessiné")]
    for kind, txt in rows:
        cx, cy = x + 8, y + 3
        tri = [(cx - 7, cy - 4), (cx + 7, cy - 4), (cx, cy + 5)]
        if kind == "pin":
            c.setFillColorRGB(*NAVY)
            c.circle(cx, cy, 5, stroke=0, fill=1)
        elif kind in ("ptz", "fixe"):
            col = ORANGE if kind == "ptz" else TEAL
            _poly(c, tri, col, col, 0.3, 0.6)
        elif kind == "sib":
            _poly(c, tri, TEAL, TEAL, 0.1, 0.6, dash=(3, 2))
        else:
            c.setFillColorRGB(*NAVY)
            c.circle(cx, cy, 3.5, stroke=0, fill=1)
            c.setStrokeColorRGB(*RED)
            c.setLineWidth(1)
            c.circle(cx, cy, 6, stroke=1, fill=0)
        d.text(x + 22, y, txt, "Barlow-Regular", 7.6)
        y -= 14
    return y - 4


def page_overview(d, items, ov, devs):
    d.new_page("overview")
    d.frame("Plan d'ensemble")
    x, y = MARGIN + 6, PAGE_H - 90 - OVERVIEW[1]
    rx = x + OVERVIEW[0] + 26
    if ov is not None:
        v = _build(ov["overview"], d.o["q"]["map"])
        d.label(x, PAGE_H - 82, "Plan d'ensemble – appareils du dossier — éch. %s" % scale_label(v, OVERVIEW[0]))

        def draw(proj, k):
            on = [it for it in items if _on_site(it)]
            for it in on:
                if it.get("view"):
                    draw_cone(d, proj, it["lat"], it["lng"], it["optics"], it["view"], "plan")
            for dv in devs:
                if _on_site(dv):
                    draw_pin(d, proj, dv["lat"], dv["lng"], label=str(dv["dev"]), kind="strong")
        d.map(v, x, y, OVERVIEW[0], OVERVIEW[1], draw)
        scale = scale_label(v, OVERVIEW[0])
    else:
        d.text(x, PAGE_H - 120, "Aucune caméra du dossier placée sur la carte.", "Barlow-Regular", 9, MUTED)
        scale = "–"
    ry = legend(d, rx, PAGE_H - 90)
    ry = d.section(rx, ry - 4, "En chiffres")
    rw = PAGE_W - MARGIN - 6 - rx
    s = _stats(items)
    by_brand = {}
    for it in items:
        by_brand[it["brand"]] = by_brand.get(it["brand"], 0) + 1
    rows = [("Vues (fiches)", str(s["n"])), ("Appareils", str(s["devices"])),
            ("Vues PTZ / fixes", "%d / %d" % (s["ptz"], s["fixe"])),
            ("Angle de vue dessiné", str(s["view"]))]
    if s["ptz"]:
        rows.append(("Presets de vue (total)", str(s["presets"])))
    rows += [("Marque : %s" % b, _plural(n, "vue")) for b, n in sorted(by_brand.items(), key=lambda x: -x[1])[:6]]
    off = [dv for dv in devs if dv.get("lat") is not None and not _on_site(dv)]
    if off:
        rows.append(("Hors du site (non tracés)", ", ".join(str(dv["dev"]) for dv in off)[:60]))
    unplaced = [dv for dv in devs if dv.get("lat") is None]
    if unplaced:
        rows.append(("Sans position", ", ".join(str(dv["dev"]) for dv in unplaced)[:60]))
    d.table(rx, ry, [("", rw - 80, "left"), ("", 80, "right")], rows, size=7.4, row_h=13, head=False)
    d.cartouche("Plan d'ensemble", scale)


def pages_index(d, items):
    x = MARGIN + 6
    W = PAGE_W - 2 * MARGIN - 12
    fixed = 34 + 38 + 86 + 110 + 66 + 44 + 82 + 44
    cols = [("Rep.", 34, "left"), ("Caméra", W - fixed, "left"), ("Vue", 38, "left"), ("Adresse", 86, "left"),
            ("Site", 110, "left"), ("Direction", 66, "left"), ("Presets", 44, "center"), ("Dernière capture", 82, "left"),
            ("Planche", 44, "center")]
    pages = [items[i:i + INDEX_ROWS] for i in range(0, len(items), INDEX_ROWS)] or [[]]
    first = None
    for k, chunk in enumerate(pages):
        d.new_page("index")
        first = first or d.page_no
        d.frame("Index des vues" + (" (%d/%d)" % (k + 1, len(pages)) if len(pages) > 1 else ""))
        rows = []
        for it in chunk:
            v = it.get("view")
            rows.append((it["rep"], it["title"], OPTICS_LABEL.get(it["optics"], "?"), it["ip"], it.get("site") or "–",
                         "%d° %s" % (round(v["az"]) % 360, cardinal(v["az"])) if v else "à dessiner",
                         str(len(it["presets"])) if it["mobile"] and it["presets_state"] != "nocontrol" else "–",
                         _fmt_dt(it.get("snap_at")) or "aucune", str(it["page"])))
        # Le tableau s'arrete au-dessus du cartouche (bas a droite)
        d.table(x, PAGE_H - 82, cols, rows, size=7, row_h=13)
        d.cartouche("Index des vues", "–")
    return first


def _preset_lines(d, x, y, w, presets, y_min):
    """Presets en deux colonnes ; renvoie le nombre affiche."""
    col_w = (w - 10) / 2
    row_h = 10.5
    per_col = max(1, int((y - y_min) / row_h))
    shown = presets[:per_col * 2]
    if len(presets) > len(shown):
        shown = presets[:per_col * 2 - 1]
    for i, p in enumerate(shown):
        cx = x + (i // per_col) * (col_w + 10)
        cy = y - (i % per_col) * row_h
        d.c.setFillColorRGB(*NAVY)
        d.c.roundRect(cx, cy - 2.5, 20, 9.5, 2, stroke=0, fill=1)
        d.text(cx + 10, cy, str(p["id"]), "Barlow-Bold", 6.2, WHITE, "center")
        name = (p.get("name") or "").strip() or "(sans nom)"
        lines = simpleSplit(name, "Barlow-Regular", 7, col_w - 26) or [""]
        d.text(cx + 25, cy, lines[0] + (" …" if len(lines) > 1 else ""), "Barlow-Regular", 7,
               MUTED if not (p.get("name") or "").strip() else NAVY)
    if len(presets) > len(shown):
        i = len(shown)
        cx = x + (i // per_col) * (col_w + 10)
        cy = y - (i % per_col) * row_h
        d.text(cx, cy, "… et %d autre%s" % (len(presets) - len(shown), "s" if len(presets) - len(shown) > 1 else ""),
               "Barlow-Bold", 7, ORANGE)
    return len(shown)


def _sibling_rows(d, x, y, w, it, y_min):
    """Autres vues du meme appareil : canal, optique, nom, fiche."""
    for s in it["siblings"]:
        if y < y_min:
            break
        col = _color(s["optics"])
        d.c.setFillColorRGB(*col)
        d.c.roundRect(x, y - 2.5, 30, 9.5, 2, stroke=0, fill=1)
        d.text(x + 15, y, OPTICS_LABEL.get(s["optics"], "?"), "Barlow-Bold", 6.2, WHITE, "center")
        txt = "Canal %d%s" % (s["no"], " – %s" % s["name"] if s.get("name") else "")
        d.text(x + 36, y, simpleSplit(txt, "Barlow-Regular", 7, w - 110)[0] if txt else "", "Barlow-Regular", 7)
        d.text(x + w, y, "fiche %s" % s["rep"] if s.get("rep") else "hors dossier", "Barlow-Regular", 6.6,
               BLUE if s.get("rep") else MUTED, "right")
        y -= 11
    return y


def page_item(d, it, devs):
    d.new_page("items")
    d.frame("%s · %s" % (it["rep"], it["title"][:60]))
    x0, top = MARGIN + 6, PAGE_H - 82
    q = d.o["q"]
    scale = "–"
    placed = it.get("lat") is not None
    kind = "PTZ" if it["mobile"] else "fixe" if it["optics"] == "fixe" else "à optique non renseignée"
    if placed:
        vm = _build(_micro_view(it), q["map"])
        vM = _build(_macro_view(it), q["map"])
        near = [dv for dv in devs if dv["cam_id"] != it["cam_id"] and dv.get("lat") is not None
                and distance_m(dv["lat"], dv["lng"], it["lat"], it["lng"]) < 1500]

        def draw_micro(proj, k):
            for dv in near:
                px, py = vm.px(dv["lat"], dv["lng"])
                if -40 <= px <= vm.w + 40 and -40 <= py <= vm.h + 40:
                    for o, v in dv["views"]:
                        draw_cone(d, proj, dv["lat"], dv["lng"], o, v, "other")
                    draw_pin(d, proj, dv["lat"], dv["lng"], label=str(dv["dev"]))
            for s in it["siblings"]:
                if s["view"]:
                    draw_cone(d, proj, it["lat"], it["lng"], s["optics"], s["view"], "sib")
            if it.get("view"):
                draw_cone(d, proj, it["lat"], it["lng"], it["optics"], it["view"], "main")
            draw_pin(d, proj, it["lat"], it["lng"], label=it["rep"], kind="main", todo=not it.get("view"))

        def draw_macro(proj, k):
            for dv in near:
                draw_pin(d, proj, dv["lat"], dv["lng"])
            x, y = proj(it["lat"], it["lng"])
            d.c.setStrokeColorRGB(*RED)
            d.c.setLineWidth(1.4)
            d.c.circle(x, y, 12, stroke=1, fill=0)
            draw_pin(d, proj, it["lat"], it["lng"], kind="main")
        what = "position et angle de vue d'origine" if it["mobile"] else "position et angle de vue"
        d.label(x0, top, "Vue micro – %s — éch. %s" % (what, scale_label(vm, MICRO[0])))
        d.map(vm, x0, top - 8 - MICRO[1], MICRO[0], MICRO[1], draw_micro)
        scale = "%s – %s" % (scale_label(vm, MICRO[0]), scale_label(vM, MACRO[0]))
    else:
        d.label(x0, top, "Vue micro – position et angle de vue")
        d.c.setFillColorRGB(*GREY_BG)
        d.c.rect(x0, top - 8 - MICRO[1], MICRO[0], MICRO[1], stroke=0, fill=1)
        d.text(x0 + MICRO[0] / 2, top - 8 - MICRO[1] / 2, "Caméra sans position : à placer sur la carte de la page Caméras",
               "Barlow-Medium", 9, MUTED, "center")
    yb = top - 8 - MICRO[1] - 18
    # Derniere capture
    d.label(x0, yb, ("Capture du dossier" if it.get("snap_fresh") else "Dernière capture")
            + (" – %s" % _fmt_dt(it["snap_at"]) if it.get("snap_at") else ""))
    sx, sy, sw, sh = x0, yb - 8 - SHOT[1], SHOT[0], SHOT[1]
    d.c.setFillColorRGB(*GREY_BG)
    d.c.rect(sx, sy, sw, sh, stroke=0, fill=1)
    shot, size = _shot_reader(it["snap_path"], q["shot"]) if it.get("snap_path") else (None, None)
    if shot:
        k = min(sw / size[0], sh / size[1])
        iw, ih = size[0] * k, size[1] * k
        d.c.drawImage(shot, sx + (sw - iw) / 2, sy + (sh - ih) / 2, iw, ih)
    else:
        d.text(sx + sw / 2, sy + sh / 2, "Aucune capture", "Barlow-Medium", 9, MUTED, "center")
    d.c.setStrokeColorRGB(*LINE)
    d.c.setLineWidth(0.6)
    d.c.rect(sx, sy, sw, sh, stroke=1, fill=0)
    if it["mobile"]:
        d.text(sx, sy - 9, "Vue au moment de la capture : une caméra PTZ n'est pas forcément sur sa position d'origine.",
               "Barlow-Regular", 5.2, MUTED)
    # Situation
    mx = x0 + SHOT[0] + 12
    d.label(mx, yb, "Situation")
    if placed:
        d.map(vM, mx, yb - 8 - MACRO[1], MACRO[0], MACRO[1], draw_macro, scale=False)
    else:
        d.c.setFillColorRGB(*GREY_BG)
        d.c.rect(mx, yb - 8 - MACRO[1], MACRO[0], MACRO[1], stroke=0, fill=1)

    # Colonne de droite
    rx = x0 + MICRO[0] + 26
    rw = PAGE_W - MARGIN - rx - 6
    ry = d.section(rx, top, "Identification")
    rows = [("Repère", "%s – vue %s" % (it["rep"], kind)), ("Caméra", it["device_name"])]
    if it["multi"]:
        rows.append(("Canal", "%d – %s" % (it["no"], it["channel_name"] or "sans nom")))
        rows.append(("Appareil", "%s (%s)" % (it["device_summary"], _plural(len(it["siblings"]) + 1, "vue"))))
    rows += [("Adresse", it["ip"] + (" (4G)" if it.get("cellular") else "")),
             ("Marque / modèle", " ".join(x for x in (it["brand"], it.get("model")) if x) or "–"),
             ("Site", " – ".join(x for x in (it.get("site"), it.get("location")) if x) or "–")]
    if it.get("usages"):
        rows.append(("Usages", ", ".join(it["usages"])))
    if placed:
        X, Y = lambert93(it["lat"], it["lng"])
        rows += [("GPS (WGS84)", "%.6f N  %.6f E" % (it["lat"], it["lng"])),
                 ("", "%s  %s" % (dms(it["lat"], "N", "S"), dms(it["lng"], "E", "O"))),
                 ("Lambert 93", "X %s  Y %s" % (format(round(X, 1), ",.1f").replace(",", " ").replace(".", ","),
                                               format(round(Y, 1), ",.1f").replace(",", " ").replace(".", ",")))]
    else:
        rows.append(("Position", "non renseignée"))
    ry = d.table(rx, ry, [("", 78, "left"), ("", rw - 78, "left")], rows, size=7.2, row_h=12.5, head=False)
    ry = d.section(rx, ry - 16, "Position d'origine" if it["mobile"] else "Angle de vue")
    v = it.get("view")
    if v:
        rows = [("Direction", "%d° %s (azimut depuis le nord)" % (round(v["az"]) % 360, cardinal(v["az"]))),
                ("Ouverture / portée", "%d° – %d m" % (round(v["fov"]), round(v["range"])))]
        if v.get("by") or v.get("at"):
            rows.append(("Dessiné", " le ".join(x for x in (v.get("by"), _fmt_dt(v.get("at")) if v.get("at") else "") if x)))
        ry = d.table(rx, ry, [("", 78, "left"), ("", rw - 78, "left")], rows, size=7.2, row_h=12.5, head=False)
    else:
        ry = d.para(rx, ry, "Angle de vue non dessiné : à relever sur la carte de la page Caméras (mode Angles de vue).",
                    rw, size=7.4, color=RED) - 2
    if it["siblings"]:
        ry = d.section(rx, ry - 16, "Autres vues de l'appareil")
        ry = _sibling_rows(d, rx, ry, rw, it, 140 if not it["mobile"] else 200) - 2
    if it["mobile"]:
        n = len(it["presets"])
        state = it["presets_state"]
        ry = d.section(rx, ry - 16, "Presets de vue (%d)" % n if state != "nocontrol" else "Presets de vue")
        txt = PRESET_STATE[state] % (_fmt_dt(it.get("presets_at")) if state in ("ok", "stale") else it.get("presets_error") or "") \
            if "%s" in PRESET_STATE[state] else PRESET_STATE[state]
        ry = d.para(rx, ry, txt, rw, size=6.2, color=ORANGE if state != "ok" else MUTED) - 4
        if it["presets"]:
            _preset_lines(d, rx, ry, rw, it["presets"], 132)
        elif state in ("ok", "stale"):
            d.text(rx, ry, "Aucun preset de vue enregistré sur la caméra.", "Barlow-Regular", 7.4)
    d.cartouche("Fiche %s" % it["rep"], scale)


# ---------------------------------------------------------------------------
# Point d'entree
# ---------------------------------------------------------------------------
def default_title(items):
    optics = {it["optics"] for it in items}
    if optics == {"mobile"}:
        return "Caméras PTZ – positions d'origine", "Relevé des positions de repos, captures et presets de vue"
    if optics == {"fixe"}:
        return "Caméras fixes – angles de vue", "Relevé des angles de vue et des captures"
    return "Caméras – relevé des vues", "Positions, angles de vue, captures et presets des caméras"


def build_pdf(items, opts, progress=None):
    """items : vues preparees par cameras._rel_items (triees, reperees).
    opts : title, subtitle, indice, author, role, filters_text.
    progress(etape, fait, total). -> octets du PDF."""
    _register_fonts()
    now = datetime.now(PARIS)
    t, st = default_title(items)
    o = {
        "title": (opts.get("title") or t).strip()[:90],
        "subtitle": (opts.get("subtitle") or st).strip()[:120],
        "indice": (opts.get("indice") or "A").strip()[:3].upper(),
        "phase": "Relevé",
        "date": now.strftime("%d/%m/%Y"),
        "month": "%s %d" % (MONTHS[now.month - 1], now.year),
        "filters_text": opts.get("filters_text") or "toutes les vues",
        "q": QUALITY_BIG if len(items) > BIG_DOSSIER else QUALITY,
    }
    author = (opts.get("author") or "").strip()[:80]
    role = (opts.get("role") or "").strip()[:80]
    o["author_line"] = " – ".join(x for x in (author, role) if x) or "Direction des Opérations ACO"
    o["short"] = o["title"][:40]
    devs = _devices(items)
    pts = [(dv["lat"], dv["lng"]) for dv in devs if _on_site(dv)]
    if progress:
        progress("tuiles", 0, 1)
    prefetch_tiles(items, pts, (lambda a, b: progress("tuiles", a, b)) if progress else None)
    ov = None
    if pts:
        ov = {"overview": fit_view(pts, OVERVIEW[0] * PX, OVERVIEW[1] * PX, min_extent_m=200, max_z=18),
              "cover": fit_view(pts, COVER_MAP[0] * PX, COVER_MAP[1] * PX, min_extent_m=200, max_z=18)}
    # Numerotation connue d'avance : couverture, plan, index, fiches (une seule passe)
    n_index = max(1, math.ceil(len(items) / INDEX_ROWS))
    o["marks"] = {"overview": 2, "index": 3, "items": 3 + n_index}
    for i, it in enumerate(items):
        it["page"] = 3 + n_index + i
    d = RelDoc(o)
    d.total = 2 + n_index + len(items)
    page_cover(d, items, ov, devs)
    page_overview(d, items, ov, devs)
    pages_index(d, items)
    for i, it in enumerate(items, 1):
        page_item(d, it, devs)
        if progress:
            progress("pdf", i, len(items))
    d.c.showPage()
    d.c.save()
    return d.buf.getvalue()
