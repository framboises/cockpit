"""Module videoprotection : logique pure (propositions, rapprochement,
syntheses, empreintes), garde-fous de base et de copie, Cerfa. Aucun acces
reseau ni base reelle (FakeDb). Donnees fictives : aucune IP ni personne."""
import importlib.util
import os
import sys
from datetime import datetime, timezone

import pytest

from conftest import FakeDb
from videoprotection import cerfa_13806 as C
from videoprotection import imports as I
from videoprotection import modele as M
from videoprotection import store as S

NOW = datetime(2026, 12, 19, tzinfo=timezone.utc)


def _vue(**k):
    v = {"cle": "a:1", "camera_id": "a", "canal": 1, "appareil": "001 - Porte Essai", "nom": "001 - Porte Essai",
         "site": "Enceinte Générale", "ptz": False, "cellulaire": False, "piste": False, "hors_seetec": False,
         "actif": True, "appareil_actif": True, "canal_actif": True, "canal_non_declare": False, "alerte_nom": "",
         "angle": False, "lat": 47.95, "lng": 0.21}
    v.update(k)
    return v


# ---------------------------------------------------------------- vues
def test_vues_cockpit_canaux_et_appareil_sans_canal():
    docs = [{"_id": "a", "name": "001 - Dome", "site": "Musée M24", "ip": "x", "_seetec": True,
             "channels": [{"no": 1, "optics": "mobile", "view": {"az": 10}}, {"no": 2, "optics": "fixe", "enabled": False}]},
            {"_id": "b", "name": "002 - Sans canal", "ip": "y", "_seetec": False}]
    vues = M.vues_cockpit(docs, {}, lambda d: False, lambda d: False)
    assert [(v["cle"], v["ptz"], v["actif"], v["angle"]) for v in vues] == [
        ("a:1", True, True, True), ("a:2", False, False, False), ("b:1", False, True, False)]
    assert vues[2]["canal_non_declare"] and vues[2]["hors_seetec"]
    assert all("ip" not in v for v in vues)
    assert M.totaux(vues) == {"vues": 3, "appareils": 2}


def test_position_manuelle_puis_couche_gps():
    geo = M.index_geo([{"features": [{"properties": {"IP": "ip1", "SEETEC NAME": "001 - Dome"},
                                      "geometry": {"type": "Point", "coordinates": [0.2, 47.9]}}]}])
    assert M.position_appareil({"ip": "ip1", "name": "001 - Dome"}, geo) == (47.9, 0.2)
    assert M.position_appareil({"ip": "ip1", "map": {"lat": 1, "lng": 2}}, geo) == (1.0, 2.0)
    assert M.position_appareil({"ip": "autre"}, geo) is None


# ---------------------------------------------------------------- propositions
def test_propositions_par_indice_seulement():
    p = M.propositions(_vue())
    assert p["en_service"][0] is True and p["entite"][0] == "aco"
    # "ouvert au public" deduit du site : FAIBLE (a confirmer)
    assert p["regime"][:1] == ("ouvert_public",) and p["regime"][2] == "site" and p["regime"][3] is True
    assert p["permanence"][0] == "permanente"
    # Nom evoquant la voie publique : indice "a verifier", JAMAIS de regime
    # (ni voie publique par le nom, ni ouvert au public par le site)
    q = M.propositions(_vue(nom="015 - Rue de Laigne", cellulaire=True))
    assert "regime" not in q
    assert q["voie_publique_champ"][:1] == ("a_verifier",) and q["voie_publique_champ"][2] == "nom"
    assert "regime" not in M.propositions(_vue(nom="010 - [F] - D139"))
    assert M.propositions(_vue(cellulaire=True))["permanence"][0] == "temporaire"
    p = M.propositions(_vue(site="Stock", hors_seetec=True))
    assert "regime" not in p and "entite" not in p and "en_service" not in p   # a qualifier


def test_alerte_nom_non_public():
    assert M.alerte_non_public("120 - Bureau Accueil") == "bureau"
    assert M.alerte_non_public("Local technique TGBT") == "local"
    assert M.alerte_non_public("Porte Nord") == ""
    # Un nom signale ne recoit pas "ouvert au public" par le site
    assert "regime" not in M.propositions(_vue(nom="Stockage pneus", alerte_nom="stockage"))


