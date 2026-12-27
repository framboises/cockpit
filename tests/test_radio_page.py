"""Page Radio (radio_page.py) : vue d'edition et routes HTTP (CODING, ?as=user|manager)."""
import os
from datetime import datetime, timezone

import pytest
from pymongo import MongoClient

import radio_page as RP

TEST_DB = "titan_test_radio"
STATE = {"deny": False, "page": True}


def test_edition_view_missing_file_is_null():
    v = RP.edition_view([{"fichier": "analyses.json", "data": {"x": 1}}], None)
    assert v["analyses"]["analyses.json"] == {"x": 1}
    assert v["analyses"]["medspec_agregats.json"] is None and v["lot"] is None


def test_edition_view_lot_comptage():
    lot = {"manifest": {"comptage": {"echanges": 3}}, "imported_at": "i", "expire_at": "e"}
    v = RP.edition_view([], lot)
    assert v["lot"] == {"echanges": 3, "imported_at": "i", "expire_at": "e"}


@pytest.fixture
def web(tmp_path, monkeypatch):
    import app as APP
    import pcorg_radio as PR
    client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1000)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip("MongoDB local injoignable")
    client.drop_database(TEST_DB)
    d = client[TEST_DB]
    now = datetime(2026, 9, 1, tzinfo=timezone.utc)
    d.radio_analyses.insert_one({"event": "24H", "year": 2026, "fichier": "analyses.json",
                                 "data": {"a": 1}, "courant": True, "imported_at": now, "expire_at": now})
    d.radio_lots.insert_one({"_id": "L1", "event": "24H", "year": 2026, "imported_at": now,
                             "expire_at": now, "manifest": {"comptage": {"echanges": 2}}})
    root = tmp_path / "audio"
    (root / "FLUX").mkdir(parents=True)
    (root / "FLUX" / "a.mp3").write_bytes(b"abc")
    (root / "FLUX" / "m.mp3").write_bytes(b"abc")
    d.radio_transmissions.insert_many([
        {"_id": "tx-flux1", "canal": "FLUX", "date": "2026-06-13", "heure": "10:00:00",
         "radio_id": "1", "duree": 3, "texte": "brut", "texte_corrige": "propre",
         "audio": "FLUX/a.mp3", "rattache_fiche": False},
        {"_id": "tx-lnk01", "canal": "FLUX", "date": "2026-06-13", "heure": "10:02:00",
         "audio": "FLUX/a.mp3", "rattache_fiche": True},
        {"_id": "tx-med01", "canal": "MED SPEC", "date": "2026-06-13", "heure": "10:01:00",
         "texte": "x", "audio": "FLUX/m.mp3"},
    ])
    d.pcorg.insert_one({"_id": "fx", "category": "CAT.Lisible", "radio_links": [{"tx_id": "tx-lnk01"}]})
    monkeypatch.setenv("RADIO_AUDIO_ROOT", str(root))
    monkeypatch.setattr(RP, "_db", lambda: d)
    monkeypatch.setattr(PR, "_db", lambda: d)
    monkeypatch.setattr(PR, "_cat_allowed", lambda p, c: c == "CAT.Lisible" and not STATE["deny"])
    monkeypatch.setattr(PR, "_radio_page_allowed", lambda: STATE["page"])
    STATE.update(deny=False, page=True)
    monkeypatch.setattr(APP, "CODING", True)
    monkeypatch.setitem(APP.app.config, "WTF_CSRF_ENABLED", False)
    monkeypatch.setitem(APP.app.config, "TESTING", True)
    yield APP.app.test_client()
    client.drop_database(TEST_DB)
    client.close()


def test_http_manager_allowed_user_refused(web):
    c = web
    for url in ("/api/radio/editions", "/api/radio/edition?event=24H&year=2026", "/radio"):
        assert c.get(url + ("&" if "?" in url else "?") + "as=manager").status_code == 200, url
        assert c.get(url + ("&" if "?" in url else "?") + "as=user").status_code in (302, 401, 403), url


def test_http_editions_and_edition(web):
    e = web.get("/api/radio/editions?as=manager").get_json()
    assert [(x["event"], x["year"]) for x in e] == [("24H", 2026)]
    v = web.get("/api/radio/edition?event=24H&year=2026&as=manager").get_json()
    assert v["analyses"]["analyses.json"] == {"a": 1} and v["analyses"]["memoire.json"] is None
    assert v["lot"]["echanges"] == 2
    assert web.get("/api/radio/edition?event=zz&year=2026&as=manager").status_code == 404
    assert web.get("/api/radio/edition?event=24H&year=abc&as=manager").status_code == 400


def test_http_echanges_filters_medspec(web):
    r = web.get("/api/radio/echanges?ids=tx-flux1,tx-med01&as=manager").get_json()
    assert [x["id"] for x in r] == ["tx-flux1"]
    assert r[0]["texte"] == "propre" and r[0]["audio"] is True


def test_http_audio_unlinked(web):
    a = "/api/pcorg/radio/audio/tx-flux1"
    assert web.get(a + "?as=user").status_code == 404
    assert web.get(a + "?as=manager").status_code == 200
    assert web.get("/api/pcorg/radio/audio/tx-med01?as=manager").status_code == 404


def test_http_linked_readable_served_to_user(web):
    assert web.get("/api/pcorg/radio/audio/tx-lnk01?as=user").status_code == 200


def test_http_linked_forbidden_refused_for_manager(web):
    STATE["deny"] = True
    assert web.get("/api/pcorg/radio/audio/tx-lnk01?as=manager").status_code == 404
    ids = [x["id"] for x in web.get("/api/radio/echanges?ids=tx-flux1,tx-lnk01&as=manager").get_json()]
    assert ids == ["tx-flux1"]


def test_http_unlinked_refused_without_radio_page(web):
    STATE["page"] = False
    assert web.get("/api/pcorg/radio/audio/tx-flux1?as=manager").status_code == 404
    assert web.get("/api/radio/echanges?ids=tx-flux1&as=manager").get_json() == []
