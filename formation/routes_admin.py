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

from formation import acces, laissez_passer, store, tentative

formation_admin_bp = Blueprint("formation_admin", __name__)
logger = logging.getLogger(__name__)

_PARIS = ZoneInfo("Europe/Paris")
STATUTS = ("non_commence", "en_cours", "terminee", "interrompue")
PURGE_RAPPEL = date(2027, 1, 23)
EXPORT_COLONNES = (["forms_id", "nom", "prenom", "email", "statut", "debut", "duree_s"]
                   + store.EPREUVES + ["global", "score_dossier", "score_final", "amenagement", "reprises", "drapeaux", "valide_d_office",
                                      "decision", "creneau", "voeu1", "voeu2", "laissez_passer"])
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
                 "creneau_force": c.get("creneau_force") is True,
                 "voeu1": _voeu(c.get("voeu1")), "voeu2": _voeu(c.get("voeu2")),
                 "dossier": c.get("score_dossier"), "final": None,
                 "creneau_libelle": store.libelle_creneau(reg, c.get("creneau")) if c.get("creneau") else None,
                 "laissez_passer": laissez_passer.code(c)}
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
    lp = (request.args.get("laissez_passer") or "").strip()
    if lp and lp not in laissez_passer.FILTRES:
        return jsonify({"ok": False, "error": "laissez_passer_inconnu"}), 400
    q = (request.args.get("q") or "").strip().lower()
    lignes = _lignes(store.get_db(), fictifs=request.args.get("fictifs") == "1")
    if lp:
        lignes = [l for l in lignes if (l["laissez_passer"] or "aucun") == lp]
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
                                  "decision", "decision_le", "creneau", "asker", "asker_retire",
                                  "desistement")}
    cand["id"] = candidat_id
    cand["laissez_passer"] = laissez_passer.code(c)
    cand["creneau_force"] = c.get("creneau_force") is True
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

def _attribues(db, fictifs=False, decision="convoque"):
    """{creneau_id: nombre de candidats de la decision sur ce creneau} : convoques (places)
    ou complementaires (reserve). Comptes test (fictifs) exclus par defaut (03/12) : ils
    ne prennent jamais de place."""
    out = {}
    filtre = {"campagne": store.CAMPAGNE, "decision": decision, "creneau": {"$ne": None}}
    if not fictifs:
        filtre["fictif"] = {"$ne": True}
    for c in db["candidats"].find(filtre, {"creneau": 1}):
        out[c["creneau"]] = out.get(c["creneau"], 0) + 1
    return out


def _creneaux_etat(db, reg):
    """Creneaux des reglages avec leurs convoques attribues (sur les places) et leurs
    complementaires de reserve (sur la reserve)."""
    n = _attribues(db)
    r = _attribues(db, decision="complementaire")
    return [dict({"id": c.get("id"), "libelle": c.get("libelle"), "places": c.get("places"),
             "voeu": c.get("voeu") if c.get("voeu") in store.VOEUX else None,
             "voeu_deduit": store.voeu_du_libelle(c.get("libelle")), "voeu_effectif": store.voeu_creneau(c),
             "attribues": n.get(c.get("id"), 0), "reserve": store.reserve_creneau(c),
             "reserve_attribuee": r.get(c.get("id"), 0),
             "du": c.get("du"), "de": c.get("de"), "a": c.get("a"),
             "asker": c.get("asker") if isinstance(c.get("asker"), dict) else None},
             **dict(zip(("du_deduit", "de_deduit"), store.horaire_du_libelle(c.get("libelle")))))
            for c in reg.get("creneaux") or []]


@formation_admin_bp.post("/api/formation/admin/candidat/<candidat_id>/decision")
@_role_required("admin")
def api_decision(candidat_id):
    """Decision du DOA : liste initiale (convoque, sur un creneau), complementaire (sur un
    creneau de reserve), non retenu, ou null. Le creneau n'a de sens que pour convoque et
    complementaire ; sans cle `creneau` dans la requete, le creneau actuel est garde (un
    complementaire qui passe en liste initiale garde son creneau). Un creneau change a la
    main remet `creneau_force` a false ; le meme creneau garde sa marque « hors voeux »."""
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
    creneau = None
    if decision in ("convoque", "complementaire"):
        creneau = data.get("creneau") if "creneau" in data else c.get("creneau")
    if creneau is not None and store.libelle_creneau(reg, creneau) is None:
        return jsonify({"ok": False, "error": "creneau_inconnu"}), 400
    force = bool(creneau) and creneau == c.get("creneau") and c.get("creneau_force") is True
    db["candidats"].update_one({"_id": oid}, {"$set": {
        "decision": decision, "creneau": creneau, "creneau_force": force,
        "decision_le": _maintenant() if decision else None}})
    store.journal(db, "decision", _auteur(), candidat_id=candidat_id,
                  avant={"decision": c.get("decision"), "creneau": c.get("creneau")},
                  apres={"decision": decision, "creneau": creneau})
    depassement = False
    if creneau:
        cr = next((x for x in reg["creneaux"] if x.get("id") == creneau), {})
        limite = cr.get("places") if decision == "convoque" else store.reserve_creneau(cr)
        depassement = isinstance(limite, int) and _attribues(db, decision=decision).get(creneau, 0) > limite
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
                    {"$set": {"decision": d, "creneau": None, "creneau_force": False, "decision_le": now}})
                out[d] = r.modified_count
        store.journal(db, "decisions_seuils", _auteur(),
                      seuils={"initiale": ini, "complementaire": comp}, **out)
    return jsonify(dict(out, ok=True, appliquer=appliquer, sans_test=sans_test))