def test_fusion_ne_touche_jamais_une_valeur_validee():
    champs = {"regime": {"v": "non_ouvert_public", "etat": "valide", "src": "Saisie", "by": "X", "at": NOW},
              "permanence": {"v": "temporaire", "etat": "propose", "src": "vieux", "by": "auto", "at": NOW}}
    out, modifie = M.fusionner(champs, {"regime": ("ouvert_public", "Site", "site", True),
                                        "entite": ("aco", "Site", "site", False)}, NOW)
    assert out["regime"]["v"] == "non_ouvert_public" and out["regime"]["etat"] == "valide"
    assert out["entite"] == {"v": "aco", "etat": "propose", "src": "Site", "origine": "site", "faible": False,
                             "by": "Proposition automatique", "at": NOW}
    assert "permanence" not in out          # proposition sans indice actuel : retiree
    assert modifie
    assert M.fusionner(out, {"entite": ("aco", "Site", "site", False)}, NOW)[1] is False


# ---------------------------------------------------------------- point 1 : inventaire 2025
LIGNES_2025 = [{"id": 1, "nom": "Porte", "commentaire": "Masque pour la voie publique"},
               {"id": 2, "nom": "Rue X", "commentaire": "Uniquement posée pour les épreuves"},
               {"id": 3, "nom": "Dome multi", "commentaire": "Masque pour la voie publique"},
               {"id": 4, "nom": "Sans commentaire", "commentaire": ""},
               {"id": 5, "nom": "Rejetee", "commentaire": "Masque pour la voie publique"}]


def _vues_inv():
    return [_vue(cle="a:1", camera_id="a"), _vue(cle="b:1", camera_id="b", cellulaire=True),
            _vue(cle="m:1", camera_id="m", ptz=True), _vue(cle="m:2", camera_id="m"), _vue(cle="m:3", camera_id="m"),
            _vue(cle="z:1", camera_id="z")]


def test_inventaire_masque_epreuves_et_multi_vues():
    rapp = [{"ligne": 1, "vue_cle": "a:1"}, {"ligne": 2, "vue_cle": "b:1", "decision": "confirme"},
            {"ligne": 3, "vue_cle": "m:1"}, {"ligne": 4, "vue_cle": "z:1"}, {"ligne": 5, "vue_cle": "z:1", "decision": "rejete"}]
    faits = M.faits_inventaire(_vues_inv(), rapp, LIGNES_2025)
    assert set(faits) == {"a:1", "b:1", "m:1", "m:2", "m:3"}      # rejet et ligne sans commentaire ignores
    # Masque, une seule vue : "masquee", regime inchange (deduit du site, faible)
    pa = M.propositions(_vue(cle="a:1"), faits["a:1"])
    assert pa["voie_publique_champ"][0] == "masquee" and pa["voie_publique_champ"][2] == "inventaire_2025"
    assert "a verifier" in pa["voie_publique_champ"][1]
    assert pa["regime"][0] == "ouvert_public" and pa["regime"][3] is True
    # 4G posee pour les epreuves : voie publique, temporaire, sans enregistrement
    pb = M.propositions(_vue(cle="b:1", cellulaire=True), faits["b:1"])
    assert pb["regime"] == ("voie_publique", pb["regime"][1], "inventaire_2025", False)
    assert pb["permanence"][0] == "temporaire" and pb["enregistrement"][0] is False
    assert pb["voie_publique_champ"][0] == "oui"
    # Appareil multi-vues (masque) : TOUTES ses vues "masquee, a verifier",
    # vue a verifier (decision du 20/12/2026 ; avant : "a verifier")
    for cle in ("m:1", "m:2", "m:3"):
        pm = M.propositions(_vue(cle=cle, camera_id="m"), faits[cle])
        assert pm["voie_publique_champ"][0] == "masquee" and pm["voie_publique_champ"][2] == "inventaire_2025"
        assert pm["voie_publique_champ"][1].endswith("(appareil multi-vues : vue a verifier) : masquee, a verifier")


