"""Page et API d'administration du module Formation (spec 9), reservees au role
admin ou a la page d'administration `formation` accordee a un groupe
(ADMIN_PAGE_REGISTRY d'app.py : /admin/formation et /api/formation/admin).

Onglets : Candidats (import, tableau, detail, amenagement, reinitialisation),
Campagne (gabarit, essai, envoi, etat), Resultats (statistiques, exports),
Reglages. Les candidats `fictif` sont exclus des statistiques et des exports.
Toute ecriture passe par le CSRF de Cockpit (en-tete X-CSRFToken).
"""
import csv
import io
import logging
import math
import re
import unicodedata
import zipfile
from datetime import date, datetime, timezone
from functools import wraps
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.errors import InvalidId
from flask import Blueprint, Response, jsonify, render_template, request

from formation import acces, store, tentative

formation_admin_bp = Blueprint("formation_admin", __name__)
logger = logging.getLogger(__name__)

_PARIS = ZoneInfo("Europe/Paris")
STATUTS = ("non_commence", "en_cours", "terminee", "interrompue")
PURGE_RAPPEL = date(2027, 1, 23)
EXPORT_COLONNES = (["forms_id", "nom", "prenom", "email", "statut", "debut", "duree_s"]
                   + store.EPREUVES + ["global", "score_dossier", "score_final", "amenagement", "reprises", "drapeaux", "valide_d_office",
                                      "decision", "creneau", "voeu1", "voeu2"])
