"""Administration du module Formation (formation/routes_admin.py) contre un
MongoDB local jetable : droits, candidats, detail, amenagement, reinitialisation,
statistiques, exports, reglages, import. smtplib.SMTP est remplace par un faux :
aucun e-mail reel. Saute sans MongoDB local."""
import csv
import io
import os
import sys
import time
import types
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId
from flask import Flask, request
from flask_wtf.csrf import CSRFProtect, generate_csrf
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from formation import acces, store

EN_TETE = (["forms_id", "nom", "prenom", "email", "statut", "debut", "duree_s"]
           + store.EPREUVES + ["global", "amenagement", "reprises", "drapeaux", "valide_d_office",
                               "decision", "creneau"])


@pytest.fixture(autouse=True)
def faux_smtp(monkeypatch):
    import smtplib

    class Refus:
        def __init__(self, *a, **k):
            raise AssertionError("aucun e-mail reel dans les tests")
    monkeypatch.setattr(smtplib, "SMTP", Refus)


def _mongo():
    try:
        client = MongoClient("mongodb://localhost:27017/", serverSelectionTimeoutMS=1500)
        client.server_info()
    except PyMongoError:
        pytest.skip("MongoDB local indisponible")
    return client


@pytest.fixture
def db():
    client = _mongo()
    name = "titan_test_formation_admin_%d" % os.getpid()
    client.drop_database(name)
    d = client[name]
    store.ensure_indexes(d)
    store.set_db_for_tests(d)
    yield d
    store.set_db_for_tests(None)
    client.drop_database(name)


@pytest.fixture
def env(db, monkeypatch):
    """Faux module `app` (modele test_declarations.py) : role_required refuse en
    403 si le role du test est insuffisant, sinon pose l'utilisateur courant."""
    who = {"role": "admin"}
    niveaux = {"user": 1, "manager": 2, "admin": 3}
    fake = types.ModuleType("app")

    def role_required(role):
        def deco(f):
            def w(*a, **k):
                if niveaux.get(who["role"], 0) < niveaux[role]:
                    return "interdit", 403
                request.user_payload = {"email": "doa@aco.fr"}
                return f(*a, **k)
            return w
        return deco
    fake.role_required = role_required
    monkeypatch.setitem(sys.modules, "app", fake)
    from formation import formation_admin_bp
    a = Flask("formation_admin_test")
    a.config.update(SECRET_KEY="t", WTF_CSRF_ENABLED=True, TESTING=True)
    CSRFProtect(a)
    a.register_blueprint(formation_admin_bp)

    @a.get("/jeton")
    def jeton():
        return generate_csrf()
    c = a.test_client()
    c.jeton = c.get("/jeton").get_data(as_text=True)
    return types.SimpleNamespace(client=c, db=db, who=who, app=a)


def _post(c, chemin, data=None, methode="post"):
    return getattr(c, methode)(chemin, json=data or {}, headers={"X-CSRFToken": c.jeton})


def _cand(db, email, nom="Martin", prenom="Alice", forms_id=1, fictif=False, amenagement=False):
    r = db["candidats"].insert_one({
        "campagne": store.CAMPAGNE, "email": email, "nom": nom, "prenom": prenom,
        "forms_id": forms_id, "tel": "0612345678", "tel4": "5678",
        "fictif": fictif, "amenagement": amenagement})
    return str(r.inserted_id)


def _tentative(db, cid, statut="terminee", scores=None, debut=None, duree_s=1200, reprises=0,
               drapeaux=None):
    debut = debut or datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    epreuves = {}
    for e in store.EPREUVES:
        if scores and e in scores:
            epreuves[e] = {"etat": "terminee", "score": scores[e], "actions": [],
                           "drapeaux": list((drapeaux or {}).get(e, [])), "detail": {},
                           "enonce": {"questions": []}}
        else:
            epreuves[e] = {"etat": "a_faire", "actions": [], "drapeaux": []}
    doc = {"campagne": store.CAMPAGNE, "candidat_id": cid, "statut": statut, "debut": debut,
           "fin": debut + timedelta(seconds=duree_s) if statut != "en_cours" else None,
           "coef": 1.0, "seed": 1, "sid": "secret-sid", "reprises": reprises,
           "reprises_trace": [], "epreuves": epreuves}
    return db["tentatives"].insert_one(doc).inserted_id


TOUS = {e: 50 for e in store.EPREUVES}


# --- Droits -----------------------------------------------------------------

def test_admin_requiert_role(env):
    env.who["role"] = "manager"
    regles = [r for r in env.app.url_map.iter_rules() if r.endpoint.startswith("formation_admin.")]
    assert len(regles) >= 20
    for r in regles:
        chemin = r.rule.replace("<candidat_id>", str(ObjectId()))
        for m in r.methods - {"HEAD", "OPTIONS"}:
            rep = _post(env.client, chemin, methode=m.lower()) if m != "GET" else env.client.get(chemin)
            assert rep.status_code == 403, (m, chemin, rep.status_code)


