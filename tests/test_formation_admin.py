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

from formation import acces, store, tentative

EN_TETE = (["forms_id", "nom", "prenom", "email", "statut", "debut", "duree_s"]
           + store.EPREUVES + ["global", "score_dossier", "score_final", "amenagement", "reprises", "drapeaux", "valide_d_office",
                               "decision", "creneau", "voeu1", "voeu2", "laissez_passer"])


@pytest.fixture(autouse=True)
def faux_smtp(monkeypatch):
    import smtplib

    class Refus:
        def __init__(self, *a, **k):
            raise AssertionError("aucun e-mail reel dans les tests")
    monkeypatch.setattr(smtplib, "SMTP", Refus)


def _mongo():
    try:
        client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1500)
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


def test_ajouter_un_candidat_a_la_main(env):
    url = "/api/formation/admin/candidats/ajouter"
    ok = {"prenom": " Jean ", "nom": "Dupont", "email": " J.Dupont@X.fr ", "tel": "+33 6 11 22 33 44"}
    assert env.client.post(url, json=ok).status_code == 400  # CSRF
    assert _post(env.client, url, dict(ok, nom=" ")).get_json()["error"] == "nom_requis"
    assert _post(env.client, url, dict(ok, email="x")).get_json()["error"] == "adresse_invalide"
    assert _post(env.client, url, dict(ok, tel="12")).get_json()["error"] == "mobile_invalide"
    r = _post(env.client, url, ok)
    assert r.status_code == 200 and r.get_json()["email"] == "j.dupont@x.fr" and r.get_json()["tel4"] == "3344"
    c = env.db["candidats"].find_one({"email": "j.dupont@x.fr"})
    assert (c["prenom"], c["nom"], c["tel"], c["fictif"], c["ajout_manuel"], c["mobile_corrige"]) == (
        "Jean", "Dupont", "0611223344", False, True, True)
    r = _post(env.client, url, dict(ok, prenom="Autre"))
    assert r.status_code == 409 and r.get_json()["error"] == "email_existe"
    assert env.db["candidats"].find_one({"email": "j.dupont@x.fr"})["prenom"] == "Jean"
    # vrai candidat : liste, campagne, connexion
    emails = [l["email"] for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]]
    assert emails == ["j.dupont@x.fr"]
    from formation import mailer
    assert mailer.compter(env.db, "non_invites") == 1
    assert acces.essayer(env.db, "j.dupont@x.fr", "3344", "10.5.5.5", datetime.now(timezone.utc))[0] == "ok"
    assert env.db["journal_admin"].count_documents({"action": "candidat_ajoute"}) == 1
    for u in ("export.csv", "export.xlsx", "export/creneaux.xlsx", "stats"):
        assert env.client.get("/api/formation/admin/" + u).status_code == 200, u


def test_comptes_test_ajout_liste_suppression(env):
    vrai = _cand(env.db, "vrai@x.fr")
    url = "/api/formation/admin/comptes-test"
    assert env.client.post(url, json={"email": "t@x.fr", "tel": "0611223344"}).status_code == 400  # CSRF
    assert _post(env.client, url, {"email": "pas-une-adresse", "tel": "0611223344"}).get_json()["error"] == "adresse_invalide"
    assert _post(env.client, url, {"email": "t@x.fr", "tel": "12"}).get_json()["error"] == "mobile_invalide"
    r = _post(env.client, url, {"email": "VRAI@x.fr", "tel": "0611223344"})
    assert r.status_code == 409 and r.get_json()["error"] == "email_candidat"
    assert env.db["candidats"].find_one({"_id": ObjectId(vrai)})["fictif"] is False  # intact
    r = _post(env.client, url, {"prenom": " Ludo ", "email": " T@X.fr ", "tel": "+33 6 11 22 33 44", "amenagement": True})
    assert r.status_code == 200
    d = r.get_json()
    assert d["cree"] is True and d["email"] == "t@x.fr" and d["tel4"] == "3344"
    c = env.db["candidats"].find_one({"email": "t@x.fr"})
    assert (c["fictif"], c["essais_illimites"], c["tel"], c["prenom"], c["nom"], c["amenagement"]) == (
        True, True, "0611223344", "Ludo", "Test", True)
    # identification immediate, essais illimites
    assert acces.essayer(env.db, "t@x.fr", "3344", "10.4.4.4", datetime.now(timezone.utc))[0] == "ok"
    assert tentative.peut_sauter(c)
    # meme adresse : mise a jour, pas de doublon
    r = _post(env.client, url, {"email": "t@x.fr", "tel": "0699887766"})
    assert r.get_json()["cree"] is False and env.db["candidats"].count_documents({"email": "t@x.fr"}) == 1
    liste = env.client.get(url).get_json()["comptes"]
    assert [(x["email"], x["tel4"], x["statut"]) for x in liste] == [("t@x.fr", "7766", "non_commence")]
    # hors campagne, hors liste par defaut
    from formation import mailer
    assert mailer.compter(env.db, "non_invites") == 1
    emails = [l["email"] for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]]
    assert emails == ["vrai@x.fr"]
    # suppression : jamais un vrai candidat
    assert _post(env.client, "/api/formation/admin/compte-test/%s/supprimer" % vrai).status_code == 404
    assert env.db["candidats"].count_documents({"_id": ObjectId(vrai)}) == 1
    _tentative(env.db, d["id"])
    r = _post(env.client, "/api/formation/admin/compte-test/%s/supprimer" % d["id"])
    assert r.get_json() == {"ok": True, "tentatives": 1}
    assert env.db["candidats"].count_documents({"email": "t@x.fr"}) == 0
    assert env.db["tentatives"].count_documents({"candidat_id": d["id"]}) == 0
    assert env.client.get(url).get_json()["comptes"] == []
    assert env.db["journal_admin"].count_documents({"action": {"$in": ["compte_test", "compte_test_supprime"]}}) == 3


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
    # liste complementaire : le creneau (de reserve) est garde ; non retenu : remis a null
    r = _post(env.client, url, {"decision": "complementaire", "creneau": "s1"})
    assert r.get_json()["creneau"] == "s1" and r.get_json()["depassement"] is False
    r = _post(env.client, url, {"decision": "non_retenu", "creneau": "s1"})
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


