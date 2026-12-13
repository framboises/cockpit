#!/usr/bin/env python3
"""
verif_synchro_groundmaster.py - La timeline est-elle a jour de GroundMaster ?

LECTURE SEULE. Pour chaque parametrage d'une epreuve en cours ou a venir (une
vignette au moins aujourd'hui ou plus tard), recalcule les vignettes comme le
merge (fonctions de generation de merge.py, qui n'ecrivent rien) et les
compare aux vignettes `origin: parametrage` du document timetable : vignettes
manquantes, en trop, ou dont la date / l'heure / l'activite / le lieu
different.

Un ecart sur une epreuve a venir veut dire qu'une sauvegarde GroundMaster n'a
pas ete fusionnee (Cockpit arrete pendant la sauvegarde : le webhook n'est
jamais rejoue), ou que la config de merge a change depuis la derniere
sauvegarde. Remede : reenregistrer le parametrage dans GroundMaster. Le script
ne relance JAMAIS le merge lui-meme (le merge ecrit et peut supprimer des
vignettes et leurs taches).

Les epreuves passees ne sont pas verifiees : leur timeline est l'historique.

Usage :
    python scripts/verif_synchro_groundmaster.py           # epreuves en cours / a venir
    python scripts/verif_synchro_groundmaster.py --toutes  # aussi les passees

Code retour : 0 tout est a jour, 3 au moins un ecart, 1 erreur.
Lance chaque nuit par la tache planifiee « Cockpit - Verif synchro GroundMaster »
(scripts/verif_synchro_groundmaster.bat, log logs/verif_synchro_groundmaster-YYYYMMDD.log).
"""
import argparse
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from pymongo import MongoClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import merge  # noqa: E402

PARIS = ZoneInfo("Europe/Paris")
_ENV = os.getenv("TITAN_ENV", "dev").strip().lower()
DEFAULT_DB = "titan" if _ENV in {"prod", "production"} else "titan_dev"
CHAMPS = ("date", "start", "end", "activity", "category", "place", "type")
EXEMPLES = 3


def vignettes_attendues(db, event, year, data):
    vs = []
    if "globalHoraires" in data:
        vs.extend(merge.process_global_horaires(data["globalHoraires"], event, year, db=db))
    vs.extend(merge.process_dynamic_categories(data, event, year, db=db))
    return {v["_id"]: v for v in vs}


def vignettes_en_base(db, event, year):
    tt = db.timetable.find_one({"event": event, "year": year}, {"data": 1}) or {}
    return {it.get("_id"): it for items in (tt.get("data") or {}).values()
            for it in items or [] if it.get("origin") == "parametrage"}


def comparer(gen, base):
    manquantes = [i for i in gen if i not in base]
    en_trop = [i for i in base if i not in gen]
    differentes = [i for i, v in gen.items() if i in base
                   and any(str(v.get(c) or "") != str(base[i].get(c) or "") for c in CHAMPS)]
    return manquantes, en_trop, differentes


def _ligne(v):
    return "%s %s %s | %s" % (v.get("date"), v.get("start") or v.get("end") or "", v.get("activity"),
                              v.get("place") or "")


def verifier(db, aujourd_hui, toutes=False, out=print):
    """Rend (nb_verifiees, nb_decalees, nb_erreurs)."""
    verifiees = decalees = erreurs = 0
    for p in db.parametrages.find({}, {"event": 1, "year": 1, "data": 1}).sort([("year", 1), ("event", 1)]):
        ev, yr = p.get("event"), str(p.get("year"))
        merge._reset_todos_cache()
        try:
            gen = vignettes_attendues(db, ev, yr, p.get("data") or {})
        except Exception as e:
            erreurs += 1
            out("ERREUR %s %s : recalcul impossible (%r), le merge de ce parametrage echoue aussi" % (ev, yr, e))
            continue
        if not toutes and not any(str(v.get("date") or "") >= aujourd_hui for v in gen.values()):
            continue
        verifiees += 1
        base = vignettes_en_base(db, ev, yr)
        manquantes, en_trop, differentes = comparer(gen, base)
        if not (manquantes or en_trop or differentes):
            continue
        decalees += 1
        out("DECALE %s %s : %d attendues, %d en base, %d manquantes, %d en trop, %d differentes"
            " -> reenregistrer le parametrage dans GroundMaster"
            % (ev, yr, len(gen), len(base), len(manquantes), len(en_trop), len(differentes)))
        for i in manquantes[:EXEMPLES]:
            out("    manquante  : " + _ligne(gen[i]))
        for i in en_trop[:EXEMPLES]:
            out("    en trop    : " + _ligne(base[i]))
        for i in differentes[:EXEMPLES]:
            out("    differente : %s (en base : %s)" % (_ligne(gen[i]), _ligne(base[i])))
    return verifiees, decalees, erreurs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--toutes", action="store_true", help="verifier aussi les epreuves passees")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--mongo", default=os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    args = ap.parse_args()
    db = MongoClient(args.mongo)[args.db]
    maintenant = datetime.now(PARIS)
    print("%s - base %s - verification %s" % (maintenant.strftime("%d/%m/%Y %H:%M"), args.db,
                                             "de toutes les epreuves" if args.toutes else "des epreuves en cours / a venir"))
    try:
        verifiees, decalees, erreurs = verifier(db, maintenant.strftime("%Y-%m-%d"), args.toutes)
    except Exception as e:
        print("ERREUR : %r" % (e,))
        return 1
    print("Bilan : %d epreuves verifiees, %d decalees, %d en erreur" % (verifiees, decalees, erreurs))
    return 3 if (decalees or erreurs) else 0


if __name__ == "__main__":
    sys.exit(main())