@formation_admin_bp.post("/api/formation/admin/decisions/repecher")
@_role_required("admin")
def api_decisions_repecher():
    """Non retenus repasses en liste complementaire (sans creneau : la repartition les
    place ensuite sur la reserve). Choix : les `n` meilleurs scores finaux parmi les
    non retenus, ou une liste d'e-mails collee. Vrais candidats, non dispenses,
    decision `non_retenu` au moment de l'ecriture. appliquer false : apercu. Chaque
    candidat porte `refus_envoye` (refus deja parti : il recevra quand meme l'e-mail
    de liste complementaire, a prevenir)."""
    from formation.normalise import normaliser_email
    data = _json()
    appliquer = data.get("appliquer")
    if not isinstance(appliquer, bool):
        return jsonify({"ok": False, "error": "appliquer_invalide"}), 400
    db = store.get_db()
    non_retenus = [l for l in _lignes(db) if l["decision"] == "non_retenu" and not l["dispense"]]
    autres = []
    inconnus = []
    if data.get("emails") is not None:
        brut = data.get("emails")
        if isinstance(brut, list):
            brut = " ".join(str(x) for x in brut)
        if not isinstance(brut, str) or not brut.strip():
            return jsonify({"ok": False, "error": "emails_vides"}), 400
        trouves = re.findall(r"[^\s,;<>()\"']+@[^\s,;<>()\"']+", brut[:100000])
        emails = sorted({e for e in (normaliser_email(x.strip(".")) for x in trouves) if e})
        if not emails:
            return jsonify({"ok": False, "error": "emails_vides"}), 400
        par_email = {l["email"]: l for l in non_retenus}
        choisis = [par_email[e] for e in emails if e in par_email]
        for e in emails:
            if e in par_email:
                continue
            c = db["candidats"].find_one({"campagne": store.CAMPAGNE, "email": e, "fictif": {"$ne": True}},
                                         {"decision": 1, "dispense": 1})
            if c is None:
                inconnus.append(e)
            else:
                autres.append({"email": e, "decision": "dispense" if c.get("dispense") is True else c.get("decision")})
    else:
        n = data.get("n")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 1000:
            return jsonify({"ok": False, "error": "nombre_invalide"}), 400
        choisis = sorted([l for l in non_retenus if l["final"] is not None],
                         key=lambda l: (-l["final"], _cle_nom(l)))[:n]
    refus = {e["candidat_id"] for e in db["envois"].find(
        {"campagne": store.CAMPAGNE, "type": "refus", "statut": "envoye",
         "candidat_id": {"$in": [l["id"] for l in choisis]}}, {"candidat_id": 1})}
    candidats = [{"id": l["id"], "nom": l["nom"], "prenom": l["prenom"], "email": l["email"],
                  "final": l["final"], "refus_envoye": l["id"] in refus} for l in choisis]
    out = {"ok": True, "appliquer": appliquer, "candidats": candidats, "autres": autres,
           "inconnus": inconnus, "restants": len(non_retenus) - len(choisis), "modifies": 0}
    if appliquer and candidats:
        r = db["candidats"].update_many(
            {"_id": {"$in": [ObjectId(c["id"]) for c in candidats]}, "campagne": store.CAMPAGNE,
             "decision": "non_retenu", "dispense": {"$ne": True}, "fictif": {"$ne": True}},
            {"$set": {"decision": "complementaire", "creneau": None, "creneau_force": False,
                      "decision_le": _maintenant()}})
        out["modifies"] = r.modified_count
        store.journal(db, "repechage_complementaire", _auteur(), modifies=r.modified_count,
                      candidats=[c["id"] for c in candidats],
                      refus_deja_envoyes=sum(1 for c in candidats if c["refus_envoye"]))
    return jsonify(_serial(out))


def _cle_nom(l):
    """Tri par nom puis prenom, sans tenir compte de la casse ni des accents."""
    def simple(t):
        return "".join(ch for ch in unicodedata.normalize("NFKD", t or "") if not unicodedata.combining(ch)).casefold()
    return (simple(l["nom"]), simple(l["prenom"]))


