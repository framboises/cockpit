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
    assert formation_voix.dit("parking P7G, Paddock CIK") == "parking P 7 G, Paddock C, I, K"


def test_enonces_portent_les_voix():
    r = banque.enonce("radio", random.Random(1))
    assert all(m["audio"]["f"] and m["audio"]["k"] and isinstance(m.get("duree_ms"), int) for m in r["messages"])
    a = banque.enonce("appel", random.Random(1))
    for ap in a["appels"]:
        for e in ap["etapes"]:
            assert e.get("audio"), e["id"]
            for c in e["choix"]:
                assert ("reaction" in c) is ("audio_reaction" in c), c["id"]
    assert all(f.get("audio") for f in banque.enonce("mc", random.Random(1))["fiches"])
    p = banque.enonce("patrouilles", random.Random(1))
    for i in p["INCIDENTS"]:
        assert i["audio"]["k"] and i["appel"] == "PC Org de Chef de poste %s, parlez. %s." % (i["zone"], i["txt"]), i["id"]


def test_voix_epreuve_noms_seulement():
    """Avant /debut : des noms de fichiers chiffres, impossibles a deviner, sans cle."""
    for ep in ("radio", "appel", "mc", "patrouilles"):
        f = banque.voix_epreuve(ep)
        assert f and all(x.endswith(".bin") and len(x) == 24 for x in f), ep
    ids = [m["id"] for m in banque.charger()["radio"]]
    assert not any(i in x for x in banque.voix_epreuve("radio") for i in ids)
    assert banque.voix_epreuve("logique") == []


def test_fichiers_publies_chiffres():
    """Seul l'essai de son est publie en clair ; un fichier se dechiffre avec sa cle en mp3."""
    import base64
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    man = _manifeste()
    publies = sorted(os.listdir(AUDIO))
    assert [x for x in publies if not x.endswith(".bin")] == ["essai.mp3"]
    assert set(publies) == {v["fichier"] for v in man.values()}
    v = man["r01"]
    with open(os.path.join(AUDIO, v["fichier"]), "rb") as f:
        data = f.read()
    assert data[:3] != b"ID3" and data[:2] != b"\xff\xfb"
    clair = AESGCM(base64.b64decode(v["cle"])).decrypt(data[:12], data[12:], None)
    assert clair[:3] == b"ID3" or clair[0] == 0xFF


def test_consignes_disent_departement_jamais_secteur():
    """Decision du 29/11 : « departement Sud-Est » dans tout texte vu par le candidat."""
    import glob
    fichiers = [f for f in glob.glob(os.path.join(RACINE, "static", "js", "formation", "*.js")) if not f.endswith("admin.js")]
    fichiers += [os.path.join(RACINE, "templates", "formation", n) for n in ("accueil.html", "test.html")]
    for chemin in fichiers:
        with open(chemin, encoding="utf-8") as f:
            for n, ligne in enumerate(f, 1):
                code = ligne.split("//")[0] if chemin.endswith(".js") else ligne
                if code.lstrip().startswith("*"):
                    continue
                assert "secteur" not in code.lower(), "%s:%d" % (os.path.basename(chemin), n)
    for _cle, texte, _v, _f in formation_voix.lignes():
        assert "secteur" not in texte.lower(), _cle
