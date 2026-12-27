"""Simulation et application d'un lot radio (radio_lot.simulate / apply), MongoDB local."""
import os
from datetime import datetime

import pytest
from pymongo import MongoClient

import radio_lot as L
from test_radio_lot import TX1, TX2, make_lot

TEST_DB = "titan_test_radio"


@pytest.fixture
def db():
    client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1000)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip("MongoDB local injoignable")
    client.drop_database(TEST_DB)
    d = client[TEST_DB]
    d.pcorg.insert_one({"_id": "f1", "category": "PCO.Securite", "cockpit_rev": 3,
                           "event": "24H CAMIONS", "year": 2026})
    yield d
    client.drop_database(TEST_DB)
    client.close()


@pytest.fixture
def lot(tmp_path):
    return L.open_lot(make_lot(tmp_path))


@pytest.fixture
def audio_root(tmp_path):
    root = tmp_path / "audio_root"
    root.mkdir()
    return os.path.realpath(str(root))


def test_apply_writes_everything(db, lot, audio_root):
    rep = L.apply(db, lot, audio_root, by="admin@test")
    assert rep["echanges_ecrits"] == 2 and rep["fiches_ecrites"] == 1 and rep["analyses_inserees"] == 2
    tx = db.radio_transmissions.find_one({"_id": TX1})
    assert tx["expire_at"] == datetime(2029, 9, 27, 22, 0)  # pymongo rend naif UTC
    assert tx["lot_id"] == lot["lot_id"]
    assert os.path.isfile(os.path.join(audio_root, tx["audio"]))
    f1 = db.pcorg.find_one({"_id": "f1"})
    assert f1["radio_links"][0]["source"] == "auto" and f1["bounce_rev"] == 1
    assert db.radio_analyses.count_documents({"courant": True}) == 2
    assert db.radio_lots.count_documents({}) == 1
    assert db.radio_lots.find_one({"_id": lot["lot_id"]})["imported_by"] == "admin@test"


def test_apply_twice_is_idempotent(db, lot, audio_root):
    L.apply(db, lot, audio_root, by="a")
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["audio_copies"] == 0
    assert db.radio_transmissions.count_documents({}) == 2
    assert db.radio_analyses.count_documents({"courant": True}) == 2
    assert db.radio_analyses.count_documents({}) == 2
    assert db.radio_lots.count_documents({}) == 1


def test_apply_requires_audio_root(db, lot):
    with pytest.raises(L.LotError) as e:
        L.apply(db, lot, "", by="a")
    assert e.value.code == "audio_non_configure"


def test_new_lot_replaces_auto_links_keeps_others(db, lot, audio_root):
    db.pcorg.update_one({"_id": "f1"}, {"$set": {"radio_links": [{"tx_id": "rc26-x", "source": "manuel"}]}})
    L.apply(db, lot, audio_root, by="a")
    sources = [l["source"] for l in db.pcorg.find_one({"_id": "f1"})["radio_links"]]
    assert sorted(sources) == ["auto", "manuel"]


def test_apply_skips_fiche_changed_meanwhile(db, lot, audio_root, monkeypatch):
    monkeypatch.setattr(L, "_before_fiche_write",
                        lambda d, fid: d.pcorg.update_one({"_id": fid}, {"$inc": {"cockpit_rev": 1}}))
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["fiches_non_ecrites"] == ["f1"] and rep["fiches_ecrites"] == 0
    assert "radio_links" not in db.pcorg.find_one({"_id": "f1"})


def test_apply_backfills_expire_at_of_same_event(db, lot, audio_root):
    db.radio_transmissions.insert_one({"_id": "rc26-old0000000000000", "event": "24H CAMIONS", "year": 2026})
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["echeance_rattrapee"] == 1
    assert db.radio_transmissions.count_documents({"expire_at": None}) == 0