# Non place : plus aucune place nulle part (complet), ou 1er voeu janvier et plus de place
# en janvier (janvier_complet : jamais force en decembre).
MOTIFS_NON_PLACE = ("complet", "janvier_complet")


def _par_score(lignes):
    """Score final decroissant, sans score a la fin (tris stables)."""
    lignes.sort(key=lambda l: -l["final"] if l["final"] is not None else 0)
    lignes.sort(key=lambda l: l["final"] is None)
    return lignes


def _repartir(lignes, creneaux, voeu_de, restant):
    """Repartition pure d'une liste ordonnee de candidats sur les creneaux (ordre des
    reglages), `restant` = places libres par creneau (modifie sur place).

    Premier passage, dans l'ordre : premier creneau du voeu 1 qui a de la place, sinon du
    voeu 2. Second passage, dans le meme ordre, pour ceux qui restent : place forcee sur le
    premier creneau qui a encore de la place, quels que soient ses voeux (aucun voeu, 2e
    voeu « aucun » compris) ; un candidat dont le 1er voeu est janvier n'est force que sur
    un creneau de janvier. Les voeux passent ainsi avant toute place forcee. Retourne
    (attributions {candidat_id: (creneau_id, rang)} avec rang voeu1 | voeu2 | force,
    non places [(ligne, motif)])."""
    def chercher(filtre):
        return next((c["id"] for c in creneaux if restant[c["id"]] > 0 and filtre(c["id"])), None)

    attributions, reste = {}, []
    for l in lignes:
        for rang in ("voeu1", "voeu2"):
            v = l[rang]
            cid = chercher(lambda i: voeu_de[i] == v) if v in store.VOEUX_CRENEAU else None
            if cid:
                restant[cid] -= 1
                attributions[l["id"]] = (cid, rang)
                break
        else:
            reste.append(l)
    non_places = []
    for l in reste:
        janvier = l["voeu1"] == "janvier"
        cid = chercher(lambda i: voeu_de[i] == "janvier") if janvier else chercher(lambda i: True)
        if cid:
            restant[cid] -= 1
            attributions[l["id"]] = (cid, "force")
        else:
            non_places.append((l, "janvier_complet" if janvier else "complet"))
    return attributions, non_places


def _rapport_repartition(db, lignes, decision, creneaux, voeu_de, capacite, appliquer):
    """Repartit une liste ordonnee (convoques sur les places, ou complementaires sur la
    reserve), ecrit si `appliquer`, et rend le rapport de cette partie."""
    occupes = _attribues(db, fictifs=False, decision=decision)
    restant = {c["id"]: capacite(c) - occupes.get(c["id"], 0) for c in creneaux}
    attributions, non_places = _repartir(lignes, creneaux, voeu_de, restant)
    if appliquer:
        ecrits = {}
        for oid, (cid, rang) in attributions.items():
            # toujours sans creneau au moment de l'ecriture (un choix fait entre-temps reste)
            r = db["candidats"].update_one(
                {"_id": ObjectId(oid), "campagne": store.CAMPAGNE, "decision": decision,
                 "creneau": None, "dispense": {"$ne": True}},
                {"$set": {"creneau": cid, "creneau_force": rang == "force"}})
            if r.modified_count:
                ecrits[oid] = (cid, rang)
        attributions = ecrits
    libelle = {c["id"]: c.get("libelle") for c in creneaux}
    par = {c["id"]: {"voeu1": 0, "voeu2": 0, "force": 0} for c in creneaux}
    for cid, rang in attributions.values():
        par[cid][rang] += 1
    rapport = [{"id": c["id"], "libelle": c.get("libelle"), "voeu": voeu_de[c["id"]],
                "places": c.get("places"), "reserve": store.reserve_creneau(c), "avant": occupes.get(c["id"], 0),
                "ajoutes": sum(par[c["id"]].values()), "voeu1": par[c["id"]]["voeu1"],
                "voeu2": par[c["id"]]["voeu2"], "forces": par[c["id"]]["force"]} for c in creneaux]

    def personne(l):
        return {"id": l["id"], "nom": l["nom"], "prenom": l["prenom"], "global": l["global"],
                "final": l["final"], "voeu1": l["voeu1"], "voeu2": l["voeu2"]}
    forces = [dict(personne(l), creneau=attributions[l["id"]][0], creneau_libelle=libelle[attributions[l["id"]][0]])
              for l in lignes if attributions.get(l["id"], (None, None))[1] == "force"]
    motifs = {l["id"]: m for l, m in non_places}
    return {"candidats": len(lignes), "places": len(attributions), "creneaux": rapport,
            "forces": forces, "non_places": [dict(personne(l), motif=motifs[l["id"]])
                                             for l in lignes if l["id"] in motifs],
            "attributions": [{"candidat_id": oid, "creneau": cid, "force": rang == "force"}
                             for oid, (cid, rang) in attributions.items()]}