def test_repecher_des_non_retenus(env):
    ids = {}
    for i, (email, note, dec) in enumerate([("a@x.fr", 30, "non_retenu"), ("b@x.fr", 35, "non_retenu"),
                                             ("c@x.fr", 20, "non_retenu"), ("d@x.fr", 80, "convoque"),
                                             ("e@x.fr", 38, "non_retenu")]):
        cid = _cand(env.db, email, forms_id=i + 1)
        _tentative(env.db, cid, scores={e: note for e in store.EPREUVES})
        env.db["candidats"].update_one({"_id": ObjectId(cid)}, {"$set": {"decision": dec}})
        ids[email] = cid
    env.db["candidats"].update_one({"_id": ObjectId(ids["e@x.fr"])}, {"$set": {"dispense": True}})
    env.db["envois"].insert_one({"campagne": store.CAMPAGNE, "candidat_id": ids["b@x.fr"], "type": "refus",
                                 "statut": "envoye"})
    url = "/api/formation/admin/decisions/repecher"
    assert _post(env.client, url, {"n": 2}).get_json()["error"] == "appliquer_invalide"
    assert _post(env.client, url, {"n": 0, "appliquer": False}).get_json()["error"] == "nombre_invalide"
    r = _post(env.client, url, {"n": 2, "appliquer": False}).get_json()
    assert [(c["email"], c["refus_envoye"]) for c in r["candidats"]] == [("b@x.fr", True), ("a@x.fr", False)]
    assert r["restants"] == 1 and r["modifies"] == 0
    assert env.db["candidats"].count_documents({"decision": "complementaire"}) == 0  # apercu
    r = _post(env.client, url, {"n": 2, "appliquer": True}).get_json()
    assert r["modifies"] == 2
    c = env.db["candidats"].find_one({"email": "b@x.fr"})
    assert (c["decision"], c["creneau"]) == ("complementaire", None)
    assert env.db["candidats"].find_one({"email": "e@x.fr"})["decision"] == "non_retenu"  # dispense : jamais
    # par liste d'adresses
    r = _post(env.client, url, {"emails": "C@x.fr; d@x.fr inconnu@y.fr", "appliquer": True}).get_json()
    assert [c["email"] for c in r["candidats"]] == ["c@x.fr"] and r["modifies"] == 1
    assert r["autres"] == [{"email": "d@x.fr", "decision": "convoque"}] and r["inconnus"] == ["inconnu@y.fr"]
    assert env.db["candidats"].find_one({"email": "d@x.fr"})["decision"] == "convoque"
    assert env.db["journal_admin"].count_documents({"action": "repechage_complementaire"}) == 2
    assert _post(env.client, url, {"emails": " ", "appliquer": False}).get_json()["error"] == "emails_vides"
    # la campagne de refus ne les vise plus, celle de la liste complementaire oui
    from formation import mailer
    assert mailer.compter(env.db, "complementaire") == 3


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

    assert ligne["voeu1"] == "" and ligne["voeu2"] == ""


# --- Voeux de creneau, repartition automatique, export par creneau (02/12) -------------

