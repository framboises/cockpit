"""Classement interieure / exterieure par secteur (20/12/2026) :
"exterieure, a confirmer" seulement sans indice contraire, cas douteux
laisses a classer, masque 2025 "masquee, a verifier", validation en lot
limitee au secteur et aux propositions cochees, vignette = derniere capture
deja enregistree (jamais une camera de piste, aucun appel reseau)."""
import sys
import types

import pytest
from flask import Flask, request

from conftest import FakeDb
from videoprotection import modele as M
from videoprotection import routes  # noqa: F401  (routes du blueprint)
from videoprotection import routes_documents as RD
from videoprotection import store as S


def _vue(nom, appareil=None, **k):
    v = {"site": "Enceinte Générale", "nom": nom, "appareil": appareil or nom, "actif": True,
         "cellulaire": False, "piste": False}
    v.update(k)
    return v


# ---------------------------------------------------------------- regle
def test_exterieure_proposee_sans_indice():
    prop, motif = M.indice_emplacement(_vue("Parking P5 mat 2"))
    assert prop == "exterieure" and "a confirmer" in motif


@pytest.mark.parametrize("nom,mot", [("Hall Entrée Siège", "hall"), ("Porte Nord - VL Intérieur", "interieur"),
                                     ("DAB Village", "dab"), ("Escalier tribune", "escalier")])
def test_indice_interieur_laisse_a_classer(nom, mot):
    prop, motif = M.indice_emplacement(_vue(nom))
    assert prop is None and "interieur" in motif and mot in motif


@pytest.mark.parametrize("nom", ["Giratoire de l'Oeuf", "Passerelle Maison Blanche", "RD92 sortie", "Route du Chemin aux Boeufs"])
def test_indice_voie_publique_laisse_a_classer(nom):
    prop, motif = M.indice_emplacement(_vue(nom))
    assert prop is None and "voie publique" in motif


def test_masque_epreuves_et_4g_laissent_a_classer():
    assert M.indice_emplacement(_vue("Mat 12"), [{"type": "masque", "ligne": 3, "multi": False}])[0] is None
    assert M.indice_emplacement(_vue("Mat 12"), [{"type": "epreuves", "ligne": 3, "multi": False}])[0] is None
    assert M.indice_emplacement(_vue("Mat 12", cellulaire=True))[0] is None


def test_propositions_emplacement_et_masque():
    p = M.propositions(_vue("Parking P5 mat 2"))
    assert p["emplacement"][0] == "exterieure" and p["emplacement"][2] == "nom" and p["emplacement"][3] is True
    # Indice contraire : aucune proposition, la vue reste a classer
    assert "emplacement" not in M.propositions(_vue("Hall Entrée Siège"))
    # Camera des epreuves : regime voie publique, pas d'emplacement propose
    p = M.propositions(_vue("Mat 7"), [{"type": "epreuves", "ligne": 4, "multi": False}])
    assert p["regime"][0] == "voie_publique" and "emplacement" not in p
    # Decision enregistree : prioritaire sur la regle
    p = M.propositions(_vue("Parking P5"), (), {"emplacement": {"valeur": "interieure", "motif": "nom"}})
    assert p["emplacement"][0] == "interieure"
    # Masque 2025 : masquee, a verifier, appareil multi-vues compris
    for multi in (False, True):
        p = M.propositions(_vue("Mat 9"), [{"type": "masque", "ligne": 5, "multi": multi}])
        assert p["voie_publique_champ"][0] == "masquee" and p["voie_publique_champ"][1].endswith("masquee, a verifier")
        assert "emplacement" not in p


def test_proposition_jamais_comptee_dans_le_cerfa():
    v = dict(_vue("Parking P5 mat 2"), cle="a:1", camera_id="a")
    ch, _ = M.fusionner({"perimetre": {"v": "circuit", "etat": "valide"}, "en_service": {"v": True, "etat": "valide"}},
                        M.propositions(v), "t")
    n = M.nombres_cerfa([v], {"a:1": ch}, "appareil")
    assert n["nombres"]["total"] is None and n["manques"]["categorie"] == 1
    assert M.nombres_cerfa([v], {"a:1": ch}, "appareil", avec_propositions=True)["provisoires"]["exterieures"] == 1


# ---------------------------------------------------------------- routes
CID = "a" * 24
PISTE = "b" * 24


