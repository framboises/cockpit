#!/usr/bin/env python3
"""
import_radio_transmissions.py - Import d'un lot radio (zip) dans Cockpit.

Enveloppe en ligne de commande de radio_lot.open_lot / simulate / apply
(contrat : TITAN/radio/CONTRAT_LOT.md). Memes regles que la page /admin/radio.

Usage :
    python scripts/import_radio_transmissions.py LOT.zip                 # simulation
    python scripts/import_radio_transmissions.py LOT.zip --apply         # ecriture
    python scripts/import_radio_transmissions.py LOT.zip --db titan_dev --mongo mongodb://...

Ecriture : l'audio est copie sous RADIO_AUDIO_ROOT (ou --audio-root). Rien
n'est supprime, hors remplacement des liens source "auto" des fiches du lot.
Code de sortie 2 si le lot est refuse.
"""
import argparse
import json
import os
import sys

from pymongo import MongoClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import pcorg_radio  # noqa: E402
import radio_lot  # noqa: E402

_ENV = os.getenv("TITAN_ENV", "dev").strip().lower()
DEFAULT_DB = "titan" if _ENV in {"prod", "production"} else "titan_dev"


def _print_simulation(sim):
    print("Epreuve : %s %s - lot version %s - periode %s" % (
        sim["event"], sim["year"], sim["version"], sim["periode"]))
    print("Echeance : %s" % sim["expire_at"])
    e = sim["echanges"]
    print("Echanges : %d (rattaches %d, cites seulement %d, nouveaux %d)" % (
        e["total"], e["rattaches"], e["cites_seulement"], e["nouveaux"]))
    f = sim["fiches"]
    print("Fiches : %d dans le lot, %d trouvees, %d introuvables, %d hors epreuve (jamais ecrites)" % (
        f["dans_lot"], f["trouvees"], f["nb_introuvables"], f["hors_epreuve"]))
    if f["introuvables"]:
        print("  ex. introuvables : " + ", ".join(str(i) for i in f["introuvables"][:5]))
    print("Liens : %d a ecrire, %d ecartes (echange absent du lot)" % (
        sim["liens"]["a_ecrire"], sim["liens"]["ecartes"]))
    a = sim["audio"]
    print("Audio : %d fichiers (nouveaux %d, deja presents %d)" % (
        a["total"], a["nouveaux"], a["deja_presents"]))
    print("Analyses : " + ", ".join("%s=%s" % kv for kv in sim["analyses"].items()))
    print("Expurges : " + json.dumps(sim["expurge"]))
    print("MED SPEC verifie : %s" % sim["medspec_verifiee"])
    print("Echanges sans echeance en base (toutes epreuves) : %d" % sim["sans_echeance"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("zip", help="lot radio (zip)")
    ap.add_argument("--apply", action="store_true", help="ecrire (sinon simulation)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--mongo", default=os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    ap.add_argument("--audio-root", default=None, help="defaut : RADIO_AUDIO_ROOT")
    ap.add_argument("--by", default="script", help="auteur journalise")
    args = ap.parse_args()

    audio_root = os.path.realpath(args.audio_root) if args.audio_root else pcorg_radio.audio_root()
    db = MongoClient(args.mongo)[args.db]
    print("Base %s - mode %s" % (args.db, "ECRITURE" if args.apply else "SIMULATION"))
    try:
        lot = radio_lot.open_lot(args.zip)
        _print_simulation(radio_lot.simulate(db, lot, audio_root))
        if not args.apply:
            print("Simulation : rien n'a ete ecrit. Relancer avec --apply.")
            return 0
        rep = radio_lot.apply(db, lot, audio_root, by=args.by)
    except radio_lot.LotError as exc:
        print("Lot refuse (%s) : %s" % (exc.code, exc.detail), file=sys.stderr)
        return 2
    print("Ecrit : " + json.dumps(rep))
    if rep["fiches_non_ecrites"]:
        print("  fiches modifiees pendant le passage, relancer : %s" % ", ".join(rep["fiches_non_ecrites"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
