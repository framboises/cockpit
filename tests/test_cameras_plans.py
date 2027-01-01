"""Plans interieurs des batiments (cameras_plans.py) et etage des cameras."""
import os

import pytest
from bson.objectid import ObjectId
from flask import Flask
from pymongo import MongoClient

import cameras as C
import cameras_plans as P

CARRE = [[[0.20, 47.95, 0], [0.21, 47.95, 0], [0.21, 47.96, 0], [0.20, 47.96, 0], [0.20, 47.95, 0]]]
GROUPE = "Musee > Cam Musee"


@pytest.fixture
def db(monkeypatch):
    client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip("MongoDB indisponible")
    name = "titan_test_plans_%d" % os.getpid()
    client.drop_database(name)
    d = client[name]
    monkeypatch.setattr(C, "_db", d)
    monkeypatch.setattr(C, "_col_cameras", d["cockpit_cameras"])
    monkeypatch.setattr(C, "_col_profiles", d["cam_credential_profiles"])
    monkeypatch.setattr(C, "_check_admin", lambda: None)
    monkeypatch.setattr(C, "_invalidate_geo", lambda: None)
    yield d
    client.drop_database(name)


@pytest.fixture
def web(db):
    app = Flask("test")
    app.register_blueprint(C.cameras_bp)
    return app.test_client()


def _fichier(db, nom, niveau, emprise="osm1", etat="publie", calage=True, echelle=1.0):
    bid = ObjectId()
    db["looker_batiments"].insert_one({
        "_id": bid, "nom": nom, "etat": etat, "version": 3,
        "emprise_osm": {"id_feature": emprise, "nom": "Musee"} if emprise else None,
        "etages": [{"id": "E1", "nom": "Niv %d" % niveau, "niveau": niveau, "emprise_wgs84": [0.2, 47.95, 0.21, 47.96],
                    "calage": {"mode": "points", "echelle": echelle} if calage else None}]})
    return bid


def _objet(db, bid, calque, geometry, texte=None, publie=True):
    o = {"batiment": bid, "etage": "E1", "calque": calque, "geometry": geometry, "publie": publie}
    if texte:
        o["texte"] = texte
    db["looker_batiments_objets"].insert_one(o)


LIGNE = {"type": "LineString", "coordinates": [[0.201, 47.951], [0.202, 47.952]]}
POINT = {"type": "Point", "coordinates": [0.203, 47.953]}


@pytest.fixture
def musee(db):
    db["batiment"].insert_one({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"_id_feature": "osm1"}, "geometry": {"type": "MultiPolygon", "coordinates": [CARRE]}},
        {"type": "Feature", "properties": {"_id_feature": "autre"}, "geometry": {"type": "Polygon", "coordinates": CARRE}}]})
    rdc = _fichier(db, "RDC", 0, echelle=1.032)
    _fichier(db, "Etage", 1)
    _fichier(db, "Brouillon", 2, etat="brouillon")
    _fichier(db, "Non cale", 3, calage=False)
    _objet(db, rdc, "Nouveau__Murs - Interieurs", LIGNE)
    _objet(db, rdc, "Nouveau_2D - Voitures", LIGNE)
    _objet(db, rdc, "Nouveau_Zones", POINT, "Boutique · Resine RAL7044 · Sol")
    _objet(db, rdc, "2D - Niveaux", POINT, "EU 200")
    _objet(db, rdc, "Murs", LIGNE, publie=False)
    return rdc


def test_un_fichier_par_niveau_un_seul_batiment(db, musee):
    bats = P.batiments(db)
    assert [(b["cle"], b["nom"], [e["niveau"] for e in b["etages"]]) for b in bats] == [("osm1", "Musee", [0, 1])]
    assert bats[0]["contour"][0][0] == [47.95, 0.2]  # lat, lng
    assert [e["alerte"] for e in bats[0]["etages"]] == ["Calage a verifier : 2 points, echelle 1,032", ""]


@pytest.mark.parametrize("points,echelle,ecart,alerte", [
    (2, 1.0, 0.0, False), (2, 1.3, 0.0, True), (3, 1.035, 0.745, False), (3, 1.0, 2.6, True), (4, None, None, False), (0, None, None, False),
])
def test_alerte_calage(points, echelle, ecart, alerte):
    assert bool(P.alerte_calage({"points": [{}] * points, "echelle": echelle, "ecart": ecart})) is alerte


def test_emprise_absente_le_fichier_fait_son_batiment(db):
    a = _fichier(db, "Hangar", 0, emprise=None)
    b = _fichier(db, "Perdu", 0, emprise="disparue")
    assert {x["cle"] for x in P.batiments(db)} == {"plan:%s" % a, "plan:%s" % b}