@formation_admin_bp.post("/api/formation/admin/creneaux/repartir")
@_role_required("admin")
def api_repartir_creneaux():
    """Repartition des candidats SANS creneau (vrais candidats non dispenses ; un creneau
    deja pose n'est jamais change), d'abord les convoques sur les places, puis (option
    `complementaires`, vrai par defaut) la liste complementaire sur la reserve de chaque
    creneau. Convoques : score final decroissant ou nom puis prenom (sans score a la fin) ;
    complementaires : toujours score final decroissant. Voeu 1, voeu 2, puis place forcee
    (`_repartir`, `creneau_force: true`). Jamais au-dela des places ni de la reserve.
    appliquer false : apercu sans ecriture."""
    data = _json()
    ordre, appliquer = data.get("ordre"), data.get("appliquer")
    avec_comp = data.get("complementaires", True)
    if ordre not in ("score", "alpha"):
        return jsonify({"ok": False, "error": "ordre_invalide"}), 400
    if not isinstance(appliquer, bool):
        return jsonify({"ok": False, "error": "appliquer_invalide"}), 400
    if not isinstance(avec_comp, bool):
        return jsonify({"ok": False, "error": "complementaires_invalide"}), 400
    db = store.get_db()
    creneaux = [c for c in store.reglages(db)["creneaux"] if c.get("id")]
    if not creneaux:
        return jsonify({"ok": False, "error": "aucun_creneau"}), 400
    # voeu choisi dans les reglages, ou a defaut deduit du libelle (store.voeu_creneau)
    voeu_de = {c["id"]: store.voeu_creneau(c) for c in creneaux}
    lignes = sorted(_lignes(db), key=_cle_nom)
    convoques = [l for l in lignes if not l["dispense"] and l["decision"] == "convoque" and not l["creneau"]]
    if ordre == "score":
        _par_score(convoques)
    else:
        convoques.sort(key=lambda l: l["final"] is None)  # tri stable : sans score a la fin
    principal = _rapport_repartition(db, convoques, "convoque", creneaux, voeu_de,
                                     lambda c: c.get("places", 0), appliquer)
    comp = None
    if avec_comp:
        complementaires = _par_score([l for l in lignes if not l["dispense"]
                                      and l["decision"] == "complementaire" and not l["creneau"]])
        comp = _rapport_repartition(db, complementaires, "complementaire", creneaux, voeu_de,
                                    store.reserve_creneau, appliquer)
    if appliquer:
        store.journal(db, "repartition_creneaux", _auteur(), ordre=ordre, places=principal["places"],
                      forces=len(principal["forces"]), non_places=len(principal["non_places"]),
                      attributions=principal["attributions"],
                      complementaires=None if comp is None else {
                          "places": comp["places"], "forces": len(comp["forces"]),
                          "non_places": len(comp["non_places"]), "attributions": comp["attributions"]})
    for partie in (principal, comp):
        if partie is not None:
            del partie["attributions"]
    out = dict(principal, ok=True, appliquer=appliquer, ordre=ordre, complementaires=comp)
    return jsonify(_serial(out))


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


# --- Candidat ajoute a la main (hors export Forms) -------------------------------------

@formation_admin_bp.post("/api/formation/admin/candidats/ajouter")
@_role_required("admin")
def api_candidat_ajouter():
    """Vrai candidat saisi a la main (prenom, nom, e-mail, mobile), traite comme un
    importe : invite par la campagne, decisions, creneaux, exports. `ajout_manuel` :
    absent des « absents du fichier » d'un reimport. Mobile saisi = `mobile_corrige`
    (un reimport ne l'ecrase pas). Adresse deja connue : 409, rien ne change."""
    from formation.normalise import normaliser_email, normaliser_tel
    d = _json()
    prenom, nom = _texte_court(d.get("prenom")), _texte_court(d.get("nom"))
    if not prenom or not nom:
        return jsonify({"ok": False, "error": "nom_requis"}), 400
    email = normaliser_email(str(d.get("email") or "")[:200])
    if not email or not _ADRESSE.fullmatch(email):
        return jsonify({"ok": False, "error": "adresse_invalide"}), 400
    tel = normaliser_tel(str(d.get("tel") or "")[:40])
    if not tel:
        return jsonify({"ok": False, "error": "mobile_invalide"}), 400
    db = store.get_db()
    now = _maintenant()
    res = db["candidats"].update_one(
        {"campagne": store.CAMPAGNE, "email": email},
        {"$setOnInsert": {"nom": nom, "prenom": prenom, "tel": tel, "tel4": tel[-4:], "tel_saisi": tel,
                          "mobile_douteux": False, "mobile_corrige": True, "forms_id": None,
                          "forms_repondu_le": None, "voeu1": None, "voeu2": None, "score_dossier": None,
                          "amenagement": False, "fictif": False, "ajout_manuel": True,
                          "importe_le": now, "maj_le": now}},
        upsert=True)
    if res.upserted_id is None:
        return jsonify({"ok": False, "error": "email_existe"}), 409
    cid = str(res.upserted_id)
    store.journal(db, "candidat_ajoute", _auteur(), candidat_id=cid, tel4=tel[-4:])
    return jsonify({"ok": True, "id": cid, "email": email, "tel4": tel[-4:]})


