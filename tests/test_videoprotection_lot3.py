"""Lot 3 : sort unique des lignes 2025, motifs des modifiees, versions,
campagne suivante, verrou, motif d'exclusion, faits agreges, textes, plans."""
import io
from datetime import datetime, timezone

import pytest

from conftest import FakeDb
from videoprotection import faits as F
from videoprotection import modele as M
from videoprotection import plans as P
from videoprotection import textes as T

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)


def _vue(**k):
    v = {"cle": "a:1", "camera_id": "a", "canal": 1, "appareil": "001 - Porte Essai", "nom": "001 - Porte Essai",
         "site": "Enceinte Générale", "ptz": False, "cellulaire": False, "piste": False, "lat": 47.95, "lng": 0.21,
         "cone": None}
    v.update(k)
    return v


def _ln(i, **k):
    ln = {"id": i, "nom": "L%d" % i, "type": "FIXE", "lat": 47.95, "lng": 0.21, "commentaire": ""}
    ln.update(k)
    return ln


CIRC = {"perimetre": {"v": "circuit"}}


# ---------------------------------------------------------------- lignes 2025
def test_numeroter_lignes_doublons():
    out = M.numeroter_lignes([_ln(699), _ln(700), _ln(700), _ln(700), _ln(700)])
    assert [x["id"] for x in out] == [699, 700, 70002, 70003, 70004]
    assert out[2]["id_2025"] == 700 and out[2]["numero"] == "700 (2/4)" and out[0]["numero"] == "699"
    assert len({x["id"] for x in out}) == len(out)


def test_chaque_ligne_un_sort_et_un_seul_total_205():
    """205 lignes (dont 4 x l'ID 700) : chaque ligne recoit exactement un statut."""
    brutes = [_ln(i) for i in range(1, 202)] + [_ln(700) for _ in range(3)] + [_ln(999, type="DOME 4G")]
    lignes = M.numeroter_lignes(brutes)
    assert len(lignes) == 205
    vues = [_vue(cle="c%d:1" % i, camera_id="c%d" % i) for i in range(1, 120)]
    champs = {v["cle"]: CIRC for v in vues}
    rapp = [{"ligne": i, "vue_cle": "c%d:1" % i} for i in range(1, 120)]
    rapp += [{"ligne": 150, "sort_2025": "jamais_posee"}, {"ligne": 999, "sort_propose": {"v": "a_reposer"}},
             {"ligne": 70002, "vue_cle": "c1:1"}]
    ev = M.evolutions(vues, champs, rapp, {}, lignes, "appareil")
    assert len(ev["par_ligne"]) == 205
    assert set(ev["par_ligne"]) == {x["id"] for x in lignes}
    assert sum(x["lignes_2025"] for x in ev["lignes"].values()) == ev["total_lignes"] == 205
    assert ev["par_ligne"][999] == "a_reposer" and ev["par_ligne"][150] == "retiree"
    assert ev["par_ligne"][70003] == "a_decider"
    # c1 recoit deux lignes : fusion -> modifiee
    assert ev["par_ligne"][1] == ev["par_ligne"][70002] == "modifiee"


@pytest.mark.parametrize("ligne,vue,champs,motif", [
    (_ln(1), _vue(lat=47.9505), CIRC, "deplacee"),                         # ~55 m
    (_ln(1, lat=None, lng=None), _vue(), CIRC, "position_inconnue"),
    (_ln(1, type="DOME"), _vue(ptz=False), CIRC, "type"),
    (_ln(1, type="FIXE"), _vue(ptz=True), CIRC, "type"),
    (_ln(1, commentaire="Uniquement posée pour les épreuves"), _vue(),
     dict(CIRC, regime={"v": "ouvert_public", "etat": "valide"}), "regime"),
])
def test_motifs_de_modification(ligne, vue, champs, motif):
    ev = M.evolutions([vue], {vue["cle"]: champs}, [{"ligne": 1, "vue_cle": vue["cle"]}], {}, [ligne])
    c = ev["cameras"][0]
    assert c["statut"] == "modifiee" and motif in c["motifs"] and ev["motifs"][motif] == 1


def test_inchangee_a_20_m_pres_et_constats_du_fichier():
    v = _vue(lat=47.95015)                                                   # ~17 m
    ev = M.evolutions([v], {"a:1": CIRC}, [{"ligne": 1, "vue_cle": "a:1"}], {}, [_ln(1)])
    assert ev["cameras"][0]["statut"] == "inchangee"
    # Le constat "position differente" du fichier de rapprochement prime
    ev = M.evolutions([v], {"a:1": CIRC}, [{"ligne": 1, "vue_cle": "a:1", "statut": "Nom identique, position différente"}], {}, [_ln(1)])
    assert ev["cameras"][0]["motifs"] == ["deplacee"]
    ev = M.evolutions([v], {"a:1": CIRC}, [{"ligne": 1, "vue_cle": "a:1", "statut": "Déclarée en fixe, PTZ en 2026"}], {}, [_ln(1)])
    assert "type" in ev["cameras"][0]["motifs"]


