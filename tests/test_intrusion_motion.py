"""2e photo d'une alerte vehicule (intrusion_motion) et reponse "vehicule a
l'arret". Aucune camera contactee : la capture est remplacee."""
import os
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

import detection as D
import intrusion_motion as M

RECT = {"x": 0.3, "y": 0.4, "w": 0.15, "h": 0.15}
DETS = [{"category": "vehicule", "class": "car", "conf": 0.9, "box": dict(RECT)}]


def _scene(voiture=None, decale=(0, 0), lumiere=1.0, bruit=1):
    rng = np.random.default_rng(1)
    im = cv2.resize(rng.integers(60, 120, (45, 80, 3), np.uint8), (1600, 900), interpolation=cv2.INTER_CUBIC)
    if voiture:
        x, y = voiture
        cv2.rectangle(im, (x, y), (x + 220, y + 120), (230, 230, 230), -1)
        cv2.rectangle(im, (x + 30, y + 15), (x + 110, y + 60), (30, 30, 30), -1)
        cv2.circle(im, (x + 50, y + 115), 18, (10, 10, 10), -1)
        cv2.circle(im, (x + 170, y + 115), 18, (10, 10, 10), -1)
    im = np.roll(im, decale, axis=(1, 0))
    n = np.random.default_rng(bruit).normal(0, 2, im.shape)
    return np.clip(im * lumiere + n, 0, 255).astype(np.uint8)


GAREE = (490, 365)


def test_comparaison():
    a = _scene(GAREE)
    c = lambda b, **k: M.compare(a, b, RECT, RECT, DETS, k.get("dets", DETS))["state"]
    assert c(_scene(GAREE, bruit=2)) == "immobile"
    assert c(_scene(GAREE, decale=(3, 2), lumiere=0.8, bruit=3)) == "immobile"  # camera qui tremble, lumiere qui baisse
    assert c(_scene(bruit=2)) == "bouge"                        # partie
    assert c(_scene((560, 365), bruit=2)) == "bouge"            # avancee de 70 px
    personne = [{"category": "personne", "conf": 0.3, "box": dict(RECT)}]
    assert c(_scene(GAREE, bruit=2), dets=personne) == "bouge"  # quelqu'un a cote : jamais immobile


def test_hors_cadre():
    r = {"x": .134, "y": .294, "w": .012, "h": .022}   # 904 du 01/01/2027 : materiaux au sol, fourgon gare a cote
    fourgon = {"category": "vehicule", "conf": .56, "box": {"x": .0917, "y": .2814, "w": .0352, "h": .0391}}
    pai = {"detections": [fourgon], "guess": [{"label": "vehicule", "p": .949}]}
    assert D.hors_cadre(pai, r) and D._ai_answer(pai, r)["hors"] is True
    # Cadre orange sur la roue, entierement dans le vehicule : bien le vehicule
    roue = {"x": .12, "y": .31, "w": .005, "h": .008}
    assert not D.hors_cadre(pai, roue) and "hors" not in D._ai_answer(pai, roue)
    # L'avis voit autre chose, ou aucun cadre : rien a signaler
    assert "hors" not in D._ai_answer(dict(pai, guess=[{"label": "oiseau", "p": .9}]), r)
    assert not D.hors_cadre({"detections": []}, r) and not D.hors_cadre(None, r) and not D.hors_cadre(pai, None)


def test_animal_devant_une_voiture_garee():
    # La voiture ne bouge pas, mais le cadre signale par la camera a change
    a, b = _scene(GAREE), _scene(GAREE, bruit=2)
    cv2.ellipse(a, (800, 700), (22, 12), 20, 0, 360, (5, 5, 5), -1)
    cadre = {"x": 0.48, "y": 0.75, "w": 0.04, "h": 0.06}
    assert M.compare(a, b, cadre, RECT, DETS, DETS)["state"] == "bouge"
    assert M.compare(a, b, RECT, RECT, DETS, DETS)["state"] == "immobile"


@pytest.fixture
def db():
    try:
        client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1500)
        client.server_info()
    except PyMongoError:
        pytest.skip("MongoDB local indisponible")
    name = "titan_test_mouvement_%d" % os.getpid()
    client.drop_database(name)
    yield client[name]
    client.drop_database(name)


def _episode(db, tmp_path, age_s=3, optics="fixe", **extra):
    cam = db.cockpit_cameras.insert_one({"name": "904", "channels": [{"no": 4, "optics": optics}]}).inserted_id
    cv2.imwrite(str(tmp_path / "a.jpg"), _scene(GAREE))
    t = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=age_s)
    doc = {"camera_id": cam, "channel": 4, "camera_name": "904", "started_at": t - timedelta(seconds=37), "last_at": t, "created_at": t,
           "target_types": ["vehicle"], "status": "new", "armed": True,
           "ai": {"status": "confirmed", "label": "vehicule", "photo": "a.jpg", "at": t},
           "photos": [{"photo": "a.jpg", "rect": RECT, "ai": {"decision": "confirmed", "detections": DETS}}]}
    doc.update(extra)
    return db.hik_intrusions.insert_one(doc).inserted_id