# --- Comptes test (candidats fictifs en essais illimites, saisis a la main) -------------

def _texte_court(v, n=60):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s[:n]


@formation_admin_bp.get("/api/formation/admin/comptes-test")
@_role_required("admin")
def api_comptes_test():
    db = store.get_db()
    out = []
    for c in db["candidats"].find({"campagne": store.CAMPAGNE, "fictif": True}).sort([("nom", 1), ("prenom", 1)]):
        cid = str(c["_id"])
        t = db["tentatives"].find_one({"campagne": store.CAMPAGNE, "candidat_id": cid}, {"statut": 1},
                                      sort=[("debut", -1)])
        out.append({"id": cid, "prenom": c.get("prenom") or "", "nom": c.get("nom") or "",
                    "email": c.get("email"), "tel": c.get("tel"), "tel4": c.get("tel4"),
                    "amenagement": c.get("amenagement") is True,
                    "essais_illimites": c.get("essais_illimites") is True,
                    "statut": t["statut"] if t else "non_commence",
                    "decision": c.get("decision"), "creneau": c.get("creneau"),
                    "laissez_passer": laissez_passer.code(c), "lien": mailer_lien(c),
                    "emails_test": c.get("emails_test") or {}})
    from formation import asker_pont
    reg = store.reglages(db)
    creneaux = [{"id": c["id"], "libelle": c.get("libelle")} for c in reg.get("creneaux") or [] if c.get("id")]
    return jsonify(_serial({"ok": True, "comptes": out, "creneaux": creneaux, "asker": asker_pont.configure()}))


def mailer_lien(c):
    from formation import mailer
    return mailer.lien_du_candidat(c)


def _compte_test(db, candidat_id):
    oid = _oid(candidat_id)
    return db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE, "fictif": True}) if oid else None


@formation_admin_bp.post("/api/formation/admin/compte-test/<candidat_id>/parcours")
@_role_required("admin")
def api_compte_test_parcours(candidat_id):
    """Decision et creneau d'un compte test (pour recevoir le parcours reel : laissez-passer
    Asker dans la visite TEST du creneau, e-mails). Ne prend aucune place."""
    data = _json()
    decision = data.get("decision")
    if decision is not None and decision not in store.DECISIONS:
        return jsonify({"ok": False, "error": "decision_invalide"}), 400
    creneau = data.get("creneau") or None
    db = store.get_db()
    c = _compte_test(db, candidat_id)
    if c is None:
        return jsonify({"ok": False, "error": "compte_test_introuvable"}), 404
    if decision not in ("convoque", "complementaire"):
        creneau = None
    reg = store.reglages(db)
    if creneau is not None and store.libelle_creneau(reg, creneau) is None:
        return jsonify({"ok": False, "error": "creneau_inconnu"}), 400
    db["candidats"].update_one({"_id": c["_id"]}, {"$set": {
        "decision": decision, "creneau": creneau, "creneau_force": False,
        "decision_le": _maintenant() if decision else None}})
    store.journal(db, "compte_test_parcours", _auteur(), candidat_id=candidat_id, decision=decision, creneau=creneau)
    return jsonify({"ok": True, "decision": decision, "creneau": creneau})


@formation_admin_bp.post("/api/formation/admin/compte-test/<candidat_id>/email")
@_role_required("admin")
def api_compte_test_email(candidat_id):
    """Envoie tout de suite a un compte test l'e-mail reel d'un type (gabarit enregistre,
    vrai lien de laissez-passer), hors campagne : ni file, ni suivi des envois."""
    from formation import mailer
    typ = _json().get("type")
    db = store.get_db()
    c = _compte_test(db, candidat_id)
    if c is None:
        return jsonify({"ok": False, "error": "compte_test_introuvable"}), 404
    try:
        mailer.envoyer_compte_test(db, c, typ, _auteur())
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:  # relais SMTP
        logger.warning("formation e-mail compte test : %s", exc)
        return jsonify({"ok": False, "error": "smtp"}), 502
    return jsonify({"ok": True, "type": typ})


