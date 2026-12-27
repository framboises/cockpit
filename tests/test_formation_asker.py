"""Laissez-passer Asker des convoques a la selection (formation/asker_pont.py,
formation/laissez_passer.py, routes /api/formation/admin/asker/*). Contrat :
docs/integrations/asker-formation.md. Asker n'est jamais appele : `requests.request`
est remplace par un faux Asker en memoire. Saute sans MongoDB local."""
import csv
import io
import json
import logging
import os
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
import requests
from bson import ObjectId
from flask import Flask, request
from flask_wtf.csrf import CSRFProtect, generate_csrf
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from formation import asker_pont, laissez_passer, mailer, store

SECRET = "s" * 40
JETON = "jeton-portail-de-l-admin"
PREFIXE = "http://127.0.0.1:4007/api/v2/visiteurs/cockpit"


# --- Faux Asker ------------------------------------------------------------------

class FausseReponse:
    def __init__(self, statut, corps, entetes=None):
        self.status_code = statut
        self._brut = corps if isinstance(corps, bytes) else json.dumps(corps).encode("utf-8")
        self.headers = dict({"Content-Type": "application/json"}, **(entetes or {}))

    def iter_content(self, chunk_size=65536):
        for i in range(0, len(self._brut), chunk_size):
            yield self._brut[i:i + chunk_size]

    def close(self):
        pass


class FauxAsker:
    """Visites en memoire, comportement du contrat (PUT idempotent, retraits, etats)."""

    def __init__(self):
        self.appels = []
        self.visites = {}        # reference -> {statut, visiteurs: {ref: {...}}}
        self.statut = "planifiee"
        self.panne = None        # exception levee a chaque appel
        self.erreur = None       # (statut, corps) rendu a chaque appel

    def __call__(self, methode, url, **kw):
        self.appels.append(dict(kw, methode=methode, url=url))
        if self.panne:
            raise self.panne
        if self.erreur:
            return FausseReponse(*self.erreur)
        chemin = url[len(PREFIXE):]
        if methode == "GET" and chemin == "/referentiel":
            return FausseReponse(200, {
                "sites": [{"id": "site1", "nom": "Circuit"}],
                "postes": [{"id": "p1", "siteId": "site1", "nom": "Porte Est", "parDefaut": True}],
                "lieux": [{"id": "l1", "siteId": "site1", "nom": "PC Organisation",
                           "parkings": [{"cle": "P7", "nom": "Parking P7"}], "parkingParDefaut": "P7"}]})
        if methode == "PUT" and chemin.startswith("/visites/"):
            ref = chemin[len("/visites/"):]
            corps = kw["json"]
            v = self.visites.setdefault(ref, {"statut": self.statut, "visiteurs": {}, "id": "v-" + ref})
            v["statut"] = self.statut
            refs = [x["reference"] for x in corps["visiteurs"]]
            for x in corps["visiteurs"]:
                p = v["visiteurs"].setdefault(x["reference"], {"etat": "invitee",
                                                               "participationId": "part-" + x["reference"]})
                if p["etat"] == "retiree":
                    p["etat"] = "invitee"
            for r, p in v["visiteurs"].items():
                if r not in refs:
                    p["etat"] = "retiree"
            return FausseReponse(200, self._visite(ref, liens=True))
        if methode == "GET" and chemin.startswith("/visites/"):
            ref = chemin[len("/visites/"):]
            if ref not in self.visites:
                return FausseReponse(404, {"erreur": {"code": "INTROUVABLE", "message": "Visite inconnue"}})
            return FausseReponse(200, self._visite(ref, liens=True))
        if methode == "GET" and chemin == "/etats":
            refs = kw["params"]["references"].split(",")
            assert len(refs) <= 50
            return FausseReponse(200, {"visites": {r: self._visite(r, liens=False) for r in refs if r in self.visites}})
        return FausseReponse(404, {"erreur": {"code": "INTROUVABLE", "message": "route"}})

    def _visite(self, ref, liens):
        v = self.visites[ref]
        out = []
        for r, p in v["visiteurs"].items():
            x = {"reference": r, "etat": p["etat"]}
            if liens:
                x.update(participationId=p["participationId"], lien="https://asker.test/v#" + r)
            else:
                x["maj"] = "2026-12-12T07:45:00Z"
            out.append(x)
        return {"visiteId": v["id"], "statut": v["statut"], "visiteurs": out}

    def poser_etat(self, ref, candidat_id, etat):
        self.visites[ref]["visiteurs"][candidat_id]["etat"] = etat

    def puts(self):
        return [a for a in self.appels if a["methode"] == "PUT"]


@pytest.fixture
def asker(monkeypatch):
    f = FauxAsker()
    monkeypatch.setattr(asker_pont.requests, "request", f)
    monkeypatch.setenv("COCKPIT_PONT_SECRET_ASKER", SECRET)
    monkeypatch.delenv("COCKPIT_PONT_URL_ASKER", raising=False)
    return f


# --- Base et application -------------------------------------------------------------