FILTRES_DECISION = store.DECISIONS + ("aucune", "dispense")
STATUTS_CLOS = ("terminee", "interrompue")
_ADRESSE = re.compile(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[^@\s,;<>\"]+")


def _role_required(role):
    def deco(f):
        @wraps(f)
        def wrapper(*args, **kwargs):
            from app import role_required
            return role_required(role)(f)(*args, **kwargs)
        return wrapper
    return deco


def _maintenant():
    return datetime.now(timezone.utc)


def _auteur():
    u = getattr(request, "user_payload", None) or {}
    return u.get("email") or "?"


def _json():
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def _utc(d):
    if isinstance(d, datetime) and d.tzinfo is None:
        return d.replace(tzinfo=timezone.utc)
    return d


def _serial(v):
    """Document MongoDB -> JSON (ObjectId en texte, dates ISO UTC)."""
    if isinstance(v, dict):
        return {str(k): _serial(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_serial(x) for x in v]
    if isinstance(v, ObjectId):
        return str(v)
    if isinstance(v, datetime):
        return _utc(v).isoformat()
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _paris_local(d):
    """'YYYY-MM-DDTHH:MM' en heure de Paris (champ datetime-local)."""
    return _utc(d).astimezone(_PARIS).strftime("%Y-%m-%dT%H:%M") if isinstance(d, datetime) else None


def _purge():
    return {"date": "2027-01-30", "rappel": _maintenant().astimezone(_PARIS).date() >= PURGE_RAPPEL}


def _oid(candidat_id):
    try:
        return ObjectId(candidat_id)
    except (InvalidId, TypeError):
        return None


# --- Page ---------------------------------------------------------------------

@formation_admin_bp.get("/admin/formation")
@_role_required("admin")
def page_admin():
    payload = getattr(request, "user_payload", None) or {}
    return render_template("formation/admin.html",
                           user_roles=payload.get("roles", []),
                           user_firstname=payload.get("firstname", ""),
                           user_lastname=payload.get("lastname", ""),
                           user_email=payload.get("email", ""),
                           app_role=payload.get("app_role", "user"))


@formation_admin_bp.get("/api/formation/admin/etat")
@_role_required("admin")
def api_etat():
    return jsonify({"ok": True, "campagne": store.CAMPAGNE, "purge": _purge()})


# --- Candidats ------------------------------------------------------------------

def _scores(t):
    out = {e: None for e in store.EPREUVES}
    for e in store.EPREUVES:
        ep = (t.get("epreuves") or {}).get(e) or {}
        if ep.get("etat") in ("terminee", "abandonnee") and isinstance(ep.get("score"), (int, float)):
            out[e] = int(ep["score"])
    return out


def _drapeaux(t):
    """['epreuve:drapeau', ...] dans l'ordre des epreuves."""
    out = []
    for e in store.EPREUVES:
        for d in ((t.get("epreuves") or {}).get(e) or {}).get("drapeaux") or []:
            x = "%s:%s" % (e, d)
            if x not in out:
                out.append(x)
    return out


def _voeu(v):
    return v if v in store.VOEUX else None


def _arrondi(g):
    return None if g is None else round(g, 1)


def _lignes(db, fictifs=False):
    """Une ligne par candidat (tentative active seulement ; reinitialisees au detail)."""
    reg = store.reglages(db)
    filtre = {"campagne": store.CAMPAGNE}
    if not fictifs:
        filtre["fictif"] = {"$ne": True}
    cands = list(db["candidats"].find(filtre).sort([("nom", 1), ("prenom", 1)]))
    tents = {t["candidat_id"]: t for t in db["tentatives"].find(
        {"campagne": store.CAMPAGNE, "statut": {"$in": store.STATUTS_TENTATIVE_ACTIFS}})}
    envois = {}
    for e in db["envois"].find({"campagne": store.CAMPAGNE, "type": {"$in": ["invitation", "relance"]}}):
        d = _utc(e.get("envoye_le") or e.get("cree_le"))
        cur = envois.get(e["candidat_id"])
        if cur is None or (d is not None and (cur["date"] is None or d > cur["date"])):
            envois[e["candidat_id"]] = {"type": e["type"], "statut": e.get("statut"), "date": d}
    out = []
    for c in cands:
        cid = str(c["_id"])
        t = tents.get(cid)
        ligne = {"id": cid, "forms_id": c.get("forms_id"), "nom": c.get("nom") or "",
                 "prenom": c.get("prenom") or "", "email": c.get("email") or "",
                 "amenagement": c.get("amenagement") is True, "fictif": c.get("fictif") is True,
                 "mobile_douteux": c.get("mobile_douteux") is True, "dispense": c.get("dispense") is True,
                 "statut": "non_commence", "debut": None, "duree_s": None, "coef": None,
                 "scores": {e: None for e in store.EPREUVES}, "global": None, "reprises": 0,
                 "drapeaux": [], "dernier_envoi": envois.get(cid),
                 "decision": c.get("decision") if c.get("decision") in store.DECISIONS else None,
                 "decision_le": c.get("decision_le"), "creneau": c.get("creneau"),
                 "voeu1": _voeu(c.get("voeu1")), "voeu2": _voeu(c.get("voeu2")),
                 "dossier": c.get("score_dossier"), "final": None,
                 "creneau_libelle": store.libelle_creneau(reg, c.get("creneau")) if c.get("creneau") else None}
        if t is not None:
            debut, fin = _utc(t.get("debut")), _utc(t.get("fin"))
            ligne.update({
                "statut": t["statut"], "debut": debut, "coef": t.get("coef"),
                "duree_s": int((fin - debut).total_seconds()) if debut and fin else None,
                "scores": _scores(t), "reprises": int(t.get("reprises") or 0),
                "global": _arrondi(tentative.score_global(t, reg["ponderations"])),
                "drapeaux": _drapeaux(t)})
        ligne["final"] = store.score_final(ligne["global"], ligne["dossier"])
        out.append(ligne)
    return out


@formation_admin_bp.get("/api/formation/admin/candidats")
@_role_required("admin")
def api_candidats():
    statut = (request.args.get("statut") or "").strip()
    if statut and statut not in STATUTS:
        return jsonify({"ok": False, "error": "statut_inconnu"}), 400
    decision = (request.args.get("decision") or "").strip()
    if decision and decision not in FILTRES_DECISION:
        return jsonify({"ok": False, "error": "decision_inconnue"}), 400
    q = (request.args.get("q") or "").strip().lower()
    lignes = _lignes(store.get_db(), fictifs=request.args.get("fictifs") == "1")
    if statut:
        lignes = [l for l in lignes if l["statut"] == statut]
    if decision == "dispense":
        lignes = [l for l in lignes if l["dispense"]]
    elif decision == "aucune":
        lignes = [l for l in lignes if not l["dispense"] and l["decision"] is None]
    elif decision:
        lignes = [l for l in lignes if l["decision"] == decision]
    if q:
        lignes = [l for l in lignes if q in " ".join(
            [l["nom"], l["prenom"], l["email"], str(l["forms_id"] or "")]).lower()]
    return jsonify({"ok": True, "candidats": _serial(lignes)})


def _corrige():
    """Reponses attendues de la banque, par epreuve : {id: {points|ok|ans|a}}.
    Reserve a l'administration (jamais envoye au candidat)."""
    from formation import banque
    return {e: banque.secrets_par_id(e) for e in store.EPREUVES}


def _tentative_admin(t, ponderations):
    d = {k: v for k, v in t.items() if k not in ("sid", "seed")}
    d["global"] = _arrondi(tentative.score_global(t, ponderations))
    return _serial(d)


@formation_admin_bp.get("/api/formation/admin/tentative/<candidat_id>")
@_role_required("admin")
def api_tentative(candidat_id):
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    reg = store.reglages(db)
    t = tentative.active(db, candidat_id)
    hist = db["tentatives"].find({"campagne": store.CAMPAGNE, "candidat_id": candidat_id,
                                  "statut": "reinitialisee"}).sort("debut", 1)
    journal = db["journal_admin"].find({"campagne": store.CAMPAGNE,
                                        "details.candidat_id": candidat_id}).sort("t", 1)
    envois = db["envois"].find({"campagne": store.CAMPAGNE, "candidat_id": candidat_id},
                               {"type": 1, "statut": 1, "cree_le": 1, "envoye_le": 1, "erreur": 1})
    cand = {k: c.get(k) for k in ("forms_id", "nom", "prenom", "email", "amenagement", "fictif",
                                  "forms_repondu_le", "importe_le", "tel", "tel_saisi",
                                  "mobile_douteux", "mobile_corrige", "dispense", "dispense_le",
                                  "decision", "decision_le", "creneau")}
    cand["id"] = candidat_id
    cand["voeu1"], cand["voeu2"] = _voeu(c.get("voeu1")), _voeu(c.get("voeu2"))
    cand["creneau_libelle"] = store.libelle_creneau(reg, c.get("creneau")) if c.get("creneau") else None
    return jsonify({
        "ok": True, "candidat": _serial(cand),
        "tentative": _tentative_admin(t, reg["ponderations"]) if t else None,
        "global": _arrondi(tentative.score_global(t, reg["ponderations"])) if t else None,
        "historique": [_tentative_admin(h, reg["ponderations"]) for h in hist],
        "journal": _serial(list(journal)), "envois": _serial(list(envois)),
        "blocage": acces.etat_blocage(db, c.get("email"), _maintenant()),
        "corrige": _corrige(), "epreuves": store.EPREUVES, "creneaux": _creneaux_etat(db, reg)})


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/amenagement")
@_role_required("admin")
def api_amenagement(candidat_id):
    actif = _json().get("actif")
    if not isinstance(actif, bool):
        return jsonify({"ok": False, "error": "actif_invalide"}), 400
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    avant = c.get("amenagement") is True
    db["candidats"].update_one({"_id": oid}, {"$set": {"amenagement": actif}})
    store.journal(db, "amenagement", _auteur(), candidat_id=candidat_id, avant=avant, apres=actif)
    # Coefficient fige au clic Commencer : sans effet sur une tentative commencee
    return jsonify({"ok": True, "amenagement": actif,
                    "tentative_commencee": tentative.active(db, candidat_id) is not None})


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/mobile")
@_role_required("admin")
def api_corriger_mobile(candidat_id):
    """Mobile corrige a la main (candidat qui s'etait trompe dans le questionnaire) :
    il peut s'identifier aussitot ; un reimport ne l'ecrase plus (importer._CHAMPS_MOBILE)."""
    from formation.normalise import normaliser_tel
    tel = normaliser_tel(str(_json().get("tel") or "")[:40])
    if not tel:
        return jsonify({"ok": False, "error": "mobile_invalide"}), 400
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    db["candidats"].update_one({"_id": oid}, {"$set": {
        "tel": tel, "tel4": tel[-4:], "mobile_douteux": False, "mobile_corrige": True}})
    store.journal(db, "mobile_corrige", _auteur(), candidat_id=candidat_id, tel4=tel[-4:])
    return jsonify({"ok": True, "tel": tel})


@formation_admin_bp.post("/api/formation/admin/candidats/dispense")
@_role_required("admin")
def api_dispense_lot():
    """Validation d'office d'une liste d'e-mails (colles depuis un mail : separateurs
    libres) : dispense du test, direct en formation, exclus de la campagne."""
    import re
    from formation.normalise import normaliser_email
    brut = _json().get("emails")
    if isinstance(brut, list):
        brut = " ".join(str(x) for x in brut)
    if not isinstance(brut, str) or not brut.strip():
        return jsonify({"ok": False, "error": "emails_vides"}), 400
    trouves = re.findall(r"[^\s,;<>()\"']+@[^\s,;<>()\"']+", brut[:100000])
    emails = sorted({e for e in (normaliser_email(x.strip(".")) for x in trouves) if e})
    db = store.get_db()
    now = _maintenant()
    valides, deja, inconnus = [], [], []
    for e in emails:
        c = db["candidats"].find_one({"campagne": store.CAMPAGNE, "email": e, "fictif": {"$ne": True}})
        if c is None:
            inconnus.append(e)
        elif c.get("dispense") is True:
            deja.append(e)
        else:
            db["candidats"].update_one({"_id": c["_id"]}, {"$set": {"dispense": True, "dispense_le": now}})
            valides.append(e)
    store.journal(db, "dispense_lot", _auteur(), valides=len(valides), deja=len(deja), inconnus=len(inconnus))
    return jsonify({"ok": True, "valides": valides, "deja": deja, "inconnus": inconnus})


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/dispense")
@_role_required("admin")
def api_dispense(candidat_id):
    actif = _json().get("actif")
    if not isinstance(actif, bool):
        return jsonify({"ok": False, "error": "actif_invalide"}), 400
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    db["candidats"].update_one({"_id": oid}, {"$set": {"dispense": actif, "dispense_le": _maintenant() if actif else None}})
    store.journal(db, "dispense", _auteur(), candidat_id=candidat_id, apres=actif)
    return jsonify({"ok": True, "dispense": actif})


# --- Decisions apres le test ---------------------------------------------------------

def _attribues(db, fictifs=True):
    """{creneau_id: nombre de candidats convoques sur ce creneau} (fictifs compris par
    defaut : une place prise par un fictif de recette se voit ; la repartition automatique
    et l'export par creneau les excluent)."""
    out = {}
    filtre = {"campagne": store.CAMPAGNE, "decision": "convoque", "creneau": {"$ne": None}}
    if not fictifs:
        filtre["fictif"] = {"$ne": True}
    for c in db["candidats"].find(filtre, {"creneau": 1}):
        out[c["creneau"]] = out.get(c["creneau"], 0) + 1
    return out


def _creneaux_etat(db, reg):
    """Creneaux des reglages avec leur nombre de candidats attribues."""
    n = _attribues(db)
    return [{"id": c.get("id"), "libelle": c.get("libelle"), "places": c.get("places"),
             "voeu": c.get("voeu") if c.get("voeu") in store.VOEUX else None,
             "voeu_deduit": store.voeu_du_libelle(c.get("libelle")), "voeu_effectif": store.voeu_creneau(c),
             "attribues": n.get(c.get("id"), 0)} for c in reg.get("creneaux") or []]


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/decision")
@_role_required("admin")
def api_decision(candidat_id):
    """Decision du DOA : liste initiale (convoque, sur un creneau), complementaire,
    non retenu, ou null. Le creneau n'a de sens que pour convoque."""
    data = _json()
    decision = data.get("decision")
    if decision is not None and decision not in store.DECISIONS:
        return jsonify({"ok": False, "error": "decision_invalide"}), 400
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    if c.get("dispense") is True:
        return jsonify({"ok": False, "error": "dispense"}), 400
    reg = store.reglages(db)
    creneau = data.get("creneau") if decision == "convoque" else None
    if creneau is not None and store.libelle_creneau(reg, creneau) is None:
        return jsonify({"ok": False, "error": "creneau_inconnu"}), 400
    db["candidats"].update_one({"_id": oid}, {"$set": {
        "decision": decision, "creneau": creneau,
        "decision_le": _maintenant() if decision else None}})
    store.journal(db, "decision", _auteur(), candidat_id=candidat_id,
                  avant={"decision": c.get("decision"), "creneau": c.get("creneau")},
                  apres={"decision": decision, "creneau": creneau})
    depassement = False
    if creneau:
        places = next((x.get("places") for x in reg["creneaux"] if x.get("id") == creneau), None)
        depassement = isinstance(places, int) and _attribues(db).get(creneau, 0) > places
    return jsonify({"ok": True, "decision": decision, "creneau": creneau, "depassement": depassement})


@formation_admin_bp.post("/api/formation/admin/decisions/seuils")
@_role_required("admin")
def api_decisions_seuils():
    """Decision en lot par score global : >= initiale -> convoque, >= complementaire ->
    complementaire, sinon non retenu. Seulement les vrais candidats, non dispenses, sans
    decision, dont la tentative est close. appliquer false : apercu sans ecriture."""
    data = _json()
    ini, comp, appliquer = data.get("initiale"), data.get("complementaire"), data.get("appliquer")
    if not (_nombre(ini) and _nombre(comp) and 0 <= comp <= ini <= 100):
        return jsonify({"ok": False, "error": "seuils_invalides"}), 400
    if not isinstance(appliquer, bool):
        return jsonify({"ok": False, "error": "appliquer_invalide"}), 400
    db = store.get_db()
    groupes = {d: [] for d in store.DECISIONS}
    sans_test = 0
    for l in _lignes(db):
        if l["dispense"] or l["decision"] is not None:
            continue
        if l["statut"] not in STATUTS_CLOS or l["final"] is None:
            sans_test += 1
            continue
        g = l["final"]  # 70 % test, 30 % dossier (store.score_final)
        d = "convoque" if g >= ini else "complementaire" if g >= comp else "non_retenu"
        groupes[d].append(l["id"])
    out = {d: len(ids) for d, ids in groupes.items()}
    if appliquer:
        now = _maintenant()
        for d, ids in groupes.items():
            if ids:
                # sans decision au moment de l'ecriture (une decision posee entre-temps reste)
                r = db["candidats"].update_many(
                    {"_id": {"$in": [ObjectId(i) for i in ids]}, "decision": None,
                     "dispense": {"$ne": True}},
                    {"$set": {"decision": d, "creneau": None, "decision_le": now}})
                out[d] = r.modified_count
        store.journal(db, "decisions_seuils", _auteur(),
                      seuils={"initiale": ini, "complementaire": comp}, **out)
    return jsonify(dict(out, ok=True, appliquer=appliquer, sans_test=sans_test))


def _cle_nom(l):
    """Tri par nom puis prenom, sans tenir compte de la casse ni des accents."""
    def simple(t):
        return "".join(ch for ch in unicodedata.normalize("NFKD", t or "") if not unicodedata.combining(ch)).casefold()
    return (simple(l["nom"]), simple(l["prenom"]))


MOTIFS_NON_PLACE = ("sans_voeu", "voeu_sans_creneau", "complet")


@formation_admin_bp.post("/api/formation/admin/creneaux/repartir")
@_role_required("admin")
def api_repartir_creneaux():
    """Repartition des convoques SANS creneau sur les creneaux lies a leurs voeux
    (reglages.creneaux[].voeu). Vrais candidats non dispenses seulement ; un creneau deja
    pose n'est jamais change. Ordre : score global decroissant (`_lignes`, celui affiche)
    ou nom puis prenom, candidats sans score a la fin. Pour chacun : premier creneau (ordre
    des reglages) du voeu 1 qui a encore de la place (places - attribues, fictifs exclus),
    sinon du voeu 2, sinon non place (rapport). Jamais au-dela des places.
    appliquer false : apercu sans ecriture."""
    data = _json()
    ordre, appliquer = data.get("ordre"), data.get("appliquer")
    if ordre not in ("score", "alpha"):
        return jsonify({"ok": False, "error": "ordre_invalide"}), 400
    if not isinstance(appliquer, bool):
        return jsonify({"ok": False, "error": "appliquer_invalide"}), 400
    db = store.get_db()
    creneaux = [c for c in store.reglages(db)["creneaux"] if c.get("id")]
    if not creneaux:
        return jsonify({"ok": False, "error": "aucun_creneau"}), 400
    occupes = _attribues(db, fictifs=False)
    restant = {c["id"]: c.get("places", 0) - occupes.get(c["id"], 0) for c in creneaux}
    # voeu choisi dans les reglages, ou a defaut deduit du libelle (store.voeu_creneau)
    voeu_de = {c["id"]: store.voeu_creneau(c) for c in creneaux}
    voeux_lies = {v for v in voeu_de.values() if v}
    a_placer = [l for l in _lignes(db)
                if not l["dispense"] and l["decision"] == "convoque" and not l["creneau"]]
    a_placer.sort(key=_cle_nom)
    if ordre == "score":
        a_placer.sort(key=lambda l: -l["final"] if l["final"] is not None else 0)
    a_placer.sort(key=lambda l: l["final"] is None)  # tris stables : sans score a la fin

    def chercher(voeu):
        if voeu not in store.VOEUX_CRENEAU:
            return None
        return next((c["id"] for c in creneaux if voeu_de[c["id"]] == voeu and restant[c["id"]] > 0), None)

    ajoutes = {c["id"]: 0 for c in creneaux}
    attributions, non_places = [], []
    for l in a_placer:
        cid = chercher(l["voeu1"]) or chercher(l["voeu2"])
        if cid:
            restant[cid] -= 1
            ajoutes[cid] += 1
            attributions.append((l["id"], cid))
            continue
        utiles = [v for v in (l["voeu1"], l["voeu2"]) if v in store.VOEUX_CRENEAU]
        motif = ("sans_voeu" if not utiles else "complet" if any(v in voeux_lies for v in utiles)
                 else "voeu_sans_creneau")
        non_places.append({"id": l["id"], "nom": l["nom"], "prenom": l["prenom"], "global": l["global"],
                           "voeu1": l["voeu1"], "voeu2": l["voeu2"], "motif": motif})
    if appliquer:
        ecrits = []
        for oid, cid in attributions:
            # toujours sans creneau au moment de l'ecriture (un choix fait entre-temps reste)
            r = db["candidats"].update_one(
                {"_id": ObjectId(oid), "campagne": store.CAMPAGNE, "decision": "convoque",
                 "creneau": None, "dispense": {"$ne": True}}, {"$set": {"creneau": cid}})
            if r.modified_count:
                ecrits.append({"candidat_id": oid, "creneau": cid})
            else:
                ajoutes[cid] -= 1
        attributions = ecrits
        store.journal(db, "repartition_creneaux", _auteur(), ordre=ordre, places=len(ecrits),
                      non_places=len(non_places), attributions=ecrits)
    rapport = [{"id": c["id"], "libelle": c.get("libelle"), "voeu": voeu_de[c["id"]],
                "places": c.get("places"), "avant": occupes.get(c["id"], 0), "ajoutes": ajoutes[c["id"]]}
               for c in creneaux]
    return jsonify({"ok": True, "appliquer": appliquer, "ordre": ordre, "candidats": len(a_placer),
                    "places": sum(ajoutes.values()), "creneaux": rapport, "non_places": _serial(non_places)})


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/reinitialiser")
@_role_required("admin")
def api_reinitialiser(candidat_id):
    motif = _json().get("motif")
    if not isinstance(motif, str) or not motif.strip():
        return jsonify({"ok": False, "error": "motif_requis"}), 400
    db = store.get_db()
    oid = _oid(candidat_id)
    if oid is None or db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    try:
        tentative.reinitialiser(db, candidat_id, motif.strip()[:500], _auteur(), _maintenant())
    except ValueError:
        return jsonify({"ok": False, "error": "aucune_tentative"}), 404
    return jsonify({"ok": True})


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/debloquer")
@_role_required("admin")
def api_debloquer(candidat_id):
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "candidat_introuvable"}), 404
    n = acces.debloquer(db, c.get("email"))
    store.journal(db, "deblocage", _auteur(), candidat_id=candidat_id, supprimes=n)
    return jsonify({"ok": True, "supprimes": n})