def test_voeux_dans_les_lignes_la_fiche_et_les_exports(env):
    import openpyxl
    a = _cand(env.db, "a@x.fr", forms_id=17)
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$set": {"voeu1": "sam_matin", "voeu2": "aucun"}})
    _cand(env.db, "b@x.fr", forms_id=18)
    lignes = {l["email"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert (lignes["a@x.fr"]["voeu1"], lignes["a@x.fr"]["voeu2"]) == ("sam_matin", "aucun")
    assert (lignes["b@x.fr"]["voeu1"], lignes["b@x.fr"]["voeu2"]) == (None, None)
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()
    assert (d["candidat"]["voeu1"], d["candidat"]["voeu2"]) == ("sam_matin", "aucun")
    rows = list(csv.reader(io.StringIO(env.client.get("/api/formation/admin/export.csv")
                                       .get_data().decode("utf-8-sig")), delimiter=";"))
    par = {r[0]: dict(zip(EN_TETE, r)) for r in rows[1:]}
    assert par["17"]["voeu1"] == "Samedi 12 matin" and par["17"]["voeu2"] == "Aucun autre créneau"
    ws = openpyxl.load_workbook(io.BytesIO(env.client.get("/api/formation/admin/export.xlsx").get_data())).worksheets[0]
    xl = {r[0]: dict(zip(EN_TETE, r)) for r in list(ws.iter_rows(values_only=True))[1:]}
    assert xl[17]["voeu1"] == "Samedi 12 matin" and xl[18]["voeu1"] is None


def test_creneau_lie_a_un_voeu(env):
    url = "/api/formation/admin/reglages"
    r = _post(env.client, url, {"creneaux": [
        {"id": "s1", "libelle": "samedi matin", "places": 2, "voeu": "sam_matin"},
        {"id": "j1", "libelle": "janvier", "places": 2, "voeu": "janvier"},
        {"id": "x1", "libelle": "sans voeu", "places": 2, "voeu": None},
        {"id": "x2", "libelle": "voeu vide", "places": 2}]}, "put")
    assert r.status_code == 200, r.get_json()
    assert [c["voeu"] for c in r.get_json()["creneaux"]] == ["sam_matin", "janvier", None, None]
    assert [c["voeu"] for c in env.client.get(url).get_json()["creneaux"]] == ["sam_matin", "janvier", None, None]
    assert store.reglages(env.db)["creneaux"][0]["voeu"] == "sam_matin"
    # « aucun » choisi explicitement : aucune deduction du libelle
    r = _post(env.client, url, {"creneaux": [
        {"id": "s1", "libelle": "samedi 12 décembre 2026 à 8h30", "places": 2},
        {"id": "s2", "libelle": "samedi 12 décembre 2026 à 14h00", "places": 2, "voeu": "aucun"},
        {"id": "j1", "libelle": "samedi 30 janvier 2027 à 8h30", "places": 2, "voeu": "dim_am"}]}, "put")
    assert r.status_code == 200, r.get_json()
    cr = r.get_json()["creneaux"]
    assert [(c["voeu"], c["voeu_deduit"], c["voeu_effectif"]) for c in cr] == [
        (None, "sam_matin", "sam_matin"), ("aucun", "sam_am", None), ("dim_am", "janvier", "dim_am")]
    for mauvais in ("lundi", 3, True):
        r = _post(env.client, url, {"creneaux": [{"id": "s1", "libelle": "x", "places": 1, "voeu": mauvais}]}, "put")
        assert r.status_code == 400 and r.get_json()["error"] == "voeu_inconnu", mauvais
    assert len(store.reglages(env.db)["creneaux"]) == 3


CRENEAUX_VOEUX = [
    {"id": "s1", "libelle": "Samedi 12 décembre matin", "places": 2, "voeu": "sam_matin"},
    {"id": "s2", "libelle": "Samedi 12 décembre après-midi", "places": 1, "voeu": "sam_am"},
    {"id": "d2", "libelle": "Dimanche 13 décembre après-midi", "places": 3, "voeu": "dim_am"},
    {"id": "j1", "libelle": "Session de janvier", "places": 5, "voeu": "janvier"},
    {"id": "z1", "libelle": "Créneau libre", "places": 5, "voeu": None}]


def _convoque(db, email, nom, v1, v2, note=None, prenom="A", creneau=None, fictif=False, dispense=False,
              decision="convoque"):
    cid = _cand(db, email, nom=nom, prenom=prenom, forms_id=abs(hash(email)) % 100000, fictif=fictif)
    db["candidats"].update_one({"_id": ObjectId(cid)}, {"$set": {
        "voeu1": v1, "voeu2": v2, "decision": decision, "creneau": creneau, "dispense": dispense}})
    if note is not None:
        _tentative(db, cid, "terminee", scores={e: note for e in store.EPREUVES})
    return cid


def _repartition(db):
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": CRENEAUX_VOEUX}}, upsert=True)
    ids = {
        # s1 : 2 places, deja une prise par un vrai candidat -> 1 libre ; la place du fictif ne compte pas
        "deja": _convoque(db, "deja@x.fr", "Deja", "dim_am", None, 10, creneau="s1"),
        "fic": _convoque(db, "fic@x.fr", "Fictif", "sam_matin", None, 99, creneau="s1", fictif=True),
        "fic2": _convoque(db, "fic2@x.fr", "Fictif2", "sam_matin", None, 99, fictif=True),
        "a90": _convoque(db, "a90@x.fr", "Zed", "sam_matin", "sam_am", 90),
        "b80": _convoque(db, "b80@x.fr", "Yves", "sam_matin", "sam_am", 80),   # s1 plein -> s2
        "c70": _convoque(db, "c70@x.fr", "Xavier", "sam_matin", "sam_am", 70),  # s1 et s2 pleins
        "d60": _convoque(db, "d60@x.fr", "Wagner", "janvier", "aucun", 60),
        "e50": _convoque(db, "e50@x.fr", "Victor", "dim_matin", None, 50),     # aucun creneau dim_matin
        "f40": _convoque(db, "f40@x.fr", "Ursule", None, None, 40),            # sans voeu
        "sans": _convoque(db, "sans@x.fr", "Albert", "sam_matin", "dim_am", None),  # sans score : a la fin
        "comp": _convoque(db, "comp@x.fr", "Comp", "sam_matin", None, 95, decision="complementaire"),
        "disp": _convoque(db, "disp@x.fr", "Disp", "sam_matin", None, 95, decision=None, dispense=True),
    }
    return ids


def test_repartir_par_score_apercu_puis_appliquer(env):
    ids = _repartition(env.db)
    url = "/api/formation/admin/creneaux/repartir"
    r = _post(env.client, url, {"ordre": "score", "appliquer": False, "complementaires": False})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["appliquer"] is False and d["ordre"] == "score" and d["complementaires"] is None
    par = {c["id"]: c for c in d["creneaux"]}
    assert (par["s1"]["avant"], par["s1"]["ajoutes"], par["s1"]["places"]) == (1, 1, 2)
    assert (par["s1"]["voeu1"], par["s1"]["voeu2"], par["s1"]["forces"]) == (1, 0, 0)
    assert (par["s2"]["avant"], par["s2"]["ajoutes"], par["s2"]["voeu2"]) == (0, 1, 1)   # b80
    # d2 : sans (2e voeu dim_am), puis c70 et e50 forces (s1, s2 pleins : premier creneau libre)
    assert (par["d2"]["ajoutes"], par["d2"]["voeu2"], par["d2"]["forces"]) == (3, 1, 2)
    assert (par["j1"]["ajoutes"], par["j1"]["voeu1"], par["j1"]["forces"]) == (2, 1, 1)  # d60, f40 force
    assert par["z1"]["ajoutes"] == 0 and par["s1"]["voeu"] == "sam_matin"
    assert d["places"] == 7 and d["candidats"] == 7 and d["non_places"] == []
    forces = {x["id"]: x for x in d["forces"]}
    assert set(forces) == {ids["c70"], ids["e50"], ids["f40"]}
    assert forces[ids["c70"]]["creneau"] == "d2" and forces[ids["c70"]]["voeu1"] == "sam_matin"
    assert forces[ids["c70"]]["creneau_libelle"] == "Dimanche 13 décembre après-midi"
    assert forces[ids["f40"]]["creneau"] == "j1" and forces[ids["c70"]]["nom"] == "Xavier"
    assert forces[ids["c70"]]["final"] == 70
    # apercu : rien n'est ecrit
    assert env.db["candidats"].count_documents({"creneau": {"$ne": None}}) == 2
    assert env.db["journal_admin"].count_documents({"action": "repartition_creneaux"}) == 0
    r = _post(env.client, url, {"ordre": "score", "appliquer": True, "complementaires": False}).get_json()
    assert r["appliquer"] is True and r["places"] == 7
    docs = {k: env.db["candidats"].find_one({"_id": ObjectId(v)}) for k, v in ids.items()}
    cr = {k: c.get("creneau") for k, c in docs.items()}
    assert cr == {"deja": "s1", "fic": "s1", "fic2": None, "a90": "s1", "b80": "s2", "c70": "d2",
                  "d60": "j1", "e50": "d2", "f40": "j1", "sans": "d2", "comp": None, "disp": None}
    assert {k for k, c in docs.items() if c.get("creneau_force") is True} == {"c70", "e50", "f40"}
    assert docs["a90"]["creneau_force"] is False and docs["sans"]["creneau_force"] is False
    j = env.db["journal_admin"].find_one({"action": "repartition_creneaux"})
    assert j["auteur"] == "doa@aco.fr" and j["details"]["ordre"] == "score" and j["details"]["places"] == 7
    assert j["details"]["forces"] == 3
    # deuxieme passage : jamais de reattribution
    r = _post(env.client, url, {"ordre": "score", "appliquer": True, "complementaires": False}).get_json()
    assert r["places"] == 0 and r["candidats"] == 0
    assert {c["id"]: c["avant"] for c in r["creneaux"]}["s1"] == 2


def test_repartir_par_ordre_alphabetique(env):
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": [
        {"id": "s1", "libelle": "Samedi matin", "places": 1, "voeu": "sam_matin"}]}}, upsert=True)
    a = _convoque(env.db, "a@x.fr", "Martin", "sam_matin", None, 20, prenom="Zoé")
    b = _convoque(env.db, "b@x.fr", "Martin", "sam_matin", None, 90, prenom="Anne")
    c = _convoque(env.db, "c@x.fr", "Abel", "sam_matin", None, None)   # sans score : a la fin
    r = _post(env.client, "/api/formation/admin/creneaux/repartir", {"ordre": "alpha", "appliquer": True}).get_json()
    assert r["places"] == 1
    assert env.db["candidats"].find_one({"_id": ObjectId(b)})["creneau"] == "s1"
    assert [x["id"] for x in r["non_places"]] == [a, c]
    assert [x["motif"] for x in r["non_places"]] == ["complet", "complet"]
    r = _post(env.client, "/api/formation/admin/creneaux/repartir", {"ordre": "score", "appliquer": False}).get_json()
    assert r["places"] == 0


