"""Outils communs du traitement radio sur le Mac (tools/radio).

Le traitement tourne sur le Mac Studio, jamais sur le serveur : Cockpit
n'importe que le lot produit (voir docs/superpowers/specs/
2026-12-05-radio-retex-pipeline-design.md).
"""
import hashlib
import json
import os
import re
import sys
import unicodedata
from datetime import date, datetime

RACINE_DEPOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if RACINE_DEPOT not in sys.path:
    sys.path.insert(0, RACINE_DEPOT)

from pcorg_radio import TX_ID_RE, channel_excluded  # noqa: E402,F401  (source unique de l'exclusion MED SPEC)

CONSERVATION_ANS = 3

# "2026-09-26 07_50_57 From 24058(24058) to Grp 117(117) .wav"
NOM_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2}) (\d{2})_(\d{2})_(\d{2}) From ([^(]*)\((\d+)\) to (.*?)\s*\.wav$", re.I)


def lire_nom(chemin_relatif):
    """Canal (dossier parent), date, heure et emetteur d'un enregistrement, ou None."""
    parties = chemin_relatif.replace("\\", "/").split("/")
    if len(parties) < 2:
        return None
    m = NOM_RE.match(parties[-1])
    if not m:
        return None
    d, hh, mi, ss, _nom, radio_id, dest = m.groups()
    return {"canal": parties[-2], "date": d, "heure": f"{hh}:{mi}:{ss}",
            "radio_id": radio_id, "destinataire": dest.strip()}


def tx_id(chemin, annee):
    """Identifiant stable d'un echange : compatible avec le lot 24H Camions 2026 deja importe."""
    return f"rc{int(annee) % 100:02d}-" + hashlib.sha1(os.path.basename(chemin).encode()).hexdigest()[:16]


def slug(texte):
    return re.sub(r"[^A-Za-z0-9]+", "_", (texte or "").strip()).strip("_").upper()


def norm(texte):
    return unicodedata.normalize("NFKD", (texte or "").lower()).encode("ascii", "ignore").decode()


def dt_message(m):
    return datetime.strptime(m["date"] + " " + m["heure"], "%Y-%m-%d %H:%M:%S")


def echeance_conservation(derniere_date, ans=CONSERVATION_ANS):
    """Date de fin de conservation des voix (derniere journee de l'epreuve + N ans)."""
    d = date.fromisoformat(derniere_date)
    try:
        return d.replace(year=d.year + ans)
    except ValueError:  # 29 fevrier
        return d.replace(year=d.year + ans, day=28)


def lire_jsonl(chemin):
    if not os.path.exists(chemin):
        return []
    with open(chemin, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def ecrire_jsonl(chemin, lignes):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for l in lignes:
            f.write(json.dumps(l, ensure_ascii=False) + "\n")
    os.replace(tmp, chemin)


def ecrire_json(chemin, donnees):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(donnees, f, ensure_ascii=False, indent=1, default=str)
    os.replace(tmp, chemin)


def log(*args):
    print(*args, flush=True)
