"""Lecture et verification du zip du lot radio (radio_lot.py)."""
import hashlib
import json
import zipfile
from datetime import datetime, timezone

import pytest

import radio_lot as L

TX1 = "rc26-0123456789abcdef"
TX2 = "rc26-fedcba9876543210"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def make_lot(tmp_path, drop=None, manifest=None, corrupt=None, extra=None, tx=None,
             drop_audio=False):
    """Ecrit un zip de lot v2 minimal et rend son chemin."""
    txs = [
        {"id": TX1, "canal": "SUD EST", "date": "2026-09-26", "heure": "07:31:02",
         "radio_id": "24058", "duree": 4.2, "texte": "brut", "texte_corrige": "corrige",
         "audio": "24H_CAMIONS/2026/SUD_EST/%s.mp3" % TX1,
         "event": "24H CAMIONS", "year": 2026},
        {"id": TX2, "canal": "FLUX", "date": "2026-09-26", "heure": "08:00:00",
         "radio_id": "24059", "duree": 2.0, "texte": "b", "texte_corrige": "c",
         "audio": "24H_CAMIONS/2026/FLUX/%s.mp3" % TX2,
         "event": "24H CAMIONS", "year": 2026, "rattache_fiche": False},
    ]
    for i, over in enumerate(tx or []):
        txs[i].update(over)
    files = {
        "transmissions.jsonl": ("\n".join(json.dumps(t) for t in txs) + "\n").encode(),
        "liens.json": json.dumps(
            {"f1": [{"tx_id": TX1, "score": 1.4, "ecart_min": -3.0}]}).encode(),
        "analyses.json": json.dumps({"version": 2}).encode(),
        "retex_radio.json": json.dumps({"section": "radio_et_communications"}).encode(),
    }
    man = {"type": "lot_radio", "version": 2, "epreuve": "24H CAMIONS", "annee": 2026,
           "expire_le": "2029-09-27",
           "fichiers": {k: _sha(v) for k, v in files.items()}}
    man.update(manifest or {})
    if corrupt:
        files[corrupt] = files[corrupt] + b" "
    path = tmp_path / "lot.zip"
    with zipfile.ZipFile(path, "w") as z:
        if drop != "manifest.json":
            z.writestr("manifest.json", json.dumps(man))
        for k, v in files.items():
            if k != drop:
                z.writestr(k, v)
        if not drop_audio:
            for t in txs:
                z.writestr("audio/" + t["audio"], b"mp3")
        for k, v in (extra or {}).items():
            z.writestr(k, v)
    return str(path)


def test_expire_at_is_next_paris_midnight_in_utc():
    assert L.expire_at_from("2029-09-27") == datetime(2029, 9, 27, 22, 0, tzinfo=timezone.utc)
    assert L.expire_at_from("2029-01-15") == datetime(2029, 1, 15, 23, 0, tzinfo=timezone.utc)


def test_open_valid_v2_lot(tmp_path):
    lot = L.open_lot(make_lot(tmp_path))
    assert lot["version"] == 2 and lot["event"] == "24H CAMIONS" and lot["year"] == 2026
    assert set(lot["analyses"]) == {"analyses.json", "retex_radio.json"}
    assert lot["transmissions"]["rc26-0123456789abcdef"]["rattache_fiche"] is True
    assert lot["transmissions"][TX2]["rattache_fiche"] is False
    assert lot["expurge"] == {"analyses.json": False, "retex_radio.json": False}
    assert lot["expire_at"] == datetime(2029, 9, 27, 22, 0, tzinfo=timezone.utc)
    assert len(lot["lot_id"]) == 64
    assert lot["liens"]["f1"][0]["tx_id"] == TX1
    assert lot["audio"]["24H_CAMIONS/2026/SUD_EST/%s.mp3" % TX1].startswith("audio/")


@pytest.mark.parametrize("override,code", [
    ({"drop": "manifest.json"}, "manifeste_absent"),
    ({"manifest": {"version": 9}}, "version_non_supportee"),
    ({"corrupt": "liens.json"}, "empreinte_fausse"),
    ({"extra": {"notes.txt": b"x"}}, "fichier_non_liste"),
    ({"extra": {"../evil.mp3": b"x"}}, "chemin_dangereux"),
    ({"tx": [{"canal": "MED SPEC"}]}, "medspec_refuse"),
    ({"extra": {"audio/24H_CAMIONS/2026/MED_SPEC/rc26-aaaaaaaaaaaaaaaa.mp3": b"x"}}, "medspec_refuse"),
    ({"drop_audio": True}, "audio_manquant"),
    ({"tx": [{"event": "24H MOTOS"}]}, "epreuve_incoherente"),
    ({"manifest": {"expire_le": "2020-01-01"}}, "lot_expire"),
    ({"drop": "liens.json"}, "fichier_absent"),
    ({"tx": [{"id": "x y"}]}, "identifiant_invalide"),
    ({"manifest": {"type": "autre"}}, "manifeste_invalide"),
])
def test_open_rejects(tmp_path, override, code):
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path, **override))
    assert e.value.code == code


def test_analysis_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "MAX_ANALYSIS_BYTES", 5)
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path))
    assert e.value.code == "analyse_trop_grosse"


def test_archive_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "MAX_UNCOMPRESSED", 10)
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path))
    assert e.value.code == "archive_trop_grosse"


def test_v3_expurge_flags(tmp_path):
    lot = L.open_lot(make_lot(tmp_path, manifest={"version": 3, "expurge": {"retex_radio.json": True}}))
    assert lot["expurge"]["retex_radio.json"] is True and lot["expurge"]["analyses.json"] is False


def test_expurge_ignored_before_v3(tmp_path):
    lot = L.open_lot(make_lot(tmp_path, manifest={"expurge": {"retex_radio.json": True}}))
    assert lot["expurge"]["retex_radio.json"] is False
