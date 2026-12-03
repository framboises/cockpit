"""Import de l'export Forms (xlsx) : upsert des candidats par (campagne, e-mail) et rapport."""
import io
import re
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import openpyxl

from formation import store
from formation.normalise import normaliser_email, normaliser_tel

_PARIS = ZoneInfo("Europe/Paris")
_COLONNES = {
    "id": "Id", "fin": "Heure de fin", "nom": "Nom1", "prenom": "Prénom",
    "tel": "Téléphone mobile", "email": "Adresse e-mail",
}
# Voeux de creneau de selection (02/12) : colonnes facultatives, reperees par leur en-tete
# exact ou, a defaut, par des mots-cles (« Quels créneaux vous conviennent », au pluriel,
# porte sur la formation et ne doit pas etre pris pour un voeu).
_COLONNES_VOEUX = {
    "voeu1": ("La sélection dure une demi-journée, sur le Circuit, sans préparation. Quel créneau préférez-vous ?",
              ("quel creneau preferez",)),
    "voeu2": ("Votre deuxième choix de créneau", ("deuxieme choix", "creneau")),
}
# Score du dossier de candidature (02/12) : colonne facultative ajoutee au fichier Forms par
# l'analyse des candidatures (disponibilite, formation, experiences et diplomes, motivation,
# soin), sur 100 ; compte pour POIDS_DOSSIER du score final (store.score_final).
_COLONNE_DOSSIER = ("Score dossier /100", ("score dossier",))
_CHAMPS_MAJ = ("forms_id", "nom", "prenom", "tel", "tel4", "tel_saisi", "mobile_douteux", "forms_repondu_le",
               "voeu1", "voeu2", "score_dossier")
_CHAMPS_VOEUX = ("voeu1", "voeu2")
# Mobile corrige a la main dans l'administration : un reimport ne l'ecrase jamais.
_CHAMPS_MOBILE = ("tel", "tel4", "mobile_douteux")


def _txt(v):
    return "" if v is None else " ".join(str(v).split())


