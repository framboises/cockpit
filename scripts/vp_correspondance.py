"""Correspondance INTERNE entre le repere d'une camera dans le dossier
(numero et nom de lieu, sans code technique) et son nom dans Cockpit.
Jamais jointe au dossier ni servie par une route.

    python scripts/vp_correspondance.py [--sortie fichier.csv]

Par defaut : uploads/videoprotection/correspondance_<date>.csv (dossier hors
depot). Calculee depuis la meme source que le dossier (version figee si la
campagne est verrouillee, sinon donnees courantes) : un repere "X<n>" (camera
sans numero dans son nom) depend de cette source, refaire la correspondance a
chaque nouvelle version. Lecture seule. Base : voir videoprotection/store.nom_base.
"""
import argparse
import csv
import os
import sys
from datetime import datetime

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)
from videoprotection import modele as M  # noqa: E402
from videoprotection import production as PR  # noqa: E402
from videoprotection import store as S  # noqa: E402


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--sortie")
    o = a.parse_args()
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        sys.exit("Aucune campagne courante")
    src, version = PR.source(d, camp)
    cams = PR.cameras(src)
    sortie = o.sortie or os.path.join(RACINE, "uploads", "videoprotection",
                                      "correspondance_%s.csv" % datetime.now().strftime("%Y-%m-%d"))
    os.makedirs(os.path.dirname(os.path.abspath(sortie)), exist_ok=True)
    n = 0
    with open(sortie, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Repere", "Nom dans le dossier", "Nom dans Cockpit", "Vue", "Vue dans le dossier", "Site"])
        for c in sorted(cams, key=lambda c: M.naturel(c["numero"])):
            for v in c["vues"]:
                w.writerow([c["numero"], M.public(c["nom"]), c["nom"], v["nom"], M.public(v["nom"]), c.get("site") or ""])
                n += 1
    print("Base : %s ; source : %s" % (S.nom_base(), "version %s" % version.get("numero") if version else "donnees courantes"))
    print("%d camera(s), %d vue(s) -> %s" % (len(cams), n, sortie))


if __name__ == "__main__":
    main()
