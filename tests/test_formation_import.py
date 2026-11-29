"""Import de l'export Forms (formation/importer.py) contre un MongoDB local jetable."""
import os
from datetime import datetime, timezone

import openpyxl
import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from formation import store
from formation.importer import importer
from formation.normalise import normaliser_email, normaliser_tel

ENTETE = ["Id", "Heure de début", "Heure de fin", "Adresse de messagerie", "Nom", "Nom1",
          "Prénom", "Téléphone mobile", "Adresse e-mail", "Code postal de résidence"]


@pytest.fixture
def db():
    try:
        client = MongoClient("mongodb://localhost:27017/", serverSelectionTimeoutMS=1500)
        client.server_info()
    except PyMongoError:
        pytest.skip("MongoDB local indisponible")
    name = "titan_test_formation_imp_%d" % os.getpid()
    client.drop_database(name)
    d = client[name]
    store.ensure_indexes(d)
    yield d
    client.drop_database(name)


def _xlsx(tmp_path, lignes):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(ENTETE)
    for i, (fid, fin, nom, prenom, tel, email) in enumerate(lignes):
        ws.append([fid, fin, fin, "anonymous", None, nom, prenom, tel, email, "72000"])
    p = tmp_path / "export.xlsx"
    wb.save(p)
    return p.read_bytes()


def D(h, mn=0):
    return datetime(2026, 11, 19, h, mn, 0)


def test_normaliser_tel():
    assert normaliser_tel("+33 6 17 96 31 79") == "0617963179"
    assert normaliser_tel("0617963179") == "0617963179"
    assert normaliser_tel("744813103") == "0744813103"
    assert normaliser_tel("612345678") == "0612345678"
    assert normaliser_tel("0695") is None
    assert normaliser_tel("123456789") is None
    assert normaliser_tel(612345678) == "0612345678"
    assert normaliser_tel(None) is None


def test_normaliser_email():
    assert normaliser_email(" F.Arbia@Gmail.com ") == "f.arbia@gmail.com"
    assert normaliser_email("pas-un-email") is None
    assert normaliser_email("") is None


def test_import_basique_heure_utc(db, tmp_path):
    r = importer(db, _xlsx(tmp_path, [(1, D(15, 19), "Arbia", "Fatima", "0617963179", "F.Arbia@x.fr")]), "a@x.fr")
    assert (r["lignes"], r["crees"]) == (1, 1)
    c = db["candidats"].find_one({"email": "f.arbia@x.fr"})
    assert c["tel4"] == "3179" and c["amenagement"] is False and c["fictif"] is False
    # 15:19 Paris (UTC+1 en novembre) = 14:19 UTC
    assert c["forms_repondu_le"].replace(tzinfo=timezone.utc) == datetime(2026, 11, 19, 14, 19, tzinfo=timezone.utc)
    assert db["imports"].count_documents({}) == 1


def test_doublon_garde_le_plus_recent(db, tmp_path):
    r = importer(db, _xlsx(tmp_path, [
        (1, D(10), "Ancien", "A", "0600000001", "dup@x.fr"),
        (2, D(12), "Recent", "A", "0600000002", "DUP@x.fr")]), "a@x.fr")
    assert r["crees"] == 1
    assert r["doublons"] == [{"email": "dup@x.fr", "ids_forms": [1, 2], "garde": 2}]
    c = db["candidats"].find_one({"email": "dup@x.fr"})
    assert c["forms_id"] == 2 and c["nom"] == "Recent"
    assert db["candidats"].count_documents({}) == 1


def test_inexploitables(db, tmp_path):
    """Sans e-mail : ecarte. Mobile illisible (29/11) : garde, signale « mobile douteux »."""
    r = importer(db, _xlsx(tmp_path, [
        (1, D(10), "A", "A", "0600000001", None),
        (2, D(10), "B", "B", "123", "b@x.fr"),
        (3, D(10), "C", "C", "+33 6 00 00 00 03", "c@x.fr")]), "a@x.fr")
    assert r["crees"] == 2
    assert {i["forms_id"] for i in r["inexploitables"]} == {1}
    assert all(i["motif"] for i in r["inexploitables"])
    assert [(m["email"], m["tel4"]) for m in r["mobiles_douteux"]] == [("b@x.fr", None)]
    b = db["candidats"].find_one({"email": "b@x.fr"})
    assert b["tel"] is None and b["tel4"] is None and b["mobile_douteux"] is True and b["tel_saisi"] == "123"


