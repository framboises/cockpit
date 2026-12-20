"""Premier remplissage du module videoprotection (docs/claude/videoprotection.md).

    python scripts/vp_import.py <dossier des sources> [--apply]

Le dossier contient donnees_initiales.json et
Rapprochement_cameras_2025_2026.xlsx (sources HORS depot : donnees
personnelles et de securite). Sans --apply : rien n'est ecrit, la base
visee est seulement annoncee.

Base visee : `titan` si TITAN_ENV=prod ; sinon COCKPIT_VP_DB (titan_vp_*),
sinon titan_dev. Avant un import en prod : mongodump des collections vp_*
et de cockpit_cameras, restauration verifiee dans une base temporaire.

Rejouable : rien de deja present n'est ecrase (decisions conservees).
Ecrit seulement dans les collections vp_* ; lit cockpit_cameras et la
couche GPS sans les identifiants ; ne contacte aucune camera.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from videoprotection import imports as I  # noqa: E402
from videoprotection import store as S  # noqa: E402

QUI = "Import initial (script)"


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("sources")
    a.add_argument("--apply", action="store_true")
    o = a.parse_args()
    js = os.path.join(o.sources, "donnees_initiales.json")
    xl = os.path.join(o.sources, "Rapprochement_cameras_2025_2026.xlsx")
    for p in (js, xl):
        if not os.path.isfile(p):
            sys.exit("Fichier absent : %s" % os.path.basename(p))
    print("Base visee :", S.nom_base())
    if not o.apply:
        print("A blanc : rien n'est ecrit (--apply pour importer).")
        return
    d = S.db()
    with open(js, encoding="utf-8") as f:
        donnees = json.load(f)
    for ligne in I.import_initial(d, donnees, "donnees_initiales.json", QUI):
        print(" -", ligne)
    for ligne in I.import_rapprochement(d, xl, QUI):
        print(" -", ligne)


if __name__ == "__main__":
    main()
