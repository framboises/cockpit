#!/usr/bin/env python3
"""Icones des alertes : UNE seule source pour la montre et pour l'apercu.

Ecrit resources/drawables/al_*.svg, resources/drawables/alertes.xml,
source/Genres.mc et static/js/watch_icones.js. Relancer apres toute retouche :

    python3 garmin/cockpit-watch/tools/icones_alertes.py

Couleurs : uniquement 00 / 55 / AA / FF par canal, les 64 teintes de l'ecran.
Une autre valeur serait tramee, donc floue.
"""
import json
import pathlib

MONTRE = pathlib.Path(__file__).resolve().parents[1]
COCKPIT = MONTRE.parents[1]
N = "#000000"
ROUGE, ORANGE, AMBRE = "#FF0000", "#FF5500", "#FFAA00"


def rond(x, y, r):
    return "M%g %g A%g %g 0 1 1 %g %g A%g %g 0 1 1 %g %g Z" % (x - r, y, r, r, x + r, y, r, r, x - r, y)


# genre -> (nom Monkey C, couleur, [(chemin sur 48 x 48, epaisseur ou 0 = plein, couleur ou None)])
ICONES = {
    "sos": ("Sos", ROUGE, [("M24 3 L46 43 H2 Z", 0, None), ("M21 16 H27 L26 30 H22 Z", 0, N), (rond(24, 36, 3), 0, N)]),
    "int": ("Int", ROUGE, [(rond(27, 8, 5), 0, None), ("M26 17 L22 30 M25 18 L14 25 M25 18 L36 26", 5, None),
                           ("M22 29 L31 44 M22 29 L13 44", 5, None)]),
    "sec": ("Sec", ROUGE, [("M24 3 L42 10 V23 C42 34 34 41 24 45 C14 41 6 34 6 23 V10 Z", 0, None),
                           ("M15 24 L22 31 L34 17", 5, N)]),
    "med": ("Med", ROUGE, [("M18 5 H30 V18 H43 V30 H30 V43 H18 V30 H5 V18 H18 Z", 0, None)]),
    "tec": ("Tec", AMBRE, [("M32 6 A12 12 0 1 0 41 22 L21 42 L12 33 L31 14 Z", 5, None)]),
    "flx": ("Flx", "#00FFAA", [("M14 42 V10 M5 19 L14 9 L23 19", 5, None), ("M34 6 V38 M25 29 L34 39 L43 29", 5, None)]),
    "plu": ("Plu", "#00AAFF", [(rond(15, 20, 9), 0, None), (rond(27, 15, 11), 0, None), (rond(36, 21, 8), 0, None),
                               ("M14 19 H37 V29 H14 Z", 0, None), ("M14 35 L11 44 M25 35 L22 44 M36 35 L33 44", 4, None)]),
    "ven": ("Ven", AMBRE, [("M4 17 H28 A6 6 0 1 0 22 11", 5, None), ("M4 26 H38 A6 6 0 1 1 32 32", 5, None),
                           ("M4 35 H20 A5 5 0 1 1 15 40", 5, None)]),
    "trf": ("Trf", ORANGE, [("M4 24 H44 V37 H4 Z", 0, None), ("M9 25 L14 11 H34 L39 25 Z", 0, None),
                            ("M15 22 L18 15 H30 L33 22 Z", 0, N), (rond(12, 30, 3), 0, N), (rond(36, 30, 3), 0, N),
                            ("M7 36 H14 V43 H7 Z", 0, None), ("M34 36 H41 V43 H34 Z", 0, None)]),
    "prt": ("Prt", AMBRE, [("M11 4 H37 V41 H11 Z", 0, None), ("M4 40 H44 V45 H4 Z", 0, None), (rond(31, 24, 3), 0, N)]),
    "pat": ("Pat", AMBRE, [(rond(11, 38, 6), 0, None), (rond(37, 10, 6), 0, None),
                           ("M17 38 H32 A7 7 0 0 0 32 24 H16 A7 7 0 0 1 16 10 H31", 5, None)]),
    "fou": ("Fou", ORANGE, [(rond(24, 13, 7), 0, None), (rond(8, 18, 5), 0, None), (rond(40, 18, 5), 0, None),
                            ("M12 42 C12 18 36 18 36 42 Z", 0, None), ("M1 38 C1 24 10 24 11 28 L9 38 Z", 0, None),
                            ("M47 38 C47 24 38 24 37 28 L39 38 Z", 0, None)]),
    "bal": ("Bal", "#55AAFF", [("M24 46 L9 24 A17 17 0 1 1 39 24 Z", 0, None), (rond(24, 17, 6), 0, N)]),
    "eqp": ("Eqp", "#AAAAAA", [("M3 14 H31 V36 H3 Z", 0, None), ("M33 24 L45 15 V35 L33 27 Z", 0, None)]),
    "cha": ("Cha", ORANGE, [(rond(24, 36, 9), 0, None), ("M24 9 V34", 10, None), ("M24 20 V34", 3, N),
                            ("M34 9 H41 M34 17 H41 M34 25 H41", 3, None)]),
    "gui": ("Gui", "#00FF00", [("M24 3 L41 44 L24 35 L7 44 Z", 0, None)]),
    "x": ("Defaut", "#FFFFFF", [("M24 5 C11 5 11 18 11 25 L6 36 H42 L37 25 C37 18 37 5 24 5 Z", 0, None),
                                (rond(24, 40, 5), 0, None)]),
}