def test_second_lot_flips_current_analyses(db, lot, audio_root, tmp_path):
    L.apply(db, lot, audio_root, by="a")
    d2 = tmp_path / "second"
    d2.mkdir()
    lot2 = L.open_lot(make_lot(d2, manifest={"genere_le": "autre"}))
    assert lot2["lot_id"] != lot["lot_id"]
    rep = L.apply(db, lot2, audio_root, by="a")
    assert rep["analyses_inserees"] == 2
    assert db.radio_analyses.count_documents({"courant": True}) == 2
    assert db.radio_analyses.count_documents({"courant": False}) == 2


def test_orphan_links_dropped(db, tmp_path, audio_root):
    lot = L.open_lot(make_lot(tmp_path))
    lot["liens"]["f1"].append({"tx_id": "rc26-0000000000000000", "score": 1.0, "ecart_min": 0.0})
    sim = L.simulate(db, lot, audio_root)
    assert sim["liens"] == {"a_ecrire": 1, "ecartes": 1, "auto_retires": 0}
    L.apply(db, lot, audio_root, by="a")
    assert [l["tx_id"] for l in db.pcorg.find_one({"_id": "f1"})["radio_links"]] == [TX1]


def test_simulate_counts_without_writing(db, lot, audio_root):
    sim = L.simulate(db, lot, audio_root)
    assert sim["fiches"]["trouvees"] == 1 and sim["analyses"]["memoire.json"] == "indisponible"
    assert sim["analyses"]["analyses.json"] == "presente"
    assert sim["echanges"] == {"total": 2, "rattaches": 1, "cites_seulement": 1, "nouveaux": 2}
    assert sim["audio"] == {"total": 2, "nouveaux": 2, "deja_presents": 0}
    assert sim["liens"] == {"a_ecrire": 1, "ecartes": 0, "auto_retires": 0}
    assert sim["fiches"]["nb_introuvables"] == 0 and sim["medspec_verifiee"] is None
    assert db.radio_transmissions.count_documents({}) == 0
    assert db.radio_lots.count_documents({}) == 0


def test_simulate_after_apply_and_without_audio_root(db, lot, audio_root):
    db.radio_transmissions.insert_one({"_id": "rc26-old0000000000000"})
    L.apply(db, lot, audio_root, by="a")
    sim = L.simulate(db, lot, audio_root)
    assert sim["echanges"]["nouveaux"] == 0
    assert sim["audio"] == {"total": 2, "nouveaux": 0, "deja_presents": 2}
    assert sim["sans_echeance"] == 1
    sim = L.simulate(db, lot, None)
    assert sim["audio"] == {"total": 2, "nouveaux": 2, "deja_presents": 0}


def test_simulate_missing_fiche(db, tmp_path, audio_root):
    lot = L.open_lot(make_lot(tmp_path))
    lot["liens"]["zz"] = [{"tx_id": TX2, "score": 1.0, "ecart_min": 0.0}]
    sim = L.simulate(db, lot, audio_root)
    assert sim["fiches"]["introuvables"] == ["zz"] and sim["fiches"]["nb_introuvables"] == 1
    assert sim["liens"]["a_ecrire"] == 1


def _lot_with_links(tmp_path, links):
    lot = L.open_lot(make_lot(tmp_path))
    lot["liens"]["f1"] = links
    return lot


def test_auto_links_sorted_by_signed_ecart(db, tmp_path, audio_root):
    lot = _lot_with_links(tmp_path, [
        {"tx_id": TX2, "score": 1.0, "ecart_min": 3.0},
        {"tx_id": TX1, "score": 1.0, "ecart_min": -5.0},
        {"tx_id": TX1.replace("0123", "0124"), "score": 1.0, "ecart_min": None}])
    lot["transmissions"][TX1.replace("0123", "0124")] = dict(lot["transmissions"][TX1])
    L.apply(db, lot, audio_root, by="a")
    got = [l["tx_id"] for l in db.pcorg.find_one({"_id": "f1"})["radio_links"]]
    assert got == [TX1, TX2, TX1.replace("0123", "0124")]  # -5, 3, None