def test_inventaire_prime_sur_le_nom():
    faits = [{"ligne": 1, "type": "masque", "multi": False, "decision": None}]
    p = M.propositions(_vue(nom="Rue de Laigne"), faits)
    assert p["voie_publique_champ"][0] == "masquee" and p["voie_publique_champ"][2] == "inventaire_2025"
    assert "regime" not in p                # le nom ne propose plus de regime : a confirmer


# ---------------------------------------------------------------- point 2 : perimetre
def test_perimetre_musee_technoparc_hors_dossier():
    assert M.propositions(_vue(site="Musée M24"))["perimetre"][0] == "musee"
    assert M.propositions(_vue(site="Technoparc"))["perimetre"][0] == "technoparc_attente"
    assert M.propositions(_vue(site="Stock"))["perimetre"][0] == "hors_dossier"
    assert M.propositions(_vue(site="", nom="Test Bosch", appareil="Test Bosch"))["perimetre"][0] == "hors_dossier"
    assert M.propositions(_vue())["perimetre"][0] == "circuit"


def test_totaux_par_perimetre_et_angles_du_circuit():
    vues = [_vue(cle="a:1", camera_id="a"), _vue(cle="a:2", camera_id="a"), _vue(cle="m:1", camera_id="m"),
            _vue(cle="t:1", camera_id="t"), _vue(cle="a:3", camera_id="a", angle=True)]
    champs = {"a:1": {"perimetre": {"v": "circuit"}}, "a:2": {"perimetre": {"v": "circuit"}},
              "m:1": {"perimetre": {"v": "musee"}}, "t:1": {"perimetre": {"v": "technoparc_attente"}},
              "a:3": {"perimetre": {"v": "circuit"}}}
    t = M.totaux_perimetre(vues, champs)
    assert t["circuit"] == {"vues": 3, "appareils": 1}
    assert t["musee"] == {"vues": 1, "appareils": 1} and t["technoparc_attente"] == {"vues": 1, "appareils": 1}
    assert t["hors_dossier"] == {"vues": 0, "appareils": 0}
    assert [v["cle"] for v in M.ordre_angles(vues, champs, {})] == ["a:1", "a:2"]   # musee, Technoparc exclus
    rows = M.tableau(vues, {}, champs)
    assert rows[0]["perimetre"] == "circuit" and {r["perimetre"] for r in rows} == {"circuit", "musee", "technoparc_attente"}


# ---------------------------------------------------------------- rapprochement
def test_similarite_ignore_numero_et_prefixe():
    assert M.similarite("[F] - Porte Château", "126 - [F] - Porte Chateau") == 1.0
    assert M.similarite("Hippodrome", "001 - Porte Nord") < 0.6


def test_rapprocher_un_pour_un_et_appareil_a_preciser():
    vues = [_vue(cle="a:1", nom="Porte Est", appareil="131 - Porte Est"),
            _vue(cle="b:1", nom="Portail HOU8", appareil="120 - Porte Houx", lat=47.95, lng=0.2101),
            _vue(cle="c:1", nom="Porte Est", appareil="999 - Loin", lat=48.5, lng=0.9)]
    lignes = [{"id": 1, "nom": "[F] - Porte Est", "lat": 47.95, "lng": 0.21},
              {"id": 2, "nom": "Porte Est bis", "lat": 47.95, "lng": 0.21},
              {"id": 3, "nom": "[F] - Porte Houx", "lat": 47.95, "lng": 0.2101}]
    r = M.rapprocher(lignes, vues)
    assert r[1]["cle"] == "a:1" and r[1]["statut"] == "Nom identique, position proche"
    assert r[3]["cle"] == "b:1" and "vue a preciser" in r[3]["statut"]
    assert 2 not in r or r[2]["cle"] != "a:1"      # une vue ne sert qu'une fois
    assert all(x["cle"] != "c:1" for x in r.values())   # > 400 m : jamais propose