@formation_admin_bp.post("/api/formation/admin/comptes-test")
@_role_required("admin")
def api_compte_test_ajouter():
    """Compte test saisi a la main (e-mail + mobile) : candidat `fictif` en essais
    illimites (rejoue a chaque connexion, bouton « Passer cette epreuve »), exclu des
    envois, statistiques, exports, repartition et laissez-passer. Jamais sur l'adresse
    d'un vrai candidat. Meme adresse qu'un compte test existant : mis a jour."""
    from formation.normalise import normaliser_email, normaliser_tel
    d = _json()
    email = normaliser_email(str(d.get("email") or "")[:200])
    if not email or not _ADRESSE.fullmatch(email):
        return jsonify({"ok": False, "error": "adresse_invalide"}), 400
    tel = normaliser_tel(str(d.get("tel") or "")[:40])
    if not tel:
        return jsonify({"ok": False, "error": "mobile_invalide"}), 400
    amenagement = d.get("amenagement", False)
    if not isinstance(amenagement, bool):
        return jsonify({"ok": False, "error": "amenagement_invalide"}), 400
    prenom = _texte_court(d.get("prenom")) or "Compte"
    nom = _texte_court(d.get("nom")) or "Test"
    db = store.get_db()
    existant = db["candidats"].find_one({"campagne": store.CAMPAGNE, "email": email})
    if existant is not None and existant.get("fictif") is not True:
        return jsonify({"ok": False, "error": "email_candidat"}), 409
    now = _maintenant()
    champs = {"nom": nom, "prenom": prenom, "tel": tel, "tel4": tel[-4:], "mobile_douteux": False,
              "amenagement": amenagement, "fictif": True, "essais_illimites": True, "maj_le": now}
    res = db["candidats"].update_one(
        {"campagne": store.CAMPAGNE, "email": email},
        {"$set": champs, "$setOnInsert": {"importe_le": now, "forms_id": None, "forms_repondu_le": now}},
        upsert=True)
    cree = res.upserted_id is not None
    cid = str(res.upserted_id) if cree else str(existant["_id"])
    store.journal(db, "compte_test", _auteur(), candidat_id=cid, cree=cree, tel4=tel[-4:])
    return jsonify({"ok": True, "id": cid, "cree": cree, "email": email, "tel4": tel[-4:]})


@formation_admin_bp.post("/api/formation/admin/compte-test/<candidat_id>/supprimer")
@_role_required("admin")
def api_compte_test_supprimer(candidat_id):
    """Efface un compte test, ses tentatives, envois et essais de connexion. Refuse
    (404) sur un vrai candidat : seul un `fictif` est efface."""
    db = store.get_db()
    oid = _oid(candidat_id)
    c = db["candidats"].find_one({"_id": oid, "campagne": store.CAMPAGNE, "fictif": True}) if oid else None
    if c is None:
        return jsonify({"ok": False, "error": "compte_test_introuvable"}), 404
    par_id = {"campagne": store.CAMPAGNE, "candidat_id": candidat_id}
    n_t = db["tentatives"].delete_many(par_id).deleted_count
    db["envois"].delete_many(par_id)
    acces.debloquer(db, c.get("email"))
    db["candidats"].delete_one({"_id": oid, "fictif": True})
    store.journal(db, "compte_test_supprime", _auteur(), candidat_id=candidat_id, tentatives=n_t)
    return jsonify({"ok": True, "tentatives": n_t})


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
               store.LIBELLES_VOEU.get(l.get("voeu1")), store.LIBELLES_VOEU.get(l.get("voeu2")),
               laissez_passer.LIBELLES.get(l.get("laissez_passer"))])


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


def _ajouter_lignes(ws, lignes):
    for ligne in lignes:
        ws.append(ligne)
        for cell in ws[ws.max_row]:
            if cell.data_type == "f":  # texte commencant par = : jamais une formule
                cell.data_type = "s"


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
    _ajouter_lignes(ws, lignes)
    for i, l in enumerate(largeurs):
        ws.column_dimensions[chr(65 + i)].width = l
    ws.freeze_panes = "A5"
    return ws