def test_mobile_illisible_garde_ses_4_derniers_chiffres(db, tmp_path):
    r = importer(db, _xlsx(tmp_path, [
        (1, D(10), "A", "A", "06088853831", "a@x.fr"),   # chiffre en trop
        (2, D(10), "B", "B", "06 6 33 74 74", "b@x.fr"),  # chiffre manquant
        (3, D(10), "C", "C", "abdallah", "c@x.fr")]), "x")
    assert {m["email"]: m["tel4"] for m in r["mobiles_douteux"]} == {"a@x.fr": "3831", "b@x.fr": "7474", "c@x.fr": None}
    assert db["candidats"].find_one({"email": "a@x.fr"})["tel4"] == "3831"


def test_reimport_n_ecrase_pas_un_mobile_corrige(db, tmp_path):
    importer(db, _xlsx(tmp_path, [(1, D(10), "A", "A", "0695", "a@x.fr")]), "x")
    db["candidats"].update_one({"email": "a@x.fr"}, {"$set": {
        "tel": "0612345678", "tel4": "5678", "mobile_douteux": False, "mobile_corrige": True}})
    r = importer(db, _xlsx(tmp_path, [(1, D(10), "A", "A", "0695", "a@x.fr")]), "x")
    a = db["candidats"].find_one({"email": "a@x.fr"})
    assert (a["tel"], a["tel4"], a["mobile_douteux"]) == ("0612345678", "5678", False)
    assert r["inchanges"] == 1


def test_relance_ne_touche_pas_tentatives(db, tmp_path):
    importer(db, _xlsx(tmp_path, [(1, D(10), "Ancien", "A", "0600000001", "a@x.fr")]), "x")
    c = db["candidats"].find_one({"email": "a@x.fr"})
    db["candidats"].update_one({"_id": c["_id"]}, {"$set": {"amenagement": True}})
    db["tentatives"].insert_one({"campagne": store.CAMPAGNE, "candidat_id": str(c["_id"]), "statut": "en_cours"})
    db["envois"].insert_one({"campagne": store.CAMPAGNE, "candidat_id": str(c["_id"]), "type": "invitation"})
    r = importer(db, _xlsx(tmp_path, [(1, D(10), "Nouveau", "A", "0600000001", "a@x.fr")]), "x")
    assert (r["crees"], r["mis_a_jour"]) == (0, 1)
    c2 = db["candidats"].find_one({"_id": c["_id"]})
    assert c2["nom"] == "Nouveau" and c2["amenagement"] is True
    assert db["tentatives"].count_documents({}) == 1 and db["envois"].count_documents({}) == 1
    r = importer(db, _xlsx(tmp_path, [(1, D(10), "Nouveau", "A", "0600000001", "a@x.fr")]), "x")
    assert r["inchanges"] == 1 and r["mis_a_jour"] == 0


def test_absents_du_fichier(db, tmp_path):
    importer(db, _xlsx(tmp_path, [(1, D(10), "A", "A", "0600000001", "a@x.fr"),
                                  (2, D(10), "B", "B", "0600000002", "b@x.fr")]), "x")
    r = importer(db, _xlsx(tmp_path, [(1, D(10), "A", "A", "0600000001", "a@x.fr")]), "x")
    assert r["absents_du_fichier"] == ["b@x.fr"]


def test_aucune_colonne_superflue(db, tmp_path):
    importer(db, _xlsx(tmp_path, [(1, D(10), "A", "A", "0600000001", "a@x.fr")]), "x")
    c = db["candidats"].find_one({"email": "a@x.fr"})
    # tel_saisi : la saisie brute du mobile, pour corriger une erreur de frappe (29/11)
    assert set(c) - {"_id"} == {"campagne", "forms_id", "nom", "prenom", "email", "tel", "tel4",
                                "tel_saisi", "mobile_douteux",
                                "amenagement", "fictif", "forms_repondu_le", "importe_le", "maj_le"}
