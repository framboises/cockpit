#!/usr/bin/env python3
"""
radio_purge.py - Purge a echeance des donnees radio de Cockpit.

Supprime ce dont `expire_at` est atteint : fichiers audio, echanges
(radio_transmissions), liens radio des fiches, analyses (radio_analyses),
journal des lots (radio_lots), et marque purgee la section radio des RETEX
de l'epreuve. Balaye aussi les voix orphelines (citees par aucun echange,
plus de 24 h) sous RADIO_AUDIO_ROOT et les envois de plus de 24 h sous
uploads/radio_lots. Une voix verrouillee garde son echange (repris au
prochain passage).

Usage :
    python scripts/radio_purge.py                  # simulation (rien n'est supprime)
    python scripts/radio_purge.py --apply          # suppression
    python scripts/radio_purge.py --db titan_dev --mongo mongodb://...

Ecriture : RADIO_AUDIO_ROOT obligatoire (sinon les voix resteraient sur le
disque), code de sortie 2.
"""
import argparse
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone

from pymongo import MongoClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
import pcorg_radio  # noqa: E402
import radio_admin  # noqa: E402
import radio_retex  # noqa: E402

log = logging.getLogger("radio_purge")

_ENV = os.getenv("TITAN_ENV", "dev").strip().lower()
DEFAULT_DB = "titan" if _ENV in {"prod", "production"} else "titan_dev"
BATCH = 1000
ORPHAN_MIN_AGE_S = 24 * 3600


def _delete_audio(audio_root, rel, apply):
    """"supprime" (ou a supprimer en simulation), "absent" ou "verrouille"."""
    path = pcorg_radio.safe_audio_path(audio_root, rel)
    if not path or not os.path.isfile(path):
        return "absent"
    if apply:
        try:
            os.remove(path)
        except FileNotFoundError:
            return "absent"
        except OSError as exc:
            # fichier verrouille (lecteur ouvert, antivirus...) : l'echange est garde,
            # repris au prochain passage
            log.warning("audio verrouille, echange conserve : %s (%s)", rel, exc)
            return "verrouille"
    return "supprime"


def _purge_orphans(db, audio_root, now_ts, apply):
    """Fichiers audio sous la racine cites par aucun echange, plus vieux que 24 h.

    L'age protege un import en cours (fichiers copies avant l'ecriture des
    echanges). Liens symboliques ignores, jamais hors de la racine."""
    if not audio_root or not os.path.isdir(audio_root):
        return 0
    # Chemins absolus resolus des deux cotes (normcase : casse ignoree sous
    # Windows) : un rel non canonique ("a/./b", "a//b") ou d'une autre casse ne
    # fait pas paraitre orphelin un fichier cite.
    cites = set()
    for tx in db["radio_transmissions"].find({"audio": {"$type": "string"}}, {"audio": 1}):
        p = pcorg_radio.safe_audio_path(audio_root, tx["audio"])
        if p is not None:
            cites.add(os.path.normcase(p))
    n = 0
    for dirpath, dirnames, filenames in os.walk(audio_root, followlinks=False):
        for name in filenames:
            if os.path.splitext(name)[1].lower() not in pcorg_radio.AUDIO_MIMETYPES:
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, audio_root).replace(os.sep, "/")
            if os.path.islink(path):
                continue
            real = os.path.realpath(path)
            if not real.startswith(audio_root + os.sep) or os.path.normcase(real) in cites:
                continue
            try:
                if now_ts - os.lstat(path).st_mtime <= ORPHAN_MIN_AGE_S:
                    continue
                if apply:
                    os.remove(path)
            except OSError as exc:
                log.warning("audio orphelin non supprime : %s (%s)", rel, exc)
                continue
            n += 1
    return n