def test_repartir_parametres_et_csrf(env):
    url = "/api/formation/admin/creneaux/repartir"
    for corps in ({"ordre": "hasard", "appliquer": False}, {"ordre": "score", "appliquer": "oui"}, {},
                  {"ordre": "score", "appliquer": False, "complementaires": "oui"}):
        assert _post(env.client, url, corps).status_code == 400, corps
    assert env.client.post(url, json={"ordre": "score", "appliquer": True}).status_code == 400  # sans CSRF
    r = _post(env.client, url, {"ordre": "score", "appliquer": False})
    assert r.status_code == 400 and r.get_json()["error"] == "aucun_creneau"


def test_export_par_creneau(env):
    import openpyxl
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": [
        {"id": "s1", "libelle": "Samedi 12/12 [matin] : 8 h 15 à 11 h 50, accueil Porte Est", "places": 3, "voeu": "sam_matin"},
        {"id": "s2", "libelle": "Samedi 12/12 [matin] : 8 h 15 à 11 h 50, accueil Porte Ouest", "places": 2},
        {"id": "s3", "libelle": "Sans créneau", "places": 2}]}}, upsert=True)
    _convoque(env.db, "z@x.fr", "Zola", "sam_matin", "dim_am", 55, creneau="s1")
    _convoque(env.db, "f@x.fr", "=HYPERLINK(1)", "sam_matin", None, 40, creneau="s1")
    _convoque(env.db, "fic@x.fr", "Fictif", "sam_matin", None, 99, creneau="s1", fictif=True)
    n = _convoque(env.db, "n@x.fr", "Nemo", "dim_am", None, 70)
    env.db["candidats"].update_one({"_id": ObjectId(n)}, {"$set": {"tel": None, "tel_saisi": "06 12"}})
    _convoque(env.db, "c1@x.fr", "Comp1", "sam_am", None, 30, decision="complementaire")
    _convoque(env.db, "c2@x.fr", "Comp2", "janvier", "aucun", 45, decision="complementaire")
    _convoque(env.db, "v@x.fr", "Valide", "dim_matin", None, None, decision=None, dispense=True)
    _convoque(env.db, "r@x.fr", "Refus", "sam_matin", None, 10, decision="non_retenu")
    r = env.client.get("/api/formation/admin/export/creneaux.xlsx")
    assert r.status_code == 200 and "spreadsheetml" in r.headers["Content-Type"]
    assert "attachment" in r.headers["Content-Disposition"]
    wb = openpyxl.load_workbook(io.BytesIO(r.get_data()))
    noms = wb.sheetnames
    assert len(noms) == 6 and len(set(n.lower() for n in noms)) == 6
    assert noms[3:] == ["Sans créneau", "Liste complémentaire", "Validés d'office"]
    for nom in noms:
        assert len(nom) <= 31 and not any(ch in nom for ch in "[]:*?/\\")
    ws = wb[noms[0]]
    assert ws["A1"].value.startswith("Samedi 12/12 [matin]") and ws["A1"].font.bold
    assert ws["A2"].value == "2 / 3 places"
    rows = list(ws.iter_rows(min_row=4, values_only=True))
    assert list(rows[0]) == ["Nom", "Prénom", "Mobile", "E-mail", "Score test", "Score dossier", "Score final", "Vœu 1", "Vœu 2", "Hors vœux", "Laissez-passer", "Émargement"]
    assert [x[0] for x in rows[1:3]] == ["=HYPERLINK(1)", "Zola"]
    # score test 55, pas de score de dossier : le score final vaut le test
    assert rows[2][2:9] == ("0612345678", "z@x.fr", 55, None, 55, "Samedi 12 matin", "Dimanche 13 après-midi")
    assert rows[2][9] is None and rows[2][10] is None
    assert ws.cell(row=5, column=1).data_type == "s"   # jamais une formule
    assert ws.freeze_panes == "A5"
    assert wb[noms[1]]["A2"].value == "0 / 2 places" and wb[noms[2]]["A2"].value == "0 / 2 places"
    sc = list(wb["Sans créneau"].iter_rows(min_row=4, values_only=True))
    assert [x[0] for x in sc[1:]] == ["Nemo"] and sc[1][2] == "06 12"
    lc = list(wb["Liste complémentaire"].iter_rows(min_row=4, values_only=True))
    assert [x[1] for x in lc[1:]] == ["Comp2", "Comp1"]   # score decroissant
    assert lc[0][0] == "Rang" and lc[1][0] == 1 and lc[1][8] == "Session de janvier"
    assert lc[0][10:12] == ("Créneau de réserve", "Hors vœux") and lc[1][10] is None
    vo = list(wb["Validés d'office"].iter_rows(min_row=4, values_only=True))
    assert [x[0] for x in vo[1:]] == ["Valide"]