def svg(formes, couleur, cote):
    corps = "".join(
        '<path d="%s" fill="%s"/>' % (d, c or couleur) if not e else
        '<path d="%s" fill="none" stroke="%s" stroke-width="%d"/>' % (d, c or couleur, e) for d, e, c in formes)
    return '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 48 48">%s</svg>\n' % (cote, cote, corps)


def main():
    dessins = MONTRE / "resources" / "drawables"
    xml, js = [], {}
    for cle, (nom, couleur, formes) in ICONES.items():
        for suffixe, cote in (("", 48), ("_p", 26)):
            fichier = "al_%s%s.svg" % (cle, suffixe)
            (dessins / fichier).write_text(svg(formes, couleur, cote))
            # La grande sert aussi a la notification, postee par le service de fond.
            xml.append('    <bitmap id="Al%s%s" filename="%s" dithering="none"%s />' % (
                nom, "P" if suffixe else "", fichier, "" if suffixe else ' scope="background"'))
        js[cle] = {"c": couleur, "s": [[d, e, c] for d, e, c in formes]}
    (dessins / "alertes.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<!-- Genere par tools/icones_alertes.py -->\n<drawables>\n%s\n</drawables>\n' % "\n".join(xml))

    def table(corps, defaut):
        return "\n".join("        if (k.equals(\"%s\")) { return %s; }" % (c, corps(v))
                         for c, v in ICONES.items() if c != "x") + "\n        return %s;" % defaut
    (MONTRE / "source" / "Genres.mc").write_text("""// Genere par tools/icones_alertes.py : ne pas modifier a la main.
// Genre d'une alerte (watch_alertes.GENRES) -> couleur et icone. Un genre
// inconnu, ou absent (serveur plus ancien), rend la cloche blanche.
(:background)
module Genres {

    function couleur(k) {
        if (k == null) { return 0xFFFFFF; }
%s
    }

    // Seules les grandes existent dans le service de fond.
    function icone(k) {
        if (k == null) { return Rez.Drawables.AlDefaut; }
%s
    }
}

module PetitesIcones {

    function icone(k) {
        if (k == null) { return Rez.Drawables.AlDefautP; }
%s
    }
}
""" % (table(lambda v: "0x" + v[1][1:], "0xFFFFFF"),
       table(lambda v: "Rez.Drawables.Al" + v[0], "Rez.Drawables.AlDefaut"),
       table(lambda v: "Rez.Drawables.Al%sP" % v[0], "Rez.Drawables.AlDefautP")))
    (COCKPIT / "static" / "js" / "watch_icones.js").write_text(
        "/* Genere par garmin/cockpit-watch/tools/icones_alertes.py : ne pas modifier a la main. */\n"
        "window.WatchIcones = %s;\n" % json.dumps(js, indent=1))


if __name__ == "__main__":
    main()