@pytest.fixture(autouse=True)
def faux_smtp(monkeypatch):
    import smtplib

    class Refus:
        def __init__(self, *a, **k):
            raise AssertionError("aucun e-mail reel dans les tests")
    monkeypatch.setattr(smtplib, "SMTP", Refus)


@pytest.fixture
def db():
    try:
        client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1500)
        client.server_info()
    except PyMongoError:
        pytest.skip("MongoDB local indisponible")
    name = "titan_test_formation_asker_%d" % os.getpid()
    client.drop_database(name)
    d = client[name]
    store.ensure_indexes(d)
    store.set_db_for_tests(d)
    yield d
    store.set_db_for_tests(None)
    client.drop_database(name)


@pytest.fixture
def env(db, monkeypatch):
    fake = types.ModuleType("app")

    def role_required(role):
        def deco(f):
            def w(*a, **k):
                request.user_payload = {"email": "doa@aco.fr"}
                return f(*a, **k)
            return w
        return deco
    fake.role_required = role_required
    monkeypatch.setitem(sys.modules, "app", fake)
    from formation import formation_admin_bp
    a = Flask("formation_asker_test")
    a.config.update(SECRET_KEY="t", WTF_CSRF_ENABLED=True, TESTING=True)
    CSRFProtect(a)
    a.register_blueprint(formation_admin_bp)

    @a.get("/jeton")
    def jeton():
        return generate_csrf()
    c = a.test_client()
    c.jeton = c.get("/jeton").get_data(as_text=True)
    return types.SimpleNamespace(client=c, db=db, app=a)


def _post(c, chemin, data=None, methode="post", portail=True):
    if portail:
        c.set_cookie("access_token", JETON)
    else:
        c.delete_cookie("access_token")
    return getattr(c, methode)("/api/formation/admin" + chemin, json=data or {},
                               headers={"X-CSRFToken": c.jeton})


LIEUX = {"site_id": "site1", "poste_ids": ["p1"], "lieu_id": "l1", "parking_cle": "P7"}
CRENEAUX = [
    {"id": "s1", "libelle": "samedi 12 décembre 2026 à 8h30", "places": 10, "reserve": 6,
     "du": "2026-12-12", "de": "08:30", "a": "12:30", "asker": dict(LIEUX)},
    {"id": "s2", "libelle": "samedi 12 décembre 2026 à 14h00", "places": 10, "reserve": 6,
     "du": "2026-12-12", "de": "14:00", "a": "18:00",
     "asker": {"site_id": "site1", "poste_ids": [], "lieu_id": None, "parking_cle": None}},
    {"id": "d1", "libelle": "dimanche 13 décembre 2026 à 8h30", "places": 10, "reserve": 6,
     "du": "2026-12-13", "de": "08:30", "a": "12:30", "asker": dict(LIEUX)},
]
REF_S1 = store.CAMPAGNE + ":s1"
REF_D1 = store.CAMPAGNE + ":d1"


def _creneaux(db, creneaux=None):
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"creneaux": creneaux or CRENEAUX}}, upsert=True)


def _cand(db, email, nom="Martin", prenom="Alice", decision="convoque", creneau="s1", tel="0612345678",
          note=None, dossier=None, **autres):
    doc = dict({"campagne": store.CAMPAGNE, "email": email, "nom": nom, "prenom": prenom,
                "tel": tel, "tel4": (tel or "0000")[-4:], "fictif": False, "decision": decision,
                "creneau": creneau, "score_dossier": dossier}, **autres)
    cid = str(db["candidats"].insert_one(doc).inserted_id)
    if note is not None:
        debut = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
        db["tentatives"].insert_one({
            "campagne": store.CAMPAGNE, "candidat_id": cid, "statut": "terminee", "debut": debut,
            "fin": debut + timedelta(minutes=20), "coef": 1.0, "reprises": 0,
            "epreuves": {e: {"etat": "terminee", "score": note, "actions": [], "drapeaux": []}
                         for e in store.EPREUVES}})
    return cid


def _c(db, cid):
    return db["candidats"].find_one({"_id": ObjectId(cid)})


# --- Client du contrat (asker_pont) ------------------------------------------------------------

def test_non_configure(monkeypatch, env, asker):
    monkeypatch.delenv("COCKPIT_PONT_SECRET_ASKER")
    assert asker_pont.configure() is False
    with pytest.raises(asker_pont.AskerNonConfigure):
        asker_pont.referentiel(JETON)
    monkeypatch.setenv("COCKPIT_PONT_SECRET_ASKER", "trop-court")
    assert asker_pont.configure() is False
    with pytest.raises(asker_pont.AskerNonConfigure):
        asker_pont.etats([REF_S1])
    assert asker.appels == []
    etat = env.client.get("/api/formation/admin/asker/etat").get_json()
    assert etat["ok"] and etat["configure"] is False
    r = env.client.get("/api/formation/admin/asker/referentiel")
    assert r.status_code == 503 and r.get_json()["error"] == "asker_non_configure"
    assert _post(env.client, "/asker/synchroniser").status_code == 503
    assert laissez_passer.demarrer_actualisation(env.db) is False
    monkeypatch.setenv("COCKPIT_PONT_SECRET_ASKER", SECRET)
    monkeypatch.setenv("COCKPIT_PONT_URL_ASKER", "ftp://127.0.0.1")
    assert asker_pont.configure() is False


