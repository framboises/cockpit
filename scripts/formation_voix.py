"""Voix du test PC Organisation (ElevenLabs), generees une fois et servies
comme fichiers statiques : ElevenLabs n'est jamais appele pendant le test.

    python scripts/formation_voix.py              # genere ce qui manque ou a change
    python scripts/formation_voix.py --force      # regenere tout
    python scripts/formation_voix.py --seulement r01,a1s1
    python scripts/formation_voix.py --verifier   # transcrit chaque fichier (controle)

Lignes parlees : messages radio (epreuve et entrainement), repliques des
appelants du 38 17 (etapes et reactions, cle `<choix>_r`), fiches de main
courante, appels radio des incidents des patrouilles, et l'essai de son de la
prise de poste. Chaque emetteur radio garde sa voix (CASTING, POSTES_ZONE).

Fichiers publies CHIFFRES (AES-GCM, une cle par fichier) : static/audio/formation/
<empreinte du chiffre>.bin = iv (12 octets) + chiffre. Le navigateur les precharge
pendant la lecture des regles mais ne peut les lire qu'avec la cle, envoyee dans
l'enonce au demarrage de l'epreuve (/debut). Noms impossibles a deviner. Seul
l'essai de son est publie en clair (essai.mp3). Le manifeste formation/voix_pcorg.json
(jamais servi) garde fichier, cle, duree_ms et l'empreinte de ce qui a ete demande :
une ligne inchangee n'est ni regeneree ni rechiffree. Les mp3 en clair restent dans
formation/.voix/ (cache local, ignore par git).

Cle : ELEVENLABS_API_KEY dans l'environnement ou dans le .env du depot (ecrit
par `npx @elevenlabs/cli onboard`, jamais commite). Effets audio : ffmpeg.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)

from formation import banque  # noqa: E402

SORTIE = os.path.join(RACINE, "static", "audio", "formation")
CACHE = os.path.join(RACINE, "formation", ".voix")  # mp3 en clair, jamais publies ni commites
MODELE = "eleven_v4"
TRAITEMENT = "3"  # a changer si les filtres ffmpeg changent : tout est regenere

# Voix francaises du compte (bibliotheque professionnelle ElevenLabs).
VOIX = {
    "alain": "qEqs132fQmytmOsVez6J",      # homme, animateur radio
    "maxime": "7Pm7442WzqlfkW9vjmO9",     # homme, naturel
    "nicolas": "2AGrjHJgmTgUqzy68M9W",    # homme, voix grave
    "franck": "qNJqclOgbiButMcyYv6d",     # homme, parisien
    "kevin": "Xgb3SR8idOHy8scGICeJ",      # homme jeune, net
    "olivier": "GFj5Qf6cNQ3Lgp8VKBwc",    # homme age
    "clemence": "i21CEl4V2LyRfaESBSjO",   # femme jeune
    "victoria": "WeAAwKYcS06VmXw086yZ",   # femme, posee
    "victoria_j": "O31r762Gb3WFygrEOGh0",  # femme jeune
    "sarah": "b6nVfb3l2zshrLZTvqbs",      # femme jeune, professionnelle
    "claire": "HuLbOdhRlvQQN8oPP0AJ",     # femme jeune
    "sarah_n": "wF1qws7ObfcJCIyAdFai",    # femme, presentatrice
    "darlene": "brPzcy4pXMIUtw6RPYu0",    # femme
}

# Une voix par emetteur, la meme dans toutes les epreuves.
CASTING = {
    "Patrouille 1": "franck", "Patrouille 2": "maxime", "Patrouille 3": "kevin",
    "Patrouille 4": "nicolas", "Tango 1": "alain", "Tango 2": "olivier", "Tango 3": "darlene",
    "Moto 1": "sarah", "Secours 1": "victoria", "Placiers du Houx": "victoria",
    "Camping du Houx": "sarah_n", "Porte Est": "clemence",
    "Chef de poste Tribune 40": "victoria_j",
}
APPELANTS = {"a1": ("victoria_j", "[panicked]"), "a2": ("darlene", "[worried, on the verge of tears]")}
# Appels radio des incidents des patrouilles : le chef de poste de la zone appelle.
POSTES_ZONE = {
    "Village": "clemence", "Grand Paddock": "alain", "Tribunes": "nicolas", "Parking Sud": "sarah",
    "Maison Blanche": "franck", "Camping Nord": "sarah_n", "Accès Est": "kevin", "Zone Est": "olivier",
}
ESSAI = ("essai", "PC Org de Patrouille 2, parlez. Essai radio, comment me recevez-vous ?", "maxime")

FILTRES = {
    # canal radio : bande etroite, compression, souffle de squelch avant / apres
    "radio": "highpass=f=320,lowpass=f=3100,acompressor=threshold=-20dB:ratio=4:attack=5:release=80,"
             "loudnorm=I=-16:TP=-1.5:LRA=7",
    # ligne telephonique : 300-3400 Hz, echantillonnage telephone
    "tel": "highpass=f=300,lowpass=f=3400,aresample=8000,aresample=44100,"
           "acompressor=threshold=-20dB:ratio=3,loudnorm=I=-16:TP=-1.5:LRA=7",
}


def _cle_api():
    if os.getenv("ELEVENLABS_API_KEY"):
        return
    chemin = os.path.join(RACINE, ".env")
    if os.path.exists(chemin):
        with open(chemin, encoding="utf-8") as f:
            for ligne in f:
                k, _, v = ligne.strip().partition("=")
                k = k.replace("export ", "").strip()
                if k == "ELEVENLABS_API_KEY" and v:
                    os.environ[k] = v.strip().strip("'\"")
    if not os.getenv("ELEVENLABS_API_KEY"):
        sys.exit("ELEVENLABS_API_KEY absente (lancer : npx -y @elevenlabs/cli@latest onboard init)")


def emetteur(texte):
    """« [PRIORITE, PRIORITE.] Appele de Appelant, parlez. ... » -> Appelant."""
    t = texte.replace("PRIORITÉ, PRIORITÉ. ", "")
    m = re.match(r"^.+? de (.+?), parlez\.", t)
    if not m:
        raise ValueError("procedure radio absente : %r" % texte)
    return m.group(1)


def dit(texte):
    """Texte prononce : ACO lettre par lettre, sigles de lieux detaches (H40 -> H 40),
    heures en toutes lettres."""
    t = re.sub(r"\bACO\b", "A, C, O", texte)  # sigle dit lettre par lettre (consigne du 29/11)
    t = t.replace("du Houx", "du Hou")  # houx se dit « ou », jamais « hô »
    t = t.replace("P7G", "P 7 G").replace("CIK", "C, I, K")  # sigles dits lettre par lettre
    t = re.sub(r"\b([A-Z])(\d+)\b", r"\1 \2", t)
    t = re.sub(r"\b(\d{1,2}) h (\d{2})\b", r"\1 heures \2", t)
    return t


def lignes():
    """[(cle, texte prononce, voix, filtre)] de tout le test."""
    b = banque.charger()
    out = []
    for m in b["radio"] + b["entrainement"]["radio"]:
        t = dit(m["texte"])
        if m["priorite"]:
            t = t.replace("PRIORITÉ, PRIORITÉ. ", "PRIORITÉ ! PRIORITÉ ! ")
        out.append((m["id"], t, CASTING[emetteur(m["texte"])], "radio"))
    for f in b["mc"]["fiches"]:
        out.append((f["id"], dit(f["texte"]), CASTING[f["de"]], "radio"))
    for a in b["appel"]:
        voix, ton = APPELANTS[a["id"]]
        for e in a["etapes"]:
            out.append((e["id"], ton + " " + dit(e["appelant"]), voix, "tel"))
            for c in e["choix"]:
                if c.get("reaction"):
                    out.append((c["id"] + "_r", ton + " " + dit(c["reaction"]), voix, "tel"))
    for i in b["patrouilles"]["INCIDENTS"] + b["entrainement"]["patrouilles"]["INCIDENTS"]:
        out.append((i["id"], dit(banque.appel_incident(i)), POSTES_ZONE[i["zone"]], "radio"))
    out.append((ESSAI[0], ESSAI[1], ESSAI[2], "radio"))
    return out


def _empreinte(texte, voix, filtre):
    s = "|".join([MODELE, VOIX[voix], texte, FILTRES[filtre], TRAITEMENT])
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]


def _ffmpeg(brut, dest, filtre):
    if filtre == "radio":
        # souffle bref (squelch) a l'ouverture et a la fermeture du canal
        graphe = ("anoisesrc=d=0.12:c=pink:a=0.06:r=44100,highpass=f=800,lowpass=f=3000[o];"
                  "[0:a]aresample=44100,aformat=channel_layouts=mono," + FILTRES["radio"] + "[v];"
                  "anoisesrc=d=0.18:c=pink:a=0.08:r=44100,highpass=f=800,lowpass=f=3000[f];"
                  "[o][v][f]concat=n=3:v=0:a=1[s]")
    else:
        graphe = "[0:a]aresample=44100,aformat=channel_layouts=mono," + FILTRES["tel"] + "[s]"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", brut, "-filter_complex", graphe, "-map", "[s]",
                    "-ac", "1", "-ar", "44100", "-b:a", "64k", dest], check=True)


def _duree_ms(chemin):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                        "default=nw=1:nk=1", chemin], check=True, capture_output=True, text=True)
    return int(round(float(r.stdout.strip()) * 1000))


def _chiffrer(clair, cle):
    """iv + AES-GCM(clair) ; nom de fichier = empreinte du resultat."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    iv = os.urandom(12)
    data = iv + AESGCM(cle).encrypt(iv, clair, None)
    return hashlib.sha256(data).hexdigest()[:20] + ".bin", data


