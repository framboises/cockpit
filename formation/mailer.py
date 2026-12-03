"""Campagne d'e-mails du test PC Organisation : gabarit, planification, fil d'envoi SMTP.

Un message par destinataire (jamais de liste visible), via le relais SMTP de
Cockpit (`pcorg_summary_mail.smtp_envoyer`). L'etat vit dans `envois` : un
redemarrage reprend les `en_file`. Un seul fil daemon par processus.
"""
import html as _html
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, formatdate, make_msgid
from zoneinfo import ZoneInfo

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from formation import store, tentative

logger = logging.getLogger(__name__)

_PARIS = ZoneInfo("Europe/Paris")
_JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
         "septembre", "octobre", "novembre", "décembre"]
# Cible -> type d'e-mail. Les trois dernieres suivent la decision du DOA apres le test.
TYPE_CIBLE = {"non_invites": "invitation", "relance_non_commences": "relance",
              "convocation": "convocation", "complementaire": "complementaire", "refus": "refus"}
CIBLES = tuple(TYPE_CIBLE)
TYPES_GABARIT = ("invitation",) + store.TYPES_DECISION
CRENEAU_EXEMPLE = "samedi 12 décembre 2026 à 9 h 00"
A_COMPLETER = "[à compléter]"
# Laissez-passer Asker du convoque (candidats.asker.lien) ; apercu et essai : lien d'exemple.
VARIABLE_LIEN_CONVOCATION = "{lien_convocation}"
LIEN_EXEMPLE = "https://exemple.invalid/v#laissez-passer"


def _lien():
    # Variable dediee : COCKPIT_PUBLIC_URL / PUBLIC_BASE_URL servent a d'autres usages
    # (PUBLIC_BASE_URL vaut safe.lemans.org ailleurs).
    base = (os.getenv("FORMATION_PUBLIC_URL") or "").strip().rstrip("/") or "https://cockpit.lemans.org"
    return base + "/test-pc-organisation"


def _date_limite(fermeture):
    d = fermeture.astimezone(_PARIS)
    return "%s %d %s à %d h %02d" % (_JOURS[d.weekday()], d.day, _MOIS[d.month - 1], d.hour, d.minute)


_URL = re.compile(r"https?://[^\s<]+")


def _html_texte(texte):
    paragraphes = []
    for bloc in re.split(r"\n\s*\n", texte.strip()):
        esc = _html.escape(bloc)
        esc = _URL.sub(lambda m: '<a href="%s">%s</a>' % (m.group(0), m.group(0)), esc)
        paragraphes.append('<p style="margin:0 0 14px 0">%s</p>' % esc.replace("\n", "<br>\n"))
    return ('<div style="font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;'
            'color:#1a1a1a">%s</div>' % "\n".join(paragraphes))


def gabarit_du_type(reglages, typ):
    """Gabarit {objet, corps} d'un type d'e-mail (la relance reprend celui de l'invitation)."""
    if typ in ("invitation", "relance"):
        return reglages["gabarit"]
    if typ in store.TYPES_DECISION:
        return reglages["gabarits_decision"][typ]
    raise ValueError("type_inconnu")


def creneau_exemple(reglages):
    """Libelle de l'apercu et de l'essai : le premier creneau des reglages, sinon un exemple."""
    for c in reglages.get("creneaux") or []:
        if c.get("libelle"):
            return c["libelle"]
    return CRENEAU_EXEMPLE


def lien_du_candidat(candidat):
    """Lien /v du laissez-passer Asker du candidat, ou None."""
    a = candidat.get("asker") if isinstance(candidat.get("asker"), dict) else {}
    return a.get("lien") if a.get("reference_visite") and a.get("lien") else None


def exige_lien_convocation(gabarit):
    g = gabarit or {}
    return VARIABLE_LIEN_CONVOCATION in (g.get("objet") or "") + (g.get("corps") or "")


