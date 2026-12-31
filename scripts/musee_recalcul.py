"""Recalcule des journees deja enregistrees du musee et des visites libres,
apres une correction du calcul (recul de compteur du 19/11/2026).

    python scripts/musee_recalcul.py                          # montre les ecarts, n'ecrit rien
    python scripts/musee_recalcul.py --ecrire 2026-11-19,...  # corrige ces jours-la seulement

Les releves bruts ne sont jamais modifies. Un ecart peut aussi venir d'horaires
changes depuis : choisir les jours a corriger, ne pas tout reprendre.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pymongo import MongoClient

import musee as M


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--db", default=os.getenv("MONGO_DB", "").strip()
                   or ("titan" if os.getenv("TITAN_ENV") == "prod" else "titan_dev"))
    p.add_argument("--ecrire", default="", help="jours AAAA-MM-JJ separes par des virgules")
    args = p.parse_args()
    jours = {j.strip() for j in args.ecrire.split(",") if j.strip()}
    if not all(M.date_ok(j) for j in jours):
        p.error("date invalide")
    db = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"))[args.db]
    cfg = M.get_config(db)
    if not cfg or not cfg["configure"]:
        sys.exit("musee non configure dans %s" % args.db)
    print("Base %s" % args.db)
    # Aujourd'hui : la collecte le recalcule toutes les 5 minutes.
    today = M.date_key(M.now_utc())
    for nom, col, calcul, save, champs in (
            ("musee", M.COL_JOURS, M.compute_day, M.save_day, ("visiteurs",)),
            ("visites libres", M.COL_SITE_JOURS, M.compute_site_day, M.save_site_day,
             ("entrees", "sorties", "presents_now"))):
        for doc in db[col].find({"_id": {"$ne": today}}).sort("_id", 1):
            jour = doc["_id"]
            neuf = calcul(db, jour, cfg)
            avant, apres = [doc.get(c) for c in champs], [neuf[c] for c in champs]
            # Releves bruts purges (400 jours) : l'agregat est la seule trace.
            if neuf["source"] is None or avant == apres:
                continue
            if jour in jours:
                save(db, jour, cfg)
            print("%s %s %s : %s -> %s%s" % (jour, nom, "/".join(champs), avant, apres,
                                             "  CORRIGE" if jour in jours else ""))


if __name__ == "__main__":
    main()