@pytest.fixture
def client(monkeypatch, tmp_path):
    faux = types.ModuleType("app")

    def role_required(_role):
        def deco(f):
            def g(*a, **k):
                request.user_payload = {"email": request.headers.get("X-Test-Email", ""), "roles": ["user"]}
                return f(*a, **k)
            return g
        return deco
    faux.role_required = role_required
    monkeypatch.setitem(sys.modules, "app", faux)
    prop = {"v": "exterieure", "etat": "propose", "src": "regle", "origine": "nom", "faible": True}
    d = FakeDb(
        vp_roles=[{"email": "saisie@exemple.org", "roles": ["lecture", "saisie"]},
                  {"email": "lecteur@exemple.org", "roles": ["lecture"]}],
        vp_cameras=[{"_id": "u1", "cle": CID + ":1", "champs": {"emplacement": dict(prop)}},
                    {"_id": "u2", "cle": CID + ":2", "champs": {}},
                    {"_id": "u3", "cle": "c" * 24 + ":1", "champs": {"emplacement": dict(prop)}},
                    {"_id": "u4", "cle": CID + ":3", "champs": {"emplacement": dict(prop)}},
                    {"_id": "p1", "cle": PISTE + ":1", "piste": True, "champs": {}}])
    monkeypatch.setattr(S, "db", lambda: d)
    carte = lambda u, p: {"uuid": u, "proposition": {"v": "exterieure"} if p else None}
    monkeypatch.setattr(RD, "_a_classer", lambda _d: ([], {"s1": [carte("u1", True), carte("u2", False), carte("u4", True)],
                                                           "s2": [carte("u3", True)]}))
    (tmp_path / "uploads" / "camera_snapshots").mkdir(parents=True)
    (tmp_path / "uploads" / "camera_snapshots" / (CID + "_latest.jpg")).write_bytes(b"\xff\xd8jpeg")
    (tmp_path / "uploads" / "camera_snapshots" / (PISTE + "_latest.jpg")).write_bytes(b"\xff\xd8piste")
    app = Flask(__name__, root_path=str(tmp_path))
    app.register_blueprint(RD.vp_bp)
    return app.test_client(), d


def _em(d, uid):
    return d["vp_cameras"].find_one({"_id": uid})["champs"].get("emplacement") or {}


def test_validation_en_lot_limitee_au_secteur_et_aux_propositions(client):
    c, d = client
    r = c.post("/api/videoprotection/classement/valider", json={"secteur": "s1", "uuids": ["u1", "u2", "u3"]},
               headers={"X-Test-Email": "saisie@exemple.org"})
    assert r.status_code == 200 and r.get_json() == {"ok": True, "validees": 1, "refusees": 2}
    assert _em(d, "u1")["etat"] == "valide"            # proposition cochee du secteur
    assert _em(d, "u2") == {}                           # cas douteux : jamais touche
    assert _em(d, "u3")["etat"] == "propose"           # autre secteur : refuse
    assert _em(d, "u4")["etat"] == "propose"           # decochee : intacte
    assert d["vp_audit"].find_one({"action": "classement_lot"})["detail"]["validees"] == 1


def test_validation_refusee_en_lecture_seule_et_secteur_inconnu(client):
    c, d = client
    r = c.post("/api/videoprotection/classement/valider", json={"secteur": "s1", "uuids": ["u1"]},
               headers={"X-Test-Email": "lecteur@exemple.org"})
    assert r.status_code == 403 and _em(d, "u1")["etat"] == "propose"
    r = c.post("/api/videoprotection/classement/valider", json={"secteur": "zz", "uuids": ["u1"]},
               headers={"X-Test-Email": "saisie@exemple.org"})
    assert r.status_code == 400


def test_vignette_derniere_capture_jamais_la_piste(client):
    c, _ = client
    h = {"X-Test-Email": "lecteur@exemple.org"}
    r = c.get("/api/videoprotection/vues/u1/capture", headers=h)
    assert r.status_code == 200 and r.data == b"\xff\xd8jpeg" and r.headers["Cache-Control"] == "no-store"
    assert c.get("/api/videoprotection/vues/u2/capture", headers=h).status_code == 404   # aucune capture
    assert c.get("/api/videoprotection/vues/p1/capture", headers=h).status_code == 404   # piste : jamais
    assert c.get("/api/videoprotection/vues/u1/capture", headers={"X-Test-Email": "x@exemple.org"}).status_code == 403


def test_fichier_capture_refuse_une_cle_hors_format(client, tmp_path):
    app = Flask(__name__, root_path=str(tmp_path))
    with app.app_context():
        assert RD._fichier_capture("../../secret:1") is None
        assert RD._fichier_capture(CID + ":x") is None
        assert RD._fichier_capture(CID + ":1").endswith(CID + "_latest.jpg")


def test_date_capture_pour_l_icone_du_tri(client, tmp_path):
    import os
    import re
    app = Flask(__name__, root_path=str(tmp_path))
    with app.app_context():
        assert re.fullmatch(r"\d\d/\d\d/\d{4} \d\d:\d\d", RD.date_capture({"cle": CID + ":1", "piste": False}))
        assert RD.date_capture({"cle": CID + ":2", "piste": False}) is None         # aucune capture
        assert RD.date_capture({"cle": PISTE + ":1", "piste": True}) is None        # piste : jamais, fichier ou non
        assert os.path.isfile(str(tmp_path / "uploads" / "camera_snapshots" / (PISTE + "_latest.jpg")))