def rendre(gabarit, candidat, reglages, creneau=None, lien_convocation=None):
    """(objet, texte, html) pour un candidat ; `creneau` : libelle du creneau de selection ;
    `lien_convocation` : a defaut, le lien Asker du candidat."""
    g = gabarit or store.GABARIT_DEFAUT
    valeurs = {
        "lien_convocation": lien_convocation or lien_du_candidat(candidat) or "",
        "prenom": (candidat.get("prenom") or "").strip(),
        "nom": (candidat.get("nom") or "").strip(),
        "creneau": creneau or "",
        "lien": _lien(),
        "date_limite": _date_limite(reglages["fermeture"]),
        "contact": reglages.get("reply_to") or "",
    }

    def sub(modele):
        return re.sub(r"\{(prenom|nom|creneau|lien_convocation|lien|date_limite|contact)\}",
                      lambda m: valeurs[m.group(1)], modele)

    objet = sub(g.get("objet", "")).replace("\n", " ").strip()
    texte = sub(g.get("corps", ""))
    return objet, texte, _html_texte(texte)


def _message(objet, texte, html, adresse, reglages):
    sender = (os.getenv("SMTP_FROM", "safe@lemans.org") or "").strip()
    domaine = sender.split("@")[-1] if "@" in sender else "lemans.org"
    m = MIMEMultipart("alternative")
    m["From"] = formataddr((reglages.get("expediteur_nom") or "", sender))
    m["To"] = adresse
    if reglages.get("reply_to"):
        m["Reply-To"] = reglages["reply_to"]
    m["Subject"] = Header(objet, "utf-8")
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=domaine)
    m.attach(MIMEText(texte, "plain", "utf-8"))
    m.attach(MIMEText(html, "html", "utf-8"))
    return m


def _smtp(message, destinataires):
    from pcorg_summary_mail import smtp_envoyer
    smtp_envoyer(message, destinataires)


CANDIDAT_EXEMPLE = {"prenom": "Camille", "nom": "Martin"}


def envoyer_essai(db, adresse, auteur, typ="invitation"):
    """Message « [ESSAI] » du gabarit ENREGISTRE du type, candidat d'exemple."""
    if typ not in TYPES_GABARIT:
        raise ValueError("type_inconnu")
    adresse = (adresse or "").strip()
    if not _ADRESSE.fullmatch(adresse):
        raise ValueError("adresse_invalide")
    reg = store.reglages(db)
    objet, texte, html = rendre(gabarit_du_type(reg, typ), CANDIDAT_EXEMPLE, reg,
                                creneau=creneau_exemple(reg), lien_convocation=LIEN_EXEMPLE)
    _smtp(_message("[ESSAI] " + objet, texte, html, adresse, reg), [adresse])
    store.journal(db, "campagne_essai", auteur, adresse=adresse, type=typ)


_ADRESSE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")


def envoyer_compte_test(db, cand, typ, auteur):
    """E-mail reel du type a un compte test (fictif), tout de suite,
    hors campagne (aucun `envois`). Memes exigences que la campagne pour le type :
    decision correspondante, creneau pour la convocation, laissez-passer si le gabarit
    contient {lien_convocation}. Leve ValueError avec le code d'erreur."""
    if cand.get("fictif") is not True:
        raise ValueError("compte_test_introuvable")
    if typ not in TYPES_GABARIT:
        raise ValueError("type_inconnu")
    reg = store.reglages(db)
    for k in ("reply_to", "contact_rgpd"):
        v = reg.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(k + "_vide")
    adresse = (cand.get("email") or "").strip()
    if not _ADRESSE.fullmatch(adresse):
        raise ValueError("adresse_invalide")
    creneau = None
    if typ in store.TYPES_DECISION:
        if cand.get("decision") != store.DECISION_DU_TYPE[typ]:
            raise ValueError("parcours_different")
        creneau = _creneau_valide(reg, cand)
        if typ == "convocation":
            if not creneau:
                raise ValueError("sans_creneau")
            if exige_lien_convocation(gabarit_du_type(reg, typ)) and not lien_du_candidat(cand):
                raise ValueError("sans_laissez_passer")
    objet, texte, html = rendre(gabarit_du_type(reg, typ), cand, reg, creneau=creneau)
    _smtp(_message(objet, texte, html, adresse, reg), [adresse])
    db["candidats"].update_one({"_id": cand["_id"]}, {"$set": {"emails_test." + typ: datetime.now(timezone.utc)}})
    store.journal(db, "compte_test_email", auteur, candidat_id=str(cand["_id"]), type=typ)


