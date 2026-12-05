"""Etape finale : lot a importer dans Cockpit (aucun echange MED SPEC, controle bloquant).

Contenu : transmissions.jsonl, liens.json, manifest.json, audio/<EPREUVE>/<ANNEE>/<CANAL>/<tx_id>.mp3
(mono 16 kHz 32 kbps), puis lot_radio_<EPREUVE>_<ANNEE>.zip.
"""
import hashlib
import os
import subprocess
import zipfile
from datetime import datetime, timezone

from .commun import (CONSERVATION_ANS, channel_excluded, dt_message, echeance_conservation, ecrire_json,
                     ecrire_jsonl, log, slug)

VERSION_LOT = 1


class LotRefuse(Exception):
    pass


def chemin_audio(epreuve, annee, canal, k):
    return f"{slug(epreuve)}/{int(annee)}/{slug(canal)}/{k}.mp3"


def sha256(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def convertir(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", src, "-ac", "1", "-ar", "16000",
                    "-b:a", "32k", dst + ".part.mp3"], check=True)
    os.replace(dst + ".part.mp3", dst)


def construire(dossier_lot, epreuve, annee, utilises, liens, comptage, dossier_wav, toutes_dates):
    exclus = [k for k, m in utilises.items() if channel_excluded(m["canal"])]
    if exclus:
        raise LotRefuse(f"{len(exclus)} echanges MED SPEC dans le lot : refuse")
    os.makedirs(dossier_lot, exist_ok=True)
    lignes = []
    for k, m in sorted(utilises.items(), key=lambda kv: dt_message(kv[1])):
        lignes.append({"id": k, "canal": m["canal"], "date": m["date"], "heure": m["heure"],
                       "radio_id": m.get("radio_id"), "duree": m.get("duree"), "texte": m.get("texte"),
                       "texte_corrige": m.get("texte_corrige"),
                       "audio": chemin_audio(epreuve, annee, m["canal"], k), "event": epreuve, "year": int(annee)})
    ecrire_jsonl(os.path.join(dossier_lot, "transmissions.jsonl"), lignes)
    ecrire_json(os.path.join(dossier_lot, "liens.json"), liens)

    attendus = {os.path.join(dossier_lot, "audio", l["audio"]) for l in lignes}
    racine_audio = os.path.join(dossier_lot, "audio")
    if os.path.isdir(racine_audio):  # extraits d'un passage precedent qui ne sont plus dans le lot
        for base, _, fichiers in os.walk(racine_audio):
            for f in fichiers:
                p = os.path.join(base, f)
                if p not in attendus:
                    os.remove(p)
    faits = 0
    for l, (k, m) in zip(lignes, sorted(utilises.items(), key=lambda kv: dt_message(kv[1]))):
        dst = os.path.join(dossier_lot, "audio", l["audio"])
        if not os.path.exists(dst):
            convertir(os.path.join(dossier_wav, m["fichier"]), dst)
            faits += 1
    log(f"Audio : {len(lignes)} extraits ({faits} convertis a ce passage)")

    echeance = echeance_conservation(max(toutes_dates))
    manifeste = {
        "type": "lot_radio", "version": VERSION_LOT, "epreuve": epreuve, "annee": int(annee),
        "genere_le": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "periode": {"debut": min(toutes_dates), "fin": max(toutes_dates)},
        "conservation_ans": CONSERVATION_ANS, "expire_le": echeance.isoformat(),
        "canaux_exclus": ["MED SPEC"], "comptage": comptage,
        "fichiers": {n: sha256(os.path.join(dossier_lot, n)) for n in ("transmissions.jsonl", "liens.json")},
        "nb_audio": len(lignes),
    }
    ecrire_json(os.path.join(dossier_lot, "manifest.json"), manifeste)

    zip_path = os.path.join(os.path.dirname(dossier_lot), f"lot_radio_{slug(epreuve)}_{int(annee)}.zip")
    with zipfile.ZipFile(zip_path + ".part", "w", zipfile.ZIP_DEFLATED) as z:
        for base, _, fichiers in os.walk(dossier_lot):
            for f in sorted(fichiers):
                if f.startswith(".") or f.endswith((".tmp", ".part.mp3")):
                    continue
                p = os.path.join(base, f)
                z.write(p, os.path.relpath(p, dossier_lot),
                        compress_type=zipfile.ZIP_STORED if f.endswith(".mp3") else zipfile.ZIP_DEFLATED)
    os.replace(zip_path + ".part", zip_path)
    log(f"Lot : {zip_path} ({os.path.getsize(zip_path) / 1e6:.1f} Mo), conservation jusqu'au {echeance:%d/%m/%Y}")
    return zip_path, manifeste
