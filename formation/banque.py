"""Banque de questions du test PC Organisation (formation/banque_pcorg.json).

Le JSON reprend la maquette test_pcorg.html (RADIO, CALLS, CATS / ZONES / MOYENS
/ MC, plan et moyens des patrouilles, BADGES, LOGIC, JUDGE) avec des ids stables :
radio r01..r14, appel a1 / etape a1s1 / choix a1s1c1, main courante m1..m3,
incidents I1..I8, badges b01..b10, logique l1 / choix l1c1, situations s1 / s1c1.

`enonce()` construit ce qui part vers le candidat :
- appel, mc, logique, situations : sans `points`, `ans`, `a`, `ok`, questions
  et choix melanges par le `rng` fourni (spec 12). Les etapes d'un appel gardent
  leur ordre (c'est une conversation) ; les listes de la main courante
  (categories, lieux, moyens) restent dans l'ordre de la maquette.
- radio, patrouilles, acces : ordre fixe, identique pour tous. Jamais la reponse
  attendue : ni `pour_moi` (radio) ni `ok` (acces) ; le retour au candidat
  pendant l'epreuve est neutre (« pris », « decision enregistree »). La
  `priorite` d'un message radio part : elle est dite dans le message.
- voix : chaque ligne parlee (message radio, replique d'un appelant, fiche de
  main courante, appel radio d'un incident des patrouilles) porte `audio` =
  {f: fichier chiffre de static/audio/formation, k: sa cle AES-GCM} d'apres le
  manifeste formation/voix_pcorg.json (scripts/formation_voix.py). La cle ne part
  qu'avec l'enonce (/debut) ; avant, `voix_epreuve` ne donne que les noms des
  fichiers a precharger. Un message radio porte aussi `duree_ms`, qui allonge
  son creneau d'affichage (correction.radio_affichages_ms) ; un incident porte
  `appel`, le texte de l'appel radio qui le signale.
"""
import copy
import json
import os

_DOSSIER = os.path.dirname(os.path.abspath(__file__))
_CHEMIN = os.path.join(_DOSSIER, "banque_pcorg.json")
CHEMIN_VOIX = os.path.join(_DOSSIER, "voix_pcorg.json")
_cache = None

_SECRETS = ("points", "ans", "a", "ok", "pour_moi")

# Questions tirees au hasard pour chaque candidat (29/11 : banque au moins 4 fois plus
# grande, pour que les candidats ne se passent pas les questions).
TIRAGE = {"logique": 5, "situations": 3}


def charger_voix():
    """Manifeste des voix {cle: {fichier, v, duree_ms, ...}} ; vide sans manifeste."""
    try:
        with open(CHEMIN_VOIX, encoding="utf-8") as f:
            return json.load(f).get("lignes", {})
    except FileNotFoundError:
        return {}


def _audio(voix, cle):
    v = voix.get(cle)
    return {"f": v["fichier"], "k": v["cle"]} if v and v.get("cle") else None


def appel_incident(inc):
    """Appel radio qui signale un incident des patrouilles : le chef de poste de la zone."""
    return "PC Org de Chef de poste %s, parlez. %s." % (inc["zone"], inc["txt"].rstrip("."))


def _avec_voix(b, voix):
    """Ajoute `audio` (et `duree_ms` a la radio) aux lignes parlees de la banque."""
    for m in b["radio"] + b["entrainement"]["radio"]:
        if m["id"] in voix:
            m["audio"] = _audio(voix, m["id"])
            m["duree_ms"] = int(voix[m["id"]]["duree_ms"])
    for f in b["mc"]["fiches"]:
        if f["id"] in voix:
            f["audio"] = _audio(voix, f["id"])
    for i in b["patrouilles"]["INCIDENTS"] + b["entrainement"]["patrouilles"]["INCIDENTS"]:
        i["appel"] = appel_incident(i)
        if i["id"] in voix:
            i["audio"] = _audio(voix, i["id"])
            i["duree_ms"] = int(voix[i["id"]]["duree_ms"])  # pour ne repeter un appel que s'il peut finir
    for a in b["appel"]:
        for e in a["etapes"]:
            if e["id"] in voix:
                e["audio"] = _audio(voix, e["id"])
            for c in e["choix"]:
                if c.get("reaction") and c["id"] + "_r" in voix:
                    c["audio_reaction"] = _audio(voix, c["id"] + "_r")
    return b


