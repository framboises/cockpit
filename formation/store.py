"""Base dediee du module Formation, index, reglages et journal d'administration.

Le module n'ecrit jamais dans la base `titan` / `titan_dev` : tout vit dans
`cockpit_formation` (prod) ou `cockpit_formation_dev` (dev).
"""
import os
import re
import unicodedata
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from pymongo import ASCENDING, MongoClient

CAMPAGNE = "pcorg-2026-12"
EPREUVES = ["radio", "appel", "mc", "patrouilles", "acces", "logique", "situations"]

# MongoDB n'accepte pas $ne dans un index partiel : l'unicite d'une tentative
# par candidat porte sur les statuts ci-dessous. Les statuts d'une tentative
# sont exactement en_cours, terminee, interrompue, reinitialisee (cette
# derniere est exclue de l'unicite).
STATUTS_TENTATIVE_ACTIFS = ["en_cours", "terminee", "interrompue"]

# Apres le test (decision du DOA) : liste initiale (convoque a la selection, sur un
# creneau), liste complementaire, non retenu. Un candidat `dispense` n'en recoit pas.
DECISIONS = ("convoque", "complementaire", "non_retenu")
# Types d'e-mail : un seul de chaque type par candidat (index unique partiel).
TYPES_DECISION = ("convocation", "complementaire", "refus")
DECISION_DU_TYPE = {"convocation": "convoque", "complementaire": "complementaire", "refus": "non_retenu"}
TYPES_ENVOI = ("invitation", "relance") + TYPES_DECISION

# Voeux de creneau de selection lus dans le questionnaire Forms (importer.voeu_code) :
# premier choix (dont « janvier ») et deuxieme choix (dont « aucun »). Un creneau des
# reglages peut porter un des VOEUX_CRENEAU (champ `voeu`) : la repartition automatique
# y place les convoques qui ont ce voeu.
VOEUX_CRENEAU = ("sam_matin", "sam_am", "dim_matin", "dim_am", "janvier")
VOEUX = VOEUX_CRENEAU + ("aucun",)
LIBELLES_VOEU = {"sam_matin": "Samedi 12 matin", "sam_am": "Samedi 12 après-midi",
                 "dim_matin": "Dimanche 13 matin", "dim_am": "Dimanche 13 après-midi",
                 "janvier": "Session de janvier", "aucun": "Aucun autre créneau"}

_PARIS = ZoneInfo("Europe/Paris")
_db_tests = None
_client = None


def est_prod():
    """Meme regle qu'app.py (IS_PROD) : prod si TITAN_ENV vaut prod ou production."""
    return os.getenv("TITAN_ENV", "dev").strip().lower() in ("prod", "production")


def nom_base():
    return "cockpit_formation" if est_prod() else "cockpit_formation_dev"


def set_db_for_tests(db):
    global _db_tests
    _db_tests = db


def get_db():
    global _client
    if _db_tests is not None:
        return _db_tests
    if _client is None:
        _client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    return _client[nom_base()]


def ensure_indexes(db):
    db["candidats"].create_index(
        [("campagne", ASCENDING), ("email", ASCENDING)], unique=True, name="uniq_campagne_email")
    db["tentatives"].create_index(
        [("campagne", ASCENDING), ("candidat_id", ASCENDING)], unique=True,
        partialFilterExpression={"statut": {"$in": STATUTS_TENTATIVE_ACTIFS}},
        name="uniq_tentative_active")
    for typ in TYPES_ENVOI:
        db["envois"].create_index(
            [("campagne", ASCENDING), ("candidat_id", ASCENDING), ("type", ASCENDING)],
            unique=True, partialFilterExpression={"type": typ}, name="uniq_envoi_" + typ)
    _ttl(db["essais_connexion"], "t", 86400, "ttl_essais")  # plafond 24 h par e-mail
    db["essais_connexion"].create_index([("cle", ASCENDING), ("t", ASCENDING)], name="cle_t")