def _simple(v):
    """Minuscules, sans accents, tout ce qui n'est ni lettre ni chiffre -> une espace."""
    t = "".join(ch for ch in unicodedata.normalize("NFKD", _txt(v)) if not unicodedata.combining(ch)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def voeu_code(v):
    """Reponse Forms a une question de creneau -> code de store.VOEUX, ou None (vide,
    inconnu ou ambigu). Par mots-cles, jamais par egalite stricte du texte."""
    t = " %s " % _simple(v)
    if not t.strip():
        return None
    if " janvier " in t:
        return "janvier"
    if " aucun " in t or " aucune " in t:
        return "aucun"
    sam, dim = " samedi " in t, " dimanche " in t
    am, matin = " apres midi " in t, " matin " in t
    if sam == dim or am == matin:
        return None
    return ("sam_" if sam else "dim_") + ("am" if am else "matin")


def _utc(v):
    """Datetime naive de l'export (heure de Paris) -> datetime aware UTC."""
    if isinstance(v, datetime):
        if v.tzinfo is None:
            v = v.replace(tzinfo=_PARIS)
        return v.astimezone(timezone.utc)
    return None


def _forms_id(v):
    if isinstance(v, float) and v == int(v):
        v = int(v)
    return v


def _lire(fichier):
    src = io.BytesIO(fichier) if isinstance(fichier, (bytes, bytearray)) else fichier
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    try:
        ws = wb.worksheets[0]
        lignes = ws.iter_rows(values_only=True)
        entete = next(lignes, None) or ()
        idx = {}
        for i, h in enumerate(entete):
            idx.setdefault(_txt(h), i)
        manquantes = [c for c in _COLONNES.values() if c not in idx]
        if manquantes:
            raise ValueError("colonnes absentes : " + ", ".join(manquantes))
        pos = {k: idx[v] for k, v in _COLONNES.items()}
        for k, (exact, mots) in list(_COLONNES_VOEUX.items()) + [("dossier", _COLONNE_DOSSIER)]:
            if exact in idx:
                pos[k] = idx[exact]
                continue
            for h, i in idx.items():
                if all(m in _simple(h) for m in mots):
                    pos[k] = i
                    break
        out = []
        for row in lignes:
            if row is None or all(c is None or _txt(c) == "" for c in row):
                continue
            out.append({k: (row[i] if i < len(row) else None) for k, i in pos.items()})
        return out, all(k in pos for k in _COLONNES_VOEUX), "dossier" in pos
    finally:
        wb.close()


def _cle_recence(c):
    fin = c["forms_repondu_le"]
    return (fin or datetime.min.replace(tzinfo=timezone.utc), c["forms_id"] if isinstance(c["forms_id"], int) else 0)


def _egal(a, b):
    if isinstance(a, datetime) and isinstance(b, datetime):
        a = a if a.tzinfo else a.replace(tzinfo=timezone.utc)
        b = b if b.tzinfo else b.replace(tzinfo=timezone.utc)
    return a == b


def _dossier(v):
    """Score du dossier (0 a 100) ou None (vide, illisible ou hors bornes)."""
    try:
        x = float(str(v).replace(",", ".")) if v is not None and str(v).strip() != "" else None
    except ValueError:
        return None
    return round(x, 2) if x is not None and 0 <= x <= 100 else None


def importer(db, fichier, auteur, now=None):
    now = now or datetime.now(timezone.utc)
    lignes, avec_voeux, avec_dossier = _lire(fichier)
    voeux = {"colonnes": avec_voeux, "voeu1": {}, "voeu2": {}, "lus": 0, "inconnus": 0}
    dossiers = {"colonne": avec_dossier, "lus": 0}
    rapport = {"lignes": len(lignes), "crees": 0, "mis_a_jour": 0, "inchanges": 0,
               "doublons": [], "inexploitables": [], "mobiles_douteux": [], "absents_du_fichier": [],
               "voeux": voeux, "dossiers": dossiers}
    par_email = {}
    for l in lignes:
        codes = {}
        for k in _CHAMPS_VOEUX:
            codes[k] = voeu_code(l.get(k))
            if codes[k]:
                voeux[k][codes[k]] = voeux[k].get(codes[k], 0) + 1
            elif _txt(l.get(k)):
                voeux["inconnus"] += 1
        if codes["voeu1"] or codes["voeu2"]:
            voeux["lus"] += 1
        fid = _forms_id(l["id"])
        email = normaliser_email(_txt(l["email"]))
        tel = normaliser_tel(l["tel"])
        if not email:
            rapport["inexploitables"].append({"forms_id": fid, "motif": "e-mail absent ou invalide"})
            continue
        # Mobile illisible (29/11) : le candidat est garde (il recoit l'e-mail). L'identification
        # n'utilise que les 4 derniers chiffres : on retient ceux qu'il a saisis s'il y en a au
        # moins 4, sinon aucun (connexion impossible tant que le mobile n'est pas corrige).
        saisi = _txt(l["tel"])
        chiffres = re.sub(r"\D", "", saisi)
        tel4 = tel[-4:] if tel else (chiffres[-4:] if len(chiffres) >= 4 else None)
        if not tel:
            rapport["mobiles_douteux"].append({"forms_id": fid, "email": email, "saisi": saisi[:40],
                                               "tel4": tel4})
        par_email.setdefault(email, []).append({
            "forms_id": fid, "nom": _txt(l["nom"]), "prenom": _txt(l["prenom"]),
            "email": email, "tel": tel, "tel4": tel4, "tel_saisi": saisi[:40], "mobile_douteux": not tel,
            "forms_repondu_le": _utc(l["fin"]), "voeu1": codes["voeu1"], "voeu2": codes["voeu2"],
            "score_dossier": _dossier(l.get("dossier"))})
        if par_email[email][-1]["score_dossier"] is not None:
            dossiers["lus"] += 1

    col = db["candidats"]
    for email, cands in par_email.items():
        cands.sort(key=_cle_recence)
        garde = cands[-1]
        if len(cands) > 1:
            rapport["doublons"].append({"email": email, "ids_forms": [c["forms_id"] for c in cands],
                                        "garde": garde["forms_id"]})
        existant = col.find_one({"campagne": store.CAMPAGNE, "email": email})
        champs = {k: garde[k] for k in _CHAMPS_MAJ}
        if existant is not None and existant.get("mobile_corrige") is True:
            champs = {k: v for k, v in champs.items() if k not in _CHAMPS_MOBILE}
        if existant is not None and not avec_dossier:
            champs.pop("score_dossier", None)  # fichier sans la colonne : on garde le score deja lu
        if existant is not None and not avec_voeux:
            # fichier sans les questions de creneau : on garde les voeux deja lus
            champs = {k: v for k, v in champs.items() if k not in _CHAMPS_VOEUX}
        if existant is None:
            col.update_one(
                {"campagne": store.CAMPAGNE, "email": email},
                {"$set": dict(champs, maj_le=now),
                 "$setOnInsert": {"amenagement": False, "fictif": False, "importe_le": now}},
                upsert=True)
            rapport["crees"] += 1
        elif all(_egal(existant.get(k), champs[k]) for k in champs):
            rapport["inchanges"] += 1
        else:
            col.update_one({"_id": existant["_id"]}, {"$set": dict(champs, maj_le=now)})
            rapport["mis_a_jour"] += 1

    presents = set(par_email)
    rapport["absents_du_fichier"] = sorted(
        d["email"] for d in col.find({"campagne": store.CAMPAGNE, "fictif": {"$ne": True}, "ajout_manuel": {"$ne": True}},
                    {"email": 1})
        if d["email"] not in presents)

    db["imports"].insert_one(dict(rapport, campagne=store.CAMPAGNE, auteur=auteur, t=now))
    store.journal(db, "import", auteur, lignes=rapport["lignes"], crees=rapport["crees"],
                  mis_a_jour=rapport["mis_a_jour"], inchanges=rapport["inchanges"],
                  doublons=len(rapport["doublons"]), inexploitables=len(rapport["inexploitables"]),
                  mobiles_douteux=len(rapport["mobiles_douteux"]), voeux_lus=voeux["lus"])
    return rapport
