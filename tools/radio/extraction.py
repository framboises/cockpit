"""Etape 1 : extraction du zip des enregistrements et inventaire (canal, horodatage, duree, niveau)."""
import os
import wave
import zipfile

from .commun import ecrire_jsonl, lire_jsonl, lire_nom, log

MARQUEUR = ".extraction_terminee"


def extraire(zip_path, dossier_wav):
    """Extrait les seuls .wav sous <canal>/<fichier>. Rejoue sans rien refaire si deja termine."""
    if os.path.exists(os.path.join(dossier_wav, MARQUEUR)):
        log("Extraction : deja faite")
        return
    os.makedirs(dossier_wav, exist_ok=True)
    n = 0
    with zipfile.ZipFile(zip_path) as z:
        for info in z.infolist():
            nom = info.filename.replace("\\", "/")
            parties = [p for p in nom.split("/") if p]
            if info.is_dir() or len(parties) < 2 or not nom.lower().endswith(".wav"):
                continue
            if "__MACOSX" in parties or parties[-1].startswith("._") or ".." in parties:
                continue
            canal, fichier = parties[-2], parties[-1]
            cible = os.path.join(dossier_wav, canal, fichier)
            if os.path.exists(cible) and os.path.getsize(cible) == info.file_size:
                n += 1
                continue
            os.makedirs(os.path.dirname(cible), exist_ok=True)
            with z.open(info) as src, open(cible + ".part", "wb") as dst:
                while True:
                    bloc = src.read(1 << 20)
                    if not bloc:
                        break
                    dst.write(bloc)
            os.replace(cible + ".part", cible)
            n += 1
    open(os.path.join(dossier_wav, MARQUEUR), "w").close()
    log(f"Extraction : {n} enregistrements")


def mesurer(chemin):
    """Duree (s) et niveau RMS (echelle 16 bits, comme audioop.rms) d'un WAV."""
    import numpy as np
    with wave.open(chemin) as w:
        sw, ch, fr, n = w.getsampwidth(), w.getnchannels(), w.getframerate(), w.getnframes()
        brut = w.readframes(n)
    if sw == 2:
        x = np.frombuffer(brut, dtype="<i2").astype(np.float64)
    elif sw == 1:
        x = (np.frombuffer(brut, dtype=np.uint8).astype(np.float64) - 128) * 256
    else:
        x = np.frombuffer(brut, dtype="<i4").astype(np.float64) / 65536
    if ch > 1:
        x = x[: len(x) // ch * ch].reshape(-1, ch).mean(axis=1)
    duree = len(x) / fr if fr else 0.0
    rms = float(np.sqrt(np.mean(x * x))) if len(x) else 0.0
    return round(duree, 1), int(rms)


def inventaire(dossier_wav, sortie):
    """Liste des enregistrements avec leur mesure ; reprend les mesures deja faites."""
    deja = {r["fichier"]: r for r in lire_jsonl(sortie)}
    lignes, ignores = [], 0
    for canal in sorted(os.listdir(dossier_wav)):
        dc = os.path.join(dossier_wav, canal)
        if not os.path.isdir(dc):
            continue
        for fichier in sorted(os.listdir(dc)):
            rel = f"{canal}/{fichier}"
            if rel in deja:
                lignes.append(deja[rel])
                continue
            info = lire_nom(rel)
            if not info:
                ignores += 1
                continue
            try:
                duree, rms = mesurer(os.path.join(dc, fichier))
            except (wave.Error, EOFError, OSError):
                ignores += 1
                continue
            lignes.append(dict(info, fichier=rel, duree=duree, rms=rms))
    lignes.sort(key=lambda r: (r["date"], r["heure"], r["canal"], r["fichier"]))
    ecrire_jsonl(sortie, lignes)
    log(f"Inventaire : {len(lignes)} enregistrements, {ignores} ignores (nom ou format illisible)")
    return lignes