def _ttl(coll, champ, secondes, nom):
    """Index TTL cree ou, s'il existe avec une autre duree, mis a jour (collMod)."""
    existant = coll.index_information().get(nom)
    if existant is None:
        coll.create_index(champ, expireAfterSeconds=secondes, name=nom)
    elif existant.get("expireAfterSeconds") != secondes:
        coll.database.command("collMod", coll.name,
                              index={"name": nom, "expireAfterSeconds": secondes})


# Score final des candidats (02/12) : 70 % test en ligne, 30 % dossier de candidature.
POIDS_TEST = 0.7


def score_final(test, dossier):
    """Score servant aux decisions : None sans test ; le test seul sans score de dossier."""
    if test is None:
        return None
    if dossier is None:
        return test
    return round(POIDS_TEST * test + (1 - POIDS_TEST) * dossier, 1)


GABARIT_DEFAUT = {
    "objet": "PC Organisation : votre test en ligne, à passer avant le {date_limite}",
    "corps": """Bonjour {prenom},

Merci pour votre candidature au PC Organisation. Avant les sélections sur le Circuit, nous vous proposons un test en ligne d'environ 25 minutes : une vacation de nuit fictive en sept épreuves courtes. Aucune connaissance du site n'est nécessaire, toutes les règles sont expliquées à l'écran.

Le test : {lien}
Pour vous identifier : l'adresse e-mail utilisée dans le questionnaire et les 4 derniers chiffres de votre téléphone mobile.
À passer avant le {date_limite}.

Important : vous ne pouvez passer ce test qu'une seule fois, sans possibilité de recommencer. Une épreuve interrompue (fenêtre fermée, page rechargée, coupure de connexion) est perdue.
Avant de commencer :
- installez-vous seul, au calme, sur un ordinateur (pas de téléphone) ;
- utilisez une connexion stable, branchez votre ordinateur et coupez les notifications ;
- prévoyez 30 minutes sans interruption ;
- le test est parlé (radio, appels) : prévoyez un casque ou des haut-parleurs, le texte s'affiche aussi à l'écran.

Vous n'arrivez pas à vous identifier ? Répondez à ce message en indiquant votre numéro de mobile.
Vous avez besoin d'un temps aménagé ? Répondez à ce message avant de commencer le test.

L'équipe de sélection vous contactera ensuite par e-mail ; les convocations partent au plus tard le 4 décembre.

Ludovic Arnault
Directeur des opérations adjoint
Automobile Club de l'Ouest""",
}

SIGNATURE = "Ludovic Arnault\nDirecteur des opérations adjoint\nAutomobile Club de l'Ouest"

# Gabarits des e-mails apres le test. « [à compléter] » bloque le lancement
# (mailer.planifier : gabarit_a_completer) tant que le DOA ne l'a pas remplace.
GABARITS_DECISION_DEFAUT = {
    "convocation": {
        "objet": "PC Organisation : votre convocation à la sélection du {creneau}",
        "corps": ("Bonjour {prenom},\n\n"
                  "Merci d'avoir passé le test en ligne. Nous avons le plaisir de vous convoquer "
                  "à la sélection des opérateurs du PC Organisation :\n\n"
                  "{creneau}\nLieu et accès : [à compléter]\nDurée : [à compléter]\n\n"
                  "Votre laissez-passer, le plan et votre QR code d'accès : {lien_convocation}\n\n"
                  "Préparez votre venue sur cette page : elle vaut confirmation de votre présence. "
                  "En cas d'empêchement, utilisez le bouton de désistement de la page, au plus vite : "
                  "votre place sera proposée à un candidat de la liste complémentaire.\n\n"
                  "À très bientôt sur le Circuit,\n\n" + SIGNATURE),
    },
    "complementaire": {
        "objet": "PC Organisation : vous êtes sur la liste complémentaire",
        "corps": ("Bonjour {prenom},\n\n"
                  "Merci d'avoir passé le test en ligne. Votre candidature a retenu notre attention "
                  "et vous êtes inscrit sur la liste complémentaire.\n\n"
                  "Si une place se libère pour la sélection des 12 et 13 décembre ou pour la seconde "
                  "session des 30 et 31 janvier, nous vous appellerons : gardez votre téléphone à "
                  "portée de main.\n\n"
                  "Si vous n'êtes plus disponible ou plus intéressé, répondez simplement à ce message "
                  "pour nous le dire.\n\n"
                  "Merci pour votre patience,\n\n" + SIGNATURE),
    },
    "refus": {
        "objet": "PC Organisation : votre candidature",
        "corps": ("Bonjour {prenom},\n\n"
                  "Merci pour votre candidature et pour le temps consacré au test en ligne.\n\n"
                  "Après examen de l'ensemble des résultats, nous ne pouvons pas retenir votre "
                  "candidature pour cette saison. Le nombre de places est limité et le niveau des "
                  "candidats était élevé.\n\n"
                  "Nous vous remercions pour l'intérêt que vous portez au PC Organisation et vous "
                  "souhaitons une bonne continuation.\n\n" + SIGNATURE),
    },
}