def _creneau_valide(reg, c):
    """Libelle du creneau attribue au candidat convoque, ou None."""
    return store.libelle_creneau(reg, c.get("creneau")) if c.get("creneau") else None


def _candidats_cibles(db, cible):
    """Candidats non fictifs concernes par la cible."""
    if cible not in CIBLES:
        raise ValueError("cible_inconnue")
    envois = db["envois"]
    typ = TYPE_CIBLE[cible]
    reg = store.reglages(db) if typ == "convocation" else None
    exige_lien = typ == "convocation" and exige_lien_convocation(gabarit_du_type(reg, typ))
    filtre = {"campagne": store.CAMPAGNE, "fictif": {"$ne": True}}
    if typ in store.TYPES_DECISION:
        filtre["decision"] = store.DECISION_DU_TYPE[typ]
    out = []
    for c in db["candidats"].find(filtre):
        if c.get("dispense") is True:
            continue  # valide d'office : direct en formation, jamais invite au test
        cid = str(c["_id"])
        base = {"campagne": store.CAMPAGNE, "candidat_id": cid}
        if typ in store.TYPES_DECISION:
            if typ == "convocation" and not _creneau_valide(reg, c):
                continue  # convoque sans creneau : compte a part (convoques_sans_creneau)
            if exige_lien and not lien_du_candidat(c):
                continue  # sans laissez-passer Asker : compte a part (convoques_sans_laissez_passer)
            if envois.find_one(dict(base, type=typ), {"_id": 1}):
                continue  # jamais deux e-mails du meme type
        elif cible == "non_invites":
            if envois.find_one(dict(base, type="invitation"), {"_id": 1}):
                continue
        else:
            if not envois.find_one(dict(base, type="invitation", statut="envoye"), {"_id": 1}):
                continue
            if envois.find_one(dict(base, type="relance"), {"_id": 1}):
                continue
            if tentative.active(db, cid):
                continue
        out.append(c)
    return out


def compter(db, cible):
    return len(_candidats_cibles(db, cible))


def convoques_sans_creneau(db):
    """Convoques (liste initiale) sans creneau valide : jamais inclus dans la convocation."""
    reg = store.reglages(db)
    return sum(1 for c in db["candidats"].find(
        {"campagne": store.CAMPAGNE, "fictif": {"$ne": True}, "decision": "convoque",
         "dispense": {"$ne": True}}, {"creneau": 1})
        if not _creneau_valide(reg, c))


def convoques_sans_laissez_passer(db):
    """Convoques avec creneau, pas encore convoques, sans lien Asker, quand le gabarit de
    la convocation contient {lien_convocation} (sinon 0) : jamais inclus dans la convocation."""
    reg = store.reglages(db)
    if not exige_lien_convocation(gabarit_du_type(reg, "convocation")):
        return 0
    deja = {e["candidat_id"] for e in db["envois"].find(
        {"campagne": store.CAMPAGNE, "type": "convocation"}, {"candidat_id": 1})}
    return sum(1 for c in db["candidats"].find(
        {"campagne": store.CAMPAGNE, "fictif": {"$ne": True}, "decision": "convoque",
         "dispense": {"$ne": True}}, {"creneau": 1, "asker": 1})
        if _creneau_valide(reg, c) and not lien_du_candidat(c) and str(c["_id"]) not in deja)


def effectifs(db):
    """Effectif de chaque cible, plus les convoques sans creneau et sans laissez-passer."""
    out = {cible: compter(db, cible) for cible in CIBLES}
    out["convoques_sans_creneau"] = convoques_sans_creneau(db)
    out["convoques_sans_laissez_passer"] = convoques_sans_laissez_passer(db)
    return out