def test_presence_ignore_les_rejets():
    rapp = [{"vue_cle": "a:1", "ligne": 1, "decision": None}, {"vue_cle": "b:1", "ligne": 2, "decision": "rejete"},
            {"vue_cle": "c:1", "ligne": 3, "decision": "confirme"}, {"vue_cle": "d:1", "ligne": None}]
    assert M.presence_2025(rapp) == {"a:1": "proposee", "c:1": "validee"}


# ---------------------------------------------------------------- syntheses
def test_tableau_compte_vues_et_appareils():
    vues = [_vue(cle="a:1", camera_id="a", ptz=True), _vue(cle="a:2", camera_id="a"), _vue(cle="a:3", camera_id="a"),
            _vue(cle="b:1", camera_id="b", actif=False)]
    t = M.tableau(vues, {"a:1": "proposee"})
    par = {(r["type"], r["cockpit"], r["inventaire_2025"]): (r["vues"], r["appareils"]) for r in t}
    assert par[("PTZ", "Actif", "Rapprochement propose")] == (1, 1)
    assert par[("Fixe", "Actif", "Sans correspondance proposee")] == (2, 1)
    assert par[("Fixe", "Desactive", "Sans correspondance proposee")] == (1, 1)


def test_ordre_angles_voie_publique_puis_nouvelles():
    vues = [_vue(cle="a:1", appareil="001"), _vue(cle="b:1", appareil="002"), _vue(cle="c:1", appareil="003"),
            _vue(cle="d:1", appareil="004"), _vue(cle="e:1", appareil="005", angle=True), _vue(cle="f:1", appareil="006")]
    champs = {"c:1": {"voie_publique_champ": {"v": "masquee", "etat": "propose"}},
              "d:1": {"regime": {"v": "voie_publique", "etat": "valide"}},
              "f:1": {"voie_publique_champ": {"v": "non", "etat": "valide"}}}
    ordre = M.ordre_angles(vues, champs, {"a:1": "proposee", "f:1": "proposee"})
    assert [(v["cle"], v["priorite"]) for v in ordre] == [("c:1", 0), ("d:1", 0), ("b:1", 1), ("a:1", 2), ("f:1", 2)]


# ---------------------------------------------------------------- point 4 : comptes
def test_explication_469_a_479():
    vues = [_vue(cle="a:1", camera_id="a"), _vue(cle="a:2", camera_id="a", actif=False, canal_actif=False),
            _vue(cle="b:1", camera_id="b", actif=False, appareil_actif=False),
            _vue(cle="c:1", camera_id="c", canal_non_declare=True, hors_seetec=True),
            _vue(cle="p:1", camera_id="p", piste=True)]
    e = M.explication_comptes(vues)
    assert e["base"] == {"vues": 1, "appareils": 1} and e["total"] == {"vues": 4, "appareils": 3}
    assert [(x["cle"], x["motif"]) for x in e["ecarts"]] == [
        ("a:2", "Canal desactive dans Cockpit"), ("b:1", "Appareil desactive dans Cockpit"),
        ("c:1", "Appareil sans canal en base (ajoute hors export SeeTec)")]
    assert e["base"]["vues"] + len(e["ecarts"]) == e["total"]["vues"]


def test_doublons_2025():
    vues = [_vue(cle="a:1", camera_id="a"), _vue(cle="a:2", camera_id="a"), _vue(cle="b:1", camera_id="b")]
    rapp = [{"ligne": 1, "vue_cle": "a:1"}, {"ligne": 2, "vue_cle": "a:1"}, {"ligne": 3, "vue_cle": "a:2"},
            {"ligne": 4, "vue_cle": "b:1"}, {"ligne": 5, "vue_cle": "b:1", "decision": "rejete"},
            {"ligne": 6, "vue_cle": None}]
    meme_vue, meme_app = M.doublons_2025(rapp, vues)
    assert meme_vue == {"a:1": [1, 2]}
    assert meme_app == {"a": [1, 2, 3]}


# ---------------------------------------------------------------- empreintes
def test_empreinte_stable_et_alteration_detectee():
    contenu = {"lignes": [{"id": 1, "nom": "Porte"}], "source": "x"}
    assert M.empreinte(contenu) == M.empreinte({"source": "x", "lignes": [{"nom": "Porte", "id": 1}]})
    doc = {"contenu": contenu, "sha256": M.empreinte(contenu)}
    assert S.verifier_snapshot(doc)
    doc["contenu"] = {"lignes": [{"id": 1, "nom": "Porte modifiee"}], "source": "x"}
    assert not S.verifier_snapshot(doc)