def test_repartir_sur_les_creneaux_de_production_sans_voeu_explicite(env):
    """Les 8 creneaux saisis en production (texte seul, 18 places) : voeu deduit du libelle ;
    plusieurs creneaux du meme voeu (janvier) : le premier se remplit, puis le suivant."""
    LIBELLES_PROD = ["samedi 12 décembre 2026 à 8h30", "samedi 12 décembre 2026 à 14h00",
                     "dimanche 13 décembre 2026 à 8h30", "dimanche 13 décembre 2026 à 14h00",
                     "samedi 30 janvier 2027 à 8h30", "samedi 30 janvier 2027 à 14h00",
                     "dimanche 31 janvier 2027 à 8h30", "dimanche 31 janvier 2027 à 14h00"]
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": [
        {"id": "c%d" % i, "libelle": l, "places": 18} for i, l in enumerate(LIBELLES_PROD)]}}, upsert=True)
    for i in range(20):
        _convoque(env.db, "j%02d@x.fr" % i, "J%02d" % i, "janvier", "aucun", 100 - i)
    _convoque(env.db, "s@x.fr", "Sam", "sam_am", None, 50)
    _convoque(env.db, "d@x.fr", "Dim", "dim_matin", "sam_matin", 40)
    g = env.client.get("/api/formation/admin/reglages").get_json()["creneaux"]
    assert [c["voeu_effectif"] for c in g] == ["sam_matin", "sam_am", "dim_matin", "dim_am"] + ["janvier"] * 4
    r = _post(env.client, "/api/formation/admin/creneaux/repartir", {"ordre": "score", "appliquer": True}).get_json()
    aj = {c["id"]: c["ajoutes"] for c in r["creneaux"]}
    assert aj == {"c0": 0, "c1": 1, "c2": 1, "c3": 0, "c4": 18, "c5": 2, "c6": 0, "c7": 0}
    assert r["creneaux"][4]["voeu"] == "janvier" and r["non_places"] == []
    assert env.db["candidats"].find_one({"email": "j00@x.fr"})["creneau"] == "c4"
    assert env.db["candidats"].find_one({"email": "j19@x.fr"})["creneau"] == "c5"


# --- Repartition forcee, reserve des listes complementaires (03/12) ---------------------