def _publier(cle_ligne, chemin_clair, prec):
    """Publie la ligne : essai en clair, le reste chiffre (cle reprise si inchangee)."""
    import base64
    with open(chemin_clair, "rb") as f:
        clair = f.read()
    if cle_ligne == ESSAI[0]:
        with open(os.path.join(SORTIE, "essai.mp3"), "wb") as f:
            f.write(clair)
        return {"fichier": "essai.mp3"}
    if prec and prec.get("cle") and prec.get("fichier", "").endswith(".bin") \
            and os.path.exists(os.path.join(SORTIE, prec["fichier"])):
        return {"fichier": prec["fichier"], "cle": prec["cle"]}
    cle = os.urandom(16)
    nom, data = _chiffrer(clair, cle)
    with open(os.path.join(SORTIE, nom), "wb") as f:
        f.write(data)
    return {"fichier": nom, "cle": base64.b64encode(cle).decode("ascii")}


def generer(force=False, seulement=None):
    from elevenlabs import ElevenLabs
    _cle_api()
    client = ElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"])
    os.makedirs(SORTIE, exist_ok=True)
    os.makedirs(CACHE, exist_ok=True)
    try:
        with open(banque.CHEMIN_VOIX, encoding="utf-8") as f:
            manifeste = json.load(f)
    except FileNotFoundError:
        manifeste = {"lignes": {}}
    anciennes = manifeste.get("lignes", {})
    nouvelles, faites = {}, 0
    for cle, texte, voix, filtre in lignes():
        emp = _empreinte(texte, voix, filtre)
        clair = os.path.join(CACHE, cle + ".mp3")
        ancien_public = os.path.join(SORTIE, cle + ".mp3")  # avant le chiffrement (29/11)
        if not os.path.exists(clair) and os.path.exists(ancien_public) and cle != ESSAI[0]:
            os.replace(ancien_public, clair)
        prec = anciennes.get(cle)
        a_faire = force or prec is None or prec.get("empreinte") != emp or not os.path.exists(clair)
        if seulement is not None:
            a_faire = cle in seulement
        if a_faire:
            audio = client.text_to_speech.convert(text=texte, voice_id=VOIX[voix], model_id=MODELE,
                                                  language_code="fr", output_format="mp3_44100_128")
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
                for morceau in audio:
                    tmp.write(morceau)
            try:
                _ffmpeg(tmp.name, clair, filtre)
            finally:
                os.unlink(tmp.name)
            prec = None  # nouveau son : nouvelle cle, nouveau fichier
            faites += 1
        ligne = {"duree_ms": _duree_ms(clair), "voix": voix, "filtre": filtre, "empreinte": emp, "texte": texte}
        ligne.update(_publier(cle, clair, prec))
        nouvelles[cle] = ligne
        if a_faire:
            print("%-10s %5d ms  %-10s %s" % (cle, ligne["duree_ms"], voix, texte))
    # fichiers publies orphelins (ligne retiree ou rechiffree) : supprimes
    publies = {v["fichier"] for v in nouvelles.values()}
    for nom in os.listdir(SORTIE):
        if nom not in publies:
            os.unlink(os.path.join(SORTIE, nom))
    with open(banque.CHEMIN_VOIX, "w", encoding="utf-8") as f:
        json.dump({"modele": MODELE, "lignes": dict(sorted(nouvelles.items()))}, f,
                  ensure_ascii=False, indent=1)
        f.write("\n")
    print("%d ligne(s) generee(s), %d au total" % (faites, len(nouvelles)))