def _paris_utc(annee, mois, jour, h, mn):
    return datetime(annee, mois, jour, h, mn, tzinfo=_PARIS).astimezone(timezone.utc)


def _defauts():
    return {
        "ouverture": _paris_utc(2026, 11, 30, 8, 0),
        "fermeture": _paris_utc(2026, 12, 2, 23, 59),
        "coef_amenagement": 1.33,
        "ponderations": {e: 1 for e in EPREUVES},
        "reply_to": "",
        "contact_rgpd": "",
        "conservation_jusqu_au": "2027-01-30",
        "debit_envoi_s": 2.0,
        "expediteur_nom": "PC Organisation - ACO",
        "gabarit": dict(GABARIT_DEFAUT),
        "gabarits_decision": {t: dict(g) for t, g in GABARITS_DECISION_DEFAUT.items()},
        # Creneaux de selection : [{id, libelle (texte de l'e-mail), places, voeu, reserve,
        # du, de, a (horaires du laissez-passer Asker), asker {site_id, poste_ids, lieu_id, parking_cle}}]
        "creneaux": [],
        "campagne_arretee": False,
    }


def _aware(v):
    if isinstance(v, datetime) and v.tzinfo is None:
        return v.replace(tzinfo=timezone.utc)
    return v


def reglages(db):
    out = _defauts()
    doc = db["reglages"].find_one({"_id": CAMPAGNE}) or {}
    for k, v in doc.items():
        if k in out:
            out[k] = _aware(v)
    if not (out["gabarit"] or {}).get("objet") or not (out["gabarit"] or {}).get("corps"):
        out["gabarit"] = dict(GABARIT_DEFAUT)
    gd = out["gabarits_decision"] if isinstance(out["gabarits_decision"], dict) else {}
    out["gabarits_decision"] = {
        t: dict(gd[t]) if isinstance(gd.get(t), dict) and gd[t].get("objet") and gd[t].get("corps")
        else dict(GABARITS_DECISION_DEFAUT[t]) for t in TYPES_DECISION}
    if not isinstance(out["creneaux"], list):
        out["creneaux"] = []
    return out


def libelle_creneau(reg, creneau_id):
    """Libelle d'un creneau des reglages, ou None."""
    for c in reg.get("creneaux") or []:
        if c.get("id") == creneau_id:
            return c.get("libelle")
    return None