LIBELLES_PROD = ["samedi 12 décembre 2026 à 8h30", "samedi 12 décembre 2026 à 14h00",
                 "dimanche 13 décembre 2026 à 8h30", "dimanche 13 décembre 2026 à 14h00",
                 "samedi 30 janvier 2027 à 8h30", "samedi 30 janvier 2027 à 14h00",
                 "dimanche 31 janvier 2027 à 8h30", "dimanche 31 janvier 2027 à 14h00"]


def _creneaux_prod(db, places=2, reserve=None):
    cr = []
    for i, l in enumerate(LIBELLES_PROD):
        c = {"id": "c%d" % i, "libelle": l, "places": places}
        if reserve is not None:
            c["reserve"] = reserve
        cr.append(c)
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": cr}}, upsert=True)


def test_decision_creneau_de_reserve_et_creneau_force(env):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    url = "/api/formation/admin/candidat/%s/decision" % a
    r = _post(env.client, url, {"decision": "complementaire", "creneau": "d1"})
    assert r.status_code == 200 and r.get_json()["creneau"] == "d1"
    # liste complementaire -> liste initiale sans creneau precise : il garde son creneau
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$set": {"creneau_force": True}})
    r = _post(env.client, url, {"decision": "convoque"})
    c = env.db["candidats"].find_one({"_id": ObjectId(a)})
    assert r.get_json()["creneau"] == "d1" and c["decision"] == "convoque" and c["creneau"] == "d1"
    assert c["creneau_force"] is True        # meme creneau : la marque « hors voeux » reste
    # attribution manuelle d'un autre creneau : creneau_force remis a false
    _post(env.client, url, {"decision": "convoque", "creneau": "s1"})
    c = env.db["candidats"].find_one({"_id": ObjectId(a)})
    assert c["creneau"] == "s1" and c["creneau_force"] is False
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$set": {"creneau_force": True}})
    _post(env.client, url, {"decision": "convoque", "creneau": None})
    c = env.db["candidats"].find_one({"_id": ObjectId(a)})
    assert c["creneau"] is None and c["creneau_force"] is False
    r = _post(env.client, url, {"decision": "complementaire", "creneau": "zz"})
    assert r.status_code == 400 and r.get_json()["error"] == "creneau_inconnu"
    # sans decision : creneau remis a null
    _post(env.client, url, {"decision": "complementaire", "creneau": "s1"})
    assert _post(env.client, url, {"decision": None, "creneau": "s1"}).get_json()["creneau"] is None
    # la ligne et la fiche portent creneau_force
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$set": {
        "decision": "complementaire", "creneau": "s1", "creneau_force": True}})
    l = env.client.get("/api/formation/admin/candidats").get_json()["candidats"][0]
    assert l["creneau_force"] is True and l["creneau_libelle"].startswith("samedi")
    d = env.client.get("/api/formation/admin/tentative/%s" % a).get_json()
    assert d["candidat"]["creneau_force"] is True
    # decompte : les complementaires comptent en reserve, pas dans les places
    assert [(x["id"], x["attribues"], x["reserve_attribuee"], x["reserve"]) for x in d["creneaux"]] == [
        ("s1", 0, 1, 6), ("d1", 0, 0, 6)]


def test_reserve_dans_les_reglages(env):
    url = "/api/formation/admin/reglages"
    r = _post(env.client, url, {"creneaux": [
        {"id": "s1", "libelle": "samedi 12 décembre 2026 à 8h30", "places": 18, "reserve": 4},
        {"id": "s2", "libelle": "samedi 12 décembre 2026 à 14h00", "places": 18, "reserve": 0},
        {"id": "s3", "libelle": "dimanche 13 décembre 2026 à 8h30", "places": 18}]}, "put")
    assert r.status_code == 200, r.get_json()
    assert [c["reserve"] for c in r.get_json()["creneaux"]] == [4, 0, 6]
    assert [c["reserve"] for c in store.reglages(env.db)["creneaux"]] == [4, 0, 6]
    g = env.client.get(url).get_json()["creneaux"]
    assert [(c["reserve"], c["reserve_attribuee"]) for c in g] == [(4, 0), (0, 0), (6, 0)]
    for mauvais in (-1, True, 1.5, "3", 10001):
        r = _post(env.client, url, {"creneaux": [{"id": "s1", "libelle": "x", "places": 1, "reserve": mauvais}]}, "put")
        assert r.status_code == 400 and r.get_json()["error"] == "creneaux_invalides", mauvais
    # creneau sans champ reserve (saisi avant le 03/12) : 6 par defaut
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": [
        {"id": "s1", "libelle": "samedi", "places": 18}]}})
    assert env.client.get(url).get_json()["creneaux"][0]["reserve"] == 6
    # un creneau de reserve attribue ne se supprime pas
    a = _cand(env.db, "a@x.fr")
    _post(env.client, "/api/formation/admin/candidat/%s/decision" % a, {"decision": "complementaire", "creneau": "s1"})
    r = _post(env.client, url, {"creneaux": []}, "put")
    assert r.status_code == 400 and r.get_json()["error"] == "creneau_utilise"