def _banque():
    """Banque en cache, voix comprises, a ne pas modifier (usage interne du module)."""
    global _cache
    if _cache is None:
        with open(_CHEMIN, encoding="utf-8") as f:
            _cache = _avec_voix(json.load(f), charger_voix())
    return _cache


def voix_epreuve(epreuve):
    """Fichiers audio d'une epreuve (noms versionnes seulement, aucun texte) :
    le navigateur les charge pendant la lecture des regles."""
    b = _banque()
    if epreuve == "radio":
        lignes = b["radio"] + b["entrainement"]["radio"]
    elif epreuve == "mc":
        lignes = b["mc"]["fiches"]
    elif epreuve == "patrouilles":
        lignes = b["patrouilles"]["INCIDENTS"] + b["entrainement"]["patrouilles"]["INCIDENTS"]
    elif epreuve == "appel":
        lignes = []
        for a in b["appel"]:
            for e in a["etapes"]:
                lignes.append(e)
                lignes += [{"audio": c.get("audio_reaction")} for c in e["choix"]]
    else:
        return []
    return sorted({x["audio"]["f"] for x in lignes if x.get("audio")})


def recharger():
    """Oublie le cache (apres regeneration des voix ou dans les tests)."""
    global _cache
    _cache = None


def charger():
    """Contenu complet de la banque (copie : l'appelant peut la modifier)."""
    return copy.deepcopy(_banque())


def secrets_par_id(epreuve):
    """Reponses attendues d'une epreuve : {id: {points|ok|ans|a}} (usage serveur, jamais envoye au candidat)."""
    acc = {}

    def walk(obj):
        if isinstance(obj, dict):
            if isinstance(obj.get("id"), str):
                sec = {k: obj[k] for k in _SECRETS if k in obj}
                if sec:
                    acc[obj["id"]] = sec
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    walk(_banque().get(epreuve))
    return copy.deepcopy(acc)


def _sans_secrets(obj):
    if isinstance(obj, dict):
        return {k: _sans_secrets(v) for k, v in obj.items() if k not in _SECRETS}
    if isinstance(obj, list):
        return [_sans_secrets(v) for v in obj]
    return obj


def _melange(liste, rng):
    out = list(liste)
    rng.shuffle(out)
    return out


def enonce(epreuve, rng):
    """Enonce de `epreuve` pour le candidat (dict pret a serialiser)."""
    b = charger()
    if epreuve == "radio":
        return {"messages": _sans_secrets(b["radio"]), "secteur": b["radio_secteur"]}
    if epreuve == "patrouilles":
        return b["patrouilles"]
    if epreuve == "acces":
        return _sans_secrets(b["acces"])
    if epreuve == "appel":
        appels = []
        for a in _melange(b["appel"], rng):
            for e in a["etapes"]:
                e["choix"] = _melange(e["choix"], rng)
            appels.append(a)
        return _sans_secrets({"appels": appels})
    if epreuve == "mc":
        mc = b["mc"]
        mc["fiches"] = _melange(mc["fiches"], rng)
        return _sans_secrets(mc)
    if epreuve in ("logique", "situations"):
        questions = []
        for q in rng.sample(b[epreuve], min(TIRAGE[epreuve], len(b[epreuve]))):
            q["choix"] = _melange(q["choix"], rng)
            questions.append(q)
        return _sans_secrets({"questions": questions})
    raise ValueError("epreuve inconnue : %s" % epreuve)