def test_etats_import():
    e = I._etats({"declarant": {"nom": "A", "mail": ""}, "cameras": {"total": None}, "date": "", "finalites": ["x"]})
    assert e == {"declarant.nom": "a_confirmer", "declarant.mail": "a_fournir", "cameras": "calcule",
                 "date": "a_fournir", "finalites": "a_confirmer"}


# ---------------------------------------------------------------- garde-fous
def test_nom_base(monkeypatch):
    monkeypatch.setenv("TITAN_ENV", "prod")
    monkeypatch.setenv("COCKPIT_VP_DB", "titan_vp_test")
    assert S.nom_base() == "titan"                 # jamais detourne en prod
    monkeypatch.setenv("TITAN_ENV", "dev")
    assert S.nom_base() == "titan_vp_test"
    monkeypatch.setenv("COCKPIT_VP_DB", "titan")
    assert S.nom_base() == "titan_dev"             # nom hors titan_vp_* ignore


def test_roles_refus_par_defaut():
    db = FakeDb(vp_roles=[{"email": "op@exemple.org", "roles": ["lecture", "inconnu"]}])
    # Liste nominative : etre admin de Cockpit ne donne aucun acces
    assert S.roles_de(db, {"roles": ["user", "manager", "admin"]}) == set()
    assert S.roles_de(db, {"roles": ["admin"], "email": "op@exemple.org"}) == {"lecture"}
    assert S.roles_de(db, {"roles": ["user"], "email": "OP@exemple.org"}) == {"lecture"}
    assert S.roles_de(db, {"roles": ["user"], "email": "autre@exemple.org"}) == set()
    assert S.roles_de(db, {}) == set()