# --- Resultats --------------------------------------------------------------------

@formation_admin_bp.get("/api/formation/admin/stats")
@_role_required("admin")
def api_stats():
    db = store.get_db()
    ids = {str(c["_id"]) for c in db["candidats"].find(
        {"campagne": store.CAMPAGNE, "fictif": {"$ne": True}}, {"_id": 1})}
    invites = {e["candidat_id"] for e in db["envois"].find(
        {"campagne": store.CAMPAGNE, "type": "invitation", "statut": "envoye"}, {"candidat_id": 1})}
    tents = [t for t in db["tentatives"].find(
        {"campagne": store.CAMPAGNE, "statut": {"$in": store.STATUTS_TENTATIVE_ACTIFS}})
        if t["candidat_id"] in ids]
    n = {s: sum(1 for t in tents if t["statut"] == s) for s in store.STATUTS_TENTATIVE_ACTIFS}
    durees = [(_utc(t["fin"]) - _utc(t["debut"])).total_seconds() for t in tents
              if t["statut"] == "terminee" and t.get("fin") and t.get("debut")]
    distribution = {e: [0] * 10 for e in store.EPREUVES}
    notes = {e: [] for e in store.EPREUVES}
    for t in tents:
        for e, s in _scores(t).items():
            if s is not None:
                distribution[e][min(9, max(0, s // 10))] += 1
                notes[e].append(s)
    pond = store.reglages(db)["ponderations"]
    globaux = [g for g in (tentative.score_global(t, pond) for t in tents if t["statut"] == "terminee")
               if g is not None]
    # Reperes de la fiche individuelle (vrais candidats seulement, fictifs exclus)
    moyennes = {e: _arrondi(sum(v) / len(v)) if v else None for e, v in notes.items()}
    moyennes["global"] = _arrondi(sum(globaux) / len(globaux)) if globaux else None
    return jsonify({"ok": True, "inscrits": len(ids), "invites": len(ids & invites),
                    "moyennes": moyennes,
                    "commences": len(tents), "termines": n["terminee"],
                    "interrompus": n["interrompue"], "en_cours": n["en_cours"],
                    "temps_moyen_s": int(round(sum(durees) / len(durees))) if durees else None,
                    "distribution": distribution})


def _ligne_export(l):
    debut = l["debut"].astimezone(_PARIS).strftime("%Y-%m-%d %H:%M") if l["debut"] else None
    return ([l["forms_id"], l["nom"], l["prenom"], l["email"], l["statut"], debut, l["duree_s"]]
            + [l["scores"][e] for e in store.EPREUVES]
            + [l["global"], l.get("dossier"), l.get("final"), "oui" if l["amenagement"] else "non", l["reprises"],
               ", ".join(l["drapeaux"]), "oui" if l.get("dispense") else "non",
               l.get("decision"), l.get("creneau_libelle"),
               store.LIBELLES_VOEU.get(l.get("voeu1")), store.LIBELLES_VOEU.get(l.get("voeu2"))])


def _sans_formule(v):
    """Texte commencant par = + - @ : prefixe d'une apostrophe (pas de formule dans Excel)."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v


def _cellule_csv(v):
    if v is None:
        return ""
    if isinstance(v, float):
        return str(int(v)) if v == int(v) else str(v).replace(".", ",")
    return _sans_formule(v)


def _nom_export(ext):
    return "formation-%s-%s.%s" % (store.CAMPAGNE, _maintenant().astimezone(_PARIS).strftime("%Y%m%d-%H%M"), ext)


@formation_admin_bp.get("/api/formation/admin/export.csv")
@_role_required("admin")
def api_export_csv():
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(EXPORT_COLONNES)
    for l in _lignes(store.get_db()):
        w.writerow([_cellule_csv(v) for v in _ligne_export(l)])
    corps = "\ufeff" + buf.getvalue()
    return Response(corps.encode("utf-8"), mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="%s"' % _nom_export("csv"),
        "Cache-Control": "no-store"})


@formation_admin_bp.get("/api/formation/admin/export.xlsx")
@_role_required("admin")
def api_export_xlsx():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Candidats"
    ws.append(EXPORT_COLONNES)
    for l in _lignes(store.get_db()):
        ws.append(_ligne_export(l))
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # texte commencant par = : jamais une formule
                cell.data_type = "s"
    ws.freeze_panes = "B2"
    buf = io.BytesIO()
    wb.save(buf)
    return Response(buf.getvalue(), headers={
        "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Content-Disposition": 'attachment; filename="%s"' % _nom_export("xlsx"),
        "Cache-Control": "no-store"})


_FEUILLES_FIXES = ("Sans créneau", "Liste complémentaire", "Validés d'office")
_COLONNES_CRENEAU = ["Nom", "Prénom", "Mobile", "E-mail", "Score test", "Score dossier", "Score final",
                     "Vœu 1", "Vœu 2"]


def _nom_feuille(libelle, pris):
    """Nom de feuille Excel : caracteres interdits remplaces, 31 caracteres, unique
    (sans tenir compte de la casse, comme Excel)."""
    base = re.sub(r"[\[\]:*?/\\]", "-", " ".join((libelle or "").split())).strip("' ") or "Créneau"
    nom, n = base[:31].strip("' ") or "Créneau", 1
    while nom.lower() in pris:
        n += 1
        suffixe = " (%d)" % n
        nom = base[:31 - len(suffixe)].rstrip("' ") + suffixe
    pris.add(nom.lower())
    return nom


def _feuille(wb, nom, titre, sous_titre, colonnes, lignes, largeurs):
    from openpyxl.styles import Font
    ws = wb.create_sheet(nom)
    ws.append([titre])
    ws.append([sous_titre])
    ws.append([])
    ws.append(colonnes)
    ws["A1"].font = Font(bold=True, size=14)
    for cell in ws[4]:
        cell.font = Font(bold=True)
    for ligne in lignes:
        ws.append(ligne)
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # texte commencant par = : jamais une formule
                cell.data_type = "s"
    for i, l in enumerate(largeurs):
        ws.column_dimensions[chr(65 + i)].width = l
    ws.freeze_panes = "A5"
    return ws


@formation_admin_bp.get("/api/formation/admin/export/creneaux.xlsx")
@_role_required("admin")
def api_export_creneaux():
    """Classeur pour la selection : une feuille par creneau (convoques tries par nom, colonne
    d'emargement), puis convoques sans creneau, liste complementaire (score decroissant,
    pour appeler en cas de desistement) et valides d'office. Fictifs exclus."""
    import openpyxl
    db = store.get_db()
    reg = store.reglages(db)
    mobiles = {str(c["_id"]): c.get("tel") or c.get("tel_saisi") for c in db["candidats"].find(
        {"campagne": store.CAMPAGNE, "fictif": {"$ne": True}}, {"tel": 1, "tel_saisi": 1})}
    lignes = sorted(_lignes(db), key=_cle_nom)

    def info(l):
        return [l["nom"], l["prenom"], mobiles.get(l["id"]), l["email"], l["global"], l["dossier"], l["final"],
                store.LIBELLES_VOEU.get(l["voeu1"]), store.LIBELLES_VOEU.get(l["voeu2"])]

    largeurs = [22, 18, 16, 32, 11, 13, 12, 24, 24]
    convoques = [l for l in lignes if not l["dispense"] and l["decision"] == "convoque"]
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    pris = {n.lower() for n in _FEUILLES_FIXES} | {"history"}
    for c in reg["creneaux"]:
        du = [l for l in convoques if l["creneau"] == c.get("id")]
        _feuille(wb, _nom_feuille(c.get("libelle"), pris), c.get("libelle") or "",
                 "%d / %s places" % (len(du), c.get("places")), _COLONNES_CRENEAU + ["Émargement"],
                 [info(l) + [None] for l in du], largeurs + [28])
    ids = {c.get("id") for c in reg["creneaux"]}
    sans = [l for l in convoques if l["creneau"] not in ids]
    _feuille(wb, _FEUILLES_FIXES[0], "Convoqués sans créneau", "%d convoqué(s)" % len(sans),
             _COLONNES_CRENEAU, [info(l) for l in sans], largeurs)
    comp = [l for l in lignes if not l["dispense"] and l["decision"] == "complementaire"]
    comp.sort(key=lambda l: -l["final"] if l["final"] is not None else 0)
    comp.sort(key=lambda l: l["final"] is None)
    _feuille(wb, _FEUILLES_FIXES[1], "Liste complémentaire (à appeler en cas de désistement)",
             "%d candidat(s), par score global décroissant" % len(comp), ["Rang"] + _COLONNES_CRENEAU,
             [[i + 1] + info(l) for i, l in enumerate(comp)], [7] + largeurs)
    disp = [l for l in lignes if l["dispense"]]
    _feuille(wb, _FEUILLES_FIXES[2], "Validés d'office (dispensés du test)", "%d candidat(s)" % len(disp),
             _COLONNES_CRENEAU, [info(l) for l in disp], largeurs)
    buf = io.BytesIO()
    wb.save(buf)
    nom = "formation-%s-creneaux-%s.xlsx" % (store.CAMPAGNE, _maintenant().astimezone(_PARIS).strftime("%Y%m%d-%H%M"))
    return Response(buf.getvalue(), headers={
        "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "Content-Disposition": 'attachment; filename="%s"' % nom,
        "Cache-Control": "no-store"})


# --- Reglages ---------------------------------------------------------------------

_CHAMPS_REGLAGES = ("ouverture", "fermeture", "coef_amenagement", "ponderations", "reply_to",
                    "contact_rgpd", "expediteur_nom", "debit_envoi_s", "creneaux")
_ID_CRENEAU = re.compile(r"[a-z0-9]{1,12}")


def _valider_creneaux(v):
    """Liste [{id?, libelle, places}] -> liste normalisee (id genere s'il manque), ou None."""
    import secrets
    if not isinstance(v, list) or len(v) > 200:
        return None
    out, vus = [], set()
    for x in v:
        if not isinstance(x, dict):
            return None
        cid, lib, places = x.get("id"), x.get("libelle"), x.get("places")
        if cid in (None, ""):
            cid = "c" + secrets.token_hex(3)
            while cid in vus:
                cid = "c" + secrets.token_hex(3)
        if not isinstance(cid, str) or not _ID_CRENEAU.fullmatch(cid) or cid in vus:
            return None
        if not isinstance(lib, str) or not lib.strip() or len(lib) > 120 or re.search(r"[\r\n{}]", lib):
            return None
        if isinstance(places, bool) or not isinstance(places, int) or not 1 <= places <= 10000:
            return None
        vus.add(cid)
        voeu = x.get("voeu")
        # null : rien choisi (voeu deduit du libelle) ; "aucun" : aucun voeu, choisi
        out.append({"id": cid, "libelle": lib.strip(), "places": places,
                    "voeu": voeu if voeu in store.VOEUX else None})
    return out


def _date_reglage(v):
    """Texte ISO -> datetime aware UTC ; sans fuseau : heure de Paris."""
    if not isinstance(v, str) or not v.strip():
        raise ValueError
    d = datetime.fromisoformat(v.strip())
    if d.tzinfo is None:
        d = d.replace(tzinfo=_PARIS)
    return d.astimezone(timezone.utc)


def _nombre(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def _valider_reglages(data, actuels):
    """Champs valides a ecrire, ou (None, code d'erreur)."""
    inconnus = [k for k in data if k not in _CHAMPS_REGLAGES]
    if inconnus:
        return None, "champ_inconnu"
    out = {}
    for k in ("ouverture", "fermeture"):
        if k in data:
            try:
                out[k] = _date_reglage(data[k])
            except (ValueError, TypeError):
                return None, k + "_invalide"
    ouv = out.get("ouverture", actuels["ouverture"])
    fer = out.get("fermeture", actuels["fermeture"])
    if ("ouverture" in out or "fermeture" in out) and not fer > ouv:
        return None, "fermeture_avant_ouverture"
    if "coef_amenagement" in data:
        v = data["coef_amenagement"]
        if not _nombre(v) or not 1 <= v <= 3:
            return None, "coef_invalide"
        out["coef_amenagement"] = float(v)
    if "ponderations" in data:
        p = data["ponderations"]
        if (not isinstance(p, dict) or set(p) != set(store.EPREUVES)
                or not all(_nombre(x) and x >= 0 for x in p.values()) or not sum(p.values()) > 0):
            return None, "ponderations_invalides"
        out["ponderations"] = {e: p[e] for e in store.EPREUVES}
    for k in ("reply_to", "contact_rgpd"):
        if k in data:
            v = data[k]
            if not isinstance(v, str) or (v.strip() and not _ADRESSE.fullmatch(v.strip())):
                return None, k + "_invalide"
            out[k] = v.strip()
    if "expediteur_nom" in data:
        v = data["expediteur_nom"]
        if not isinstance(v, str) or len(v) > 100 or re.search(r"[\r\n]", v):
            return None, "expediteur_invalide"
        out["expediteur_nom"] = v.strip()
    if "debit_envoi_s" in data:
        v = data["debit_envoi_s"]
        if not _nombre(v) or not 0.5 <= v <= 60:
            return None, "debit_invalide"
        out["debit_envoi_s"] = float(v)
    if "creneaux" in data:
        if isinstance(data["creneaux"], list) and any(
                isinstance(x, dict) and x.get("voeu") not in (None, "") + store.VOEUX
                for x in data["creneaux"]):
            return None, "voeu_inconnu"
        cr = _valider_creneaux(data["creneaux"])
        if cr is None:
            return None, "creneaux_invalides"
        out["creneaux"] = cr
    return out, None


def _reglages_json(reg):
    d = {k: reg.get(k) for k in _CHAMPS_REGLAGES + ("conservation_jusqu_au", "campagne_arretee")}
    d["ouverture_paris"] = _paris_local(reg["ouverture"])
    d["fermeture_paris"] = _paris_local(reg["fermeture"])
    return _serial(d)


@formation_admin_bp.get("/api/formation/admin/reglages")
@_role_required("admin")
def api_reglages():
    db = store.get_db()
    reg = store.reglages(db)
    gabarits = dict(reg["gabarits_decision"], invitation=reg["gabarit"])
    return jsonify({"ok": True, "reglages": _reglages_json(reg), "gabarit": reg["gabarit"],
                    "gabarits": gabarits, "creneaux": _creneaux_etat(db, reg), "purge": _purge()})


@formation_admin_bp.put("/api/formation/admin/reglages")
@_role_required("admin")
def api_reglages_put():
    db = store.get_db()
    champs, err = _valider_reglages(_json(), store.reglages(db))
    if err:
        return jsonify({"ok": False, "error": err}), 400
    if "creneaux" in champs:
        gardes = {c["id"] for c in champs["creneaux"]}
        if any(cid not in gardes for cid in _attribues(db)):
            return jsonify({"ok": False, "error": "creneau_utilise"}), 400
    reg = store.maj_reglages(db, champs, _auteur())
    return jsonify({"ok": True, "reglages": _reglages_json(reg), "creneaux": _creneaux_etat(db, reg)})


# --- Import -------------------------------------------------------------------------

@formation_admin_bp.post("/api/formation/admin/import")
@_role_required("admin")
def api_import():
    from openpyxl.utils.exceptions import InvalidFileException
    from formation import importer
    f = request.files.get("fichier")
    if f is None:
        return jsonify({"ok": False, "error": "fichier_manquant"}), 400
    try:
        rapport = importer.importer(store.get_db(), f.read(), _auteur())
    except (InvalidFileException, zipfile.BadZipFile, ValueError) as exc:
        return jsonify({"ok": False, "error": "fichier_illisible", "detail": str(exc)[:200]}), 400
    except Exception:
        logger.exception("formation import : erreur inattendue")
        return jsonify({"ok": False, "error": "erreur_interne"}), 500
    return jsonify({"ok": True, "rapport": _serial(rapport)})


# --- Campagne d'e-mails -----------------------------------------------------


@formation_admin_bp.post("/api/formation/admin/campagne/essai")
@_role_required("admin")
def api_campagne_essai():
    from formation import mailer, store
    from pcorg_summary_mail import SmtpError
    try:
        d = _json()
        mailer.envoyer_essai(store.get_db(), d.get("adresse"), _auteur(), typ=d.get("type") or "invitation")
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except SmtpError as exc:
        return jsonify({"ok": False, "error": "smtp", "detail": str(exc)[:200]}), 502
    return jsonify({"ok": True})


@formation_admin_bp.post("/api/formation/admin/campagne/compter")
@_role_required("admin")
def api_campagne_compter():
    from formation import mailer, store
    db = store.get_db()
    cible = _json().get("cible")
    try:
        n = mailer.compter(db, cible)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    out = {"ok": True, "n": n}
    if cible == "convocation":
        out["sans_creneau"] = mailer.convoques_sans_creneau(db)
    return jsonify(out)


@formation_admin_bp.get("/api/formation/admin/campagne/effectifs")
@_role_required("admin")
def api_campagne_effectifs():
    from formation import mailer
    return jsonify({"ok": True, "effectifs": mailer.effectifs(store.get_db())})


@formation_admin_bp.post("/api/formation/admin/campagne/lancer")
@_role_required("admin")
def api_campagne_lancer():
    from datetime import datetime, timezone
    from formation import mailer, store
    data = _json()
    db = store.get_db()
    cn = data.get("confirmation_n")
    if not isinstance(cn, int) or isinstance(cn, bool):
        return jsonify({"ok": False, "error": "confirmation_requise"}), 400
    try:
        res = mailer.lancer(db, data.get("cible"), data.get("confirmation_n"), _auteur(),
                            datetime.now(timezone.utc))
    except ValueError as exc:
        if exc.args and exc.args[0] == "confirmation_differente":
            return jsonify({"ok": False, "error": "confirmation_differente", "n": exc.args[1]}), 409
        return jsonify({"ok": False, "error": str(exc)}), 400
    return jsonify({"ok": True, "planifies": res["planifies"], "invalides": res["invalides"],
                    "actif": mailer.fil.etat()["actif"], "etat": mailer.fil.etat()})


@formation_admin_bp.post("/api/formation/admin/campagne/arreter")
@_role_required("admin")
def api_campagne_arreter():
    from formation import mailer, store
    mailer.arreter(store.get_db(), _auteur())
    return jsonify({"ok": True, "etat": mailer.fil.etat()})


@formation_admin_bp.post("/api/formation/admin/campagne/reprendre")
@_role_required("admin")
def api_campagne_reprendre():
    from formation import mailer, store
    mailer.reprendre(store.get_db(), _auteur())
    etat = mailer.fil.etat()
    return jsonify({"ok": True, "actif": etat["actif"], "etat": etat})


@formation_admin_bp.post("/api/formation/admin/campagne/renvoyer-echecs")
@_role_required("admin")
def api_campagne_renvoyer_echecs():
    from formation import mailer, store
    db = store.get_db()
    n = mailer.renvoyer_echecs(db, _auteur())
    if n:
        mailer.fil.demarrer(db)
    return jsonify({"ok": True, "n": n, "etat": mailer.fil.etat()})


@formation_admin_bp.get("/api/formation/admin/campagne/etat")
@_role_required("admin")
def api_campagne_etat():
    from formation import mailer
    return jsonify({"ok": True, "etat": mailer.fil.etat()})


@formation_admin_bp.put("/api/formation/admin/gabarit")
@_role_required("admin")
def api_gabarit():
    from formation import store
    from formation import mailer
    data = _json()
    objet, corps, typ = data.get("objet"), data.get("corps"), data.get("type") or "invitation"
    if typ not in mailer.TYPES_GABARIT:
        return jsonify({"ok": False, "error": "type_inconnu"}), 400
    if not isinstance(objet, str) or not isinstance(corps, str) or not objet.strip() or not corps.strip():
        return jsonify({"ok": False, "error": "gabarit_invalide"}), 400
    db = store.get_db()
    if typ == "invitation":
        reg = store.maj_reglages(db, {"gabarit": {"objet": objet, "corps": corps}}, _auteur())
        return jsonify({"ok": True, "type": typ, "gabarit": reg["gabarit"]})
    gd = dict(store.reglages(db)["gabarits_decision"])
    gd[typ] = {"objet": objet, "corps": corps}
    reg = store.maj_reglages(db, {"gabarits_decision": gd}, _auteur())
    return jsonify({"ok": True, "type": typ, "gabarit": reg["gabarits_decision"][typ]})


@formation_admin_bp.post("/api/formation/admin/gabarit/apercu")
@_role_required("admin")
def api_gabarit_apercu():
    """Rendu du gabarit saisi (non enregistre) pour un candidat d'exemple."""
    from formation import mailer
    data = _json()
    objet, corps = data.get("objet"), data.get("corps")
    if not isinstance(objet, str) or not isinstance(corps, str):
        return jsonify({"ok": False, "error": "gabarit_invalide"}), 400
    if (data.get("type") or "invitation") not in mailer.TYPES_GABARIT:
        return jsonify({"ok": False, "error": "type_inconnu"}), 400
    reg = store.reglages(store.get_db())
    o, texte, html = mailer.rendre({"objet": objet, "corps": corps}, mailer.CANDIDAT_EXEMPLE, reg,
                                   creneau=mailer.creneau_exemple(reg))
    return jsonify({"ok": True, "objet": o, "texte": texte, "html": html})
