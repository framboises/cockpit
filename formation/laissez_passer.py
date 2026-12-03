"""Laissez-passer Asker des convoques a la selection (contrat
docs/integrations/asker-formation.md, client formation/asker_pont.py).

- Synchronisation (bouton de l'administration, jeton portail de l'admin connecte) :
  un creneau complet (du, de, a, site, au moins un poste) = une visite Asker de
  reference `<campagne>:<id du creneau>`, envoyee avec la liste complete de ses
  convoques (vrais, non dispenses). Le resultat est ecrit sur chaque candidat
  (`candidats.asker`) ; un candidat qui n'est plus dans la visite perd `asker`
  (`asker_retire` garde la trace). Visites synchronisees : collection `asker_visites`.
- Actualisation (bouton et fil d'arriere-plan toutes les 3 min, secret seul) : etats
  des laissez-passer ; un passage a `desistee` pose `desistement` et cree une alerte
  d'administration (collection `alertes_asker`) avec le premier complementaire de
  reserve du creneau par score final, encore sans laissez-passer.
- Comptes test (fictifs en essais illimites) convoques sur un creneau : visite Asker
  SEPAREE `<campagne>:<id du creneau>:test` (mot d'accueil « TEST - ... »), jamais
  dans la visite des vrais candidats ; leurs etats sont relus comme les autres, un
  desistement ne cree aucune alerte. Ils ne comptent dans aucun resume.
"""
import logging
import threading
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId

from formation import asker_pont, store, tentative

logger = logging.getLogger(__name__)

INTERVALLE_S = 180
MOT_ACCUEIL = "Sélection des opérateurs du PC Organisation"
MOT_ACCUEIL_TEST = "TEST - " + MOT_ACCUEIL + " (comptes test de l'équipe)"
MAX_VISITEURS = 200

# Code affiche (colonne « Laissez-passer », filtre, exports) -> libelle
LIBELLES = {"envoye": "Envoyé", "confirme": "Confirmé", "arrive": "Arrivé", "desiste": "Désisté",
            "retire": "Retiré", "a_valider": "À valider dans Asker", "refoule": "Refoulé",
            "absent": "Absent", "autre": "Autre état Asker"}
FILTRES = tuple(LIBELLES) + ("aucun",)
_CODE_ETAT = {"invitee": "envoye", "prete": "confirme", "sur_site": "arrive", "sortie": "arrive",
              "desistee": "desiste", "retiree": "retire", "refoulee": "refoule", "absente": "absent"}

MESSAGES = {
    401: "Asker refuse l'accès de Cockpit : secret du pont ou session portail à vérifier.",
    403: "Vous n'avez pas le droit de créer des visiteurs sur ce site dans Asker.",
    404: "Asker ne trouve pas cette visite ou ce site.",
    429: "Trop de demandes à Asker : réessayez dans une minute.",
    503: "Asker n'est pas configuré pour Cockpit (secret du pont absent côté Asker).",
}



def lien_sur(lien):
    """Lien de page visiteur rendu par Asker, garde seulement s'il est sur : https (ou http
    vers la machine locale en developpement), page /v, 500 caracteres max. Sinon None : le lien
    est affiche dans l'administration et ecrit dans l'e-mail de convocation (jamais de javascript:)."""
    from urllib.parse import urlsplit
    if not isinstance(lien, str) or len(lien) > 500:
        return None
    try:
        u = urlsplit(lien)
    except ValueError:
        return None
    local = u.hostname in ("127.0.0.1", "localhost", "::1")
    if u.scheme != "https" and not (u.scheme == "http" and local):
        return None
    if not u.hostname or u.path.rstrip("/") != "/v" or any(c in lien for c in "\"<> "):
        return None
    return lien

def _maintenant():
    return datetime.now(timezone.utc)


def reference(creneau_id, test=False):
    return "%s:%s%s" % (store.CAMPAGNE, creneau_id, ":test" if test else "")


def code(cand):
    """Code du laissez-passer d'un candidat (None : aucun)."""
    a = cand.get("asker") if isinstance(cand.get("asker"), dict) else None
    if not a or not a.get("reference_visite"):
        return "retire" if cand.get("asker_retire") else None
    c = _CODE_ETAT.get(a.get("etat"), "autre")
    if c in ("envoye", "confirme") and a.get("statut_visite") == "a_valider":
        return "a_valider"
    return c