def test_repartir_force_sur_les_creneaux_de_production(env):
    """Vœu 1, vœu 2, puis place forcee sur le premier creneau libre dans l'ordre des
    reglages (autres dates de decembre d'abord, puis janvier). Jamais au-dela des places."""
    _creneaux_prod(env.db, places=2)
    ids = {}
    for i, note in enumerate([100, 99, 98, 97, 96, 95]):
        ids["s%d" % note] = _convoque(env.db, "s%d@x.fr" % note, "S%d" % note, "sam_matin", "aucun", note)
    ids["v2"] = _convoque(env.db, "v2@x.fr", "V2", "sam_matin", "dim_matin", 90)
    ids["sam_am"] = _convoque(env.db, "am@x.fr", "Am", "sam_am", None, 50)
    for note in range(80, 73, -1):
        ids["j%d" % note] = _convoque(env.db, "j%d@x.fr" % note, "J%d" % note, "janvier", "aucun", note)
    ids["n40"] = _convoque(env.db, "n40@x.fr", "N40", None, None, 40)
    ids["n30"] = _convoque(env.db, "n30@x.fr", "N30", None, None, 30)
    url = "/api/formation/admin/creneaux/repartir"
    r = _post(env.client, url, {"ordre": "score", "appliquer": True})
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    par = {c["id"]: (c["ajoutes"], c["voeu1"], c["voeu2"], c["forces"]) for c in d["creneaux"]}
    assert par == {"c0": (2, 2, 0, 0), "c1": (2, 1, 0, 1), "c2": (2, 0, 1, 1), "c3": (2, 0, 0, 2),
                   "c4": (2, 2, 0, 0), "c5": (2, 2, 0, 0), "c6": (2, 2, 0, 0), "c7": (2, 1, 0, 1)}
    assert d["places"] == 16 and d["candidats"] == 17
    cr = {k: env.db["candidats"].find_one({"_id": ObjectId(v)}) for k, v in ids.items()}
    assert [cr[k]["creneau"] for k in ("s100", "s99", "s98", "s97", "s96", "s95")] == ["c0", "c0", "c1", "c2", "c3", "c3"]
    assert cr["v2"]["creneau"] == "c2" and cr["v2"]["creneau_force"] is False
    assert cr["n40"]["creneau"] == "c7" and cr["n40"]["creneau_force"] is True
    assert [x["id"] for x in d["forces"]] == [ids[k] for k in ("s98", "s97", "s96", "s95", "n40")]
    assert d["forces"][0]["creneau_libelle"] == "samedi 12 décembre 2026 à 14h00"
    assert d["forces"][0]["voeu1"] == "sam_matin" and d["forces"][0]["voeu2"] == "aucun"
    assert [(x["id"], x["motif"]) for x in d["non_places"]] == [(ids["n30"], "complet")]
    for c in d["creneaux"]:
        assert c["avant"] + c["ajoutes"] <= c["places"]


def test_repartir_janvier_jamais_force_en_decembre(env):
    """1er vœu janvier : vœu 1, vœu 2, puis seulement un creneau de janvier ; sinon non place
    (janvier_complet) meme s'il reste de la place en decembre."""
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": [
        {"id": "s1", "libelle": LIBELLES_PROD[0], "places": 5},
        {"id": "j1", "libelle": LIBELLES_PROD[4], "places": 1},
        {"id": "j2", "libelle": "Session de rattrapage", "places": 3}]}}, upsert=True)
    a = _convoque(env.db, "a@x.fr", "A", "janvier", "aucun", 90)
    b = _convoque(env.db, "b@x.fr", "B", "janvier", None, 80)
    c = _convoque(env.db, "c@x.fr", "C", "janvier", "sam_matin", 70)   # 2e voeu decembre : permis
    r = _post(env.client, "/api/formation/admin/creneaux/repartir", {"ordre": "score", "appliquer": True}).get_json()
    assert env.db["candidats"].find_one({"_id": ObjectId(a)})["creneau"] == "j1"
    assert env.db["candidats"].find_one({"_id": ObjectId(b)})["creneau"] is None
    cc = env.db["candidats"].find_one({"_id": ObjectId(c)})
    assert cc["creneau"] == "s1" and cc["creneau_force"] is False
    assert [(x["id"], x["motif"]) for x in r["non_places"]] == [(b, "janvier_complet")]
    assert r["forces"] == []