# ---------------------------------------------------------------- versions
def test_ecarts_versions():
    a = {"campagne": {"donnees": {"declarant": {"mail": ""}}}, "vues": [{"uuid": "x", "champs": {"regime": "voie_publique"}}],
         "decisions": [{"_id": "d1", "etat": "propose"}], "nombres": {"nombres": {"total": 3}}}
    b = {"campagne": {"donnees": {"declarant": {"mail": "a@b.fr"}}},
         "vues": [{"uuid": "x", "champs": {"regime": "ouvert_public"}}, {"uuid": "y", "champs": {}}],
         "decisions": [{"_id": "d1", "etat": "valide"}, {"_id": "d2", "etat": "propose"}], "nombres": {"nombres": {"total": 4}}}
    e = M.ecarts_versions(a, b)
    assert e["vues"] == {"ajoutees": 1, "retirees": 0, "modifiees": 1}
    assert e["decisions"] == {"nouvelles": 1, "changees": 1}
    assert any("mail" in c for c in e["champs_campagne"])


def test_nouvelle_campagne_reprend_a_confirmer():
    from videoprotection.routes_versions import nouvelle_campagne
    camp = {"_id": "c1", "nom": "2026", "donnees": {"declarant": {"nom": "X", "mail": ""}}, "unite_compte": "appareil"}
    version = {"_id": "v1", "numero": 3, "contenu": {
        "personnes": [{"_id": "p1", "type": "nominative", "nom": "A", "etat": "confirme"},
                      {"_id": "p2", "type": "nominative", "nom": "B", "etat": "retiree"}],
        "epreuves": [{"_id": "e1", "nom": "24 Heures", "debut": "2026-06-10", "fin": "2026-06-14"}]}}
    nouv, pers, epr = nouvelle_campagne(camp, version, "2027", "qui", NOW)
    assert nouv["statut"] == "brouillon" and nouv["precedente"] == "c1" and nouv["unite_compte"] == "appareil"
    assert nouv["etats"]["declarant.nom"] == "a_confirmer" and nouv["etats"]["declarant.mail"] == "a_fournir"
    assert [p["nom"] for p in pers] == ["A"] and pers[0]["etat"] == "a_confirmer" and pers[0]["_id"] != "p1"
    assert epr[0]["nom"] == "24 Heures" and epr[0]["debut"] == "" and epr[0]["fin"] == ""


def test_verrou_refuse_les_ecritures(monkeypatch):
    import flask
    from videoprotection import routes_versions as RV
    from videoprotection import store as S
    app = flask.Flask(__name__)
    camp = {"_id": "c", "statut": "verrouillee"}
    monkeypatch.setattr(S, "db", lambda: None)
    monkeypatch.setattr(S, "campagne_courante", lambda d: camp)
    with app.test_request_context("/api/videoprotection/campagne/champ", method="POST"):
        r = RV._refus_si_verrouillee()
        assert r is not None and r[1] == 423
    with app.test_request_context("/api/videoprotection/etat", method="GET"):
        assert RV._refus_si_verrouillee() is None
    camp["statut"] = "brouillon"
    with app.test_request_context("/api/videoprotection/campagne/champ", method="POST"):
        assert RV._refus_si_verrouillee() is None


def test_motif_requis_appareil_actif_seulement():
    from videoprotection.routes import _motif_requis
    x = {"type": "exclusion", "unitaire": True}
    assert _motif_requis(x, {"actif": True, "canaux_actifs": 2})
    assert not _motif_requis(x, {"actif": False, "canaux_actifs": 0})
    assert not _motif_requis(x, {"actif": True, "canaux_actifs": 0})
    assert not _motif_requis({"type": "exclusion"}, {"actif": True, "canaux_actifs": 2})


# ---------------------------------------------------------------- faits constates
def _csv(txt):
    return F.lire_tableau("f.csv", txt.encode("utf-8"))


def test_faits_agreges_acceptes():
    a = F.analyser(_csv("mois;secteur;type de fait;nombre\n2025-06;Tertre Rouge;Vol;3\n2025-06;Nord;Rixe;1\n06/2025;Nord;Vol;0\n"))
    assert len(a["lignes"]) == 3 and a["total"] == 4 and a["periode"] == ("2025-06", "2025-06")
    assert a["secteurs"] == ["Nord", "Tertre Rouge"] and a["types"] == ["Rixe", "Vol"]
    assert F.synthese(a["lignes"])[0]["total"] == 4


@pytest.mark.parametrize("txt", [
    "mois;secteur;type de fait;nombre;nom\n2025-06;A;Vol;1;Dupont\n",          # colonne en trop
    "mois;secteur;nombre\n2025-06;A;1\n",                                      # colonne manquante
    "date;lieu;description;victime\n2025-06-01;A;texte;X\n",                   # main courante
])
def test_faits_colonnes_refusees(txt):
    with pytest.raises(F.Refus):
        F.analyser(_csv(txt))


