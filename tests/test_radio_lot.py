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
           "expire_le": "2029-09-27", "periode": {"debut": "2026-09-26", "fin": "2026-09-27"},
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
    ({"tx": [{"audio": "24H_CAMIONS/2026/SUD_EST/./rc26-0123456789abcdef.mp3"}]},
     "chemin_dangereux"),
    ({"tx": [{"audio": "24H_CAMIONS/2026/SUD_EST//rc26-0123456789abcdef.mp3"}]},
     "chemin_dangereux"),
    ({"extra": {"audio/24H_CAMIONS/2026/SUD_EST/rc26-aaaaaaaaaaaaaaaa.mp3": b"x"}},
     "audio_non_reference"),
    ({"tx": [{"event": "24H MOTOS"}]}, "epreuve_incoherente"),
    ({"manifest": {"expire_le": "2020-01-01"}}, "lot_expire"),
    ({"extra": {"audio/MED_SPEC/x.mp3": b"x"}}, "medspec_refuse"),
    ({"extra": {"audio/24H_CAMIONS/MED_SPEC/x.mp3": b"x"}}, "medspec_refuse"),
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


def test_orphan_link_is_kept(tmp_path):
    path = make_lot(tmp_path)
    # reecrit liens.json avec un lien orphelin et recalcule l'empreinte
    src = zipfile.ZipFile(path)
    liens = json.dumps({"f1": [{"tx_id": TX1, "score": 1.0, "ecart_min": -1.0},
                               {"tx_id": "rc26-0000000000000000", "score": 1.0, "ecart_min": 0.0}]}).encode()
    man = json.loads(src.read("manifest.json"))
    man["fichiers"]["liens.json"] = _sha(liens)
    out = str(tmp_path / "orphan.zip")
    with zipfile.ZipFile(out, "w") as z:
        for i in src.infolist():
            if i.filename == "manifest.json":
                z.writestr(i.filename, json.dumps(man))
            elif i.filename == "liens.json":
                z.writestr(i.filename, liens)
            else:
                z.writestr(i.filename, src.read(i.filename))
    lot = L.open_lot(out)
    assert [l["tx_id"] for l in lot["liens"]["f1"]] == [TX1, "rc26-0000000000000000"]


def test_manifest_or_liens_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "MAX_META_BYTES", 5)
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path))
    assert e.value.code == "fichier_trop_gros"


def test_transmissions_too_big(tmp_path, monkeypatch):
    monkeypatch.setattr(L, "MAX_TRANSMISSIONS_BYTES", 5)
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path))
    assert e.value.code == "fichier_trop_gros"


def test_expiry_beyond_policy_refused(tmp_path):
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path, manifest={"expire_le": "2031-09-27"}))
    assert e.value.code == "expiration_hors_politique"


def test_periode_fin_required_from_v2(tmp_path):
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path, manifest={"periode": {}}))
    assert e.value.code == "manifeste_invalide"


def test_v1_without_periode_skips_bound(tmp_path):
    lot = L.open_lot(make_lot(tmp_path, manifest={"version": 1, "periode": None, "expire_le": "2029-12-31"}))
    assert lot["version"] == 1


def test_v1_without_periode_still_bounded(tmp_path):
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path, manifest={"version": 1, "periode": None,
                                                "expire_le": "2035-01-01"}))
    assert e.value.code == "expiration_hors_politique"


def test_open_accepts_zip_directory_entries(tmp_path):
    lot = L.open_lot(make_lot(tmp_path, extra={"audio/24H_CAMIONS/2026/": b""}))
    assert len(lot["audio"]) == 2
