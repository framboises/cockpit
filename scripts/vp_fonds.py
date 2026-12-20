"""Cache local du fond de plan des plans de videoprotection.

Telecharge les tuiles "Plan IGN" (Geoplateforme, WMTS public) qui couvrent
UN GRAND RECTANGLE autour du circuit, calcule sur l'ensemble des cameras
avec une marge de 500 m et arrondi aux tuiles : aucune requete ne porte la
position ni l'angle d'une camera. Les tuiles deja presentes ne sont pas
redemandees. Le module ne lit que ce cache (aucun appel reseau en ligne).

--ortho : orthophotos IGN des planches des vues et des plans de secteur
(cache du dossier des cameras, uploads/tiles_cache/ign_ortho). Aux zooms
fins un grand rectangle compterait des dizaines de milliers de tuiles : on
demande celles des vues, comme le fait deja le dossier des cameras.

Usage :
  python scripts/vp_fonds.py              (affiche le nombre de tuiles, ne telecharge rien)
  python scripts/vp_fonds.py --telecharger
  python scripts/vp_fonds.py --ortho [--telecharger]
Variables : COCKPIT_VP_DB (base lue), TITAN_ENV.
"""
import argparse
import os
import sys
import time

ICI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(ICI))

from videoprotection import plans as P  # noqa: E402
from videoprotection import store as S  # noqa: E402

MAX_TUILES = 3000


def telecharger(taches, url, chemin, agent):
    import requests
    s = requests.Session()
    s.headers["User-Agent"] = agent
    ok = ko = 0
    for z, x, y in taches:
        try:
            r = s.get(url.format(z=z, x=x, y=y), timeout=20)
            if r.status_code == 200 and r.headers.get("Content-Type", "").startswith("image/"):
                p = chemin(z, x, y)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p + ".tmp", "wb") as f:
                    f.write(r.content)
                os.replace(p + ".tmp", p)
                ok += 1
            else:
                ko += 1
        except requests.RequestException:
            ko += 1
        time.sleep(0.05)
    print("Telechargees : %d, echecs : %d" % (ok, ko))
    return 0 if not ko else 3


def ortho(d, a):
    import cameras_dossier as CD
    from videoprotection import planches as PL
    from videoprotection import production as PR
    src = PR.source(d, S.campagne_courante(d))[0]
    cams = PR.cameras(src)
    plans = P.tuiles_fonds(cams, src["secteurs"])
    rep = os.path.join(os.path.dirname(ICI), "uploads", "videoprotection", "fonds")
    lots = [("Orthophotos", PL.tuiles_ortho(PL.items(cams, {}, os.devnull)) | plans["ortho"], CD.TILE_URL,
             lambda z, x, y: os.path.join(CD.TILE_DIR, str(z), str(x), "%d.jpg" % y)),
            # OpenStreetMap (plan de masse) : politique d'usage des tuiles, quelques dizaines au plus
            ("OpenStreetMap", plans["osm"], P.URL_OSM, lambda z, x, y: P.chemin_tuile(rep, z, x, y, "osm"))]
    code = 0
    for nom, voulues, url, chemin in lots:
        taches = sorted(t for t in voulues if not os.path.exists(chemin(*t)))
        print("%s : %d tuile(s) utiles, %d a telecharger" % (nom, len(voulues), len(taches)))
        if not a.telecharger or not taches:
            continue
        if len(taches) > MAX_TUILES:
            print("Trop de tuiles (%d > %d) : abandon" % (len(taches), MAX_TUILES))
            code = 2
            continue
        code = telecharger(taches, url, chemin, "Cockpit-videoprotection/1.0 (dossier prefecture, cache local)") or code
    return code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--telecharger", action="store_true")
    ap.add_argument("--ortho", action="store_true")
    a = ap.parse_args()
    d = S.db()
    if a.ortho:
        return ortho(d, a)
    vues, fiches = S.lire_vues(d), None
    pts = [(v["lat"], v["lng"]) for v in vues if v.get("lat") is not None and not v["piste"]]
    cams = [{"id": i, "lat": p[0], "lng": p[1]} for i, p in enumerate(pts)]
    gard, ecartes = P.filtrer_eloignes(cams)
    bb = P.bbox_points([(c["lat"], c["lng"]) for c in gard], marge_m=500)
    if bb is None:
        print("Aucune position")
        return 1
    rep = os.path.join(os.path.dirname(ICI), "uploads", "videoprotection", "fonds")
    taches = []
    for z in sorted(set(P.ZOOMS.values())):
        x0, y0, x1, y1 = P.tuiles_bbox(bb, z)
        for x in range(x0, x1 + 1):
            for y in range(y0, y1 + 1):
                if not os.path.exists(P.chemin_tuile(rep, z, x, y)):
                    taches.append((z, x, y))
        print("zoom %d : %d x %d tuiles" % (z, x1 - x0 + 1, y1 - y0 + 1))
    print("Rectangle (arrondi aux tuiles) : %.3f..%.3f N, %.3f..%.3f E ; %d point(s) ecarte(s) ; %d tuile(s) a "
          "telecharger" % (bb[0], bb[2], bb[1], bb[3], len(ecartes), len(taches)))
    if not a.telecharger or not taches:
        return 0
    if len(taches) > MAX_TUILES:
        print("Trop de tuiles (%d > %d) : abandon" % (len(taches), MAX_TUILES))
        return 2
    return telecharger(taches, P.URL_COUCHE, lambda z, x, y: P.chemin_tuile(rep, z, x, y),
                       "Cockpit-videoprotection/1.0")


if __name__ == "__main__":
    sys.exit(main())