def _scan(db, tmp_path, monkeypatch, scene=None, dets=DETS):
    appels = []
    monkeypatch.setattr(M, "_detect", lambda photo, rect: dets)

    def capture(ep, rect):
        appels.append(ep["_id"])
        if scene is None:
            raise RuntimeError("camera injoignable")
        cv2.imwrite(str(tmp_path / "b.jpg"), scene)
        return "b.jpg", "b_t.jpg"
    M.scan(db, capture, str(tmp_path))
    return appels


def test_observation_ne_touche_qu_au_champ_motion(db, tmp_path, monkeypatch):
    i = _episode(db, tmp_path)
    avant = db.hik_intrusions.find_one({"_id": i})
    assert _scan(db, tmp_path, monkeypatch, _scene(GAREE, bruit=2)) == [i]
    e = db.hik_intrusions.find_one({"_id": i})
    m = e.pop("motion")
    assert m["hors_cadre"] is False and m["state"] == "immobile" and m["mode"] == "observe" and 2 <= m["delay_s"] < 10
    assert e == avant and D.portee(e) == "alerte"
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    c = A.app.test_client()
    lus = c.get("/api/detection/episodes?period=24h&ai=immobile").get_json()["items"]
    assert [x["id"] for x in lus] == [str(i)] and lus[0]["motion"]["state"] == "immobile"
    # Une seule fois par intrusion
    assert _scan(db, tmp_path, monkeypatch, _scene(GAREE)) == []


@pytest.mark.parametrize("cas", [
    {"armed": False}, {"age_s": 1}, {"age_s": 40},
    {"ai": {"status": "filtered", "label": "vehicule", "photo": "a.jpg"}},
    {"ai": {"status": "confirmed", "label": "personne", "photo": "a.jpg"}}])
def test_cameras_non_contactees(db, tmp_path, monkeypatch, cas):
    if "ai" in cas:
        cas = {"ai": dict(cas["ai"], at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=3))}
    _episode(db, tmp_path, **cas)
    assert _scan(db, tmp_path, monkeypatch, _scene(GAREE)) == []


def test_ptz_reglage_et_panne(db, tmp_path, monkeypatch):
    i = _episode(db, tmp_path, optics="mobile")
    assert _scan(db, tmp_path, monkeypatch, _scene(GAREE)) == []
    assert "PTZ" in db.hik_intrusions.find_one({"_id": i})["motion"]["reason"]
    i = _episode(db, tmp_path)
    db.cockpit_settings.insert_one({"_id": "detection_ai_filter", "motion": "off"})
    assert _scan(db, tmp_path, monkeypatch, _scene(GAREE)) == []
    db.cockpit_settings.delete_many({})
    _scan(db, tmp_path, monkeypatch, None)
    assert db.hik_intrusions.find_one({"_id": i})["motion"]["state"] == "inconnu"
    i = _episode(db, tmp_path)
    _scan(db, tmp_path, monkeypatch, _scene(GAREE), dets=None)  # verificateur muet
    assert db.hik_intrusions.find_one({"_id": i})["motion"]["state"] == "inconnu"


def test_reponse_vehicule_a_l_arret(db, tmp_path, monkeypatch):
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    monkeypatch.setitem(A.app.config, "WTF_CSRF_ENABLED", False)
    i = _episode(db, tmp_path)
    c = A.app.test_client()
    r = c.post("/api/detection/episodes/%s/photos/0/truth" % i, json={"photo": D._img("a.jpg"), "truth": "vehicule_arret"})
    assert r.status_code == 200, r.get_json()
    e = db.hik_intrusions.find_one({"_id": i})
    assert D.portee(e) == "ecartee" and e["ai_vote"]["vote"] == "down"
    assert e["photos"][0]["det_fb"]["0"]["verdict"] == "juste"   # le detecteur avait bien vu un vehicule
    assert c.get("/api/detection/episodes?period=24h").get_json()["items"] == []


def test_entrainement():
    import importlib.util
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "intrusion_training.py")
    spec = importlib.util.spec_from_file_location("intrusion_training_t", p)
    T = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(T)
    assert T.TO_CLASS["vehicule_arret"] == "vehicule"
    base = [{"truth": "vehicule", "real": True, "yolo": None, "real_conf": 0.9}] * 3
    gare = [{"truth": "vehicule_arret", "real": False, "yolo": None, "real_conf": 0.9}] * 5
    rep = T.level1(base + gare, None, [], None, 1, None, None, 0.3, {"new_total": 0}, False)
    assert (rep["n"], rep["false"]) == (3, 0)
