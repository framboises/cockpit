"""Import de l'export Forms (formation/importer.py) contre un MongoDB local jetable."""
import os
from datetime import datetime, timezone

import openpyxl
import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

from formation import store
from formation.importer import importer, voeu_code
from formation.normalise import normaliser_email, normaliser_tel

ENTETE = ["Id", "Heure de début", "Heure de fin", "Adresse de messagerie", "Nom", "Nom1",
          "Prénom", "Téléphone mobile", "Adresse e-mail", "Code postal de résidence"]


@pytest.fixture
def db():
    try:
        client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1500)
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
    # voeu1 / voeu2 : voeux de creneau de selection, necessaires a la convocation (02/12)
    assert set(c) - {"_id"} == {"campagne", "forms_id", "nom", "prenom", "email", "tel", "tel4",
                                "tel_saisi", "mobile_douteux", "score_dossier", "voeu1", "voeu2",
                                "amenagement", "fictif", "forms_repondu_le", "importe_le", "maj_le"}


# --- Voeux de creneau de selection (02/12) --------------------------------------------

Q1 = "La sélection dure une demi-journée, sur le Circuit, sans préparation. Quel créneau préférez-vous ?"
Q2 = "Votre deuxième choix de créneau"
SAM_M = "Samedi 12 décembre, matin (8 h 15 à 11 h 50)"
SAM_AM = "Samedi 12 décembre, après-midi (13 h 45 à 17 h 20)"
DIM_M = "Dimanche 13 décembre, matin (8 h 15 à 11 h 50)"
DIM_AM = "Dimanche 13 décembre, après-midi (13 h 45 à 17 h 20)"
JANV = "Aucun de ces créneaux : proposez-moi une session en janvier"
AUCUN = "Aucun autre créneau possible"


def _xlsx_voeux(tmp_path, lignes):
    """Export avec les deux questions de creneau (et la question des creneaux de formation,
    au pluriel, qui ne doit pas etre prise pour un voeu)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(ENTETE + ["La formation représente 10 à 12 jours. Quels créneaux vous conviennent ?", Q1, Q2])
    for fid, email, v1, v2 in lignes:
        ws.append([fid, D(10), D(10), "anonymous", None, "N%d" % fid, "P", "060000000%d" % (fid % 10), email,
                   "72000", "Samedis;Dimanches", v1, v2])
    p = tmp_path / "voeux.xlsx"
    wb.save(p)
    return p.read_bytes()


def test_voeu_code_par_mots_cles():
    assert voeu_code(SAM_M) == "sam_matin"
    assert voeu_code(SAM_AM) == "sam_am"
    assert voeu_code(DIM_M) == "dim_matin"
    assert voeu_code(DIM_AM) == "dim_am"
    assert voeu_code(JANV) == "janvier"
    assert voeu_code(AUCUN) == "aucun"
    # casse, accents, tirets, espaces : indifferents
    assert voeu_code("  SAMEDI 12 DECEMBRE, APRES MIDI ") == "sam_am"
    assert voeu_code("dimanche matin") == "dim_matin"
    assert voeu_code("Dimanche 13 décembre, après\u2011midi") == "dim_am"
    assert voeu_code("Session en Janvier") == "janvier"
    # vide ou inconnu : null
    for v in (None, "", "   ", "Samedi", "matin", "Samedi ou dimanche matin", "samedi matin et après-midi", 12):
        assert voeu_code(v) is None, v


def test_import_lit_les_voeux(db, tmp_path):
    r = importer(db, _xlsx_voeux(tmp_path, [
        (1, "a@x.fr", SAM_M, DIM_AM), (2, "b@x.fr", JANV, AUCUN), (3, "c@x.fr", DIM_M, None),
        (4, "d@x.fr", "n'importe quoi", "")]), "x")
    v = {c["email"]: (c["voeu1"], c["voeu2"]) for c in db["candidats"].find()}
    assert v == {"a@x.fr": ("sam_matin", "dim_am"), "b@x.fr": ("janvier", "aucun"),
                 "c@x.fr": ("dim_matin", None), "d@x.fr": (None, None)}
    assert r["voeux"]["colonnes"] is True
    assert r["voeux"]["voeu1"] == {"sam_matin": 1, "janvier": 1, "dim_matin": 1}
    assert r["voeux"]["voeu2"] == {"dim_am": 1, "aucun": 1}
    assert r["voeux"]["lus"] == 3 and r["voeux"]["inconnus"] == 1
    # reimport : les voeux modifies sont mis a jour
    r = importer(db, _xlsx_voeux(tmp_path, [
        (1, "a@x.fr", SAM_AM, None), (2, "b@x.fr", JANV, AUCUN), (3, "c@x.fr", DIM_M, None),
        (4, "d@x.fr", "n'importe quoi", "")]), "x")
    assert (r["mis_a_jour"], r["inchanges"]) == (1, 3)
    a = db["candidats"].find_one({"email": "a@x.fr"})
    assert (a["voeu1"], a["voeu2"]) == ("sam_am", None)


def test_import_sans_colonnes_de_voeux(db, tmp_path):
    """Colonnes absentes : l'import passe, voeux a null pour un nouveau candidat ; un
    reimport d'un fichier sans ces colonnes n'efface pas les voeux deja lus."""
    importer(db, _xlsx_voeux(tmp_path, [(1, "a@x.fr", SAM_M, DIM_AM)]), "x")
    r = importer(db, _xlsx(tmp_path, [(1, D(10), "N1", "P", "0600000001", "a@x.fr"),
                                      (2, D(10), "B", "B", "0600000002", "b@x.fr")]), "x")
    assert r["voeux"]["colonnes"] is False and r["voeux"]["lus"] == 0
    v = {c["email"]: (c["voeu1"], c["voeu2"]) for c in db["candidats"].find()}
    assert v == {"a@x.fr": ("sam_matin", "dim_am"), "b@x.fr": (None, None)}


def test_score_dossier_lu_et_garde(db, tmp_path):
    """Colonne « Score dossier /100 » (02/12) : lue, bornee 0-100 ; un fichier sans la colonne
    garde le score deja lu."""
    import openpyxl
    def fichier(avec):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(ENTETE + (["Score dossier /100"] if avec else []))
        ws.append([1, D(10), D(10), "anonymous", None, "A", "A", "0600000001", "a@x.fr", "72000"] + ([72.5] if avec else []))
        ws.append([2, D(10), D(10), "anonymous", None, "B", "B", "0600000002", "b@x.fr", "72000"] + (["150"] if avec else []))
        p = tmp_path / ("d%d.xlsx" % avec)
        wb.save(p)
        return p.read_bytes()
    r = importer(db, fichier(True), "x")
    assert r["dossiers"] == {"colonne": True, "lus": 1}
    assert db["candidats"].find_one({"email": "a@x.fr"})["score_dossier"] == 72.5
    assert db["candidats"].find_one({"email": "b@x.fr"})["score_dossier"] is None
    importer(db, fichier(False), "x")
    assert db["candidats"].find_one({"email": "a@x.fr"})["score_dossier"] == 72.5
