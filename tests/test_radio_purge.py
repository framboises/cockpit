"""Purge a echeance des donnees radio (scripts/radio_purge.py, radio_retex.py)."""
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import radio_lot as L  # noqa: E402
import radio_purge as P  # noqa: E402
import radio_retex as R  # noqa: E402
from test_radio_lot import TX1, TX2  # noqa: E402
from test_radio_lot_apply import db, lot, audio_root  # noqa: E402,F401

BEFORE = datetime(2029, 9, 27, 21, 59, tzinfo=timezone.utc)
AFTER = datetime(2029, 9, 27, 22, 1, tzinfo=timezone.utc)


@pytest.fixture
def imported(db, lot, audio_root):
    L.apply(db, lot, audio_root, by="t")
    db.edition_retex.insert_many([
        {"_id": "r1", "event": "24H CAMIONS", "year": 2026,
         "dataset": {"blocs": {"radio": {"statut": "ok"}}}, "section_radio": {"x": 1}},
        {"_id": "r2", "event": "24H CAMIONS", "year": "2026",
         "dataset": {"blocs": {"radio": {"statut": "ok"}}}, "section_radio": {"x": 2}},
        {"_id": "r3", "event": "24H CAMIONS", "year": 2026, "dataset": {"blocs": {}}},
    ])
    return lot


def test_purge_nothing_before_expiry(db, imported, audio_root):
    rep = P.purge(db, audio_root, BEFORE, apply=True)
    assert rep == {"echanges": 0, "audio_supprimes": 0, "fiches_nettoyees": 0,
                   "analyses": 0, "lots": 0, "retex": 0,
                   "sans_echeance": 0, "audio_invalides": 0}
    assert db.radio_transmissions.count_documents({}) == 2


def test_purge_after_expiry_removes_all(db, imported, audio_root):
    paths = [os.path.join(audio_root, t["audio"]) for t in db.radio_transmissions.find()]
    rep = P.purge(db, audio_root, AFTER, apply=True)
    assert rep["echanges"] == 2 and rep["audio_supprimes"] == 2 and rep["fiches_nettoyees"] == 1
    assert not any(os.path.exists(p) for p in paths)
    f1 = db.pcorg.find_one({"_id": "f1"})
    assert f1["radio_links"] == [] and f1["bounce_rev"] == 2
    assert db.radio_transmissions.count_documents({}) == 0
    assert db.radio_analyses.count_documents({}) == 0 and db.radio_lots.count_documents({}) == 0
    assert rep["retex"] == 2


def test_purge_dry_run_writes_nothing(db, imported, audio_root):
    rep = P.purge(db, audio_root, AFTER, apply=False)
    assert rep["echanges"] == 2 and rep["audio_supprimes"] == 2 and rep["fiches_nettoyees"] == 1
    assert db.radio_transmissions.count_documents({}) == 2
    assert len(db.pcorg.find_one({"_id": "f1"})["radio_links"]) == 1
    assert db.radio_lots.count_documents({}) == 1
    assert db.edition_retex.find_one({"_id": "r1"})["dataset"]["blocs"]["radio"]["statut"] == "ok"
    assert all(os.path.exists(os.path.join(audio_root, t["audio"]))
               for t in db.radio_transmissions.find())


def test_purge_clears_retex_radio_section(db, imported, audio_root):
    P.purge(db, audio_root, AFTER, apply=True)
    for i in ("r1", "r2"):
        d = db.edition_retex.find_one({"_id": i})
        assert d["dataset"]["blocs"]["radio"]["statut"] == "purge"
        assert d["section_radio"] is None
    r3 = db.edition_retex.find_one({"_id": "r3"})
    assert "radio" not in r3["dataset"]["blocs"] and "section_radio" not in r3


def test_purge_missing_audio_file_ignored(db, imported, audio_root):
    tx = db.radio_transmissions.find_one({"_id": TX1})
    os.remove(os.path.join(audio_root, tx["audio"]))
    rep = P.purge(db, audio_root, AFTER, apply=True)
    assert rep["echanges"] == 2 and rep["audio_supprimes"] == 1


def test_purge_never_deletes_outside_root(db, imported, audio_root, tmp_path):
    outside = tmp_path / "secret.mp3"
    outside.write_bytes(b"x")
    db.radio_transmissions.update_one({"_id": TX2}, {"$set": {"audio": "../secret.mp3"}})
    rep = P.purge(db, audio_root, AFTER, apply=True)
    assert outside.exists() and rep["audio_supprimes"] == 1
    assert rep["echanges"] == 1 and rep["audio_invalides"] == 1
    assert db.radio_transmissions.count_documents({}) == 1
    assert db.radio_transmissions.find_one({"_id": TX2}) is not None
    assert len(db.pcorg.find_one({"_id": "f1"})["radio_links"]) == 0  # lien de TX1 seul


def test_purge_apply_requires_audio_root(db, imported):
    with pytest.raises(SystemExit) as e:
        P.purge(db, None, AFTER, apply=True)
    assert e.value.code == 2
    assert db.radio_transmissions.count_documents({}) == 2


def test_purge_retex_radio_direct(db, imported):
    assert R.purge_retex_radio(db, "24H CAMIONS", 2026, AFTER) == 2


def test_retex_failure_keeps_lots_then_rerun_resumes(db, imported, audio_root, monkeypatch):
    real = R.purge_retex_radio
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("panne")
        return real(*a, **k)

    monkeypatch.setattr(R, "purge_retex_radio", boom)
    with pytest.raises(RuntimeError):
        P.purge(db, audio_root, AFTER, apply=True)
    assert db.radio_lots.count_documents({}) == 1
    rep = P.purge(db, audio_root, AFTER, apply=True)
    assert rep["lots"] == 1 and rep["retex"] == 2
    assert db.radio_lots.count_documents({}) == 0
    assert db.edition_retex.find_one({"_id": "r1"})["dataset"]["blocs"]["radio"]["statut"] == "purge"


def test_exchanges_without_expiry_reported_not_deleted(db, imported, audio_root, caplog):
    db.radio_transmissions.insert_many([
        {"_id": "rc26-n1", "event": "24H CAMIONS", "year": 2026, "expire_at": None},
        {"_id": "rc26-n2", "event": "24H CAMIONS", "year": 2026}])
    with caplog.at_level("WARNING", logger="radio_purge"):
        rep = P.purge(db, audio_root, AFTER, apply=True)
    assert rep["sans_echeance"] == 2 and rep["echanges"] == 2
    assert db.radio_transmissions.count_documents({}) == 2
    assert "sans expire_at" in caplog.text


def test_already_purged_retex_skipped(db, imported):
    t0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert R.purge_retex_radio(db, "24H CAMIONS", 2026, t0) == 2
    assert R.purge_retex_radio(db, "24H CAMIONS", 2026, AFTER) == 0
    d = db.edition_retex.find_one({"_id": "r1"})
    assert d["dataset"]["blocs"]["radio"]["purge_le"].replace(tzinfo=timezone.utc) == t0


def test_dry_run_retex_count_matches_apply(db, imported, audio_root):
    dry = P.purge(db, audio_root, AFTER, apply=False)
    real = P.purge(db, audio_root, AFTER, apply=True)
    assert dry["retex"] == real["retex"] == 2
