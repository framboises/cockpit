"""Traitement complet des enregistrements radio d'une epreuve, sur le Mac Studio.

    ~/venvs/radio/bin/python -m tools.radio.traiter Recordings.zip --epreuve "24H CAMIONS" --annee 2026

Depuis la racine du depot cockpit. Enchaine : extraction -> inventaire ->
transcription (reprise automatique) -> lexique -> rattachement aux fiches ->
lot pour Cockpit. Les fiches sont lues dans la base locale (titan_dev =
derniere sauvegarde de prod restauree). Relancer la meme commande reprend
la ou le traitement s'est arrete.

Dossier de travail : ~/RadioTraitements/<EPREUVE>_<ANNEE>/ (hors Dropbox :
plusieurs Go de WAV). Le lot a envoyer a Cockpit y est ecrit :
lot_radio_<EPREUVE>_<ANNEE>.zip.
"""
import argparse
import os
import sys
import time

from . import extraction, lexique, lot, rattachement, transcription
from .commun import ecrire_json, ecrire_jsonl, lire_jsonl, log, slug


def main(argv=None):
    ap = argparse.ArgumentParser(description="Traitement radio d'une epreuve (Mac)")
    ap.add_argument("zip", help="zip des enregistrements (un dossier par canal)")
    ap.add_argument("--epreuve", required=True, help='nom de l\'epreuve dans Cockpit, ex. "24H CAMIONS"')
    ap.add_argument("--annee", required=True, type=int)
    ap.add_argument("--travail", default=os.path.expanduser("~/RadioTraitements"))
    ap.add_argument("--db", default="titan_dev", help="base locale ou lire les fiches")
    ap.add_argument("--mongo", default=os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    ap.add_argument("--modele", default=transcription.MODELE_DEFAUT)
    ap.add_argument("--lexique", default=lexique.LEXIQUE_DEFAUT)
    ap.add_argument("--categorie", default="PCO", help="prefixe des categories de fiches a rattacher ('' = toutes)")
    ap.add_argument("--transcription-existante", help="jsonl d'un passage precedent a reprendre (evite de retranscrire)")
    ap.add_argument("--jusqua", choices=["inventaire", "transcription", "lexique", "rattachement", "lot"], default="lot")
    a = ap.parse_args(argv)

    t0 = time.time()
    travail = os.path.join(a.travail, f"{slug(a.epreuve)}_{a.annee}")
    wav = os.path.join(travail, "wav")
    os.makedirs(travail, exist_ok=True)
    log(f"Epreuve {a.epreuve} {a.annee} - dossier de travail {travail}")

    extraction.extraire(a.zip, wav)
    inv = extraction.inventaire(wav, os.path.join(travail, "inventaire.jsonl"))
    if a.jusqua == "inventaire":
        return
    brut = os.path.join(travail, "transcription.jsonl")
    transcription.transcrire(inv, wav, brut, a.modele, a.transcription_existante)
    if a.jusqua == "transcription":
        return

    lex = lexique.charger(a.lexique)
    messages = lexique.appliquer(lire_jsonl(brut), lex)
    ecrire_jsonl(os.path.join(travail, "transcription_corrigee.jsonl"), messages)
    ecrire_json(os.path.join(travail, "termes_nouveaux.json"), lexique.termes_nouveaux(messages, lex))
    if a.jusqua == "lexique":
        return

    from pymongo import MongoClient
    db = MongoClient(a.mongo, serverSelectionTimeoutMS=5000)[a.db]
    dates = sorted({m["date"] for m in messages})
    fiches = rattachement.charger_fiches(db, a.epreuve, a.annee, dates, a.categorie)
    if not fiches:
        log(f"ATTENTION : aucune fiche {a.epreuve} {a.annee} dans {a.db} sur {dates} "
            "(restaurer la derniere sauvegarde de prod ?)")
    croisement = rattachement.croiser(messages, fiches)
    liens, utilises = rattachement.choisir_liens(croisement, messages, a.annee)
    compte = rattachement.comptage(croisement, liens, utilises)
    for x in croisement:
        x["rattachee"] = x["fiche_id"] in liens
    ecrire_json(os.path.join(travail, "croisement_fiches.json"), croisement)
    ecrire_json(os.path.join(travail, "comptage_rattachement.json"), compte)
    if a.jusqua == "rattachement":
        return

    try:
        zip_path, _ = lot.construire(os.path.join(travail, "lot"), a.epreuve, a.annee, utilises, liens, compte,
                                     wav, dates)
    except lot.LotRefuse as e:
        log(f"ARRET : {e}")
        return 2
    log(f"Termine en {(time.time() - t0) / 60:.0f} min. A importer dans Cockpit : {zip_path}")


if __name__ == "__main__":
    sys.exit(main())