def purge(db, audio_root, now, apply):
    """Purge ce qui est echu a `now`. Rapport des comptes (simulation si apply=False)."""
    if apply and not audio_root:
        print("RADIO_AUDIO_ROOT non defini : purge refusee (les voix resteraient sur le disque).",
              file=sys.stderr)
        raise SystemExit(2)
    if audio_root:
        audio_root = os.path.realpath(audio_root)

    due = {"expire_at": {"$lte": now}}
    tx_col = db["radio_transmissions"]
    echanges = audio = invalides = verrouilles = 0
    fiches = set()
    ids = []

    def flush():
        nonlocal ids
        if not ids:
            return
        links = {"radio_links.tx_id": {"$in": ids}}
        fiches.update(d["_id"] for d in db["pcorg"].find(links, {"_id": 1}))
        if apply:
            db["pcorg"].update_many(
                links, {"$pull": {"radio_links": {"tx_id": {"$in": ids}}}, "$inc": {"bounce_rev": 1}})
            tx_col.delete_many({"_id": {"$in": ids}})
        ids = []

    for tx in tx_col.find(due, {"audio": 1}):
        rel = tx.get("audio")
        if rel and not pcorg_radio.safe_audio_path(audio_root, rel):
            # chemin invalide : on garde l'echange (et ses liens), repris au prochain passage
            invalides += 1
            log.warning("audio invalide, echange conserve : %s (%r)", tx["_id"], rel)
            continue
        etat = _delete_audio(audio_root, rel, apply) if rel else "absent"
        if etat == "verrouille":
            verrouilles += 1
            continue
        echanges += 1
        if etat == "supprime":
            audio += 1
        ids.append(tx["_id"])
        if len(ids) >= BATCH:
            flush()
    flush()

    sans_echeance = tx_col.count_documents({"expire_at": None})
    if sans_echeance:
        log.warning("%d echange(s) sans expire_at : jamais purges", sans_echeance)

    analyses = db["radio_analyses"].count_documents(due)
    lots_docs = list(db["radio_lots"].find(due, {"event": 1, "year": 1}))
    epreuves = {(d.get("event"), d.get("year")) for d in lots_docs}
    retex = 0
    if apply:
        # RETEX avant les lots : si la purge des RETEX echoue, le lot reste et un
        # nouveau passage reprend.
        for event, year in epreuves:
            retex += radio_retex.purge_retex_radio(db, event, year, now)
        db["radio_analyses"].delete_many(due)
        db["radio_lots"].delete_many(due)
    else:
        for event, year in epreuves:
            retex += db["edition_retex"].count_documents(radio_retex.retex_a_purger(event, year))

    # Apres les echanges : en ecriture, les voix des echanges purges sont deja
    # supprimees ; en simulation, encore citees (comptees dans audio_supprimes).
    orphelins = _purge_orphans(db, audio_root, time.time(), apply)  # age reel des fichiers
    # Zips deposes jamais balayes (page jamais rouverte) : processus separe du
    # serveur, aucun job vivant connu, donc tout ce qui a plus de 24 h.
    envois = radio_admin.sweep(radio_admin.UPLOAD_DIR, max_age_s=radio_admin.JOB_TTL_S,
                               unfinished_age_s=radio_admin.JOB_TTL_S, dry_run=not apply)

    report = {"echanges": echanges, "audio_supprimes": audio, "fiches_nettoyees": len(fiches),
              "analyses": analyses, "lots": len(lots_docs), "retex": retex,
              "sans_echeance": sans_echeance, "audio_invalides": invalides,
              "audio_verrouilles": verrouilles, "audio_orphelins": orphelins,
              "envois_balayes": envois}
    log.info("purge radio (%s) : %s", "ecriture" if apply else "simulation", json.dumps(report))
    return report


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="supprimer (sinon simulation)")
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--mongo", default=os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    db = MongoClient(args.mongo)[args.db]
    print("Base %s - mode %s" % (args.db, "ECRITURE" if args.apply else "SIMULATION"))
    rep = purge(db, pcorg_radio.audio_root(), datetime.now(timezone.utc), args.apply)
    print(json.dumps(rep))
    if not args.apply:
        print("Simulation : rien n'a ete supprime. Relancer avec --apply.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