def planifier(db, cible, auteur, now, confirmation_n=None):
    """Retourne {planifies, invalides}. Leve ValueError reply_to_vide, contact_rgpd_vide
    (spec 12), ou confirmation_differente (args : n recalcule) si confirmation_n ne
    correspond pas."""
    reg = store.reglages(db)
    for k in ("reply_to", "contact_rgpd"):
        v = reg.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(k + "_vide")
    typ = TYPE_CIBLE.get(cible)
    if typ is None:
        raise ValueError("cible_inconnue")
    g = gabarit_du_type(reg, typ)
    if A_COMPLETER in (g.get("objet") or "") or A_COMPLETER in (g.get("corps") or ""):
        raise ValueError("gabarit_a_completer")
    liste = _candidats_cibles(db, cible)
    if confirmation_n is not None and (isinstance(confirmation_n, bool) or confirmation_n != len(liste)):
        raise ValueError("confirmation_differente", len(liste))
    n = invalides = 0
    for c in liste:
        if not _ADRESSE.fullmatch((c.get("email") or "").strip()):
            invalides += 1
            continue
        try:
            db["envois"].insert_one({
                "campagne": store.CAMPAGNE, "candidat_id": str(c["_id"]), "type": typ,
                "email": c["email"].strip(), "statut": "en_file", "cree_le": now, "auteur": auteur})
            n += 1
        except DuplicateKeyError:
            pass
    store.journal(db, "campagne_planifier", auteur, cible=cible, n=n, invalides=invalides)
    return {"planifies": n, "invalides": invalides}


def _fixer_arret(db, valeur, auteur, action):
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"campagne_arretee": valeur}}, upsert=True)
    store.journal(db, action, auteur)


def arreter(db, auteur):
    """Arret persistant : survit a un redemarrage ; les en_file restent en file."""
    _fixer_arret(db, True, auteur, "campagne_arreter")
    fil.arreter()


def reprendre(db, auteur):
    _fixer_arret(db, False, auteur, "campagne_reprendre")
    remettre_orphelins(db)
    if db["envois"].count_documents({"campagne": store.CAMPAGNE, "statut": "en_file"}):
        fil.demarrer(db)


def lancer(db, cible, confirmation_n, auteur, now):
    """Planifie (confirmation explicite obligatoire), leve l'arret et demarre le fil."""
    res = planifier(db, cible, auteur, now, confirmation_n=confirmation_n)
    if store.reglages(db).get("campagne_arretee"):
        _fixer_arret(db, False, auteur, "campagne_reprendre")
    fil.demarrer(db)
    return res


def renvoyer_echecs(db, auteur):
    r = db["envois"].update_many({"campagne": store.CAMPAGNE, "statut": "echec"},
                                 {"$set": {"statut": "en_file"}, "$unset": {"erreur": ""}})
    store.journal(db, "campagne_renvoyer_echecs", auteur, n=r.modified_count)
    return r.modified_count