def test_repartir_la_liste_complementaire_en_reserve(env):
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": [
        {"id": "c0", "libelle": LIBELLES_PROD[0], "places": 1, "reserve": 1},
        {"id": "c1", "libelle": LIBELLES_PROD[1], "places": 1, "reserve": 2},
        {"id": "c4", "libelle": LIBELLES_PROD[4], "places": 1, "reserve": 1}]}}, upsert=True)
    conv = _convoque(env.db, "conv@x.fr", "Conv", "sam_matin", None, 90)
    k = {}
    # ordre alpha demande : la liste complementaire reste traitee par score final decroissant
    for cle, nom, v1, v2, note in (("k1", "Zz", "sam_matin", "aucun", 70), ("k2", "Yy", "sam_matin", "sam_am", 65),
                                   ("k3", "Xx", "janvier", None, 60), ("k4", "Ww", "janvier", "aucun", 55),
                                   ("k5", "Vv", None, None, 50), ("k6", "Aa", "sam_matin", None, 45)):
        k[cle] = _convoque(env.db, cle + "@x.fr", nom, v1, v2, note, decision="complementaire")
    _convoque(env.db, "kf@x.fr", "Fictif", "sam_matin", None, 99, decision="complementaire", fictif=True)
    kd = _convoque(env.db, "kd@x.fr", "Dispense", "sam_matin", None, 99, decision="complementaire", dispense=True)
    url = "/api/formation/admin/creneaux/repartir"
    r = _post(env.client, url, {"ordre": "alpha", "appliquer": False}).get_json()
    assert r["places"] == 1 and {c["id"]: c["ajoutes"] for c in r["creneaux"]}["c0"] == 1
    lc = r["complementaires"]
    assert lc["candidats"] == 6 and lc["places"] == 4
    par = {c["id"]: c for c in lc["creneaux"]}
    assert (par["c0"]["reserve"], par["c0"]["avant"], par["c0"]["ajoutes"], par["c0"]["voeu1"]) == (1, 0, 1, 1)
    assert (par["c1"]["reserve"], par["c1"]["ajoutes"], par["c1"]["voeu2"], par["c1"]["forces"]) == (2, 2, 1, 1)
    assert (par["c4"]["ajoutes"], par["c4"]["voeu1"]) == (1, 1)
    assert [x["id"] for x in lc["forces"]] == [k["k5"]] and lc["forces"][0]["creneau"] == "c1"
    assert [(x["id"], x["motif"]) for x in lc["non_places"]] == [(k["k4"], "janvier_complet"), (k["k6"], "complet")]
    assert env.db["candidats"].count_documents({"decision": "complementaire", "creneau": {"$ne": None}}) == 0
    r = _post(env.client, url, {"ordre": "alpha", "appliquer": True}).get_json()
    assert r["complementaires"]["places"] == 4
    cr = {c: env.db["candidats"].find_one({"_id": ObjectId(v)}) for c, v in k.items()}
    assert {c: x.get("creneau") for c, x in cr.items()} == {
        "k1": "c0", "k2": "c1", "k3": "c4", "k4": None, "k5": "c1", "k6": None}
    assert cr["k5"]["creneau_force"] is True and cr["k1"]["creneau_force"] is False
    assert cr["k1"]["decision"] == "complementaire"
    assert env.db["candidats"].find_one({"_id": ObjectId(conv)})["creneau"] == "c0"
    assert env.db["candidats"].find_one({"_id": ObjectId(kd)}).get("creneau") is None
    j = env.db["journal_admin"].find_one({"action": "repartition_creneaux"})
    assert j["details"]["complementaires"]["places"] == 4
    # decompte des reglages : places (convoques) et reserve (complementaires) separees
    g = {c["id"]: c for c in env.client.get("/api/formation/admin/reglages").get_json()["creneaux"]}
    assert (g["c0"]["attribues"], g["c0"]["reserve_attribuee"]) == (1, 1)
    assert (g["c1"]["attribues"], g["c1"]["reserve_attribuee"]) == (0, 2)


def test_repartir_sans_la_liste_complementaire(env):
    _creneaux_prod(env.db, places=2)
    _convoque(env.db, "k@x.fr", "K", "sam_matin", None, 70, decision="complementaire")
    r = _post(env.client, "/api/formation/admin/creneaux/repartir",
              {"ordre": "score", "appliquer": True, "complementaires": False}).get_json()
    assert r["complementaires"] is None
    assert env.db["candidats"].find_one({"email": "k@x.fr"}).get("creneau") is None


def test_export_par_creneau_avec_la_reserve(env):
    import openpyxl
    _creneaux_prod(env.db, places=3, reserve=2)
    _convoque(env.db, "a@x.fr", "Alpha", "sam_matin", None, 60, creneau="c0")
    f = _convoque(env.db, "b@x.fr", "Beta", "dim_am", None, 50, creneau="c0")
    env.db["candidats"].update_one({"_id": ObjectId(f)}, {"$set": {"creneau_force": True}})
    _convoque(env.db, "k1@x.fr", "Kilo", "sam_matin", None, 40, creneau="c0", decision="complementaire")
    k2 = _convoque(env.db, "k2@x.fr", "Lima", "dim_am", None, 45, creneau="c0", decision="complementaire")
    env.db["candidats"].update_one({"_id": ObjectId(k2)}, {"$set": {"creneau_force": True, "tel": "0699999999"}})
    _convoque(env.db, "k3@x.fr", "Mike", "sam_am", None, 44, decision="complementaire")
    wb = openpyxl.load_workbook(io.BytesIO(env.client.get("/api/formation/admin/export/creneaux.xlsx").get_data()))
    ws = wb[wb.sheetnames[0]]
    assert ws["A2"].value == "2 / 3 places"
    rows = list(ws.iter_rows(min_row=4, values_only=True))
    assert [x[0] for x in rows[1:3]] == ["Alpha", "Beta"]
    assert rows[1][9] is None and rows[2][9] == "oui"
    i = [n for n, x in enumerate(rows) if x[0] == "Liste complémentaire (à appeler en cas de désistement)"]
    assert len(i) == 1
    i = i[0]
    assert rows[i][1] == "2 / 2 en réserve"
    assert list(rows[i + 1][:4]) == ["Rang", "Nom", "Prénom", "Mobile"] and rows[i + 1][10] == "Hors vœux"
    assert [x[:4] for x in rows[i + 2:i + 4]] == [(1, "Lima", "A", "0699999999"), (2, "Kilo", "A", "0612345678")]
    assert rows[i + 2][10] == "oui" and rows[i + 3][10] is None
    assert len(rows) == i + 4
    # creneau sans reserve : section presente, vide
    rows2 = list(wb[wb.sheetnames[1]].iter_rows(min_row=4, values_only=True))
    assert any(x[0] == "Liste complémentaire (à appeler en cas de désistement)" and x[1] == "0 / 2 en réserve" for x in rows2)
    lc = list(wb["Liste complémentaire"].iter_rows(min_row=4, values_only=True))
    assert [(x[1], x[10], x[11]) for x in lc[1:]] == [
        ("Lima", LIBELLES_PROD[0], "oui"), ("Mike", None, None), ("Kilo", LIBELLES_PROD[0], None)]
