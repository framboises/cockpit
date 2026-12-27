"""Import radio (radio_admin.py) : reassemblage des morceaux et balayage."""
import hashlib
import os
import time

import pytest

import radio_admin as A
from radio_lot import LotError


def _put(d, index, data):
    with open(os.path.join(str(d), "%05d.part" % index), "wb") as f:
        f.write(data)


def test_assemble_in_index_order(tmp_path):
    _put(tmp_path, 1, b"b")
    _put(tmp_path, 0, b"a")
    path = A.assemble(str(tmp_path), hashlib.sha256(b"ab").hexdigest(), 2)
    with open(path, "rb") as f:
        assert f.read() == b"ab"


def test_assemble_rejects_missing_chunk(tmp_path):
    _put(tmp_path, 0, b"a")
    with pytest.raises(LotError) as e:
        A.assemble(str(tmp_path), "", 2)
    assert e.value.code == "envoi_incomplet"


def test_assemble_rejects_wrong_sha(tmp_path):
    _put(tmp_path, 0, b"a")
    with pytest.raises(LotError) as e:
        A.assemble(str(tmp_path), "0" * 64, 1)
    assert e.value.code == "empreinte_envoi"


def test_assemble_skips_sha_when_empty(tmp_path):
    _put(tmp_path, 0, b"a")
    assert os.path.isfile(A.assemble(str(tmp_path), "", 1))


def test_sweep_removes_older_than_24h(tmp_path):
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    now = time.time()
    os.utime(str(old), (now - 25 * 3600, now - 25 * 3600))
    os.utime(str(new), (now - 3600, now - 3600))
    assert A.sweep(str(tmp_path), now=now) == 1
    assert not old.exists() and new.exists()


# ---------------------------------------------------------------------------
# Routes HTTP (vraie application, CODING : ?as=user simule un non-admin)

import hashlib as _hl
import time as _t

from pymongo import MongoClient
from test_radio_lot import make_lot

TEST_DB = "titan_test_radio"
API = "/api/admin/radio"


