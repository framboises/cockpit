#!/usr/bin/env python3
"""
export_crise_collections.py - Export des collections `crise_*` de l'ancien outil
d'exercices de crise de Cockpit (parti dans Cerebro), AVANT leur suppression.

LECTURE SEULE : le script ne fait que lister, compter et lire. Il n'ecrit,
ne modifie ni ne supprime rien en base ; la suppression des collections est un
geste separe, sur accord du proprietaire (docs/claude/crise.md).

Collections attendues : crise_config (empreinte du PIN par exercice),
crise_auth_attempts (TTL 1 h), crise_livefeed_state, crise_livefeed_audit
(TTL 7 j). Toute collection dont le nom commence par `crise_` est prise.

Usage :
    python scripts/export_crise_collections.py --compter
        effectifs seuls (rien n'est ecrit, ni en base ni sur le disque)
    python scripts/export_crise_collections.py --dossier E:\\TITAN\\production\\cerebro-donnees\\sauvegardes\\cockpit-crise-AAAAMMJJ
        un fichier <collection>.jsonl par collection (une ligne = un document en
        JSON etendu canonique, relisible par mongoimport --mode=insert) et
        manifeste.json (base, date, effectifs, octets, sha256, index)

Options : --base <nom> (defaut : titan si TITAN_ENV=prod, sinon titan_dev).
Le dossier d'export doit etre absent ou vide, hors du depot Cockpit (il contient
les empreintes des PIN) ; le placer sous un dossier a acces restreint.
L'URI vient de MONGO_URI (jamais affichee).

Codes retour : 0 termine, 1 erreur, 2 argument ou dossier refuse.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

from bson import json_util
from bson.json_util import CANONICAL_JSON_OPTIONS
from pymongo import MongoClient

PREFIXE = "crise_"
DEPOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_ENV = os.getenv("TITAN_ENV", "dev").strip().lower()
BASE_DEFAUT = "titan" if _ENV in {"prod", "production"} else "titan_dev"


def collections_crise(db):
    """Noms des collections `crise_*`, tries (jamais les vues systeme)."""
    noms = db.list_collection_names(filter={"name": {"$regex": "^" + PREFIXE}})
    return sorted(n for n in noms if n.startswith(PREFIXE))


def dossier_refuse(dossier):
    """Motif de refus du dossier d'export, ou None s'il convient."""
    cible = os.path.abspath(dossier)
    try:
        dans_depot = os.path.commonpath([os.path.normcase(cible), os.path.normcase(DEPOT)]) == os.path.normcase(DEPOT)
    except ValueError:  # lecteurs differents (Windows)
        dans_depot = False
    if dans_depot:
        return "dossier dans le depot Cockpit refuse (donnees sensibles, risque de commit)"
    if os.path.exists(cible):
        if not os.path.isdir(cible):
            return "le chemin existe et n'est pas un dossier"
        if os.listdir(cible):
            return "dossier non vide : rien n'est ecrase, choisir un dossier neuf"
    return None


def exporter_collection(col, chemin):
    """Ecrit la collection en JSON Lines canonique ; rend (documents, octets, sha256)."""
    empreinte = hashlib.sha256()
    documents = 0
    octets = 0
    with open(chemin, "xb") as f:
        for doc in col.find({}, sort=[("_id", 1)]):
            ligne = (json_util.dumps(doc, json_options=CANONICAL_JSON_OPTIONS) + "\n").encode("utf-8")
            f.write(ligne)
            empreinte.update(ligne)
            documents += 1
            octets += len(ligne)
    return documents, octets, empreinte.hexdigest()


def index_lisibles(col):
    """Index de la collection (pour les recreer si besoin), sans valeur binaire."""
    return json.loads(json_util.dumps(col.index_information(), json_options=CANONICAL_JSON_OPTIONS))


def principal(argv):
    p = argparse.ArgumentParser(description="Export LECTURE SEULE des collections crise_* de Cockpit.")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--compter", action="store_true", help="effectifs seuls, rien n'est ecrit")
    mode.add_argument("--dossier", help="dossier d'export (absent ou vide, hors du depot)")
    p.add_argument("--base", default=BASE_DEFAUT, help="base MongoDB (defaut %s)" % BASE_DEFAUT)
    args = p.parse_args(argv)

    if args.dossier:
        motif = dossier_refuse(args.dossier)
        if motif:
            print("[export-crise] %s : %s" % (args.dossier, motif), file=sys.stderr)
            return 2

    uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
    client = MongoClient(uri, serverSelectionTimeoutMS=5000)
    try:
        db = client[args.base]
        noms = collections_crise(db)
        print("[export-crise] base %s : %d collection(s) %s*" % (args.base, len(noms), PREFIXE))
        if args.compter:
            for nom in noms:
                print("[export-crise]   %-28s %8d document(s)" % (nom, db[nom].count_documents({})))
            print("[export-crise] comptage seul : rien n'a ete ecrit")
            return 0

        dossier = os.path.abspath(args.dossier)
        os.makedirs(dossier, exist_ok=True)
        manifeste = {
            "base": args.base,
            "exporte_le": datetime.now(timezone.utc).isoformat(),
            "format": "JSON Lines, JSON etendu canonique (bson.json_util), un document par ligne",
            "collections": {},
        }
        for nom in noms:
            avant = db[nom].count_documents({})
            documents, octets, sha = exporter_collection(db[nom], os.path.join(dossier, nom + ".jsonl"))
            manifeste["collections"][nom] = {
                "fichier": nom + ".jsonl", "documents": documents, "compte_avant": avant,
                "octets": octets, "sha256": sha, "index": index_lisibles(db[nom]),
            }
            ecart = "" if documents == avant else " (compte avant : %d, ecart du a un TTL ou une ecriture)" % avant
            print("[export-crise]   %-28s %8d document(s) %10d octets%s" % (nom, documents, octets, ecart))
        with open(os.path.join(dossier, "manifeste.json"), "x", encoding="utf-8") as f:
            json.dump(manifeste, f, ensure_ascii=False, indent=2)
        print("[export-crise] export termine dans %s (manifeste.json) ; rien n'a ete modifie en base" % dossier)
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    try:
        sys.exit(principal(sys.argv[1:]))
    except Exception as exc:  # message court, jamais l'URI
        print("[export-crise] echec : %s" % type(exc).__name__, file=sys.stderr)
        sys.exit(1)