def _mots(t):
    t = re.sub(r"\[[^\]]*\]", " ", t.lower())
    return re.findall(r"[a-zàâçéèêëîïôûùüÿœ0-9]+", t)


def verifier():
    """Transcrit chaque fichier et signale ceux qui s'ecartent du texte."""
    from difflib import SequenceMatcher
    from elevenlabs import ElevenLabs
    _cle_api()
    client = ElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"])
    with open(banque.CHEMIN_VOIX, encoding="utf-8") as f:
        man = json.load(f)["lignes"]
    ecarts = 0
    for cle, v in man.items():
        texte = None
        for _essai in range(3):
            try:
                with open(os.path.join(CACHE, cle + ".mp3"), "rb") as f:
                    texte = client.speech_to_text.convert(file=f, model_id="scribe_v3", language_code="fr").text
                break
            except Exception as e:  # coupure reseau : on reessaie
                err = e
        if texte is None:
            print("?? %-10s transcription impossible : %s" % (cle, err))
            ecarts += 1
            continue
        attendu, entendu = _mots(v["texte"]), _mots(texte)
        ratio = SequenceMatcher(None, attendu, entendu).ratio()
        drapeau = "  " if ratio >= 0.8 else "!!"
        ecarts += ratio < 0.8
        print("%s %-10s %.2f  %s" % (drapeau, cle, ratio, texte))
    print("%d ecart(s)" % ecarts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--force", action="store_true")
    p.add_argument("--seulement", help="cles separees par des virgules")
    p.add_argument("--verifier", action="store_true")
    a = p.parse_args()
    if a.verifier:
        verifier()
    else:
        generer(force=a.force, seulement=set(a.seulement.split(",")) if a.seulement else None)