def libelle(cand):
    c = code(cand)
    return LIBELLES.get(c) if c else None


def erreur_lisible(exc):
    """(statut HTTP pour une route de relais, code, message en francais) d'une exception du pont."""
    if isinstance(exc, asker_pont.AskerNonConfigure):
        return 503, "asker_non_configure", "Le pont Asker n'est pas configuré dans Cockpit."
    if isinstance(exc, asker_pont.AskerIndisponible):
        return 502, "asker_indisponible", "Asker injoignable ou en erreur : réessayez plus tard."
    if isinstance(exc, asker_pont.AskerErreur):
        msg = MESSAGES.get(exc.statut)
        if not msg:
            msg = "Asker refuse : %s" % (exc.message or exc.code or exc.statut)
        if exc.statut in (401, 503):
            # jamais un 401 relaye : session_portail.js couperait l'onglet
            return 502, "asker_refus_service", msg
        return exc.statut, "asker_" + (exc.code or "erreur").lower(), msg
    return 500, "erreur_interne", "Erreur inattendue."


# --- Creneaux ------------------------------------------------------------------------

def manques(cr):
    """Ce qui manque a un creneau pour etre synchronise (liste vide : complet)."""
    a = cr.get("asker") if isinstance(cr.get("asker"), dict) else {}
    out = []
    if not cr.get("du"):
        out.append("date")
    if not cr.get("de"):
        out.append("heure de début")
    if not cr.get("a"):
        out.append("heure de fin")
    if not a.get("site_id"):
        out.append("site")
    if not a.get("poste_ids"):
        out.append("poste d'entrée")
    return out


def _convoques(db, creneau_id, test=False):
    """Convoques du creneau : vrais candidats non dispenses, ou (test) comptes test."""
    filtre = {"campagne": store.CAMPAGNE, "decision": "convoque", "creneau": creneau_id,
              "dispense": {"$ne": True}}
    if test:
        filtre["fictif"] = True
    else:
        filtre["fictif"] = {"$ne": True}
    return list(db["candidats"].find(filtre).sort([("nom", 1), ("prenom", 1), ("_id", 1)]))


def _corps(cr, convoques, test=False):
    a = cr["asker"]
    return {"siteId": a["site_id"], "posteIds": list(a["poste_ids"]), "lieuId": a.get("lieu_id"),
            "parkingCle": a.get("parking_cle"), "du": cr["du"], "de": cr["de"], "a": cr["a"],
            "motAccueil": MOT_ACCUEIL_TEST if test else MOT_ACCUEIL,
            "visiteurs": [{"reference": str(c["_id"]), "prenom": (c.get("prenom") or "").strip(),
                           "nom": (c.get("nom") or "").strip(), "email": c.get("email") or "",
                           "telephone": c.get("tel") or None} for c in convoques]}


def _date_asker(v, defaut):
    if isinstance(v, str) and v:
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return defaut


# --- Etats et desistements ----------------------------------------------------------------

def _appliquer(db, reg, cand_id, ref, creneau_id, champs, now):
    """Ecrit les champs `asker.*` d'un candidat de la visite `ref`. Un passage a `desistee`
    (atomique : un seul appelant le voit) pose `desistement` et cree l'alerte. Rend
    (modifie, desiste)."""
    try:
        oid = ObjectId(cand_id)
    except (InvalidId, TypeError):
        return False, False
    maj = {"asker." + k: v for k, v in champs.items()}
    if champs.get("etat") == "desistee":
        avant = db["candidats"].find_one_and_update(
            {"_id": oid, "campagne": store.CAMPAGNE, "asker.reference_visite": ref,
             "asker.etat": {"$ne": "desistee"}},
            {"$set": dict(maj, desistement={"le": now, "creneau": creneau_id})})
        if avant is not None:
            _alerte_desistement(db, reg, avant, creneau_id, now)
            return True, True
    filtre = {"_id": oid, "campagne": store.CAMPAGNE, "asker.reference_visite": ref}
    ecart = {"$or": [{"asker." + k: {"$ne": v}} for k, v in champs.items() if k != "maj"]}
    r = db["candidats"].update_one(dict(filtre, **ecart), {"$set": maj})
    return r.modified_count > 0, False


