"""Socle du module Formation (formation/store.py) contre un MongoDB local jetable."""
import os
from datetime import datetime, timezone

import pytest
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, PyMongoError

from formation import store


@pytest.fixture
def db():
    try:
        client = MongoClient("mongodb://localhost:27017/", serverSelectionTimeoutMS=1500)
        client.server_info()
    except PyMongoError:
        pytest.skip("MongoDB local indisponible")
    name = "titan_test_formation_%d" % os.getpid()
    client.drop_database(name)
    d = client[name]
    store.ensure_indexes(d)
    yield d
    client.drop_database(name)


def test_nom_de_base_dev_et_prod(monkeypatch):
    monkeypatch.setenv("TITAN_ENV", "dev")
    assert store.nom_base() == "cockpit_formation_dev"
    monkeypatch.setenv("TITAN_ENV", "prod")
    assert store.nom_base() == "cockpit_formation"


def test_reglages_par_defaut(db):
    r = store.reglages(db)
    assert r["coef_amenagement"] == 1.33
    assert r["ponderations"] == {e: 1 for e in store.EPREUVES}
    assert r["debit_envoi_s"] == 2.0
    assert r["expediteur_nom"] == "PC Organisation - ACO"
    assert r["reply_to"] == "" and r["contact_rgpd"] == ""
    assert r["conservation_jusqu_au"] == "2027-01-30"
    # 08:00 Paris (UTC+1 en novembre) = 07:00 UTC
    assert r["ouverture"] == datetime(2026, 11, 30, 7, 0, tzinfo=timezone.utc)
    assert r["fermeture"] == datetime(2026, 12, 2, 22, 59, tzinfo=timezone.utc)


def test_maj_reglages_journalise(db):
    r = store.maj_reglages(db, {"coef_amenagement": 1.5}, "alice@x.fr")
    assert r["coef_amenagement"] == 1.5
    assert store.reglages(db)["coef_amenagement"] == 1.5
    j = db["journal_admin"].find_one({"action": "reglages"})
    assert j and j["auteur"] == "alice@x.fr"


def test_index_tentative_unique(db):
    t = db["tentatives"]
    t.insert_one({"campagne": store.CAMPAGNE, "candidat_id": "c1", "statut": "reinitialisee"})
    t.insert_one({"campagne": store.CAMPAGNE, "candidat_id": "c1", "statut": "en_cours"})
    with pytest.raises(DuplicateKeyError):
        t.insert_one({"campagne": store.CAMPAGNE, "candidat_id": "c1", "statut": "terminee"})


def test_index_envois_invitation_et_relance(db):
    e = db["envois"]
    base = {"campagne": store.CAMPAGNE, "candidat_id": "c1"}
    e.insert_one(dict(base, type="invitation"))
    e.insert_one(dict(base, type="relance"))
    with pytest.raises(DuplicateKeyError):
        e.insert_one(dict(base, type="invitation"))
    with pytest.raises(DuplicateKeyError):
        e.insert_one(dict(base, type="relance"))


def test_index_tentative_interrompue_compte(db):
    t = db["tentatives"]
    t.insert_one({"campagne": store.CAMPAGNE, "candidat_id": "c2", "statut": "interrompue"})
    with pytest.raises(DuplicateKeyError):
        t.insert_one({"campagne": store.CAMPAGNE, "candidat_id": "c2", "statut": "en_cours"})


def test_index_envois_des_decisions(db):
    """Jamais deux e-mails du meme type a un candidat (convocation, complementaire, refus)."""
    e = db["envois"]
    base = {"campagne": store.CAMPAGNE, "candidat_id": "c1"}
    for typ in ("convocation", "complementaire", "refus"):
        e.insert_one(dict(base, type=typ))
        with pytest.raises(DuplicateKeyError):
            e.insert_one(dict(base, type=typ))
    # types differents : autorises (complementaire passe ensuite en liste initiale)
    assert e.count_documents(base) == 3


def test_gabarits_de_decision_par_defaut(db):
    r = store.reglages(db)
    assert r["creneaux"] == []
    g = r["gabarits_decision"]
    assert set(g) == {"convocation", "complementaire", "refus"}
    assert g["convocation"]["objet"] == "PC Organisation : votre convocation à la sélection du {creneau}"
    assert "[à compléter]" in g["convocation"]["corps"] and "{creneau}" in g["convocation"]["corps"]
    assert g["complementaire"]["objet"] == "PC Organisation : vous êtes sur la liste complémentaire"
    assert g["refus"]["objet"] == "PC Organisation : votre candidature"
    signature = "Ludovic Arnault\nDirecteur des opérations adjoint\nAutomobile Club de l'Ouest"
    assert store.GABARIT_DEFAUT["corps"].endswith(signature)
    for typ in g:
        assert g[typ]["corps"].startswith("Bonjour {prenom},\n\n")
        assert g[typ]["corps"].endswith("\n\n" + signature)
        for q in (chr(0x2018), chr(0x2019), chr(0x201C), chr(0x201D)):
            assert q not in g[typ]["corps"] and q not in g[typ]["objet"]
    # un type enregistre seul ne fait pas disparaitre les autres
    db["reglages"].update_one({"_id": store.CAMPAGNE}, {"$set": {
        "gabarits_decision": {"refus": {"objet": "O", "corps": "C"}}}}, upsert=True)
    g = store.reglages(db)["gabarits_decision"]
    assert g["refus"] == {"objet": "O", "corps": "C"}
    assert g["convocation"] == store.GABARITS_DECISION_DEFAUT["convocation"]
