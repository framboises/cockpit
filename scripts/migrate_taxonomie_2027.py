#!/usr/bin/env python3
"""
migrate_taxonomie_2027.py - Reclasse toutes les fiches dans la taxonomie 2027.

Reference : docs/taxonomie-pcorg-2027.md ; regles : taxonomie_2027.py.

Chaque fiche recoit sa nouvelle categorie et sa nouvelle sous-classification :
  - ancien libelle suffisant (table) : methode "libelle" ;
  - libelle fourre-tout, absent, ou fiche PCS / Information : deduit du texte,
    methode "texte" (un incident consigne en Information part dans la
    categorie du service qui intervient) ;
  - rien trouve : "Autre" de la categorie, methode "defaut".

Simulation par defaut : rien n'est ecrit en base. Produit
  - un resume (ancien -> nouveau, par methode) a l'ecran ;
  - un CSV d'une ligne par fiche (--csv) pour relecture.

--apply (a l'arret de la synchro SQL, 01/02/2027) :
  - ecrit category et content_category.sous_classification ;
  - garde l'origine dans `taxo_2027` {category_origine,
    sous_classification_origine, methode, regle, at} : rejouable, une fiche
    deja migree est ignoree ;
  - remplace les listes pcorg_config.pcorg_lists.sous_classifications ;
  - ecriture gardee par cockpit_rev, incremente cockpit_rev et bounce_rev
    (les postes rechargent) ; ne touche ni la chronologie ni le XML brut.
  Refuse avant le 01/02/2027 sans --avant-arret-synchro : la synchro
  reinjecterait les anciens libelles.

Usage :
    python scripts/migrate_taxonomie_2027.py                      # simulation
    python scripts/migrate_taxonomie_2027.py --csv C:/tmp/taxo.csv
    python scripts/migrate_taxonomie_2027.py --apply              # a partir du 01/02/2027
    python scripts/migrate_taxonomie_2027.py --db titan
"""
import argparse
import collections
import csv
import datetime
import os
import sys

from pymongo import MongoClient, UpdateOne

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import taxonomie_2027 as TX  # noqa: E402

_ENV = os.getenv("TITAN_ENV", "dev").strip().lower()
DEFAULT_DB = "titan" if _ENV in {"prod", "production"} else "titan_dev"
DATE_ARRET_SYNCHRO = datetime.date(2027, 2, 1)
PROJ = {"category": 1, "content_category": 1, "text": 1, "event": 1, "year": 1,
        "ts": 1, "cockpit_rev": 1, "taxo_2027": 1, "comment": 1}


def _lists_doc():
    return {cat: [{"id": f"t27-{i:02d}", "label": lbl} for i, lbl in enumerate(items, 1)]
            for cat, items in TX.LISTES.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="ecrire (sinon simulation)")
    ap.add_argument("--avant-arret-synchro", action="store_true",
                    help="autoriser --apply avant le 01/02/2027 (deconseille)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--mongo", default=os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    ap.add_argument("--csv", default="migration_taxonomie_2027.csv",
                    help="fichier de relecture, une ligne par fiche")
    args = ap.parse_args()

    if args.apply and datetime.date.today() < DATE_ARRET_SYNCHRO and not args.avant_arret_synchro:
        sys.exit("Refus : la synchro SQL tourne jusqu'au 01/02/2027 et reinjecterait les "
                 "anciens libelles. Relancer apres l'arret, ou --avant-arret-synchro.")

    db = MongoClient(args.mongo)[args.db]
    col = db["pcorg"]
    print(f"Base {args.db} - mode {'ECRITURE' if args.apply else 'SIMULATION'}")

    matrix = collections.Counter()
    per_cat_old, per_cat_new = collections.Counter(), collections.Counter()
    methodes = collections.Counter()
    ops, deja, total = [], 0, 0
    now = datetime.datetime.now(datetime.timezone.utc)

    with open(args.csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(["id", "event", "year", "ancienne_categorie", "ancienne_sous_classification",
                    "nouvelle_categorie", "nouvelle_sous_classification", "methode", "regle", "texte"])
        for d in col.find({}, PROJ):
            total += 1
            if d.get("taxo_2027"):
                deja += 1
                continue
            old_cat = d.get("category") or ""
            old_sc = TX.old_sous(d)
            r = TX.classify(d)
            methodes[r["methode"]] += 1
            per_cat_old[old_cat] += 1
            per_cat_new[r["category"]] += 1
            matrix[(old_cat, old_sc or "-", r["category"], r["sous_classification"] or "-", r["methode"])] += 1
            w.writerow([d["_id"], d.get("event"), d.get("year"), old_cat, old_sc or "",
                        r["category"], r["sous_classification"] or "", r["methode"], r["regle"],
                        TX.fiche_text(d).strip()[:300]])
            if r["methode"] == "inchange" and r["category"] == old_cat:
                continue
            sets = {
                "category": r["category"],
                "taxo_2027": {"category_origine": old_cat, "sous_classification_origine": old_sc,
                              "methode": r["methode"], "regle": r["regle"], "at": now},
            }
            if r["sous_classification"] is not None:
                sets["content_category.sous_classification"] = r["sous_classification"]
            ops.append(UpdateOne({"_id": d["_id"], "cockpit_rev": d.get("cockpit_rev"),
                                  "taxo_2027": {"$exists": False}},
                                 {"$set": sets, "$inc": {"cockpit_rev": 1, "bounce_rev": 1}}))

    print(f"\nFiches : {total} (deja migrees : {deja}) ; a modifier : {len(ops)}")
    print("Methodes :", dict(methodes))
    print("\nCategories avant -> apres :")
    for cat in sorted(set(per_cat_old) | set(per_cat_new)):
        print(f"  {cat:18} {per_cat_old[cat]:6} -> {per_cat_new[cat]:6}")

    print("\nPassages (ancienne categorie / libelle -> nouvelle categorie / rubrique), par volume :")
    for (oc, osc, nc, nsc, m), n in matrix.most_common():
        print(f"  {n:6}  {oc} / {osc}  ->  {nc} / {nsc}  [{m}]")

    print("\nNouvelles listes (pcorg_lists.sous_classifications) :")
    for cat, items in TX.LISTES.items():
        print(f"  {cat}: {len(items)} rubriques")
    print(f"\nRelecture : {os.path.abspath(args.csv)}")

    if not args.apply:
        print("\nSIMULATION : rien n'a ete ecrit.")
        return
    db["pcorg_config"].update_one(
        {"_id": "pcorg_lists"},
        {"$set": {"sous_classifications": _lists_doc(), "taxo_2027_at": now}}, upsert=True)
    done = 0
    for i in range(0, len(ops), 500):
        done += col.bulk_write(ops[i:i + 500], ordered=False).modified_count
    print(f"\nListes remplacees ; fiches reclassees : {done} / {len(ops)}"
          f"{' (les autres ont change entre-temps : relancer)' if done < len(ops) else ''}")


if __name__ == "__main__":
    main()
