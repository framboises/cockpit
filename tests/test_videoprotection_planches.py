"""Planches des vues du dossier (20/12/2026) : captures avec / sans masques
deja enregistrees, jamais de capture pour une vue de piste, repere = numero
propre de la vue, aucune adresse IP dans le PDF."""
import os
import time

from videoprotection import planches as PL
from videoprotection import production as PR

CID = "a" * 24
CID2 = "b" * 24


def _jpg(p, age_s=0):
    from PIL import Image
    Image.new("RGB", (32, 18), (120, 130, 140)).save(str(p), "JPEG")
    t = time.time() - age_s
    os.utime(str(p), (t, t))


def test_emplacements_avec_et_sans_masques(tmp_path):
    _jpg(tmp_path / (CID + "_ch2_masque.jpg"), 100)
    _jpg(tmp_path / (CID + "_ch2_sansmasque.jpg"), 200)
    _jpg(tmp_path / (CID + "_ch2_latest.jpg"), 100)
    e = PL.emplacements_captures(PL.captures_de(str(tmp_path), CID, 2))
    assert [x[0] for x in e] == ["Avec masques", "Sans masques"] and all(x[1] for x in e)


def test_emplacements_une_seule_capture_classee(tmp_path):
    _jpg(tmp_path / (CID + "_masque.jpg"), 3600)
    _jpg(tmp_path / (CID + "_latest.jpg"), 3600)
    e = PL.emplacements_captures(PL.captures_de(str(tmp_path), CID, 1))
    assert e[0][0] == "Avec masques" and e[1] == ("Sans masques", None, None)
    _jpg(tmp_path / (CID + "_latest.jpg"), 0)          # capture plus recente, masques non releves
    e = PL.emplacements_captures(PL.captures_de(str(tmp_path), CID, 1))
    assert e[1][0] == "Dernière capture" and e[1][1]


def test_emplacements_sans_capture_classee(tmp_path):
    _jpg(tmp_path / (CID + "_latest.jpg"))
    e = PL.emplacements_captures(PL.captures_de(str(tmp_path), CID, 1))
    assert e[0][0] == "Dernière capture" and e[0][1] and e[1][1] is None
    assert PL.emplacements_captures({}) == [("Dernière capture", None, None), ("Avec / sans masques", None, None)]


def _cams():
    vue = lambda nom, canal, cle, ptz=False: {"nom": nom, "ptz": ptz, "cone": {"az": 90, "fov": 60, "range": 40},
                                              "categorie": "exterieure", "valide": False, "cle": cle, "canal": canal,
                                              "vpc": "non", "masques": "sans_objet"}
    return [{"id": CID, "numero": "001", "nom": "001 - Porte Nord", "site": "Enceinte", "lat": 47.95, "lng": 0.2,
             "categorie": "exterieure", "valide": False,
             "vues": [vue("001 - Porte Nord", 1, CID + ":1", True), vue("002 - Porte Nord - Pietons", 2, CID + ":2")]},
            {"id": CID2, "numero": "700", "nom": "700 - Piste", "site": "Piste", "lat": 47.94, "lng": 0.21,
             "categorie": "exterieure", "valide": False, "vues": [vue("700 - Piste", 1, CID2 + ":1")]}]


def test_items_repere_et_piste_sans_capture(tmp_path):
    _jpg(tmp_path / (CID + "_latest.jpg"))
    _jpg(tmp_path / (CID2 + "_latest.jpg"))
    its = PL.items(_cams(), {CID: "Secteur 3 - Porte Nord"}, str(tmp_path), pistes={CID2 + ":1"})
    assert [i["rep"] for i in its] == ["001", "002", "700"]
    assert its[0]["captures"][0][1] and its[0]["freres"][0]["rep"] == "002"
    assert all(x[1] is None for x in its[2]["captures"])     # piste : jamais de capture


def test_rendu_sans_ip_et_controle_de_confidentialite(tmp_path):
    _jpg(tmp_path / (CID + "_latest.jpg"))
    cams = _cams()
    cams[0]["nom"] = "001 - Porte Nord"
    its = PL.items(cams, {}, str(tmp_path))
    sortie = str(tmp_path / "planches.pdf")
    info = PL.rendre(its, sortie, "Planches des vues des caméras", "Essai", True)
    assert info["pages"] == 1 + 1 + 3
    PR._controle_pdf(sortie, "texte")                         # leve Refus si IP, identifiant...
    texte = PR.texte_pdf(sortie)
    assert "PLANCHE 002" in texte.upper() and "Avec / sans masques" in texte
