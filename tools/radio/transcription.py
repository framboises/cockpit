"""Etape 2 : transcription Whisper (MLX, local) avec filtres anti-hallucination.

Reprise : chaque enregistrement transcrit est ajoute aussitot au fichier de
sortie ; une relance repart du premier non transcrit.
"""
import json
import os

from .commun import lire_jsonl, log

MODELE_DEFAUT = "mlx-community/whisper-large-v3-mlx"
DUREE_MIN = 0.6
RMS_MIN = 80


def statut_texte(texte):
    non_latin = sum(1 for c in texte if ord(c) > 0x24F)
    return "douteux" if (non_latin > 2 or not texte) else "ok"


def filtrer_segments(segments):
    garde = [s for s in segments if s.get("no_speech_prob", 0) < 0.6 and s.get("avg_logprob", 0) > -1.2
             and s.get("compression_ratio", 0) < 2.4]
    return " ".join(s["text"].strip() for s in garde).strip()


def transcrire(inventaire, dossier_wav, sortie, modele=MODELE_DEFAUT, existante=None):
    deja = {r["fichier"] for r in lire_jsonl(sortie)}
    reprise = {}
    if existante:
        for r in lire_jsonl(existante):
            reprise[os.path.basename(r.get("fichier") or "")] = r
    a_faire = [r for r in inventaire if r["fichier"] not in deja]
    log(f"Transcription : {len(deja)} deja faites, {len(a_faire)} a faire"
        + (f" (dont reprises d'une transcription existante : "
           f"{sum(1 for r in a_faire if os.path.basename(r['fichier']) in reprise)})" if reprise else ""))
    if not a_faire:
        return
    whisper = None
    with open(sortie, "a", encoding="utf-8") as out:
        for i, r in enumerate(a_faire, 1):
            rec = dict(r)
            ancien = reprise.get(os.path.basename(r["fichier"]))
            if ancien is not None:
                rec.update(texte=ancien.get("texte", ""), statut=ancien.get("statut", "ok"), source="reprise")
            elif r["duree"] < DUREE_MIN or r["rms"] < RMS_MIN:
                rec.update(texte="", statut="silence")
            else:
                if whisper is None:
                    import mlx_whisper as whisper
                res = whisper.transcribe(
                    os.path.join(dossier_wav, r["fichier"]), path_or_hf_repo=modele, language="fr",
                    condition_on_previous_text=False, temperature=0.0, no_speech_threshold=0.5,
                    compression_ratio_threshold=2.0, logprob_threshold=-1.0)
                texte = filtrer_segments(res.get("segments") or [])
                rec.update(texte=texte, statut=statut_texte(texte))
            out.write(json.dumps(rec, ensure_ascii=False) + "\n")
            out.flush()
            if i % 200 == 0 or i == len(a_faire):
                log(f"  {i}/{len(a_faire)}  {rec['canal']} {rec['date']} {rec['heure']}")