def test_faits_lignes_refusees():
    a = F.analyser(_csv("mois;secteur;type;nombre\n2025-06;A;Vol;1\n2025-13;A;Vol;1\n2025-06;a@b.fr;Vol;1\n"
                        "2025-06;A;Vol signale par M. X tel 0612345678;1\n2025-06;A;Vol;-2\n2025-06;A;Vol;1.5\n"
                        "2025-06;A;Vol;4\n2025-06;" + "x " * 20 + ";Vol;1\n"))
    assert len(a["lignes"]) == 1 and len(a["refus"]) == 7


def test_faits_format_refuse():
    with pytest.raises(F.Refus):
        F.lire_tableau("f.txt", b"x")


# ---------------------------------------------------------------- textes
def test_textes_sans_donnee_inventee():
    blocs, manques = T.contenu_affiche({})
    txt = " ".join(b for _, b in blocs)
    assert "compl\u00e9ter" in txt and "raison sociale du responsable" in manques
    don = {"declarant": {"raison_sociale": "ACO"}, "finalites": [], "conservation_jours": 15,
           "droit_acces": {"service": "DPO", "voie": "rue", "code_postal": "72000", "commune": "Le Mans", "mail": "dpo@x.fr"}}
    blocs, manques = T.contenu_affiche(don)
    d = dict(blocs)
    assert "15 jours" in d["Conservation des images"] and "ACO" in d["Responsable du syst\u00e8me"]
    assert "finalites" in manques


def test_empreinte_modele_stable():
    assert T.empreinte_modele("affiche") == T.empreinte_modele("affiche")
    assert T.empreinte_modele("affiche") != T.empreinte_modele("droit_acces")


def test_textes_pdf_projet(tmp_path):
    p = tmp_path / "a.pdf"
    assert T.rendre("affiche", {}, str(p), relu=True)["projet"] is True          # champs manquants
    assert p.stat().st_size > 1000


# ---------------------------------------------------------------- plans
def test_cone_et_projection():
    pts = P.cone(47.95, 0.21, {"az": 90, "fov": 60, "range": 100})
    assert pts[0] == (47.95, 0.21)
    assert all(M.distance_m((47.95, 0.21), q) == pytest.approx(100, abs=1) for q in pts[1:])
    assert all(q[1] > 0.21 for q in pts[1:])                                    # vers l'est
    x1, _ = P.px(47.95, 0.21, 16)
    x2, _ = P.px(47.95, 0.22, 16)
    assert x2 > x1


def test_secteurs_deterministes_et_points_eloignes():
    cams = [{"id": "c%d" % i, "nom": "%03d - Cam" % i, "lat": 47.93 + (i % 10) * 0.003, "lng": 0.20 + (i // 10) * 0.004}
            for i in range(60)] + [{"id": "paris", "nom": "999 - Paris", "lat": 48.87, "lng": 2.31}]
    s1 = P.proposer_secteurs(cams)
    assert s1 == P.proposer_secteurs(cams)
    ids = [i for s in s1 for i in s["camera_ids"]]
    assert "paris" not in ids and len(ids) == len(set(ids)) == 60
    gard, ecartes = P.filtrer_eloignes(cams)
    assert [c["id"] for c in ecartes] == ["paris"]


def test_plan_pdf_sans_fond(tmp_path, monkeypatch):
    import cameras_dossier as CD
    monkeypatch.setattr(CD, "TILE_DIR", str(tmp_path / "ortho_vide"))     # pages de secteur : orthophotos
    cams =[{"id": "a", "numero": "001", "nom": "001 - A", "lat": 47.95, "lng": 0.21, "categorie": "voie_publique",
             "valide": False, "vues": [{"nom": "a", "ptz": False, "cone": {"az": 10, "fov": 50, "range": 40},
                                        "categorie": "voie_publique", "valide": False, "vpc": "oui", "masques": None}]},
            {"id": "b", "numero": "002", "nom": "002 - B", "lat": None, "lng": None, "categorie": "a_classer",
             "valide": False, "vues": [{"nom": "b", "ptz": True, "cone": None, "categorie": "a_classer", "valide": False}]}]
    secs = [{"id": "s", "nom": "Secteur 1", "camera_ids": ["a"], "centre": [47.95, 0.21]}]
    for t in ("masse", "zones", "secteurs"):
        info = P.rendre(t, cams, secs, str(tmp_path / "vide"), {"titre": "T"}, str(tmp_path / ("%s.pdf" % t)))
        assert info["pages"] >= 1 and info["fond_complet"] is False
        assert info["sans_position"] == ["002 002 - B"]
        assert (tmp_path / ("%s.pdf" % t)).read_bytes()[:4] == b"%PDF"
    assert P.lignes_tableau(cams[:1])[0][4] == "Oui"


def test_faits_garde_fous_volume(monkeypatch):
    with pytest.raises(F.Refus):
        _csv("mois;secteur;type;nombre\n" + "2025-06;A;Vol;1\n" * (F.LIGNES_MAX + 1))
    # XLSX qui gonfle a la decompression : refuse avant toute lecture
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/worksheets/sheet1.xml", b"0" * (F.DECOMPRESSE_MAX + 1))
    with pytest.raises(F.Refus):
        F.lire_tableau("f.xlsx", buf.getvalue())
    with pytest.raises(F.Refus):
        F.lire_tableau("f.xlsx", b"pas un zip")