def _score_final(db, reg, c):
    t = tentative.active(db, str(c["_id"]))
    g = tentative.score_global(t, reg["ponderations"]) if t else None
    return store.score_final(None if g is None else round(g, 1), c.get("score_dossier"))


def premier_complementaire(db, reg, creneau_id):
    """Premier complementaire de reserve du creneau (vrai, non dispense) par score final
    decroissant, encore sans laissez-passer et pas deja propose par une alerte de ce creneau."""
    proposes = {a["complementaire"]["id"] for a in db["alertes_asker"].find(
        {"campagne": store.CAMPAGNE, "creneau": creneau_id, "complementaire": {"$ne": None}},
        {"complementaire": 1})}
    meilleurs = []
    for c in db["candidats"].find({"campagne": store.CAMPAGNE, "decision": "complementaire",
                                   "creneau": creneau_id, "fictif": {"$ne": True},
                                   "dispense": {"$ne": True}}):
        if str(c["_id"]) in proposes or ((c.get("asker") or {}).get("lien")):
            continue
        meilleurs.append((_score_final(db, reg, c), c))
    if not meilleurs:
        return None
    meilleurs.sort(key=lambda x: (x[0] is None, -(x[0] or 0), (x[1].get("nom") or "").lower()))
    return meilleurs[0][1]


def _nom(c):
    return " ".join(x for x in ((c.get("prenom") or "").strip(), (c.get("nom") or "").strip()) if x)


def _alerte_desistement(db, reg, cand, creneau_id, now):
    if cand.get("fictif") is True:  # compte test : aucune alerte, aucun complementaire propose
        store.journal(db, "asker_desistement_compte_test", "systeme", candidat_id=str(cand["_id"]),
                      creneau=creneau_id)
        return
    lib = store.libelle_creneau(reg, creneau_id) or creneau_id
    comp = premier_complementaire(db, reg, creneau_id)
    if comp is not None:
        mobile = comp.get("tel") or comp.get("tel_saisi") or "mobile inconnu"
        suite = "premier complémentaire de réserve : %s, %s" % (_nom(comp), mobile)
        info = {"id": str(comp["_id"]), "nom": comp.get("nom"), "prenom": comp.get("prenom"), "tel": mobile}
    else:
        suite = "aucun complémentaire de réserve disponible"
        info = None
    texte = "%s s'est désisté du créneau %s : %s" % (_nom(cand), lib, suite)
    db["alertes_asker"].insert_one({
        "campagne": store.CAMPAGNE, "type": "desistement", "candidat_id": str(cand["_id"]),
        "creneau": creneau_id, "texte": texte, "complementaire": info, "cree_le": now,
        "traitee": False})
    store.journal(db, "asker_desistement", "systeme", candidat_id=str(cand["_id"]), creneau=creneau_id,
                  complementaire=info["id"] if info else None)


def alertes(db):
    """Alertes non traitees, plus recentes d'abord."""
    return [{"id": str(a["_id"]), "texte": a.get("texte"), "creneau": a.get("creneau"),
             "candidat_id": a.get("candidat_id"), "complementaire": a.get("complementaire"),
             "cree_le": a.get("cree_le")}
            for a in db["alertes_asker"].find({"campagne": store.CAMPAGNE, "traitee": False}).sort("cree_le", -1)]


def traiter_alerte(db, alerte_id, auteur):
    try:
        oid = ObjectId(alerte_id)
    except (InvalidId, TypeError):
        return False
    r = db["alertes_asker"].update_one({"_id": oid, "campagne": store.CAMPAGNE, "traitee": False},
                                       {"$set": {"traitee": True, "traitee_le": _maintenant(),
                                                 "traitee_par": auteur}})
    if r.modified_count:
        store.journal(db, "asker_alerte_traitee", auteur, alerte_id=alerte_id)
    return r.matched_count > 0 or db["alertes_asker"].count_documents({"_id": oid}) > 0


# --- Synchronisation -------------------------------------------------------------------------