def test_admin_delegue_par_la_page_formation():
    """Vraie application : un compte cockpit `user` passe sur /api/formation/admin
    quand un de ses groupes lui accorde la page d'administration `formation`,
    et reste refuse sans cette page."""
    import jwt
    from pymongo.collection import Collection
    from titan_shared.revocation import cache_par_defaut
    import app as A
    client = _mongo()
    name = "titan_test_formation_admin_app_%d" % os.getpid()
    client.drop_database(name)
    mdb = client[name]
    fdb = client[name + "_f"]
    store.ensure_indexes(fdb)
    store.set_db_for_tests(fdb)
    sauve = {}
    try:
        for attr, val in list(vars(A).items()):
            if isinstance(val, Collection) and val.database.name != name:
                sauve[attr] = val
                setattr(A, attr, mdb[val.name])
        sauve["db"], sauve["client"] = A.db, A.client
        sauve["CODING"], sauve["JWT_SECRET"] = A.CODING, A.JWT_SECRET
        A.db, A.client, A.CODING = mdb, None, False
        A.JWT_SECRET = "secret-hs256-de-test-" + "x" * 20
        A._user_name_cache.clear()
        cache_par_defaut.vider()
        uid = ObjectId()
        email = "%s@test" % uid
        mdb["users"].insert_one({"_id": uid, "email": email, "actif": True})
        gid = mdb["cockpit_groups"].insert_one({"name": "selection", "admin_pages": ["formation"]}).inserted_id
        maintenant = int(time.time())
        jeton = jwt.encode({
            "user_id": str(uid), "email": email, "roles_by_app": {"cockpit": "user"},
            "global_roles": [], "iss": "titan-home", "jti": str(uuid.uuid4()), "sid": "b" * 32,
            "iat": maintenant - 60, "exp": maintenant + 3600, "type_compte": "domaine",
            "firstname": "Sel", "lastname": "Ection"}, A.JWT_SECRET, algorithm="HS256")
        c = A.app.test_client()
        c.set_cookie("access_token", jeton)
        assert c.get("/api/formation/admin/candidats").status_code == 302
        mdb["cockpit_user_groups"].insert_one({"user_id": uid, "groups": [gid]})
        rep = c.get("/api/formation/admin/candidats")
        assert rep.status_code == 200 and rep.get_json()["ok"] is True
        page = c.get("/admin/formation")
        assert page.status_code == 200 and b"formation/admin.js" in page.data
    finally:
        for attr, val in sauve.items():
            setattr(A, attr, val)
        cache_par_defaut.vider()
        store.set_db_for_tests(None)
        client.drop_database(name)
        client.drop_database(name + "_f")


# --- Candidats et detail -------------------------------------------------------

def test_statut_non_commence_sans_tentative(env):
    cid = _cand(env.db, "a@x.fr")
    _cand(env.db, "fictif@x.fr", fictif=True, forms_id=9)
    lignes = env.client.get("/api/formation/admin/candidats").get_json()["candidats"]
    assert [l["email"] for l in lignes] == ["a@x.fr"]
    l = lignes[0]
    assert l["id"] == cid and l["statut"] == "non_commence" and l["global"] is None
    assert l["scores"] == {e: None for e in store.EPREUVES} and l["reprises"] == 0
    assert l["debut"] is None and l["duree_s"] is None and l["dernier_envoi"] is None
    tous = env.client.get("/api/formation/admin/candidats?fictifs=1").get_json()["candidats"]
    assert len(tous) == 2