def _copie():
    chemin = os.path.join(os.path.dirname(os.path.dirname(__file__)), "scripts", "vp_copie_test.py")
    spec = importlib.util.spec_from_file_location("vp_copie_test", chemin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_copie_retire_les_identifiants():
    mod = _copie()
    doc = {"_id": 1, "name": "x", "credential_profile_id": "p", "user": "u",
           "source": {"seetec": {"Password": "s", "Nom": "n"}}, "channels": [{"no": 1, "api_token": "t"}]}
    assert mod.nettoyer(doc) == {"_id": 1, "name": "x", "source": {"seetec": {"Nom": "n"}}, "channels": [{"no": 1}]}


# ---------------------------------------------------------------- Cerfa
def test_cerfa_controle_bloquant_sur_manques():
    err, _ = C.controler({"nature": "modification", "personne_privee": True, "finalites": ["terrorisme"]})
    assert any("numéro de dossier" in e for e in err)
    assert any("n'est pas ouverte" in e for e in err)


@pytest.mark.skipif(not C.OFFICIEL.exists(), reason="Cerfa officiel absent")
def test_cerfa_officiel_recale():
    for _, (_, _, ecart, n) in C.recaler(C.OFFICIEL).items():
        assert n >= 4 and ecart <= 2.5


# ---------------------------------------------------------------- lot 2 : decisions
def test_exclusion_proposee_met_hors_dossier_sans_rien_supprimer():
    dec = {"exclusion": {"motif": "doublon de 025", "source": "Ludo, 19/12/2026"}}
    p = M.propositions(_vue(), decisions=dec)
    assert p["perimetre"][0] == "hors_dossier" and p["perimetre"][2] == "decision"
    assert "doublon de 025" in p["perimetre"][1]
    # proposition seulement : une valeur validee n'est jamais touchee
    champs = {"perimetre": {"v": "circuit", "etat": "valide", "src": "Saisie", "by": "X", "at": NOW}}
    out, _ = M.fusionner(champs, p, NOW)
    assert out["perimetre"]["v"] == "circuit"


def test_remplacement_termine_masques_a_refaire():
    p = M.propositions(_vue(), decisions={"remplacement": {"travaux": "termine", "date": "2026-04-30", "source": "devis 02-17610"}})
    assert p["masques"][0] == "a_refaire" and p["masques"][2] == "decision" and "capture masquee" in p["masques"][1]
    assert "masques" not in M.propositions(_vue(), decisions={"remplacement": {"travaux": "prevu"}})


def test_evolutions_par_statut():
    vues = [_vue(cle="a:1", camera_id="a"), _vue(cle="a:2", camera_id="a"), _vue(cle="r:1", camera_id="r"),
            _vue(cle="n:1", camera_id="n"), _vue(cle="p:1", camera_id="p"), _vue(cle="m:1", camera_id="m")]
    champs = {k: {"perimetre": {"v": "circuit"}} for k in ("a:1", "a:2", "r:1", "n:1", "p:1")}
    champs["m:1"] = {"perimetre": {"v": "musee"}}
    rapp = [{"ligne": 1, "vue_cle": "a:1"}, {"ligne": 2, "vue_cle": "r:1"},
            {"ligne": 3, "relation": "remplacee_par", "cible_app": "r", "relation_etat": "propose"},
            {"ligne": 4, "vue_cle": "p:1"}, {"ligne": 5, "vue_cle": "m:1"},
            {"ligne": 6, "sort_2025": "jamais_posee"}, {"ligne": 7, "sort_propose": {"v": "a_reposer"}},
            {"ligne": 8}, {"ligne": 9, "vue_cle": "n:1", "decision": "rejete"}]
    lignes = [{"id": i, "type": "FIXE", "lat": 47.95, "lng": 0.21, "commentaire": ""} for i in range(1, 10)]
    ev = M.evolutions(vues, champs, rapp, {"r": {"travaux": "termine"}, "p": {"travaux": "prevu"}}, lignes)
    l = ev["lignes"]
    assert l["inchangee"] == {"lignes_2025": 2, "appareils": 2, "vues": 3}      # a (2 vues) + p (prevu)
    assert l["modifiee"]["appareils"] == 0
    assert sum(x["lignes_2025"] for x in l.values()) == ev["total_lignes"] == 9
    assert l["remplacee"] == {"lignes_2025": 2, "appareils": 1, "vues": 1}      # deux lignes vers un appareil
    assert l["ajoutee"] == {"lignes_2025": 0, "appareils": 1, "vues": 1}        # n : rapprochement rejete
    assert l["retiree"]["lignes_2025"] == 1 and l["a_reposer"]["lignes_2025"] == 1
    assert l["a_decider"]["lignes_2025"] == 2 and l["hors_campagne"]["lignes_2025"] == 1
    assert ev["remplacement_prevu"] == {"appareils": 1, "vues": 1}


def _val(**k):
    return {c: {"v": v, "etat": "valide"} for c, v in k.items()}


def test_nombres_cerfa_par_appareil_ou_par_vue():
    vues = [_vue(cle="a:1", camera_id="a"), _vue(cle="a:2", camera_id="a"), _vue(cle="b:1", camera_id="b"),
            _vue(cle="c:1", camera_id="c"), _vue(cle="h:1", camera_id="h"), _vue(cle="o:1", camera_id="o")]
    champs = {"a:1": _val(perimetre="circuit", en_service=True, regime="voie_publique"),
              "a:2": _val(perimetre="circuit", en_service=True, emplacement="interieure"),
              "b:1": _val(perimetre="circuit", en_service=True, emplacement="exterieure"),
              "c:1": _val(perimetre="circuit", en_service=True, emplacement="interieure"),
              "h:1": _val(perimetre="musee"),
              "o:1": _val(perimetre="circuit", en_service=False)}
    n = M.nombres_cerfa(vues, champs, "appareil")
    assert n["complet"] and n["nombres"] == {"interieures": 1, "exterieures": 1, "voie_publique": 1, "total": 3}
    v = M.nombres_cerfa(vues, champs, "vue")
    assert v["nombres"] == {"interieures": 2, "exterieures": 1, "voie_publique": 1, "total": 4}
    # une proposition (non validee) ne compte jamais : nombres vides
    champs["c:1"]["emplacement"]["etat"] = "propose"
    i = M.nombres_cerfa(vues, champs, "appareil")
    assert not i["complet"] and i["nombres"]["total"] is None and i["manques"]["categorie"] == 1
    champs["b:1"]["perimetre"]["etat"] = "propose"
    assert M.nombres_cerfa(vues, champs)["manques"]["perimetre"] == 1


def test_rapprochements_decores_sans_reecrire():
    db = FakeDb()
    db["vp_rapprochement"].insert_one({"_id": "r1", "ligne": 221, "vue_cle": None})
    db["vp_rapprochement"].insert_one({"_id": "r2", "ligne": 59, "vue_cle": None})
    db["vp_decisions"].insert_one({"_id": "d1", "type": "remplacement", "camera_id": "app220", "lignes": [221],
                                   "etat": "propose", "cree_le": "1"})
    db["vp_decisions"].insert_one({"_id": "d2", "type": "sort_2025", "ligne": 59, "sort": "a_retrouver",
                                   "etat": "propose", "cree_le": "2"})
    db["vp_decisions"].insert_one({"_id": "d3", "type": "exclusion", "camera_id": "x", "motif": "test",
                                   "etat": "rejete", "cree_le": "3"})
    r = {x["ligne"]: x for x in S.rapprochements_decores(db)}
    assert r[221]["relation"] == "remplacee_par" and r[221]["cible_app"] == "app220"
    assert r[59]["sort_propose"]["v"] == "a_retrouver" and M.sort_de(r[59]) == "a_retrouver"
    assert "relation" not in db["vp_rapprochement"].find_one({"_id": "r1"})     # rien de reecrit
    assert S.decisions_par_app(db) == {"app220": {"remplacement": db["vp_decisions"].find_one({"_id": "d1"})}}


# ---------------------------------------------------------------- lot 2 : saisie et Cerfa
def test_rubriques_conversion_et_personnes():
    from videoprotection import rubriques as R
    assert R.convertir("conservation_jours", "15") == 15
    with pytest.raises(R.Invalide):
        R.convertir("conservation_jours", "45")
    with pytest.raises(R.Invalide):
        R.convertir("inconnu", "x")
    assert R.convertir("installateur.certifie", "inconnu") is None
    assert R.etat_de({}, "x", "") == "a_fournir" and R.etat_de({}, "x", "v") == "a_confirmer"
    assert R.etat_de({"x": "confirme"}, "x", "v") == "confirme"
    ok = {"nom": "Durand", "prenom": "Anne", "fonction": "Operatrice", "employeur": "ACO"}
    assert R.verifier_personne(ok) == []
    assert any("collective" in e for e in R.verifier_personne(dict(ok, nom="Agents", prenom="S3M")))
    assert R.verifier_personne({"nom": "Durand"})


def test_epreuves_controles_de_dates():
    from videoprotection import rubriques as R
    e = {"nom": "24 Heures", "debut": "2027-06-07", "fin": "2027-06-14",
         "debut_demasquage": "2027-06-10", "fin_demasquage": "2027-06-15"}
    err, av = R.verifier_epreuve(e, 2027)
    assert err == [] and av == ["Demasquage en dehors des dates de l'epreuve"]
    assert R.verifier_epreuve(dict(e, fin="2027-06-01"), 2027)[0] == ["Fin avant le debut"]
    assert "hors periode" in R.verifier_epreuve(dict(e, debut="2025-06-07", fin="2025-06-14"), 2027)[0][0]
    assert R.verifier_epreuve({"nom": "X"})[0] == ["Dates de l'epreuve absentes"]


def test_gardes_du_cerfa_a_deposer():
    from videoprotection import dossier as D
    camp = {"donnees": {"installateur": {"certifie": None}, "declarant": {"mail": ""}}}
    m = [t for t, _ in D.gardes_depot(camp, {"complet": False})]
    assert len(m) == 3
    camp = {"donnees": {"installateur": {"certifie": False}, "declarant": {"mail": "a@b.fr"}}}
    assert D.gardes_depot(camp, {"complet": True}) == []        # "non" certifie tranche aussi