def test_entetes_exacts_et_auth_relayee(env, asker):
    env.client.set_cookie("access_token", JETON)
    r = env.client.get("/api/formation/admin/asker/referentiel")
    assert r.status_code == 200, r.get_json()
    d = r.get_json()
    assert d["ok"] and d["sites"][0]["id"] == "site1" and d["lieux"][0]["parkings"][0]["cle"] == "P7"
    a = asker.appels[0]
    assert a["methode"] == "GET" and a["url"] == PREFIXE + "/referentiel"
    assert a["headers"]["Authorization"] == "Bearer " + JETON
    assert a["headers"]["X-Cockpit-Cle"] == SECRET and a["headers"]["X-Real-IP"] == "127.0.0.1"
    assert a["allow_redirects"] is False and a["timeout"] == (3, 8)


def test_url_configurable_et_reference_validee(monkeypatch, asker):
    monkeypatch.setenv("COCKPIT_PONT_URL_ASKER", "http://127.0.0.1:4999/")
    with pytest.raises(ValueError):
        asker_pont.synchroniser_visite(JETON, "Pas Valide !", {})
    with pytest.raises(ValueError):
        asker_pont.lire_visite(JETON, "x" * 81)
    asker.erreur = (404, {"erreur": {"code": "INTROUVABLE", "message": "Visite inconnue"}})
    with pytest.raises(asker_pont.AskerErreur) as exc:
        asker_pont.lire_visite(JETON, REF_S1)
    assert exc.value.statut == 404 and exc.value.code == "INTROUVABLE" and exc.value.message == "Visite inconnue"
    assert asker.appels[0]["url"] == "http://127.0.0.1:4999/api/v2/visiteurs/cockpit/visites/" + REF_S1


def test_reponses_anormales(asker):
    asker.erreur = (302, {}, {"Location": "http://ailleurs"})
    with pytest.raises(asker_pont.AskerIndisponible):
        asker_pont.referentiel(JETON)
    asker.erreur = (500, b"<html>")
    with pytest.raises(asker_pont.AskerIndisponible):
        asker_pont.referentiel(JETON)
    asker.erreur = (200, b"x" * (asker_pont.TAILLE_MAX + 10))
    with pytest.raises(asker_pont.AskerIndisponible):
        asker_pont.referentiel(JETON)
    asker.erreur = (200, b"pas du json")
    with pytest.raises(asker_pont.AskerIndisponible):
        asker_pont.referentiel(JETON)
    asker.erreur = (503, {"erreur": {"code": "INDISPONIBLE", "message": "Pont non configure"}})
    with pytest.raises(asker_pont.AskerErreur) as exc:
        asker_pont.referentiel(JETON)
    assert exc.value.statut == 503


def test_etats_secret_seul_par_paquets_de_50(asker):
    refs = ["%s:c%03d" % (store.CAMPAGNE, i) for i in range(120)]
    for r in refs[:3]:
        asker.visites[r] = {"statut": "planifiee", "id": "v", "visiteurs": {"x": {"etat": "prete", "participationId": "p"}}}
    out = asker_pont.etats(refs + refs[:5])
    assert set(out["visites"]) == set(refs[:3])
    assert len(asker.appels) == 3
    for a in asker.appels:
        assert a["url"] == PREFIXE + "/etats" and "Authorization" not in a["headers"]
        assert a["headers"]["X-Cockpit-Cle"] == SECRET
    assert sum(len(a["params"]["references"].split(",")) for a in asker.appels) == 120
    assert asker_pont.etats([]) == {"visites": {}}


def test_asker_indisponible_et_secret_jamais_journalise(env, asker, caplog):
    caplog.set_level(logging.DEBUG)
    asker.panne = requests.ConnectionError("refus " + SECRET)
    env.client.set_cookie("access_token", JETON)
    r = env.client.get("/api/formation/admin/asker/referentiel")
    assert r.status_code == 502 and r.get_json()["error"] == "asker_indisponible"
    _creneaux(env.db)
    _cand(env.db, "a@x.fr")
    r = _post(env.client, "/asker/synchroniser")
    assert r.status_code == 200
    s1 = [c for c in r.get_json()["creneaux"] if c["id"] == "s1"][0]
    assert s1["statut"] == "erreur" and "injoignable" in s1["erreur"]["message"]
    assert SECRET not in caplog.text and JETON not in caplog.text


# --- Reglages des creneaux ---------------------------------------------------------------