def test_candidats_filtres_scores_drapeaux(env):
    a = _cand(env.db, "a@x.fr", nom="Dupont", forms_id=1)
    b = _cand(env.db, "b@x.fr", nom="Leroy", forms_id=2)
    _tentative(env.db, a, "terminee", scores=TOUS, drapeaux={"radio": ["incoherente"]})
    _tentative(env.db, b, "interrompue", scores={"radio": 80}, reprises=1)
    env.db["envois"].insert_one({"campagne": store.CAMPAGNE, "candidat_id": a, "type": "invitation",
                                 "statut": "envoye", "cree_le": datetime.now(timezone.utc)})
    lignes = {l["email"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes["a@x.fr"]["global"] == 50 and lignes["a@x.fr"]["duree_s"] == 1200
    assert lignes["a@x.fr"]["drapeaux"] == ["radio:incoherente"]
    assert lignes["a@x.fr"]["dernier_envoi"]["type"] == "invitation"
    # interrompue : epreuves non jouees comptees 0 (80 / 7)
    assert lignes["b@x.fr"]["global"] == pytest.approx(80 / 7, abs=0.1)
    assert lignes["b@x.fr"]["reprises"] == 1 and lignes["b@x.fr"]["scores"]["appel"] is None
    r = env.client.get("/api/formation/admin/candidats?statut=interrompue").get_json()["candidats"]
    assert [l["email"] for l in r] == ["b@x.fr"]
    r = env.client.get("/api/formation/admin/candidats?q=dupo").get_json()["candidats"]
    assert [l["email"] for l in r] == ["a@x.fr"]
    assert env.client.get("/api/formation/admin/candidats?statut=x").status_code == 400


def test_detail_tentative_et_historique(env):
    a = _cand(env.db, "a@x.fr")
    _tentative(env.db, a, "reinitialisee", scores={"radio": 10})
    _tentative(env.db, a, "terminee", scores=TOUS)
    d = env.client.get("/api/formation/admin/tentative/" + a).get_json()
    assert d["ok"] and d["candidat"]["email"] == "a@x.fr"
    assert d["tentative"]["statut"] == "terminee" and "sid" not in d["tentative"]
    assert d["tentative"]["epreuves"]["radio"]["enonce"] == {"questions": []}
    assert [h["statut"] for h in d["historique"]] == ["reinitialisee"]
    assert d["global"] == 50
    assert "a1s1c1" in d["corrige"]["appel"]
    assert env.client.get("/api/formation/admin/tentative/" + str(ObjectId())).status_code == 404
    assert env.client.get("/api/formation/admin/tentative/pasunid").status_code == 404


# --- Amenagement et reinitialisation ---------------------------------------------

def test_amenagement_journalise(env):
    a = _cand(env.db, "a@x.fr")
    url = "/api/formation/admin/candidat/%s/amenagement" % a
    r = _post(env.client, url, {"actif": True})
    assert r.status_code == 200 and r.get_json()["amenagement"] is True
    assert r.get_json()["tentative_commencee"] is False
    assert env.db["candidats"].find_one({"_id": ObjectId(a)})["amenagement"] is True
    j = env.db["journal_admin"].find_one({"action": "amenagement"})
    assert j["auteur"] == "doa@aco.fr" and j["details"] == {"candidat_id": a, "avant": False, "apres": True}
    assert _post(env.client, url, {"actif": "oui"}).status_code == 400
    _tentative(env.db, a, "en_cours", scores={"radio": 1})
    r = _post(env.client, url, {"actif": False}).get_json()
    assert r["tentative_commencee"] is True
    assert _post(env.client, "/api/formation/admin/candidat/%s/amenagement" % ObjectId(),
                 {"actif": True}).status_code == 404
    r = env.client.post(url, json={"actif": True})  # sans CSRF
    assert r.status_code == 400


def test_reinitialiser_sans_motif_400(env):
    a = _cand(env.db, "a@x.fr")
    _tentative(env.db, a, "interrompue", scores={"radio": 1})
    url = "/api/formation/admin/candidat/%s/reinitialiser" % a
    for motif in (None, "", "   ", 12):
        r = _post(env.client, url, {"motif": motif})
        assert r.status_code == 400 and r.get_json()["error"] == "motif_requis"
    assert env.db["tentatives"].find_one()["statut"] == "interrompue"
    r = _post(env.client, url, {"motif": "coupure reseau signalee par e-mail"})
    assert r.status_code == 200
    t = env.db["tentatives"].find_one()
    assert t["statut"] == "reinitialisee" and t["reinitialisation"]["auteur"] == "doa@aco.fr"
    assert _post(env.client, url, {"motif": "encore"}).status_code == 404
    l = env.client.get("/api/formation/admin/candidats").get_json()["candidats"][0]
    assert l["statut"] == "non_commence"


# --- Deblocage d'identification -----------------------------------------------------

def _echecs(db, cle, n, t=None):
    t = t or datetime.now(timezone.utc)
    db["essais_connexion"].insert_many(
        [{"campagne": store.CAMPAGNE, "cle": cle, "t": t} for _ in range(n)])


def test_blocage_visible_et_debloquer(env):
    a = _cand(env.db, "a@x.fr")
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()
    assert d["blocage"] == {"echecs_15min": 0, "echecs_24h": 0, "bloque": False}
    _echecs(env.db, "email:a@x.fr", 5)
    _echecs(env.db, "ip:10.0.0.1", 3)
    _echecs(env.db, "email:autre@x.fr", 2)
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()
    assert d["blocage"] == {"echecs_15min": 5, "echecs_24h": 5, "bloque": True}
    r = _post(env.client, "/api/formation/admin/candidat/%s/debloquer" % a)
    assert r.status_code == 200 and r.get_json() == {"ok": True, "supprimes": 5}
    assert env.db["essais_connexion"].count_documents({"cle": "email:a@x.fr"}) == 0
    assert env.db["essais_connexion"].count_documents({"cle": "ip:10.0.0.1"}) == 3
    assert env.db["essais_connexion"].count_documents({"cle": "email:autre@x.fr"}) == 2
    j = env.db["journal_admin"].find_one({"action": "deblocage"})
    assert j["auteur"] == "doa@aco.fr" and j["details"] == {"candidat_id": a, "supprimes": 5}
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()
    assert d["blocage"]["bloque"] is False and len(d["journal"]) == 1


def test_debloquer_leve_le_plafond_24h(env):
    a = _cand(env.db, "a@x.fr")
    now = datetime.now(timezone.utc)
    _echecs(env.db, "email:a@x.fr", 20, now - timedelta(hours=3))
    assert acces.essayer(env.db, "a@x.fr", "5678", "10.1.1.1", now)[0] == "bloque"
    _post(env.client, "/api/formation/admin/candidat/%s/debloquer" % a)
    assert acces.essayer(env.db, "a@x.fr", "5678", "10.2.2.2", now)[0] == "ok"


def test_debloquer_csrf_et_inconnu(env):
    a = _cand(env.db, "a@x.fr")
    assert env.client.post("/api/formation/admin/candidat/%s/debloquer" % a, json={}).status_code == 400
    r = _post(env.client, "/api/formation/admin/candidat/%s/debloquer" % ObjectId())
    assert r.status_code == 404 and r.get_json()["error"] == "candidat_introuvable"


def test_corriger_le_mobile(env):
    a = _cand(env.db, "a@x.fr")
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$set": {
        "tel": None, "tel4": None, "tel_saisi": "abdallah", "mobile_douteux": True}})
    lignes = env.client.get("/api/formation/admin/candidats").get_json()["candidats"]
    assert lignes[0]["mobile_douteux"] is True
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()["candidat"]
    assert d["tel_saisi"] == "abdallah" and d["mobile_douteux"] is True
    r = _post(env.client, "/api/formation/admin/candidat/%s/mobile" % a, {"tel": "abc"})
    assert r.status_code == 400 and r.get_json()["error"] == "mobile_invalide"
    r = _post(env.client, "/api/formation/admin/candidat/%s/mobile" % a, {"tel": "+33 6 12 34 56 78"})
    assert r.status_code == 200 and r.get_json() == {"ok": True, "tel": "0612345678"}
    c = env.db["candidats"].find_one({"_id": ObjectId(a)})
    assert (c["tel"], c["tel4"], c["mobile_douteux"], c["mobile_corrige"]) == ("0612345678", "5678", False, True)
    j = env.db["journal_admin"].find_one({"action": "mobile_corrige"})
    assert j["details"]["candidat_id"] == a and j["details"]["tel4"] == "5678"
    # le candidat peut maintenant s'identifier
    assert acces.essayer(env.db, "a@x.fr", "5678", "10.3.3.3", datetime.now(timezone.utc))[0] == "ok"


