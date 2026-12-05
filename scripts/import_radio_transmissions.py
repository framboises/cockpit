#!/usr/bin/env python3
"""
import_radio_transmissions.py - Import des echanges radio d'une epreuve et
rattachement aux fiches de main courante (pcorg).

Entree : le dossier prepare hors serveur (transcription, croisement fiches /
radio, audio converti), contenant :
  transmissions.jsonl   une ligne par echange : id, canal, date, heure,
                        radio_id, duree, texte, texte_corrige, audio
                        (chemin relatif du fichier sous audio/)
  liens.json            {fiche_id: [{tx_id, score, ecart_min}, ...]}
  audio/...             fichiers audio (a copier sous RADIO_AUDIO_ROOT)

Ecritures :
  - radio_transmissions : upsert par id (rejouable sans doublon) ;
  - pcorg.radio_links    : liste remplacee pour chaque fiche du fichier,
    champ de premier niveau ignore par la synchro Prysm. Garde cockpit_rev
    (une fiche modifiee pendant le passage est signalee, pas ecrasee) et
    bounce_rev incremente (les postes rechargent la fiche).
  Le canal MED SPEC n'est jamais importe (pcorg_radio.channel_excluded).
  Rien n'est jamais supprime.

Usage :
    python scripts/import_radio_transmissions.py DOSSIER            # simulation
    python scripts/import_radio_transmissions.py DOSSIER --apply    # ecriture
    python scripts/import_radio_transmissions.py DOSSIER --db titan_dev
Option --check-audio : verifie la presence des fichiers sous RADIO_AUDIO_ROOT.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timezone

from pymongo import ASCENDING, MongoClient, UpdateOne

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import pcorg_radio as R  # noqa: E402

_ENV = os.getenv("TITAN_ENV", "dev").strip().lower()
DEFAULT_DB = "titan" if _ENV in {"prod", "production"} else "titan_dev"
FIELDS = ("canal", "date", "heure", "radio_id", "duree", "texte", "texte_corrige", "audio", "event", "year")


def load_transmissions(path):
    txs, excluded, invalid = {}, 0, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            t = json.loads(line)
            tx_id = t.get("id")
            if not isinstance(tx_id, str) or not R.TX_ID_RE.match(tx_id):
                invalid += 1
                continue
            if R.channel_excluded(t.get("canal")):
                excluded += 1
                continue
            txs[tx_id] = {k: t.get(k) for k in FIELDS}
    return txs, excluded, invalid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dossier", help="dossier contenant transmissions.jsonl et liens.json")
    ap.add_argument("--apply", action="store_true", help="ecrire (sinon simulation)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--mongo", default=os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    ap.add_argument("--check-audio", action="store_true", help="verifier les fichiers sous RADIO_AUDIO_ROOT")
    args = ap.parse_args()

    txs, excluded, invalid = load_transmissions(os.path.join(args.dossier, "transmissions.jsonl"))
    with open(os.path.join(args.dossier, "liens.json"), encoding="utf-8") as f:
        liens = json.load(f)

    db = MongoClient(args.mongo)[args.db]
    print(f"Base {args.db} - mode {'ECRITURE' if args.apply else 'SIMULATION'}")
    print(f"Echanges lus : {len(txs)} (MED SPEC ecartes : {excluded}, identifiants invalides : {invalid})")

    if args.check_audio:
        root = R.audio_root()
        if not root:
            print("RADIO_AUDIO_ROOT non defini : verification impossible")
        else:
            absents = [t for t, v in txs.items() if v.get("audio") and not
                       (R.safe_audio_path(root, v["audio"]) and os.path.isfile(R.safe_audio_path(root, v["audio"])))]
            print(f"Audio sous {root} : {len(txs) - len(absents)} presents, {len(absents)} absents")

    # Fiches : liens valides seulement (echange connu, hors MED SPEC)
    now = datetime.now(timezone.utc)
    fiche_ops, missing_fiches, links_total, links_dropped = [], [], 0, 0
    fiches = {d["_id"]: d for d in db["pcorg"].find({"_id": {"$in": list(liens)}}, {"cockpit_rev": 1, "category": 1})}
    for fiche_id, links in liens.items():
        doc = fiches.get(fiche_id)
        if not doc:
            missing_fiches.append(fiche_id)
            continue
        clean = []
        for link in links[:R.MAX_LINKS]:
            tx_id = link.get("tx_id")
            if tx_id not in txs:
                links_dropped += 1
                continue
            clean.append({"tx_id": tx_id, "score": link.get("score"), "ecart_min": link.get("ecart_min"),
                          "source": "auto"})
        if not clean:
            continue
        links_total += len(clean)
        fiche_ops.append(UpdateOne(
            {"_id": fiche_id, "cockpit_rev": doc.get("cockpit_rev")},
            {"$set": {"radio_links": clean, "radio_links_at": now}, "$inc": {"bounce_rev": 1}},
        ))

    linked_ids = {l["tx_id"] for links in liens.values() for l in links if l.get("tx_id") in txs}
    print(f"Fiches du fichier : {len(liens)} - a rattacher : {len(fiche_ops)} - introuvables en base : {len(missing_fiches)}")
    print(f"Liens ecrits : {links_total} (ecartes, echange absent ou MED SPEC : {links_dropped})")
    print(f"Echanges rattaches a au moins une fiche : {len(linked_ids)} / {len(txs)}")
    if missing_fiches[:5]:
        print("  ex. fiches introuvables :", ", ".join(missing_fiches[:5]))

    if not args.apply:
        print("Simulation : rien n'a ete ecrit. Relancer avec --apply.")
        return

    tx_ops = [UpdateOne({"_id": k}, {"$set": dict(v, imported_at=now)}, upsert=True) for k, v in txs.items()]
    for i in range(0, len(tx_ops), 1000):
        db["radio_transmissions"].bulk_write(tx_ops[i:i + 1000], ordered=False)
    db["radio_transmissions"].create_index([("event", ASCENDING), ("year", ASCENDING), ("date", ASCENDING), ("heure", ASCENDING)])
    db["pcorg"].create_index([("radio_links.tx_id", ASCENDING)], sparse=True)
    res = db["pcorg"].bulk_write(fiche_ops, ordered=False) if fiche_ops else None
    written = res.modified_count if res else 0
    print(f"radio_transmissions : {len(tx_ops)} echanges ecrits")
    print(f"pcorg : {written} fiches mises a jour")
    if res and written < len(fiche_ops):
        print(f"  {len(fiche_ops) - written} fiches non ecrites (modifiees pendant le passage ou deja identiques) : relancer le script")


if __name__ == "__main__":
    main()
