"""Voix du test PC Organisation (formation/voix_pcorg.json, static/audio/formation) :
chaque ligne parlee a son fichier, a jour, et rien d'autre que des noms de
fichiers ne part avant l'epreuve."""
import json
import os
import random
import sys

from formation import banque

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIO = os.path.join(RACINE, "static", "audio", "formation")
sys.path.insert(0, os.path.join(RACINE, "scripts"))
import formation_voix  # noqa: E402


def _manifeste():
    with open(banque.CHEMIN_VOIX, encoding="utf-8") as f:
        return json.load(f)["lignes"]


def test_chaque_ligne_parlee_a_sa_voix_a_jour():
    man = _manifeste()
    for cle, texte, voix, filtre in formation_voix.lignes():
        assert cle in man, cle
        assert man[cle]["empreinte"] == formation_voix._empreinte(texte, voix, filtre), \
            "%s : texte change, relancer scripts/formation_voix.py" % cle
        assert os.path.exists(os.path.join(AUDIO, man[cle]["fichier"])), cle


def test_emetteurs_radio_ont_une_voix():
    b = banque.charger()
    for m in b["radio"] + b["entrainement"]["radio"]:
        assert formation_voix.emetteur(m["texte"]) in formation_voix.CASTING, m["id"]


def test_prononciation():
    assert formation_voix.dit("Le PC de l'ACO") == "Le PC de l'A, C, O"
    assert formation_voix.dit("emplacement H40 à 22 h 41") == "emplacement H 40 à 22 heures 41"
    assert formation_voix.dit("Placiers du Houx") == "Placiers du Hou"


def test_enonces_portent_les_voix():
    r = banque.enonce("radio", random.Random(1))
    assert all(m.get("audio") and isinstance(m.get("duree_ms"), int) for m in r["messages"])
    a = banque.enonce("appel", random.Random(1))
    for ap in a["appels"]:
        for e in ap["etapes"]:
            assert e.get("audio"), e["id"]
            for c in e["choix"]:
                assert ("reaction" in c) is ("audio_reaction" in c), c["id"]
    assert all(f.get("audio") for f in banque.enonce("mc", random.Random(1))["fiches"])


def test_voix_epreuve_noms_seulement():
    f = banque.voix_epreuve("radio")
    assert f and all(x.endswith(tuple("0123456789abcdef")) and ".mp3?v=" in x for x in f)
    assert banque.voix_epreuve("logique") == []