def synchroniser(db, jeton, auteur, creneau_id=None, now=None, seulement_tests=False):
    """Synchronise chaque creneau complet (ou le seul demande) ; rend le rapport par creneau.
    Visite des comptes test en plus (rapport `test`) quand le creneau en a, ou en avait.
    `seulement_tests` : la visite des vrais candidats n'est pas touchee.
    Leve ValueError("creneau_inconnu") et AskerNonConfigure."""
    if not asker_pont.configure():
        raise asker_pont.AskerNonConfigure("pont Asker non configure")
    now = now or _maintenant()
    reg = store.reglages(db)
    creneaux = [c for c in reg["creneaux"] if c.get("id")]
    if creneau_id is not None:
        creneaux = [c for c in creneaux if c["id"] == creneau_id]
        if not creneaux:
            raise ValueError("creneau_inconnu")
    rapport = []
    for cr in creneaux:
        out = None if seulement_tests else _synchroniser_un(db, reg, jeton, cr, now)
        test = None
        if _convoques(db, cr["id"], test=True) or db["asker_visites"].find_one({"_id": reference(cr["id"], True)}):
            test = _synchroniser_un(db, reg, jeton, cr, now, test=True)
        if out is None:
            if test is None:
                continue
            out = dict(test)
        out["test"] = test
        rapport.append(out)
    store.journal(db, "asker_synchronisation", auteur, creneau=creneau_id, seulement_tests=seulement_tests, creneaux=[
        {k: r.get(k) for k in ("id", "statut", "synchronises", "nouveaux", "retires", "statut_visite")}
        | ({"erreur": r["erreur"]["code"]} if r.get("erreur") else {}) for r in rapport])
    return rapport


def _synchroniser_un(db, reg, jeton, cr, now, test=False):
    ref = reference(cr["id"], test)
    out = {"id": cr["id"], "libelle": cr.get("libelle"), "reference": ref, "statut": None,
           "manques": manques(cr), "synchronises": 0, "nouveaux": 0, "retires": 0,
           "statut_visite": None, "a_valider": False, "erreur": None, "absents_reponse": 0}
    if out["manques"]:
        out["statut"] = "incomplet"
        return out
    convoques = _convoques(db, cr["id"], test)
    if len(convoques) > MAX_VISITEURS:
        out["statut"] = "erreur"
        out["erreur"] = {"statut": None, "code": "trop_de_visiteurs",
                         "message": "Plus de %d convoqués sur ce créneau : Asker n'en accepte pas autant." % MAX_VISITEURS}
        return out
    try:
        rep = asker_pont.synchroniser_visite(jeton, ref, _corps(cr, convoques, test))
    except (asker_pont.AskerIndisponible, asker_pont.AskerErreur, asker_pont.AskerNonConfigure) as exc:
        _, c, msg = erreur_lisible(exc)
        out["statut"] = "erreur"
        out["erreur"] = {"statut": getattr(exc, "statut", None), "code": getattr(exc, "code", None) or c,
                         "message": msg}
        return out
    statut_visite = rep.get("statut") if isinstance(rep.get("statut"), str) else None
    out.update(statut="synchronise", statut_visite=statut_visite, a_valider=statut_visite == "a_valider")
    envoyes = {str(c["_id"]): c for c in convoques}
    recus = {v.get("reference"): v for v in rep.get("visiteurs") or [] if isinstance(v, dict)}
    for cid, c in envoyes.items():
        v = recus.get(cid)
        if v is None:
            out["absents_reponse"] += 1
            continue
        avant = c.get("asker") if isinstance(c.get("asker"), dict) else {}
        if avant.get("reference_visite") != ref:
            out["nouveaux"] += 1
            db["candidats"].update_one({"_id": c["_id"]}, {
                "$set": {"asker": {"reference_visite": ref, "participation_id": v.get("participationId"),
                                   "lien": lien_sur(v.get("lien")), "etat": None, "statut_visite": statut_visite,
                                   "maj": now}},
                "$unset": {"asker_retire": ""}})
        _appliquer(db, reg, cid, ref, cr["id"], {
            "participation_id": v.get("participationId"), "lien": lien_sur(v.get("lien")), "etat": v.get("etat"),
            "statut_visite": statut_visite, "maj": now}, now)
        out["synchronises"] += 1
    # Retraits : candidats de cette visite absents de la liste envoyee
    for c in db["candidats"].find({"campagne": store.CAMPAGNE, "asker.reference_visite": ref},
                                  {"_id": 1}):
        if str(c["_id"]) not in envoyes:
            db["candidats"].update_one({"_id": c["_id"], "asker.reference_visite": ref}, {
                "$unset": {"asker": ""},
                "$set": {"asker_retire": {"reference_visite": ref, "le": now}}})
            out["retires"] += 1
    db["asker_visites"].update_one({"_id": ref}, {"$set": {
        "campagne": store.CAMPAGNE, "creneau": cr["id"], "visite_id": rep.get("visiteId"),
        "statut": statut_visite, "synchronise_le": now, "test": test}}, upsert=True)
    return out