@formation_admin_bp.get("/api/formation/admin/export/creneaux.xlsx")
@_role_required("admin")
def api_export_creneaux():
    """Classeur pour la selection : une feuille par creneau (convoques tries par nom, colonne
    d'emargement, puis les complementaires de reserve du creneau par rang de score final,
    a appeler en cas de desistement), puis convoques sans creneau, liste complementaire
    (score decroissant, creneau de reserve) et valides d'office. Fictifs exclus."""
    import openpyxl
    from openpyxl.styles import Font
    db = store.get_db()
    reg = store.reglages(db)
    mobiles = {str(c["_id"]): c.get("tel") or c.get("tel_saisi") for c in db["candidats"].find(
        {"campagne": store.CAMPAGNE, "fictif": {"$ne": True}}, {"tel": 1, "tel_saisi": 1})}
    lignes = sorted(_lignes(db), key=_cle_nom)

    def info(l):
        return [l["nom"], l["prenom"], mobiles.get(l["id"]), l["email"], l["global"], l["dossier"], l["final"],
                store.LIBELLES_VOEU.get(l["voeu1"]), store.LIBELLES_VOEU.get(l["voeu2"])]

    def hors_voeux(l):
        return "oui" if l.get("creneau_force") else None

    largeurs = [22, 18, 16, 32, 11, 13, 12, 24, 24]
    convoques = [l for l in lignes if not l["dispense"] and l["decision"] == "convoque"]
    comp = _par_score([l for l in lignes if not l["dispense"] and l["decision"] == "complementaire"])
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    pris = {n.lower() for n in _FEUILLES_FIXES} | {"history"}
    for c in reg["creneaux"]:
        du = [l for l in convoques if l["creneau"] == c.get("id")]
        ws = _feuille(wb, _nom_feuille(c.get("libelle"), pris), c.get("libelle") or "",
                      "%d / %s places" % (len(du), c.get("places")),
                      _COLONNES_CRENEAU + ["Hors vœux", "Laissez-passer", "Émargement"],
                      [info(l) + [hors_voeux(l), laissez_passer.LIBELLES.get(l["laissez_passer"]), None] for l in du],
                      largeurs + [11, 20, 28])
        reserve = [l for l in comp if l["creneau"] == c.get("id")]
        ws.append([])
        ws.append(["Liste complémentaire (à appeler en cas de désistement)",
                   "%d / %d en réserve" % (len(reserve), store.reserve_creneau(c))])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True, size=12)
        ws.append(["Rang"] + _COLONNES_CRENEAU + ["Hors vœux"])
        for cell in ws[ws.max_row]:
            cell.font = Font(bold=True)
        _ajouter_lignes(ws, [[i + 1] + info(l) + [hors_voeux(l)] for i, l in enumerate(reserve)])
    ids = {c.get("id") for c in reg["creneaux"]}
    sans = [l for l in convoques if l["creneau"] not in ids]
    _feuille(wb, _FEUILLES_FIXES[0], "Convoqués sans créneau", "%d convoqué(s)" % len(sans),
             _COLONNES_CRENEAU, [info(l) for l in sans], largeurs)
    _feuille(wb, _FEUILLES_FIXES[1], "Liste complémentaire (à appeler en cas de désistement)",
             "%d candidat(s), par score final décroissant" % len(comp),
             ["Rang"] + _COLONNES_CRENEAU + ["Créneau de réserve", "Hors vœux"],
             [[i + 1] + info(l) + [l["creneau_libelle"], hors_voeux(l)] for i, l in enumerate(comp)],
             [7] + largeurs + [32, 11])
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
    """Liste [{id?, libelle, places, voeu?, reserve?}] -> liste normalisee (id genere s'il
    manque, reserve 6 si absente), ou None."""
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
        reserve = x.get("reserve")
        if reserve is None:
            reserve = store.RESERVE_DEFAUT
        if isinstance(reserve, bool) or not isinstance(reserve, int) or not 0 <= reserve <= 10000:
            return None
        vus.add(cid)
        voeu = x.get("voeu")
        # null : rien choisi (voeu deduit du libelle) ; "aucun" : aucun voeu, choisi
        out.append({"id": cid, "libelle": lib.strip(), "places": places,
                    "voeu": voeu if voeu in store.VOEUX else None, "reserve": reserve,
                    "du": x.get("du") or None, "de": x.get("de") or None, "a": x.get("a") or None,
                    "asker": _asker_creneau(x.get("asker"))})
    return out


_HEURE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")
_ID_ASKER = re.compile(r"[^\x00-\x1f\x7f]{1,100}")


def _horaires_valides(x):
    """du (AAAA-MM-JJ), de et a (HH:MM, de < a si les deux sont donnes), chacun facultatif."""
    du, de, a = x.get("du"), x.get("de"), x.get("a")
    if du not in (None, ""):
        if not isinstance(du, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", du):
            return False
        try:
            date.fromisoformat(du)
        except ValueError:
            return False
    for h in (de, a):
        if h not in (None, "") and (not isinstance(h, str) or not _HEURE.fullmatch(h)):
            return False
    return not (de and a and not de < a)


def _id_asker(v, vide_permis=True):
    if v in (None, "") and vide_permis:
        return True
    return isinstance(v, str) and bool(_ID_ASKER.fullmatch(v)) and v.strip() == v


def _asker_valide(v):
    """null, ou {site_id, poste_ids[] (20 max), lieu_id|null, parking_cle|null}."""
    if v is None:
        return True
    if not isinstance(v, dict) or set(v) - {"site_id", "poste_ids", "lieu_id", "parking_cle"}:
        return False
    postes = v.get("poste_ids", [])
    if not isinstance(postes, list) or len(postes) > 20 or not all(_id_asker(p, False) for p in postes):
        return False
    return all(_id_asker(v.get(k)) for k in ("site_id", "lieu_id", "parking_cle"))


def _asker_creneau(v):
    if not isinstance(v, dict):
        return None
    postes = []
    for p in v.get("poste_ids") or []:
        if p not in postes:
            postes.append(p)
    return {"site_id": v.get("site_id") or None, "poste_ids": postes,
            "lieu_id": v.get("lieu_id") or None, "parking_cle": v.get("parking_cle") or None}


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
        if isinstance(data["creneaux"], list):
            dicts = [x for x in data["creneaux"] if isinstance(x, dict)]
            if not all(_horaires_valides(x) for x in dicts):
                return None, "horaires_invalides"
            if not all(_asker_valide(x.get("asker")) for x in dicts):
                return None, "asker_invalide"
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
        utilises = set(_attribues(db)) | set(_attribues(db, decision="complementaire"))
        if any(cid not in gardes for cid in utilises):
            return jsonify({"ok": False, "error": "creneau_utilise"}), 400
    reg = store.maj_reglages(db, champs, _auteur())
    if "creneaux" in champs:
        # comptes test d'un creneau supprime : ils perdent le creneau (jamais bloquant)
        db["candidats"].update_many({"campagne": store.CAMPAGNE, "fictif": True, "creneau": {"$nin": list(gardes) + [None]}},
                                    {"$set": {"creneau": None}})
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
        out["sans_laissez_passer"] = mailer.convoques_sans_laissez_passer(db)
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
                                   creneau=mailer.creneau_exemple(reg), lien_convocation=mailer.LIEN_EXEMPLE)
    return jsonify({"ok": True, "objet": o, "texte": texte, "html": html})