@pytest.mark.parametrize("calque,famille", [
    ("Nouveau__Murs - Intérieurs", "mur"), ("sabh-4-PRT-c", "ouverture"), ("_CLOISONS_No_stylo__4", "cloison"),
    ("Nouveau_2D - Voitures", "exterieur"), ("Equip - Escaliers et ascenseurs", "escalier"), ("A01-ISO", "hachure"),
    ("ELECTRICITE", "autre"), ("Nouveau_Zones", "surface"), ("0", "autre"), (None, "autre"),
])
def test_familles_comme_looker(calque, famille):
    assert P.famille_de(calque) == famille


@pytest.mark.parametrize("texte,attendu", [
    ("Boutique · Résine · Sol", "Boutique"), ("WC", "WC"), ("2.50", ""), ("h= 0.90 m", ""), ("90x210", ""),
    ("#####", ""), ("", ""), (None, ""), ("12,5 m2\nAtelier", "Atelier"),
])
def test_libelle(texte, attendu):
    assert P.libelle(texte) == attendu


def test_trace_essentiel_et_complet(web, musee):
    r = web.get("/api/cameras/plans/trace?batiment=osm1&niveau=0", headers={"Accept-Encoding": "identity"})
    assert r.status_code == 200
    assert r.json["traits"] == {"mur": [[[47.951, 0.201], [47.952, 0.202]]]}
    assert [t["t"] for t in r.json["textes"]] == ["Boutique"]
    tout = web.get("/api/cameras/plans/trace?batiment=osm1&niveau=0&tout=1", headers={"Accept-Encoding": "identity"})
    assert set(tout.json["traits"]) == {"mur", "autre"} and len(tout.json["textes"]) == 2
    assert web.get("/api/cameras/plans/trace?batiment=osm1&niveau=0", headers={"If-None-Match": r.headers["ETag"]}).status_code == 304
    assert r.headers["ETag"] != tout.headers["ETag"]
    gz = web.get("/api/cameras/plans/trace?batiment=osm1&niveau=0", headers={"Accept-Encoding": "gzip"})
    assert gz.headers["Content-Encoding"] == "gzip"


@pytest.mark.parametrize("q", ["batiment=osm1&niveau=2", "batiment=osm1&niveau=3", "batiment=autre&niveau=0", "batiment=osm1", ""])
def test_trace_introuvable(web, musee, q):
    assert web.get("/api/cameras/plans/trace?" + q).status_code == 404


def _camera(db, **k):
    doc = dict({"_id": ObjectId(), "name": "Boutique 2", "ip": "10.34.3.134", "group_path": "ACO-->Musee-->Cam Musee",
                "channels": [{"no": 1, "name": "x"}]}, **k)
    db["cockpit_cameras"].insert_one(doc)
    return doc["_id"]


def test_groupe_associe_puis_retire(web, db, musee):
    _camera(db)
    put = lambda **b: web.put("/api/cameras/plans/groupe", json=b)
    assert put(groupe=GROUPE, batiment="osm1").json["groupes"] == {GROUPE: "osm1"}
    assert web.get("/api/cameras/plans").json["groupes"] == {GROUPE: "osm1"}
    assert put(groupe=GROUPE, batiment="inconnu").status_code == 404
    assert put(groupe="Autre", batiment="osm1").status_code == 404
    assert put(groupe={"$ne": 1}, batiment="osm1").status_code == 404
    assert put(groupe=GROUPE, batiment=None).json["groupes"] == {}


def test_etage_ecrit_garde_ou_efface(web, db):
    cid = _camera(db)
    url = "/api/cameras/%s/geo" % cid
    lire = lambda: db["cockpit_cameras"].find_one({"_id": cid}).get("niveau", "absent")
    pos = {"lat": 47.955, "lng": 0.205}
    assert web.put(url, json=dict(pos, niveau=1)).json["niveau"] == 1 and lire() == 1
    assert web.put(url, json=pos).json["niveau"] == 1 and lire() == 1  # pin glisse, page Detection
    for faux in (21, -4, "1", 1.5, True):
        assert web.put(url, json=dict(pos, niveau=faux)).status_code == 400
    assert lire() == 1
    assert web.put(url, json=dict(pos, niveau=None)).json["niveau"] is None and lire() == "absent"
    assert [e.get("niveau") for e in db["cameras_geo_edits"].find().sort("_id", 1)] == [[None, 1], None, [1, None]]
