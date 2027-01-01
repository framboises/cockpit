"""2e avis Qwen4 sur les intrusions (intrusion_vlm). VM jamais appelee."""
import pytest

import detection as D
import intrusion_vlm as V
from test_intrusion_motion import _episode, db  # noqa: F401 (fixture)


@pytest.fixture(autouse=True)
def _reprise(monkeypatch):
    monkeypatch.setattr(V, "_pause_jusqua", 0.0)
    monkeypatch.setattr(V, "_bouton_pause_jusqua", 0.0)


def test_lecture_de_la_reponse():
    r = V.parse('{"cible": "v\\u00e9hicule", "sur": 95, "description": "Fourgon blanc"}')
    assert r == {"cible": "vehicule", "sur": 95, "description": "Fourgon blanc", "reel": True}
    assert V.parse('{"cible": "objet", "sur": null}')["reel"] is False
    for mauvais in ("", "bonjour", '{"cible": "ovni"}', "{}"):
        with pytest.raises(ValueError):
            V.parse(mauvais)


def test_observation_et_filtre(db, tmp_path, monkeypatch):  # noqa: F811
    i = _episode(db, tmp_path, age_s=10)
    avant = db.hik_intrusions.find_one({"_id": i})
    monkeypatch.setattr(V, "ask", lambda im, rect: V.parse('{"cible": "objet", "sur": 95, "description": "Materiaux au sol"}'))
    assert V.scan(db, str(tmp_path)) is True
    e = db.hik_intrusions.find_one({"_id": i})
    v = e.pop("vlm")
    assert e == avant and D.portee(e) == "alerte"       # rien d'autre ne change
    assert v["state"] == "ok" and v["reel"] is False and v["photo"] == "a.jpg"
    assert V.scan(db, str(tmp_path)) is False           # une seule fois
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    lus = A.app.test_client().get("/api/detection/episodes?period=24h&ai=desaccord").get_json()["items"]
    assert [x["id"] for x in lus] == [str(i)] and lus[0]["vlm"]["description"] == "Materiaux au sol"


def test_panne_pause_et_coupure(db, tmp_path, monkeypatch):  # noqa: F811
    i = _episode(db, tmp_path, age_s=10)
    _episode(db, tmp_path, age_s=10)

    def panne(im, rect):
        raise OSError("timed out")
    monkeypatch.setattr(V, "ask", panne)
    assert V.scan(db, str(tmp_path)) is True
    assert V.scan(db, str(tmp_path)) is False           # en pause : la VM n'est pas relancee
    assert db.hik_intrusions.count_documents({"vlm.state": "erreur"}) == 1
    monkeypatch.setattr(V, "_pause_jusqua", 0.0)
    db.cockpit_settings.insert_one({"_id": "detection_ai_filter", "vlm": "off"})
    assert V.scan(db, str(tmp_path)) is False


def test_hors_planning_et_trop_recent(db, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(V, "ask", lambda im, rect: pytest.fail("VM appelee"))
    _episode(db, tmp_path, age_s=10, armed=False)
    _episode(db, tmp_path, age_s=2)                      # la 2e photo passe d'abord
    assert V.scan(db, str(tmp_path)) is False


def test_bouton_de_la_fiche(db, tmp_path, monkeypatch):  # noqa: F811
    import app as A
    import detection_snapshot
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    monkeypatch.setitem(A.app.config, "WTF_CSRF_ENABLED", False)
    monkeypatch.setattr(detection_snapshot, "IMAGE_ROOT", str(tmp_path))
    i = _episode(db, tmp_path, age_s=7200, armed=False)  # ancienne et hors planning
    avant = db.hik_intrusions.find_one({"_id": i})
    url, c, appels = "/api/detection/episodes/%s/vlm" % i, A.app.test_client(), []

    def panne(im, rect):
        raise OSError("timed out")
    monkeypatch.setattr(V, "ask", panne)
    assert c.post(url, json={}).get_json()["vlm"]["state"] == "erreur"

    def avis(im, rect):
        appels.append(1)
        return V.parse('{"cible": "objet", "sur": 95, "description": "Materiaux"}')
    monkeypatch.setattr(V, "ask", avis)
    assert c.post(url, json={}).status_code == 503 and not appels       # juste apres une panne : refus immediat
    monkeypatch.setattr(V, "_bouton_pause_jusqua", 0.0)
    monkeypatch.setattr(V, "ATTENTE_BOUTON_S", 0.05)
    with V._UNE_A_LA_FOIS:                                               # une autre analyse en cours
        assert c.post(url, json={}).status_code == 503 and not appels
        _episode(db, tmp_path, age_s=10)
        assert V.scan(db, str(tmp_path)) is False                       # le thread de fond n'attend pas
    assert not V._UNE_A_LA_FOIS.locked()
    assert c.post(url, json={}).get_json()["vlm"]["cible"] == "objet"   # apres une panne, on peut redemander
    assert c.post(url, json={}).get_json()["vlm"]["cible"] == "objet" and len(appels) == 1  # deja rendu : garde
    e = db.hik_intrusions.find_one({"_id": i})
    e.pop("vlm")
    assert e == avant
    assert c.post("/api/detection/episodes/000000000000000000000000/vlm", json={}).status_code == 404