def test_reglages_horaires_et_lieux_asker(env):
    url = "/reglages"
    base = {"libelle": "samedi 12 décembre 2026 à 8h30", "places": 10}
    r = _post(env.client, url, {"creneaux": [dict(base, id="s1", du="2026-12-12", de="08:30", a="12:30",
                                                  asker=LIEUX)]}, "put")
    assert r.status_code == 200, r.get_json()
    cr = store.reglages(env.db)["creneaux"][0]
    assert (cr["du"], cr["de"], cr["a"]) == ("2026-12-12", "08:30", "12:30")
    assert cr["asker"] == LIEUX
    g = env.client.get("/api/formation/admin/reglages").get_json()["creneaux"][0]
    assert g["du"] == "2026-12-12" and g["asker"]["poste_ids"] == ["p1"]
    assert g["du_deduit"] == "2026-12-12" and g["de_deduit"] == "08:30"
    # sans horaires ni lieux : permis (creneaux saisis avant le pont)
    r = _post(env.client, url, {"creneaux": [dict(base, id="s1")]}, "put")
    assert r.status_code == 200
    cr = store.reglages(env.db)["creneaux"][0]
    assert cr["du"] is None and cr["asker"] is None
    for mauvais in ({"du": "2026-13-01"}, {"du": "12/12/2026"}, {"de": "8h30"}, {"de": "25:00"},
                    {"de": "12:30", "a": "08:30"}, {"de": "08:30", "a": "08:30"}):
        r = _post(env.client, url, {"creneaux": [dict(base, **mauvais)]}, "put")
        assert r.status_code == 400 and r.get_json()["error"] == "horaires_invalides", mauvais
    for mauvais in ("x", {"site_id": "site1", "poste_ids": "p1"}, {"site_id": 3, "poste_ids": []},
                    {"site_id": "s", "poste_ids": ["p"] * 30}, {"site_id": "s\n", "poste_ids": []}):
        r = _post(env.client, url, {"creneaux": [dict(base, asker=mauvais)]}, "put")
        assert r.status_code == 400 and r.get_json()["error"] == "asker_invalide", mauvais


def test_horaire_du_libelle():
    assert store.horaire_du_libelle("samedi 12 décembre 2026 à 8h30") == ("2026-12-12", "08:30")
    assert store.horaire_du_libelle("Dimanche 31 janvier 2027 à 14 h") == ("2027-01-31", "14:00")
    assert store.horaire_du_libelle("dimanche 13 décembre 2026 à 14 h 00") == ("2026-12-13", "14:00")
    assert store.horaire_du_libelle("Samedi 12/12/2026, 9h15") == ("2026-12-12", "09:15")
    assert store.horaire_du_libelle("samedi matin") == (None, None)
    assert store.horaire_du_libelle("samedi 31 février 2026 à 25h") == (None, None)


# --- Synchronisation ------------------------------------------------------------------

def test_jeton_absent_401(env, asker):
    _creneaux(env.db)
    r = _post(env.client, "/asker/synchroniser", portail=False)
    assert r.status_code == 401 and r.get_json()["error"] == "jeton_portail_absent"
    assert asker.appels == []