@pytest.fixture
def web(tmp_path, monkeypatch):
    import app as APP
    client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1000)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip("MongoDB local injoignable")
    client.drop_database(TEST_DB)
    d = client[TEST_DB]
    d.pcorg.insert_one({"_id": "f1", "category": "PCO.Securite", "cockpit_rev": 3,
                        "event": "24H CAMIONS", "year": 2026})
    root = tmp_path / "audio_root"
    root.mkdir()
    monkeypatch.setenv("RADIO_AUDIO_ROOT", str(root))
    monkeypatch.setattr(A, "_db", lambda: d)
    monkeypatch.setattr(A, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(A, "_JOBS", {})
    monkeypatch.setattr(APP, "CODING", True)
    monkeypatch.setitem(APP.app.config, "WTF_CSRF_ENABLED", False)
    monkeypatch.setitem(APP.app.config, "TESTING", True)
    yield APP.app.test_client(), tmp_path, d
    client.drop_database(TEST_DB)
    client.close()


def _wait(c, job, want):
    for _ in range(100):
        j = c.get("%s/job/%s" % (API, job)).get_json()
        if j["statut"] in want:
            return j
        _t.sleep(0.1)
    raise AssertionError(j)


def _send(c, data, sha=True):
    r = c.post(API + "/upload/start", json={
        "taille": len(data), "sha256": _hl.sha256(data).hexdigest() if sha else "", "nom": "lot.zip"})
    assert r.status_code == 200, r.data
    tok = r.get_json()["token"]
    r = c.post("%s/upload/%s/chunk?index=0" % (API, tok), data=data)
    assert r.get_json() == {"recus": 1}
    r = c.post("%s/upload/%s/finish" % (API, tok))
    assert r.status_code == 200
    return tok, r.get_json()["job"]


def test_http_non_admin_refuse(web):
    c = web[0]
    r = c.post(API + "/upload/start?as=user", json={"taille": 1, "nom": "a.zip"})
    assert r.status_code in (302, 401, 403)
    assert c.get(API + "/lots?as=user").status_code in (302, 401, 403)
    assert c.get(API + "/lots").status_code == 200
    assert c.get("/admin/radio").status_code == 200


def test_http_start_refuse_nom_et_taille(web):
    c = web[0]
    assert c.post(API + "/upload/start", json={"taille": 5, "nom": "a.txt"}).status_code == 400
    assert c.post(API + "/upload/start", json={"taille": 5 * 1024 ** 3, "nom": "a.zip"}).status_code == 400


def test_http_chunk_trop_gros_413(web):
    c = web[0]
    tok = c.post(API + "/upload/start", json={"taille": 100, "nom": "a.zip"}).get_json()["token"]
    r = c.post("%s/upload/%s/chunk?index=0" % (API, tok), data=b"x" * (8 * 1024 * 1024 + 1))
    assert r.status_code == 413
    assert c.post("%s/upload/%s/chunk?index=9" % (API, tok), data=b"x").status_code == 400


def test_http_finish_incomplet_400(web):
    c = web[0]
    tok = c.post(API + "/upload/start", json={"taille": 100, "nom": "a.zip"}).get_json()["token"]
    assert c.post("%s/upload/%s/finish" % (API, tok)).status_code == 400


def test_http_envoi_simulation_application(web):
    c, tmp, d = web
    data = open(make_lot(tmp), "rb").read()
    tok, job = _send(c, data)
    j = _wait(c, job, ("pret", "erreur"))
    assert j["statut"] == "pret", j
    assert j["simulation"]["echanges"]["total"] == 2
    assert j["simulation"]["expire_at"].startswith("2029-09-27T22:00")
    assert c.post("%s/job/%s/apply" % (API, job)).status_code == 200
    j = _wait(c, job, ("applique", "erreur"))
    assert j["statut"] == "applique", j
    assert j["rapport"]["echanges_ecrits"] == 2
    assert d.radio_lots.count_documents({}) == 1
    assert not os.path.exists(os.path.join(A.UPLOAD_DIR, tok))
    lots = c.get(API + "/lots").get_json()
    assert lots["lots"][0]["echanges"] == 2


def test_http_abandon_supprime_le_zip(web):
    c, tmp, d = web
    tok, job = _send(c, open(make_lot(tmp), "rb").read())
    assert _wait(c, job, ("pret", "erreur"))["statut"] == "pret"
    assert os.path.isfile(os.path.join(A.UPLOAD_DIR, tok, "lot.zip"))
    assert c.post("%s/job/%s/abandon" % (API, job)).status_code == 200
    assert not os.path.exists(os.path.join(A.UPLOAD_DIR, tok))
    assert c.get("%s/job/%s" % (API, job)).status_code == 404


def test_http_lot_corrompu_erreur(web):
    c, tmp, d = web
    tok, job = _send(c, b"pas un zip")
    j = _wait(c, job, ("pret", "erreur"))
    assert j["statut"] == "erreur" and j["erreur"]["code"]
    assert not os.path.exists(os.path.join(A.UPLOAD_DIR, tok))


def test_http_mauvais_sha_refuse(web):
    c, tmp, d = web
    tok = c.post(API + "/upload/start", json={"taille": 1, "nom": "a.zip", "sha256": "0" * 64}).get_json()["token"]
    c.post("%s/upload/%s/chunk?index=0" % (API, tok), data=b"a")
    job = c.post("%s/upload/%s/finish" % (API, tok)).get_json()["job"]
    j = _wait(c, job, ("erreur",))
    assert j["erreur"]["code"] == "empreinte_envoi"


def _start(c, taille=100):
    return c.post(API + "/upload/start", json={"taille": taille, "nom": "a.zip"})


def test_http_double_finish_409_et_job_pret(web):
    c, tmp, d = web
    data = open(make_lot(tmp), "rb").read()
    r = c.post(API + "/upload/start", json={"taille": len(data), "nom": "lot.zip"})
    tok = r.get_json()["token"]
    assert c.post("%s/upload/%s/chunk?index=0" % (API, tok), data=data).status_code == 200
    job = c.post("%s/upload/%s/finish" % (API, tok)).get_json()["job"]
    assert c.post("%s/upload/%s/finish" % (API, tok)).status_code == 409
    assert c.post("%s/upload/%s/chunk?index=0" % (API, tok), data=data).status_code == 409
    assert _wait(c, job, ("pret", "erreur"))["statut"] == "pret"


def test_http_quatrieme_envoi_429(web):
    c = web[0]
    for _ in range(3):
        assert _start(c).status_code == 200
    assert _start(c).status_code == 429


def test_sweep_session_non_terminee_2h(tmp_path):
    now = time.time()
    for name, fin in (("brouillon", False), ("termine", True)):
        d = tmp_path / name
        d.mkdir()
        (d / "meta.json").write_text('{"finished": %s}' % ("true" if fin else "false"))
        os.utime(str(d), (now - 3 * 3600, now - 3 * 3600))
    assert A.sweep(str(tmp_path), now=now) == 1
    assert not (tmp_path / "brouillon").exists() and (tmp_path / "termine").exists()


def test_sweep_jamais_le_dossier_d_un_job_vivant(tmp_path):
    now = time.time()
    d = tmp_path / "vivant"
    d.mkdir()
    os.utime(str(d), (now - 48 * 3600, now - 48 * 3600))
    assert A.sweep(str(tmp_path), now=now, live_dirs=[str(d)]) == 0
    assert d.exists()


def test_http_lots_et_page_balayent(web):
    c, tmp, d = web
    os.makedirs(A.UPLOAD_DIR)
    vieux = os.path.join(A.UPLOAD_DIR, "x" * 22)
    os.makedirs(vieux)
    old = time.time() - 48 * 3600
    os.utime(vieux, (old, old))
    c.get(API + "/lots")
    assert not os.path.exists(vieux)
    os.makedirs(vieux)
    os.utime(vieux, (old, old))
    c.get("/admin/radio")
    assert not os.path.exists(vieux)


def test_http_trois_jobs_vivants_429_au_finish(web):
    c, tmp, d = web
    data = open(make_lot(tmp), "rb").read()
    for _ in range(3):
        _, job = _send(c, data)
        assert _wait(c, job, ("pret", "erreur"))["statut"] == "pret"
    tok = c.post(API + "/upload/start", json={"taille": len(data), "nom": "lot.zip"}).get_json()["token"]
    c.post("%s/upload/%s/chunk?index=0" % (API, tok), data=data)
    assert c.post("%s/upload/%s/finish" % (API, tok)).status_code == 429


def test_http_apply_sur_job_non_pret_409(web):
    c, tmp, d = web
    tok, job = _send(c, b"pas un zip")
    assert _wait(c, job, ("erreur",))["statut"] == "erreur"
    assert c.post("%s/job/%s/apply" % (API, job)).status_code == 409


def test_sweep_uploads_expire_d_abord_les_jobs_prets(tmp_path, monkeypatch):
    monkeypatch.setattr(A, "UPLOAD_DIR", str(tmp_path))
    d = tmp_path / ("p" * 22)
    d.mkdir()
    old = time.time() - 25 * 3600
    os.utime(str(d), (old, old))
    with A._JOBS_LOCK:
        A._JOBS["jobpret" * 3] = {"created": old, "statut": "pret", "dir": str(d), "lot": {}}
    try:
        A._sweep_uploads()
        assert "jobpret" * 3 not in A._JOBS
        assert not d.exists()
    finally:
        A._JOBS.pop("jobpret" * 3, None)


def test_http_apply_job_pret_trop_vieux_409(web):
    c, tmp, d = web
    data = open(make_lot(tmp), "rb").read()
    _, job = _send(c, data)
    assert _wait(c, job, ("pret", "erreur"))["statut"] == "pret"
    A._JOBS[job]["created"] = _t.time() - A.JOB_TTL_S - 60
    r = c.post("%s/job/%s/apply" % (API, job))
    assert r.status_code == 409 and r.get_json()["error"] == "lot_expire_redeposer"
    assert A._JOBS[job]["statut"] == "pret"