# --- Laissez-passer Asker (contrat docs/integrations/asker-formation.md) ---------------------
# Cockpit appelle Asker (meme VM) avec le jeton portail de l'admin connecte ; aucun appel
# d'Asker vers Cockpit. Pont non configure : 503, l'interface masque le bloc.

def _jeton_portail():
    return request.cookies.get("access_token") or None


def _refus_asker(exc):
    statut, code, msg = laissez_passer.erreur_lisible(exc)
    return jsonify({"ok": False, "error": code, "message": msg}), statut


@formation_admin_bp.get("/api/formation/admin/asker/etat")
@_role_required("admin")
def api_asker_etat():
    from formation import asker_pont
    db = store.get_db()
    return jsonify(_serial({"ok": True, "configure": asker_pont.configure(),
                            "creneaux": laissez_passer.resume(db), "alertes": laissez_passer.alertes(db)}))


@formation_admin_bp.get("/api/formation/admin/asker/referentiel")
@_role_required("admin")
def api_asker_referentiel():
    """Relais du referentiel Asker (sites, postes, lieux et parkings permis a l'admin)."""
    from formation import asker_pont
    if not asker_pont.configure():
        return _refus_asker(asker_pont.AskerNonConfigure())
    jeton = _jeton_portail()
    if not jeton:
        return jsonify({"ok": False, "error": "jeton_portail_absent"}), 401
    try:
        d = asker_pont.referentiel(jeton)
    except (asker_pont.AskerIndisponible, asker_pont.AskerErreur) as exc:
        return _refus_asker(exc)
    return jsonify({"ok": True, "sites": d.get("sites") or [], "postes": d.get("postes") or [],
                    "lieux": d.get("lieux") or []})


@formation_admin_bp.post("/api/formation/admin/asker/synchroniser")
@_role_required("admin")
def api_asker_synchroniser():
    """Synchronise les creneaux complets (ou `creneau_id`) avec Asker ; rapport par creneau."""
    from formation import asker_pont
    if not asker_pont.configure():
        return _refus_asker(asker_pont.AskerNonConfigure())
    jeton = _jeton_portail()
    if not jeton:
        return jsonify({"ok": False, "error": "jeton_portail_absent"}), 401
    data = _json()
    creneau_id = data.get("creneau_id")
    if creneau_id is not None and not isinstance(creneau_id, str):
        return jsonify({"ok": False, "error": "creneau_inconnu"}), 400
    db = store.get_db()
    try:
        rapport = laissez_passer.synchroniser(db, jeton, _auteur(), creneau_id=creneau_id or None,
                                              seulement_tests=data.get("seulement_tests") is True)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except asker_pont.AskerNonConfigure as exc:
        return _refus_asker(exc)
    return jsonify(_serial({"ok": True, "creneaux": rapport, "resume": laissez_passer.resume(db)}))


@formation_admin_bp.post("/api/formation/admin/asker/actualiser")
@_role_required("admin")
def api_asker_actualiser():
    from formation import asker_pont
    db = store.get_db()
    try:
        res = laissez_passer.actualiser(db)
    except (asker_pont.AskerNonConfigure, asker_pont.AskerIndisponible, asker_pont.AskerErreur) as exc:
        return _refus_asker(exc)
    store.journal(db, "asker_actualisation", _auteur(), **res)
    return jsonify(_serial(dict(res, ok=True, resume=laissez_passer.resume(db),
                                alertes=laissez_passer.alertes(db))))


@formation_admin_bp.post("/api/formation/admin/asker/alerte/<alerte_id>/traiter")
@_role_required("admin")
def api_asker_alerte_traiter(alerte_id):
    if not laissez_passer.traiter_alerte(store.get_db(), alerte_id, _auteur()):
        return jsonify({"ok": False, "error": "alerte_introuvable"}), 404
    return jsonify({"ok": True})