def test_corriger_le_mobile_csrf_et_inconnu(env):
    a = _cand(env.db, "a@x.fr")
    assert env.client.post("/api/formation/admin/candidat/%s/mobile" % a, json={"tel": "0612345678"}).status_code == 400
    r = _post(env.client, "/api/formation/admin/candidat/%s/mobile" % ObjectId(), {"tel": "0612345678"})
    assert r.status_code == 404


def test_valider_d_office_une_liste(env):
    a = _cand(env.db, "a@x.fr")
    _cand(env.db, "b@x.fr", forms_id=2)
    f = _cand(env.db, "fictif@x.fr", fictif=True, forms_id=3)
    texte = "Destinataires : A@X.fr; <b@x.fr>, inconnu@y.fr fictif@x.fr\n"
    r = _post(env.client, "/api/formation/admin/candidats/dispense", {"emails": texte})
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "valides": ["a@x.fr", "b@x.fr"], "deja": [],
                            "inconnus": ["fictif@x.fr", "inconnu@y.fr"]}
    r = _post(env.client, "/api/formation/admin/candidats/dispense", {"emails": "a@x.fr"})
    assert r.get_json()["deja"] == ["a@x.fr"]
    lignes = {l["email"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes["a@x.fr"]["dispense"] is True
    # exclus de la campagne d'invitations
    from formation import mailer
    assert mailer.compter(env.db, "non_invites") == 0
    # annulation depuis la fiche
    r = _post(env.client, "/api/formation/admin/candidat/%s/dispense" % a, {"actif": False})
    assert r.get_json() == {"ok": True, "dispense": False}
    assert mailer.compter(env.db, "non_invites") == 1
    assert env.db["journal_admin"].count_documents({"action": {"$in": ["dispense_lot", "dispense"]}}) == 3
    assert _post(env.client, "/api/formation/admin/candidats/dispense", {"emails": "  "}).status_code == 400
    assert env.client.post("/api/formation/admin/candidats/dispense", json={"emails": "a@x.fr"}).status_code == 400


# --- Statistiques et exports --------------------------------------------------------

def test_stats_compte_les_statuts(env):
    ids = [_cand(env.db, "c%d@x.fr" % i, forms_id=i) for i in range(5)]
    f = _cand(env.db, "fictif@x.fr", fictif=True, forms_id=99)
    _tentative(env.db, ids[0], "terminee", scores=dict(TOUS, radio=100), duree_s=1000)
    _tentative(env.db, ids[1], "terminee", scores=dict(TOUS, radio=5), duree_s=2000)
    _tentative(env.db, ids[2], "interrompue", scores={"radio": 42})
    _tentative(env.db, ids[3], "en_cours", scores={"radio": 42})
    _tentative(env.db, f, "terminee", scores=TOUS)
    env.db["envois"].insert_many([
        {"campagne": store.CAMPAGNE, "candidat_id": ids[0], "type": "invitation", "statut": "envoye"},
        {"campagne": store.CAMPAGNE, "candidat_id": ids[1], "type": "invitation", "statut": "echec"},
        {"campagne": store.CAMPAGNE, "candidat_id": f, "type": "invitation", "statut": "envoye"}])
    s = env.client.get("/api/formation/admin/stats").get_json()
    assert (s["inscrits"], s["invites"], s["commences"], s["termines"], s["interrompus"], s["en_cours"]) \
        == (5, 1, 4, 2, 1, 1)
    assert s["temps_moyen_s"] == 1500
    d = s["distribution"]["radio"]
    assert len(d) == 10 and d[9] == 1 and d[0] == 1 and d[4] == 2 and sum(d) == 4
    assert sum(s["distribution"]["appel"]) == 2


def test_export_csv_colonnes(env):
    a = _cand(env.db, "a@x.fr", nom="=HYPERLINK(1)", forms_id=17)
    _cand(env.db, "fictif@x.fr", fictif=True, forms_id=99)
    _tentative(env.db, a, "terminee", scores=TOUS, drapeaux={"radio": ["incoherente"]})
    r = env.client.get("/api/formation/admin/export.csv")
    assert r.status_code == 200 and "text/csv" in r.headers["Content-Type"]
    assert "attachment" in r.headers["Content-Disposition"]
    brut = r.get_data()
    assert brut.startswith(b"\xef\xbb\xbf")
    lignes = list(csv.reader(io.StringIO(brut.decode("utf-8-sig")), delimiter=";"))
    assert lignes[0] == EN_TETE and len(lignes) == 2
    ligne = dict(zip(EN_TETE, lignes[1]))
    assert ligne["forms_id"] == "17" and ligne["email"] == "a@x.fr" and ligne["statut"] == "terminee"
    assert ligne["nom"] == "'=HYPERLINK(1)"  # pas de formule a l'ouverture dans Excel
    assert ligne["radio"] == "50" and ligne["global"] == "50" and "radio:incoherente" in ligne["drapeaux"]
    assert ligne["debut"] == "2026-12-01 11:00"  # heure de Paris
    b = _cand(env.db, "b@x.fr", nom="Zola", forms_id=18)
    _tentative(env.db, b, "interrompue", scores={"radio": 80})
    lignes = list(csv.reader(io.StringIO(env.client.get("/api/formation/admin/export.csv")
                                         .get_data().decode("utf-8-sig")), delimiter=";"))
    assert dict(zip(EN_TETE, lignes[2]))["global"] == "11,4"  # virgule decimale (Excel francais)


def test_export_xlsx_lisible(env):
    import openpyxl
    a = _cand(env.db, "a@x.fr", nom="=1+1", forms_id=17)
    _cand(env.db, "b@x.fr", forms_id=18)
    _cand(env.db, "fictif@x.fr", fictif=True, forms_id=99)
    _tentative(env.db, a, "terminee", scores=TOUS)
    r = env.client.get("/api/formation/admin/export.xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["Content-Type"]
    ws = openpyxl.load_workbook(io.BytesIO(r.get_data())).worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    assert list(rows[0]) == EN_TETE and len(rows) == 3
    par_id = {row[0]: dict(zip(EN_TETE, row)) for row in rows[1:]}
    assert set(par_id) == {17, 18}
    assert par_id[17]["nom"] == "=1+1" and par_id[17]["radio"] == 50
    assert ws.cell(row=2 if rows[1][0] == 17 else 3, column=2).data_type == "s"
    assert par_id[18]["statut"] == "non_commence" and par_id[18]["global"] is None


# --- Reglages ----------------------------------------------------------------------

def test_reglages_get_put_valide_et_journalise(env):
    url = "/api/formation/admin/reglages"
    g = env.client.get(url).get_json()
    assert g["reglages"]["coef_amenagement"] == 1.33 and "gabarit" not in g["reglages"]
    assert g["reglages"]["ouverture_paris"] == "2026-11-30T08:00"
    r = _post(env.client, url, {"ouverture": "2026-11-29T09:00", "fermeture": "2026-12-03T20:00",
                                "coef_amenagement": 1.5, "reply_to": "selection@lemans.org",
                                "debit_envoi_s": 3}, "put")
    assert r.status_code == 200, r.get_json()
    reg = store.reglages(env.db)
    assert reg["ouverture"] == datetime(2026, 11, 29, 8, 0, tzinfo=timezone.utc)
    assert reg["coef_amenagement"] == 1.5 and reg["debit_envoi_s"] == 3.0
    j = env.db["journal_admin"].find_one({"action": "reglages"})
    assert j["details"]["avant"]["coef_amenagement"] == 1.33
    assert j["details"]["apres"]["coef_amenagement"] == 1.5
    assert j["details"]["avant"]["reply_to"] == "" and j["details"]["apres"]["reply_to"] == "selection@lemans.org"
    mauvais = [
        {"ouverture": "pas une date"},
        {"fermeture": "2026-11-28T10:00"},  # avant l'ouverture enregistree
        {"coef_amenagement": 0.9}, {"coef_amenagement": 3.5}, {"coef_amenagement": True},
        {"coef_amenagement": "1.2"},
        {"ponderations": dict({e: 1 for e in store.EPREUVES}, radio=-1)},
        {"ponderations": {"radio": 1}},
        {"ponderations": dict({e: 1 for e in store.EPREUVES}, radio="2")},
        {"ponderations": {e: 0 for e in store.EPREUVES}},
        {"reply_to": "pas une adresse"}, {"contact_rgpd": "a@b"},
        {"debit_envoi_s": 0.2}, {"expediteur_nom": "a\nBcc: x@y.fr"},
        {"gabarit": {"objet": "x", "corps": "y"}}, {"campagne_arretee": True},
    ]
    for m in mauvais:
        r = _post(env.client, url, m, "put")
        assert r.status_code == 400, (m, r.get_json())
    assert store.reglages(env.db)["coef_amenagement"] == 1.5
    r = _post(env.client, url, {"ponderations": dict({e: 1 for e in store.EPREUVES}, radio=2.5),
                                "reply_to": "", "contact_rgpd": "dpo@lemans.org"}, "put")
    assert r.status_code == 200 and store.reglages(env.db)["ponderations"]["radio"] == 2.5


def test_rappel_de_purge(env, monkeypatch):
    from formation import routes_admin
    monkeypatch.setattr(routes_admin, "_maintenant", lambda: datetime(2027, 1, 22, 22, 0, tzinfo=timezone.utc))
    p = env.client.get("/api/formation/admin/etat").get_json()["purge"]
    assert p == {"date": "2027-01-30", "rappel": False}
    monkeypatch.setattr(routes_admin, "_maintenant", lambda: datetime(2027, 1, 22, 23, 30, tzinfo=timezone.utc))
    assert env.client.get("/api/formation/admin/etat").get_json()["purge"]["rappel"] is True


# --- Import, apercu du gabarit -----------------------------------------------------

def test_import_fichier_illisible_400(env):
    r = env.client.post("/api/formation/admin/import", data={"fichier": (io.BytesIO(b"pas un xlsx"), "x.xlsx")},
                        headers={"X-CSRFToken": env.client.jeton}, content_type="multipart/form-data")
    assert r.status_code == 400 and r.get_json()["error"] == "fichier_illisible"


def test_import_erreur_inattendue_500(env, monkeypatch):
    import formation.importer as imp

    def boum(*a, **k):
        raise RuntimeError("panne base")
    monkeypatch.setattr(imp, "importer", boum)
    r = env.client.post("/api/formation/admin/import", data={"fichier": (io.BytesIO(b"x"), "x.xlsx")},
                        headers={"X-CSRFToken": env.client.jeton}, content_type="multipart/form-data")
    assert r.status_code == 500 and "panne" not in r.get_data(as_text=True)


def test_apercu_gabarit(env):
    r = _post(env.client, "/api/formation/admin/gabarit/apercu",
              {"objet": "Test {prenom}", "corps": "Bonjour {prenom}, {lien}"})
    d = r.get_json()
    assert r.status_code == 200 and d["objet"] == "Test Camille"
    assert d["texte"].startswith("Bonjour Camille, http") and "<a href=" in d["html"]
    assert _post(env.client, "/api/formation/admin/gabarit/apercu", {"objet": 1}).status_code == 400


# --- Apres le test : decisions et creneaux -------------------------------------------

CRENEAUX = [{"id": "s1", "libelle": "samedi 12 décembre 2026 à 9 h 00", "places": 1},
            {"id": "d1", "libelle": "dimanche 13 décembre 2026 à 14 h 00", "places": 5}]


def _creneaux(db):
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": CRENEAUX}}, upsert=True)


def test_decision_par_candidat(env):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    b = _cand(env.db, "b@x.fr", forms_id=2)
    url = "/api/formation/admin/candidat/%s/decision" % a
    r = _post(env.client, url, {"decision": "convoque", "creneau": "s1"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["decision"] == "convoque" and r.get_json()["creneau"] == "s1"
    assert r.get_json()["depassement"] is False
    c = env.db["candidats"].find_one({"_id": ObjectId(a)})
    assert c["decision"] == "convoque" and c["creneau"] == "s1" and c["decision_le"]
    j = env.db["journal_admin"].find_one({"action": "decision"})
    assert j["auteur"] == "doa@aco.fr" and j["details"]["candidat_id"] == a
    assert j["details"]["apres"] == {"decision": "convoque", "creneau": "s1"}
    # au-dela des places : autorise mais signale
    r = _post(env.client, "/api/formation/admin/candidat/%s/decision" % b, {"decision": "convoque", "creneau": "s1"})
    assert r.status_code == 200 and r.get_json()["depassement"] is True
    # creneau remis a null hors liste initiale
    r = _post(env.client, url, {"decision": "complementaire", "creneau": "s1"})
    assert r.get_json()["creneau"] is None
    assert env.db["candidats"].find_one({"_id": ObjectId(a)})["creneau"] is None
    # retrait de la decision
    r = _post(env.client, url, {"decision": None})
    assert r.status_code == 200 and env.db["candidats"].find_one({"_id": ObjectId(a)})["decision"] is None
    # convoque sans creneau : autorise (signale a la campagne)
    assert _post(env.client, url, {"decision": "convoque"}).get_json()["creneau"] is None
    for corps, code in (({"decision": "oui"}, "decision_invalide"),
                        ({"decision": "convoque", "creneau": "zz"}, "creneau_inconnu")):
        r = _post(env.client, url, corps)
        assert r.status_code == 400 and r.get_json()["error"] == code
    r = _post(env.client, "/api/formation/admin/candidat/%s/decision" % ObjectId(), {"decision": "convoque"})
    assert r.status_code == 404 and r.get_json()["error"] == "candidat_introuvable"
    assert env.client.post(url, json={"decision": "convoque"}).status_code == 400  # sans CSRF
    # valide d'office : aucune decision
    env.db["candidats"].update_one({"_id": ObjectId(b)}, {"$set": {"dispense": True}})
    r = _post(env.client, "/api/formation/admin/candidat/%s/decision" % b, {"decision": "non_retenu"})
    assert r.status_code == 400 and r.get_json()["error"] == "dispense"


def test_decision_dans_les_lignes_la_fiche_et_le_filtre(env):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr", nom="A")
    b = _cand(env.db, "b@x.fr", nom="B", forms_id=2)
    _cand(env.db, "c@x.fr", nom="C", forms_id=3)
    _post(env.client, "/api/formation/admin/candidat/%s/decision" % a, {"decision": "convoque", "creneau": "d1"})
    env.db["candidats"].update_one({"_id": ObjectId(b)}, {"$set": {"dispense": True}})
    lignes = {l["email"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes["a@x.fr"]["decision"] == "convoque" and lignes["a@x.fr"]["creneau"] == "d1"
    assert lignes["a@x.fr"]["creneau_libelle"] == "dimanche 13 décembre 2026 à 14 h 00"
    assert lignes["c@x.fr"]["decision"] is None and lignes["c@x.fr"]["creneau_libelle"] is None
    filtre = lambda v: [l["email"] for l in env.client.get(
        "/api/formation/admin/candidats?decision=" + v).get_json()["candidats"]]
    assert filtre("convoque") == ["a@x.fr"]
    assert filtre("dispense") == ["b@x.fr"]
    assert filtre("aucune") == ["c@x.fr"]
    assert env.client.get("/api/formation/admin/candidats?decision=x").status_code == 400
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()
    assert d["candidat"]["decision"] == "convoque" and d["candidat"]["creneau"] == "d1"
    assert d["candidat"]["creneau_libelle"].startswith("dimanche")
    assert [(c["id"], c["attribues"]) for c in d["creneaux"]] == [("s1", 0), ("d1", 1)]


def test_decider_par_score(env):
    ids = {}
    for i, (statut, note) in enumerate([("terminee", 80), ("terminee", 60), ("terminee", 30),
                                        ("interrompue", 70), ("en_cours", 90)]):
        ids[i] = _cand(env.db, "c%d@x.fr" % i, forms_id=i)
        _tentative(env.db, ids[i], statut, scores={e: note for e in store.EPREUVES})
    sans = _cand(env.db, "sans@x.fr", forms_id=10)                      # pas de test
    deja = _cand(env.db, "deja@x.fr", forms_id=11)
    _tentative(env.db, deja, "terminee", scores=TOUS)
    env.db["candidats"].update_one({"_id": ObjectId(deja)}, {"$set": {"decision": "non_retenu"}})
    disp = _cand(env.db, "disp@x.fr", forms_id=12)
    _tentative(env.db, disp, "terminee", scores=TOUS)
    env.db["candidats"].update_one({"_id": ObjectId(disp)}, {"$set": {"dispense": True}})
    fic = _cand(env.db, "fic@x.fr", forms_id=13, fictif=True)
    _tentative(env.db, fic, "terminee", scores=TOUS)
    url = "/api/formation/admin/decisions/seuils"
    # interrompue a 70 : 70 sur 7 epreuves jouees -> 70
    r = _post(env.client, url, {"initiale": 70, "complementaire": 50, "appliquer": False})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert (d["convoque"], d["complementaire"], d["non_retenu"]) == (2, 1, 1)
    assert d["appliquer"] is False
    assert env.db["candidats"].count_documents({"decision": {"$in": ["convoque", "complementaire"]}}) == 0
    r = _post(env.client, url, {"initiale": 70, "complementaire": 50, "appliquer": True}).get_json()
    assert (r["convoque"], r["complementaire"], r["non_retenu"]) == (2, 1, 1)
    dec = {k: env.db["candidats"].find_one({"_id": ObjectId(v)}).get("decision") for k, v in ids.items()}
    assert dec == {0: "convoque", 1: "complementaire", 2: "non_retenu", 3: "convoque", 4: None}
    assert env.db["candidats"].find_one({"_id": ObjectId(sans)}).get("decision") is None
    assert env.db["candidats"].find_one({"_id": ObjectId(deja)})["decision"] == "non_retenu"
    assert env.db["candidats"].find_one({"_id": ObjectId(disp)}).get("decision") is None
    assert env.db["candidats"].find_one({"_id": ObjectId(fic)}).get("decision") is None
    assert env.db["candidats"].find_one({"_id": ObjectId(ids[0])})["decision_le"]
    j = env.db["journal_admin"].find_one({"action": "decisions_seuils"})
    assert j["details"]["seuils"] == {"initiale": 70, "complementaire": 50} and j["details"]["convoque"] == 2
    # deuxieme passage : plus personne a decider
    r = _post(env.client, url, {"initiale": 10, "complementaire": 5, "appliquer": True}).get_json()
    assert (r["convoque"], r["complementaire"], r["non_retenu"]) == (0, 0, 0)
    for corps in ({"initiale": 50, "complementaire": 60, "appliquer": False},
                  {"initiale": 101, "complementaire": 0, "appliquer": False},
                  {"initiale": "50", "complementaire": 0, "appliquer": False},
                  {"initiale": 50, "complementaire": -1, "appliquer": False},
                  {"initiale": 50, "complementaire": 10, "appliquer": "oui"}):
        assert _post(env.client, url, corps).status_code == 400, corps
    assert env.client.post(url, json={"initiale": 1, "complementaire": 0, "appliquer": False}).status_code == 400


def test_creneaux_dans_les_reglages(env):
    url = "/api/formation/admin/reglages"
    r = _post(env.client, url, {"creneaux": [
        {"libelle": "samedi 12 décembre 2026 à 9 h 00", "places": 12},
        {"id": "d1", "libelle": "dimanche 13 décembre 2026 à 14 h 00", "places": 10}]}, "put")
    assert r.status_code == 200, r.get_json()
    cr = store.reglages(env.db)["creneaux"]
    assert len(cr) == 2 and cr[1]["id"] == "d1" and cr[0]["id"] and cr[0]["places"] == 12
    sid = cr[0]["id"]
    a = _cand(env.db, "a@x.fr")
    _post(env.client, "/api/formation/admin/candidat/%s/decision" % a, {"decision": "convoque", "creneau": sid})
    g = env.client.get(url).get_json()
    assert [(c["id"], c["attribues"], c["places"]) for c in g["creneaux"]] == [(sid, 1, 12), ("d1", 0, 10)]
    # modifier libelle et places d'un creneau attribue : autorise, l'id reste
    r = _post(env.client, url, {"creneaux": [{"id": sid, "libelle": "samedi 12 décembre 2026 à 9 h 30", "places": 1}]}, "put")
    assert r.status_code == 200
    # supprimer un creneau attribue : refuse
    r = _post(env.client, url, {"creneaux": []}, "put")
    assert r.status_code == 400 and r.get_json()["error"] == "creneau_utilise"
    for mauvais in ([{"libelle": "", "places": 1}], [{"libelle": "x", "places": 0}],
                    [{"libelle": "x", "places": True}], [{"libelle": "x", "places": 1.5}],
                    [{"id": "a", "libelle": "x", "places": 1}, {"id": "a", "libelle": "y", "places": 1}],
                    [{"id": "pas un id !", "libelle": "x", "places": 1}], "x"):
        r = _post(env.client, url, {"creneaux": mauvais}, "put")
        assert r.status_code == 400 and r.get_json()["error"] == "creneaux_invalides", mauvais
    assert [c["libelle"] for c in store.reglages(env.db)["creneaux"]] == ["samedi 12 décembre 2026 à 9 h 30"]


def test_export_decision_et_creneau(env):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr", forms_id=17)
    _post(env.client, "/api/formation/admin/candidat/%s/decision" % a, {"decision": "convoque", "creneau": "s1"})
    lignes = list(csv.reader(io.StringIO(env.client.get("/api/formation/admin/export.csv")
                                         .get_data().decode("utf-8-sig")), delimiter=";"))
    ligne = dict(zip(EN_TETE, lignes[1]))
    assert ligne["decision"] == "convoque" and ligne["creneau"] == "samedi 12 décembre 2026 à 9 h 00"