def _simple(v):
    """Minuscules, sans accents, ponctuation -> espaces (comparaison par mots-cles)."""
    t = "" if v is None else str(v)
    t = "".join(ch for ch in unicodedata.normalize("NFKD", t) if not unicodedata.combining(ch)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def voeu_du_libelle(libelle):
    """Voeu deduit du libelle d'un creneau (fonction pure) : mois de janvier -> "janvier" ;
    sinon samedi / dimanche + heure (« 8h30 », « 8 h 30 », « 14 h ») avant 12 h -> matin,
    a partir de 12 h -> apres-midi (a defaut d'heure : « matin » / « après-midi »). Rien
    de reconnu ou ambigu -> None."""
    t = " %s " % _simple(libelle)
    if " janvier " in t:
        return "janvier"
    sam, dim = " samedi " in t, " dimanche " in t
    if sam == dim:
        return None
    h = re.search(r"(?<![0-9])(\d{1,2}) ?h(?: ?\d{2})?(?![a-z0-9])", t)
    if h and int(h.group(1)) < 24:
        matin = int(h.group(1)) < 12
    elif (" matin " in t) != (" apres midi " in t):
        matin = " matin " in t
    else:
        return None
    return ("sam_" if sam else "dim_") + ("matin" if matin else "am")


_MOIS_NUM = {m: i + 1 for i, m in enumerate(
    ["janvier", "fevrier", "mars", "avril", "mai", "juin", "juillet", "aout", "septembre",
     "octobre", "novembre", "decembre"])}


def horaire_du_libelle(libelle):
    """(du "AAAA-MM-JJ", de "HH:MM") deduits du libelle d'un creneau (fonction pure) :
    « samedi 12 décembre 2026 à 8h30 » -> ("2026-12-12", "08:30") ; date aussi en
    12/12/2026 ; heure « 8h30 », « 8 h 30 », « 14 h ». Ce qui n'est pas reconnu : None."""
    t = " %s " % _simple(libelle)
    du = de = None
    m = re.search(r"(?<![0-9])(\d{1,2}) (%s) (\d{4})(?![0-9])" % "|".join(_MOIS_NUM), t)
    if m:
        j, mo, an = int(m.group(1)), _MOIS_NUM[m.group(2)], int(m.group(3))
    else:
        m = re.search(r"(?<![0-9])(\d{1,2}) (\d{1,2}) (\d{4})(?![0-9])", t)
        j, mo, an = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)
    if m:
        try:
            du = datetime(an, mo, j).strftime("%Y-%m-%d")
        except ValueError:
            du = None
    reste = t[m.end():] if m else t
    h = re.search(r"(?<![0-9])(\d{1,2}) ?h(?: ?(\d{2}))?(?![a-z0-9])", reste)
    if h and int(h.group(1)) < 24 and int(h.group(2) or 0) < 60:
        de = "%02d:%02d" % (int(h.group(1)), int(h.group(2) or 0))
    return du, de


# Places de reserve d'un creneau (03/12) : candidats de la liste complementaire a appeler
# en cas de desistement sur ce creneau. Champ `reserve` des creneaux, 6 quand il manque.
RESERVE_DEFAUT = 6


def reserve_creneau(creneau):
    """Places de reserve d'un creneau des reglages : entier >= 0, sinon RESERVE_DEFAUT."""
    v = (creneau or {}).get("reserve")
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return RESERVE_DEFAUT
    return v


def voeu_creneau(creneau):
    """Voeu effectif d'un creneau des reglages : le voeu choisi par le responsable, aucun
    s'il a choisi « aucun », sinon (rien choisi) celui deduit du libelle."""
    v = (creneau or {}).get("voeu")
    if v == "aucun":
        return None
    if v in VOEUX_CRENEAU:
        return v
    return voeu_du_libelle((creneau or {}).get("libelle"))


def journal(db, action, auteur, **details):
    db["journal_admin"].insert_one({
        "campagne": CAMPAGNE, "action": action, "auteur": auteur,
        "details": details, "t": datetime.now(timezone.utc)})


def maj_reglages(db, champs, auteur):
    """Ecrit les champs connus ; le journal garde l'ancienne et la nouvelle valeur des seuls champs modifies."""
    champs = {k: v for k, v in (champs or {}).items() if k in _defauts()}
    if champs:
        avant = reglages(db)
        db["reglages"].update_one({"_id": CAMPAGNE}, {"$set": champs}, upsert=True)
        changes = {k: v for k, v in champs.items() if _aware(v) != avant.get(k)}
        if changes:
            journal(db, "reglages", auteur, champs=sorted(changes),
                    avant={k: avant.get(k) for k in changes}, apres=changes)
    return reglages(db)