# --- Actualisation des etats ----------------------------------------------------------------

def actualiser(db, now=None):
    """Lit les etats des visites synchronisees (secret seul) ; rend {visites, maj, desistements}."""
    now = now or _maintenant()
    visites = {v["_id"]: v for v in db["asker_visites"].find({"campagne": store.CAMPAGNE})}
    out = {"visites": 0, "maj": 0, "desistements": 0}
    if not visites:
        return out
    reponse = asker_pont.etats(sorted(visites))
    reg = store.reglages(db)
    for ref, v in reponse["visites"].items():
        if ref not in visites:
            continue
        out["visites"] += 1
        statut = v.get("statut") if isinstance(v.get("statut"), str) else None
        db["asker_visites"].update_one({"_id": ref}, {"$set": {"statut": statut, "lu_le": now}})
        for x in v.get("visiteurs") or []:
            if not isinstance(x, dict) or not isinstance(x.get("etat"), str):
                continue
            modifie, desiste = _appliquer(db, reg, x.get("reference"), ref, visites[ref].get("creneau"), {
                "etat": x["etat"], "statut_visite": statut, "maj": _date_asker(x.get("maj"), now)}, now)
            out["maj"] += 1 if modifie else 0
            out["desistements"] += 1 if desiste else 0
    return out


# --- Resume par creneau --------------------------------------------------------------------

def resume(db):
    reg = store.reglages(db)
    visites = {v["_id"]: v for v in db["asker_visites"].find({"campagne": store.CAMPAGNE})}
    out = []
    for cr in reg["creneaux"]:
        if not cr.get("id"):
            continue
        ref = reference(cr["id"])
        conv = _convoques(db, cr["id"])
        codes = [code(c) if (c.get("asker") or {}).get("reference_visite") == ref else None for c in conv]
        v = visites.get(ref) or {}
        out.append({"id": cr["id"], "libelle": cr.get("libelle"), "reference": ref,
                    "du": cr.get("du"), "de": cr.get("de"), "a": cr.get("a"),
                    "manques": manques(cr), "complet": not manques(cr),
                    "synchronise_le": v.get("synchronise_le"), "statut_visite": v.get("statut"),
                    "convoques": len(conv), "laissez_passer": sum(1 for x in codes if x),
                    "confirmes": codes.count("confirme"), "arrives": codes.count("arrive"),
                    "desistes": codes.count("desiste"), "a_valider": codes.count("a_valider"),
                    "comptes_test": len(_convoques(db, cr["id"], test=True))})
    return out


# --- Fil d'arriere-plan ------------------------------------------------------------------------

class FilActualisation:
    """Actualise les etats toutes les INTERVALLE_S secondes. Demarre depuis le __main__
    d'app.py seulement (jamais a l'import ni pendant les tests)."""

    def __init__(self):
        self._thread = None
        self._stop = threading.Event()
        self._verrou = threading.Lock()

    def _boucle(self, db):
        while not self._stop.wait(INTERVALLE_S):
            if not asker_pont.configure():
                continue
            try:
                actualiser(db)
            except (asker_pont.AskerIndisponible, asker_pont.AskerErreur) as exc:
                logger.warning("formation laissez-passer : actualisation impossible (%s)", type(exc).__name__)
            except Exception:
                logger.exception("formation laissez-passer : erreur inattendue de l'actualisation")

    def demarrer(self, db):
        with self._verrou:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop = threading.Event()
            self._thread = threading.Thread(target=self._boucle, args=(db,),
                                            name="formation-laissez-passer", daemon=True)
            self._thread.start()
            return True

    def arreter(self):
        self._stop.set()


fil = FilActualisation()


def demarrer_actualisation(db):
    """Demarre le fil si le pont est configure ; rend True s'il a demarre."""
    if not asker_pont.configure():
        return False
    return fil.demarrer(db)