class FilEnvoi:
    def __init__(self, envoyer=None, sleep=None):
        self._envoyer = envoyer or _smtp
        self._stop = threading.Event()
        self._sleep = sleep or (lambda s: self._stop.wait(s))
        self._thread = None
        self._db = None
        self._verrou = threading.Lock()

    def traiter_un(self, db):
        """Traite un envoi en file. Retourne False s'il n'en reste aucun."""
        e = db["envois"].find_one_and_update(
            {"campagne": store.CAMPAGNE, "statut": "en_file"},
            {"$set": {"statut": "en_cours", "debut": datetime.now(timezone.utc)}},
            sort=[("cree_le", 1), ("_id", 1)])
        if e is None:
            return False
        try:
            try:
                oid = ObjectId(e["candidat_id"])
            except Exception:
                oid = None
            cand = db["candidats"].find_one({"_id": oid}) if oid else None
            if cand is None:
                raise ValueError("candidat_introuvable")
            if cand.get("fictif"):
                db["envois"].update_one({"_id": e["_id"]}, {"$set": {"statut": "annule"}})
                return True
            reg = store.reglages(db)
            if not reg.get("reply_to"):
                logger.error("formation campagne arretee : reply_to vide")
                db["envois"].update_one({"_id": e["_id"]}, {"$set": {"statut": "en_file"}})
                _fixer_arret(db, True, "systeme", "campagne_arret_reply_to")
                self._stop.set()
                return True
            typ = e.get("type") or "invitation"
            creneau = None
            if typ in store.TYPES_DECISION:
                creneau = _creneau_valide(reg, cand)
                # Decision changee depuis la mise en file : rien ne part, l'envoi est
                # retire (ce type pourra repartir si la decision revient).
                sans_lien = (typ == "convocation" and exige_lien_convocation(gabarit_du_type(reg, typ))
                             and not lien_du_candidat(cand))
                if (cand.get("dispense") is True or cand.get("decision") != store.DECISION_DU_TYPE[typ]
                        or (typ == "convocation" and not creneau) or sans_lien):
                    db["envois"].delete_one({"_id": e["_id"], "statut": "en_cours"})
                    store.journal(db, "envoi_annule", "systeme", candidat_id=e["candidat_id"], type=typ,
                                  decision=cand.get("decision"))
                    return True
            objet, texte, html = rendre(gabarit_du_type(reg, typ), cand, reg, creneau=creneau)
            adresse = e["email"]
            self._envoyer(_message(objet, texte, html, adresse, reg), [adresse])
        except Exception as exc:
            logger.warning("formation envoi echec: %s", exc)
            db["envois"].update_one({"_id": e["_id"]}, {"$set": {
                "statut": "echec", "erreur": str(exc)[:300]}})
        else:
            db["envois"].update_one({"_id": e["_id"]}, {"$set": {
                "statut": "envoye", "envoye_le": datetime.now(timezone.utc)}})
        return True

    def traiter_tout(self, db):
        """Boucle jusqu'a epuisement ou arret ; pause debit_envoi_s entre deux messages."""
        while not self._stop.is_set():
            try:
                remettre_orphelins(db)
                reg = store.reglages(db)
                if reg.get("campagne_arretee"):
                    break
                if not self.traiter_un(db):
                    break
                if self._stop.is_set():
                    break
                self._sleep(float(reg.get("debit_envoi_s") or 0))
            except Exception:
                logger.exception("formation envoi : erreur inattendue, fil arrete")
                break

    def demarrer(self, db):
        with self._verrou:
            t = self._thread
            if t is not None and t.is_alive():
                if not self._stop.is_set():
                    return False  # deja en marche
                t.join(timeout=15)
                if t.is_alive():
                    return False
            self._db = db
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self.traiter_tout, args=(db,), name="formation-envoi", daemon=True)
            self._thread.start()
            return True

    def arreter(self):
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=15)

    def etat(self):
        db = self._db if self._db is not None else store.get_db()
        n = {s: db["envois"].count_documents({"campagne": store.CAMPAGNE, "statut": s})
             for s in ("en_file", "en_cours", "envoye", "echec")}
        return {"en_file": n["en_file"] + n["en_cours"], "envoyes": n["envoye"],
                "echecs": n["echec"],
                "arretee": bool(store.reglages(db).get("campagne_arretee")),
                "actif": self._thread is not None and self._thread.is_alive()}


fil = FilEnvoi()


def remettre_orphelins(db, now=None):
    """en_cours dont le debut date de plus de 5 min (fil mort) -> en_file."""
    now = now or datetime.now(timezone.utc)
    db["envois"].update_many(
        {"campagne": store.CAMPAGNE, "statut": "en_cours",
         "debut": {"$lt": now - timedelta(minutes=5)}},
        {"$set": {"statut": "en_file"}})


def reprendre_au_demarrage(db, now=None):
    """Requeue les orphelins ; le fil repart s'il reste des en_file, sauf campagne arretee."""
    remettre_orphelins(db, now)
    if store.reglages(db).get("campagne_arretee"):
        return
    if db["envois"].count_documents({"campagne": store.CAMPAGNE, "statut": "en_file"}):
        fil.demarrer(db)