def test_synchroniser_les_creneaux(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr", nom="Durand", prenom="Bob")
    b = _cand(env.db, "b@x.fr", nom="Arnaud", prenom="Léa", tel=None, tel_saisi="06 12")
    _cand(env.db, "f@x.fr", fictif=True)
    _cand(env.db, "v@x.fr", dispense=True)
    _cand(env.db, "c@x.fr", decision="complementaire")
    _cand(env.db, "s2@x.fr", creneau="s2")
    r = _post(env.client, "/asker/synchroniser")
    assert r.status_code == 200, r.get_json()
    rap = {c["id"]: c for c in r.get_json()["creneaux"]}
    assert rap["s1"]["statut"] == "synchronise" and rap["s1"]["synchronises"] == 2 and rap["s1"]["nouveaux"] == 2
    assert rap["s2"]["statut"] == "incomplet" and "poste d'entrée" in rap["s2"]["manques"]
    assert rap["d1"]["statut"] == "synchronise" and rap["d1"]["synchronises"] == 0   # liste vide envoyee
    puts = {p["url"].rsplit("/", 1)[1]: p for p in asker.puts()}
    assert set(puts) == {REF_S1, REF_D1, REF_S1 + ":test"}  # le fictif : visite TEST a part
    assert [v["email"] for v in puts[REF_S1 + ":test"]["json"]["visiteurs"]] == ["f@x.fr"]
    p = puts[REF_S1]
    assert p["headers"]["Authorization"] == "Bearer " + JETON and p["headers"]["X-Cockpit-Cle"] == SECRET
    assert p["timeout"] == (3, 15) and p["allow_redirects"] is False
    corps = p["json"]
    assert {k: corps[k] for k in ("siteId", "posteIds", "lieuId", "parkingCle", "du", "de", "a")} == {
        "siteId": "site1", "posteIds": ["p1"], "lieuId": "l1", "parkingCle": "P7",
        "du": "2026-12-12", "de": "08:30", "a": "12:30"}
    assert corps["visiteurs"] == [
        {"reference": b, "prenom": "Léa", "nom": "Arnaud", "email": "b@x.fr", "telephone": None},
        {"reference": a, "prenom": "Bob", "nom": "Durand", "email": "a@x.fr", "telephone": "0612345678"}]
    assert puts[REF_D1]["json"]["visiteurs"] == []
    ca = _c(env.db, a)["asker"]
    assert ca["reference_visite"] == REF_S1 and ca["participation_id"] == "part-" + a
    assert ca["lien"] == "https://asker.test/v#" + a and ca["etat"] == "invitee" and ca["statut_visite"] == "planifiee"
    assert isinstance(ca["maj"], datetime)
    j = env.db["journal_admin"].find_one({"action": "asker_synchronisation"})
    assert j and j["auteur"] == "doa@aco.fr"
    # ligne du tableau, filtre et fiche
    lignes = env.client.get("/api/formation/admin/candidats?laissez_passer=envoye").get_json()["candidats"]
    assert sorted(l["id"] for l in lignes) == sorted([a, b])
    assert env.client.get("/api/formation/admin/candidats?laissez_passer=x").status_code == 400
    fiche = env.client.get("/api/formation/admin/tentative/" + a).get_json()["candidat"]
    assert fiche["asker"]["lien"] == "https://asker.test/v#" + a and fiche["laissez_passer"] == "envoye"
    # resume par creneau
    res = {c["id"]: c for c in env.client.get("/api/formation/admin/asker/etat").get_json()["creneaux"]}
    assert res["s1"]["convoques"] == 2 and res["s1"]["laissez_passer"] == 2 and res["s1"]["complet"]
    assert res["s2"]["complet"] is False and res["s2"]["convoques"] == 1


def test_synchroniser_un_creneau_et_creneau_inconnu(env, asker):
    _creneaux(env.db)
    _cand(env.db, "a@x.fr")
    _cand(env.db, "d@x.fr", creneau="d1")
    r = _post(env.client, "/asker/synchroniser", {"creneau_id": "d1"})
    assert [c["id"] for c in r.get_json()["creneaux"]] == ["d1"]
    assert [p["url"].rsplit("/", 1)[1] for p in asker.puts()] == [REF_D1]
    r = _post(env.client, "/asker/synchroniser", {"creneau_id": "zz"})
    assert r.status_code == 400 and r.get_json()["error"] == "creneau_inconnu"


def test_idempotence_cote_cockpit(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    avant = _c(env.db, a)["asker"]
    r = _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"}).get_json()["creneaux"][0]
    assert r["synchronises"] == 1 and r["nouveaux"] == 0 and r["retires"] == 0
    apres = _c(env.db, a)["asker"]
    assert {k: apres[k] for k in ("participation_id", "lien", "reference_visite")} == \
        {k: avant[k] for k in ("participation_id", "lien", "reference_visite")}
    p1, p2 = asker.puts()
    assert p1["json"] == p2["json"]
    assert env.db["alertes_asker"].count_documents({}) == 0


def test_retraits(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    b = _cand(env.db, "b@x.fr")
    _post(env.client, "/asker/synchroniser")
    env.db["candidats"].update_one({"_id": ObjectId(b)}, {"$set": {"decision": "non_retenu", "creneau": None}})
    r = _post(env.client, "/asker/synchroniser").get_json()
    s1 = [c for c in r["creneaux"] if c["id"] == "s1"][0]
    assert s1["synchronises"] == 1 and s1["retires"] == 1
    assert [v["reference"] for v in asker.puts()[-2]["json"]["visiteurs"]] == [a]
    cb = _c(env.db, b)
    assert "asker" not in cb and cb["asker_retire"]["reference_visite"] == REF_S1
    lignes = {l["id"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes[b]["laissez_passer"] == "retire" and lignes[a]["laissez_passer"] == "envoye"
    # changement de creneau : retire de s1, ajoute a d1
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$set": {"creneau": "d1"}})
    r = {c["id"]: c for c in _post(env.client, "/asker/synchroniser").get_json()["creneaux"]}
    assert r["s1"]["retires"] == 1 and r["d1"]["nouveaux"] == 1
    ca = _c(env.db, a)
    assert ca["asker"]["reference_visite"] == REF_D1 and "asker_retire" not in ca


def test_403_relaye_lisiblement(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    asker.erreur = (403, {"erreur": {"code": "INTERDIT", "message": "Forbidden"}})
    r = _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    s1 = r.get_json()["creneaux"][0]
    assert s1["statut"] == "erreur" and s1["erreur"]["statut"] == 403 and s1["erreur"]["code"] == "INTERDIT"
    assert "vous n'avez pas le droit de créer des visiteurs sur ce site dans Asker" in s1["erreur"]["message"].replace("Vous", "vous")
    assert "asker" not in _c(env.db, a)
    env.client.set_cookie("access_token", JETON)
    r = env.client.get("/api/formation/admin/asker/referentiel")
    assert r.status_code == 403 and "droit" in r.get_json()["message"]
    asker.erreur = (401, {"erreur": {"code": "NON_AUTHENTIFIE", "message": "x"}})
    r = env.client.get("/api/formation/admin/asker/referentiel")
    assert r.status_code == 502 and r.get_json()["error"] == "asker_refus_service"


def test_visite_a_valider(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    asker.statut = "a_valider"
    s1 = _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"}).get_json()["creneaux"][0]
    assert s1["statut_visite"] == "a_valider" and s1["a_valider"] is True
    lignes = {l["id"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes[a]["laissez_passer"] == "a_valider"


def test_synchronisation_csrf(env, asker):
    env.client.set_cookie("access_token", JETON)
    r = env.client.post("/api/formation/admin/asker/synchroniser", json={})
    assert r.status_code == 400
    assert asker.appels == []


# --- Etats et desistements --------------------------------------------------------------------

def test_actualiser_les_etats(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    b = _cand(env.db, "b@x.fr")
    _post(env.client, "/asker/synchroniser")
    asker.poser_etat(REF_S1, a, "prete")
    asker.poser_etat(REF_S1, b, "sur_site")
    n = len(asker.appels)
    r = _post(env.client, "/asker/actualiser")
    assert r.status_code == 200 and r.get_json()["maj"] == 2
    appels = asker.appels[n:]
    assert len(appels) == 1 and "Authorization" not in appels[0]["headers"]
    assert set(appels[0]["params"]["references"].split(",")) == {REF_S1, REF_D1}
    lignes = {l["id"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes[a]["laissez_passer"] == "confirme" and lignes[b]["laissez_passer"] == "arrive"
    res = {c["id"]: c for c in env.client.get("/api/formation/admin/asker/etat").get_json()["creneaux"]}
    assert res["s1"]["confirmes"] == 1 and res["s1"]["arrives"] == 1
    # le fil d'arriere-plan appelle la meme fonction (secret seul, sans jeton)
    asker.poser_etat(REF_S1, a, "sortie")
    assert laissez_passer.actualiser(env.db)["maj"] == 1
    assert _c(env.db, a)["asker"]["etat"] == "sortie"


def test_desistement_alerte_avec_le_bon_complementaire(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr", nom="DURAND", prenom="Bob")
    _cand(env.db, "k1@x.fr", nom="Kilo", prenom="K", decision="complementaire", note=70, tel="0611111111")
    _cand(env.db, "k2@x.fr", nom="Lima", prenom="L", decision="complementaire", note=60, dossier=100,
          tel="0622222222")  # final 72
    _cand(env.db, "k3@x.fr", nom="Mike", prenom="M", decision="complementaire", note=95, fictif=True)
    _cand(env.db, "k4@x.fr", nom="Nova", prenom="N", decision="complementaire", note=90, creneau="d1")
    _cand(env.db, "k5@x.fr", nom="Oscar", prenom="O", decision="complementaire", note=99,
          asker={"lien": "https://asker.test/v#k5", "reference_visite": "autre:visite", "etat": "invitee"})
    _post(env.client, "/asker/synchroniser")
    asker.poser_etat(REF_S1, a, "desistee")
    r = _post(env.client, "/asker/actualiser").get_json()
    assert r["desistements"] == 1
    ca = _c(env.db, a)
    assert ca["asker"]["etat"] == "desistee" and ca["desistement"]["creneau"] == "s1"
    assert isinstance(ca["desistement"]["le"], datetime)
    al = list(env.db["alertes_asker"].find())
    assert len(al) == 1
    assert al[0]["texte"] == ("Bob DURAND s'est désisté du créneau samedi 12 décembre 2026 à 8h30 : "
                              "premier complémentaire de réserve : L Lima, 0622222222")
    assert env.db["journal_admin"].find_one({"action": "asker_desistement"})
    # actualiser encore : pas de seconde alerte
    _post(env.client, "/asker/actualiser")
    laissez_passer.actualiser(env.db)
    assert env.db["alertes_asker"].count_documents({}) == 1
    etat = env.client.get("/api/formation/admin/asker/etat").get_json()
    assert [x["texte"] for x in etat["alertes"]] == [al[0]["texte"]]
    lignes = {l["id"]: l for l in env.client.get("/api/formation/admin/candidats").get_json()["candidats"]}
    assert lignes[a]["laissez_passer"] == "desiste"
    # un second desistement sur le creneau propose le complementaire suivant
    b = _cand(env.db, "b@x.fr", nom="Zed", prenom="Z")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    asker.poser_etat(REF_S1, b, "desistee")
    laissez_passer.actualiser(env.db)
    textes = sorted(x["texte"] for x in env.db["alertes_asker"].find())
    assert any(t.endswith("premier complémentaire de réserve : K Kilo, 0611111111") for t in textes)
    # Traite
    aid = str(al[0]["_id"])
    r = _post(env.client, "/asker/alerte/%s/traiter" % aid)
    assert r.status_code == 200
    etat = env.client.get("/api/formation/admin/asker/etat").get_json()
    assert aid not in [x["id"] for x in etat["alertes"]] and len(etat["alertes"]) == 1
    assert env.db["journal_admin"].find_one({"action": "asker_alerte_traitee"})
    assert _post(env.client, "/asker/alerte/pasunid/traiter").status_code == 404


def test_desistement_detecte_a_la_synchronisation(env, asker):
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    asker.poser_etat(REF_S1, a, "desistee")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    al = list(env.db["alertes_asker"].find())
    assert len(al) == 1 and al[0]["texte"].endswith("aucun complémentaire de réserve disponible")


def test_fil_jamais_demarre_a_l_import(env, asker):
    assert laissez_passer.fil._thread is None


# --- E-mail de convocation ------------------------------------------------------------------

def _gabarit_complet(db):
    g = {t: {"objet": v["objet"], "corps": v["corps"].replace("[à compléter]", "Porte Est, 2 h")}
         for t, v in store.GABARITS_DECISION_DEFAUT.items()}
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {
        "gabarits_decision": g, "reply_to": "selection@lemans.org", "contact_rgpd": "dpo@lemans.org"}}, upsert=True)


def test_email_convocation_avec_et_sans_lien(env, asker):
    _creneaux(env.db)
    _gabarit_complet(env.db)
    assert "{lien_convocation}" in store.GABARITS_DECISION_DEFAUT["convocation"]["corps"]
    a = _cand(env.db, "a@x.fr", prenom="Léa")
    _cand(env.db, "b@x.fr")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    _cand(env.db, "c@x.fr")   # convoque apres la synchronisation : pas encore de laissez-passer
    assert mailer.compter(env.db, "convocation") == 2
    assert mailer.convoques_sans_laissez_passer(env.db) == 1
    assert mailer.effectifs(env.db)["convoques_sans_laissez_passer"] == 1
    r = _post(env.client, "/campagne/compter", {"cible": "convocation"}).get_json()
    assert r["n"] == 2 and r["sans_laissez_passer"] == 1
    reg = store.reglages(env.db)
    _, texte, html = mailer.rendre(reg["gabarits_decision"]["convocation"], _c(env.db, a), reg,
                                   creneau="samedi 12 décembre 2026 à 8h30")
    assert "Votre laissez-passer, le plan et votre QR code d'accès : https://asker.test/v#" + a in texte
    assert "désistement" in texte and "{" not in texte
    # aperçu : lien d'exemple
    ap = _post(env.client, "/gabarit/apercu", {"type": "convocation", "objet": "O",
                                               "corps": "L : {lien_convocation}"}).get_json()
    assert ap["texte"] == "L : " + mailer.LIEN_EXEMPLE
    # gabarit sans la variable : tous les convoques avec creneau
    gd = dict(reg["gabarits_decision"])
    gd["convocation"] = {"objet": "Convocation", "corps": "Bonjour {prenom}, {creneau}"}
    env.db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {"gabarits_decision": gd}})
    assert mailer.compter(env.db, "convocation") == 3 and mailer.convoques_sans_laissez_passer(env.db) == 0


def test_envoi_annule_si_le_laissez_passer_disparait(env, asker, monkeypatch):
    _creneaux(env.db)
    _gabarit_complet(env.db)
    a = _cand(env.db, "a@x.fr")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    now = datetime.now(timezone.utc)
    assert mailer.planifier(env.db, "convocation", "adm", now)["planifies"] == 1
    env.db["candidats"].update_one({"_id": ObjectId(a)}, {"$unset": {"asker": ""}})
    envoyes = []
    f = mailer.FilEnvoi(envoyer=lambda m, d: envoyes.append(d), sleep=lambda s: None)
    f.traiter_tout(env.db)
    assert envoyes == [] and env.db["envois"].count_documents({"type": "convocation"}) == 0
    assert env.db["journal_admin"].find_one({"action": "envoi_annule"})


# --- Exports ---------------------------------------------------------------------------

def test_exports_laissez_passer(env, asker):
    import openpyxl
    _creneaux(env.db)
    a = _cand(env.db, "a@x.fr", nom="Alpha")
    _post(env.client, "/asker/synchroniser", {"creneau_id": "s1"})
    asker.poser_etat(REF_S1, a, "prete")
    laissez_passer.actualiser(env.db)
    lignes = list(csv.reader(io.StringIO(env.client.get("/api/formation/admin/export.csv")
                                         .get_data().decode("utf-8-sig")), delimiter=";"))
    assert lignes[0][-1] == "laissez_passer" and lignes[1][-1] == "Confirmé"
    wb = openpyxl.load_workbook(io.BytesIO(env.client.get("/api/formation/admin/export.xlsx").get_data()))
    rows = list(wb.worksheets[0].iter_rows(values_only=True))
    assert rows[0][-1] == "laissez_passer" and rows[1][-1] == "Confirmé"
    wb = openpyxl.load_workbook(io.BytesIO(env.client.get("/api/formation/admin/export/creneaux.xlsx").get_data()))
    rows = list(wb[wb.sheetnames[0]].iter_rows(min_row=4, values_only=True))
    assert rows[0][9:12] == ("Hors vœux", "Laissez-passer", "Émargement")
    assert rows[1][0] == "Alpha" and rows[1][10] == "Confirmé"


def test_lien_asker_controle_avant_enregistrement():
    from formation.laissez_passer import lien_sur
    assert lien_sur("https://asker.lemans.org/v#AbC-123_x") == "https://asker.lemans.org/v#AbC-123_x"
    assert lien_sur("https://asker.lemans.org/v?langue=en#AbC") == "https://asker.lemans.org/v?langue=en#AbC"
    assert lien_sur("http://127.0.0.1:4007/v#AbC") == "http://127.0.0.1:4007/v#AbC"
    for mauvais in ("javascript:alert(1)", "http://asker.lemans.org/v#x", "https://asker.lemans.org/autre#x",
                    "data:text/html,x", "https://a.org/v#x\"onmouseover=1", None, 42, "https://" + "a" * 600):
        assert lien_sur(mauvais) is None, mauvais


# --- Comptes test : parcours reel, visite TEST separee, comptes nulle part --------------------

def test_compte_test_parcours_reel(env, asker, monkeypatch):
    _creneaux(env.db)
    _gabarit_complet(env.db)
    vrai = _cand(env.db, "vrai@x.fr")
    t = _cand(env.db, "test@x.fr", prenom="Ludo", decision=None, creneau=None, fictif=True, essais_illimites=True)
    envoyes = []
    monkeypatch.setattr(mailer, "_smtp", lambda msg, dest: envoyes.append((msg, dest)))
    # parcours : liste initiale sur s1 (fictif seulement)
    url = "/compte-test/%s/parcours" % t
    assert _post(env.client, "/compte-test/%s/parcours" % vrai, {"decision": "convoque", "creneau": "s1"}).status_code == 404
    assert _post(env.client, url, {"decision": "convoque", "creneau": "zz"}).get_json()["error"] == "creneau_inconnu"
    assert _post(env.client, url, {"decision": "convoque", "creneau": "s1"}).get_json()["creneau"] == "s1"
    # ne prend aucune place
    cr = {c["id"]: c for c in env.client.get("/api/formation/admin/reglages").get_json()["creneaux"]}
    assert cr["s1"]["attribues"] == 1
    # convocation impossible avant le laissez-passer
    r = _post(env.client, "/compte-test/%s/email" % t, {"type": "convocation"})
    assert r.get_json()["error"] == "sans_laissez_passer" and not envoyes
    assert _post(env.client, "/compte-test/%s/email" % t, {"type": "refus"}).get_json()["error"] == "parcours_different"
    # synchronisation des seuls comptes test : visite TEST, la visite reelle n'est pas touchee
    r = _post(env.client, "/asker/synchroniser", {"seulement_tests": True})
    assert r.status_code == 200, r.get_json()
    ref_test = REF_S1 + ":test"
    puts = {p["url"].rsplit("/", 1)[1]: p["json"] for p in asker.puts()}
    assert set(puts) == {ref_test}
    assert [v["reference"] for v in puts[ref_test]["visiteurs"]] == [t]
    assert puts[ref_test]["motAccueil"].startswith("TEST - ")
    assert _c(env.db, t)["asker"]["lien"] == "https://asker.test/v#" + t
    # synchronisation complete : le vrai candidat n'est jamais dans la visite TEST, et inversement
    _post(env.client, "/asker/synchroniser")
    assert list(asker.visites[REF_S1]["visiteurs"]) == [vrai]
    assert list(asker.visites[ref_test]["visiteurs"]) == [t]
    res = {c["id"]: c for c in env.client.get("/api/formation/admin/asker/etat").get_json()["creneaux"]}
    assert res["s1"]["convoques"] == 1 and res["s1"]["laissez_passer"] == 1 and res["s1"]["comptes_test"] == 1
    # e-mail reel avec le vrai lien, hors campagne
    r = _post(env.client, "/compte-test/%s/email" % t, {"type": "convocation"})
    assert r.status_code == 200, r.get_json()
    msg, dest = envoyes[-1]
    texte = "".join(part.get_payload(decode=True).decode("utf-8") for part in msg.walk()
                    if part.get_content_type() == "text/plain")
    assert dest == ["test@x.fr"] and "https://asker.test/v#" + t in texte
    assert "[ESSAI]" not in str(msg["Subject"])
    assert env.db["envois"].count_documents({}) == 0
    assert mailer.compter(env.db, "convocation") == 1  # le vrai candidat seulement
    liste = env.client.get("/api/formation/admin/comptes-test").get_json()
    c = liste["comptes"][0]
    assert c["laissez_passer"] == "envoye" and c["lien"] and "convocation" in c["emails_test"]
    assert liste["creneaux"][0]["id"] == "s1"
    # etats relus ; un desistement de compte test ne cree aucune alerte
    asker.poser_etat(ref_test, t, "desistee")
    laissez_passer.actualiser(env.db)
    assert _c(env.db, t)["asker"]["etat"] == "desistee"
    assert env.db["alertes_asker"].count_documents({}) == 0
    # retire du creneau : retire de la visite TEST
    _post(env.client, url, {"decision": "non_retenu"})
    assert _c(env.db, t)["creneau"] is None
    _post(env.client, "/asker/synchroniser", {"seulement_tests": True})
    assert asker.visites[ref_test]["visiteurs"][t]["etat"] == "retiree"
    assert _post(env.client, "/compte-test/%s/email" % t, {"type": "refus"}).status_code == 200
    # un creneau qui n'a que des comptes test peut etre supprime
    _post(env.client, url, {"decision": "convoque", "creneau": "d1"})
    r = _post(env.client, "/reglages", {"creneaux": [x for x in CRENEAUX if x["id"] != "d1"]}, methode="put")
    assert r.status_code == 200, r.get_json()
    assert _c(env.db, t)["creneau"] is None