def test_fiche_with_only_orphan_links_loses_old_auto(db, tmp_path, audio_root):
    db.pcorg.update_one({"_id": "f1"}, {"$set": {"radio_links": [
        {"tx_id": "rc26-aaaaaaaaaaaaaaaa", "source": "auto"},
        {"tx_id": "rc26-bbbbbbbbbbbbbbbb", "source": "manuel"}]}})
    lot = _lot_with_links(tmp_path, [{"tx_id": "rc26-0000000000000000", "score": 1.0, "ecart_min": 0.0}])
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["fiches_ecrites"] == 1
    links = db.pcorg.find_one({"_id": "f1"})["radio_links"]
    assert [l["tx_id"] for l in links] == ["rc26-bbbbbbbbbbbbbbbb"]


def test_manual_link_wins_over_auto_same_tx(db, tmp_path, audio_root):
    db.pcorg.update_one({"_id": "f1"}, {"$set": {"radio_links": [{"tx_id": TX1, "source": "manuel"}]}})
    lot = _lot_with_links(tmp_path, [{"tx_id": TX1, "score": 1.0, "ecart_min": 0.0},
                                     {"tx_id": TX2, "score": 1.0, "ecart_min": 1.0}])
    L.apply(db, lot, audio_root, by="a")
    links = db.pcorg.find_one({"_id": "f1"})["radio_links"]
    assert [(l["tx_id"], l["source"]) for l in links] == [(TX1, "manuel"), (TX2, "auto")]


def test_other_event_fiche_never_written(db, lot, audio_root):
    db.pcorg.insert_one({"_id": "f2", "cockpit_rev": 1, "event": "24H MOTOS", "year": 2026})
    db.pcorg.insert_one({"_id": "f3", "cockpit_rev": 1, "event": "24H CAMIONS", "year": "2026"})
    lot["liens"]["f2"] = [{"tx_id": TX1, "score": 1.0, "ecart_min": 0.0}]
    lot["liens"]["f3"] = [{"tx_id": TX1, "score": 1.0, "ecart_min": 0.0}]
    sim = L.simulate(db, lot, audio_root)
    assert sim["fiches"]["hors_epreuve"] == 1 and sim["fiches"]["hors_epreuve_ids"] == ["f2"]
    assert sim["fiches"]["trouvees"] == 2 and sim["fiches"]["nb_introuvables"] == 0
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["fiches_hors_epreuve"] == 1 and rep["fiches_ecrites"] == 2
    assert "radio_links" not in db.pcorg.find_one({"_id": "f2"})


def test_simulate_shows_removed_auto_links(db, lot, audio_root):
    db.pcorg.update_one({"_id": "f1"}, {"$set": {"radio_links": [
        {"tx_id": "rc26-old0000000000000", "source": "auto"},
        {"tx_id": TX1, "source": "auto"},
        {"tx_id": "rc26-man0000000000000", "source": "manuel"}]}})
    sim = L.simulate(db, lot, audio_root)
    assert sim["liens"]["auto_retires"] == 1 and sim["fiches"]["videes"] == 0


def test_simulate_shows_emptied_fiches(db, lot, audio_root):
    db.pcorg.update_one({"_id": "f1"}, {"$set": {"radio_links": [
        {"tx_id": "rc26-old0000000000000", "source": "auto"}]}})
    lot["liens"]["f1"] = []
    sim = L.simulate(db, lot, audio_root)
    assert sim["liens"]["auto_retires"] == 1 and sim["fiches"]["videes"] == 1


def test_simulate_without_existing_auto_links_destroys_nothing(db, lot, audio_root):
    sim = L.simulate(db, lot, audio_root)
    assert sim["liens"]["auto_retires"] == 0 and sim["fiches"]["videes"] == 0
