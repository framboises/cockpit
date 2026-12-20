"""Lot 4 : source unique depuis la version figee, conservation des PDF,
dossier complet, bordereau R. 252-3, confidentialite (aucune IP, aucun
identifiant technique, aucun element de patrouille dans les PDF), annexe
sans case inferieure a 3, remplacee / ajoutee, secteurs de 25 cameras au plus."""
import os
from datetime import datetime, timezone

import pytest

from conftest import FakeDb
from videoprotection import cerfa_13806 as C
from videoprotection import faits as F
from videoprotection import modele as M
from videoprotection import plans as P
from videoprotection import production as PR
from videoprotection import store as S
from videoprotection import textes as T

NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)
UUID_A = "6f1c2a3b-1111-4a2b-9c3d-0123456789ab"
UUID_B = "7a2d3b4c-2222-4b3c-8d4e-123456789abc"
CHAMPS_VP = {"perimetre": {"v": "circuit", "etat": "valide"}, "en_service": {"v": True, "etat": "valide"},
             "regime": {"v": "voie_publique", "etat": "valide"}, "voie_publique_champ": {"v": "oui", "etat": "valide"}}
CHAMPS_INT = {"perimetre": {"v": "circuit", "etat": "valide"}, "en_service": {"v": True, "etat": "valide"},
              "regime": {"v": "ouvert_public", "etat": "valide"}, "emplacement": {"v": "interieure", "etat": "valide"}}
DONNEES = {"numero_dossier": "20260007", "conservation_jours": 15,
           "declarant": {"raison_sociale": "Responsable Essai"},
           "droit_acces": {"service": "Service Essai", "mail": "essai@example.org", "delai": "Un mois",
                           "procedure": "1. Reception.\n2. Mise de cote."},
           "finalites": ["lieux_ouverts_public"],
           "rapport_presentation": {"risques": "Risques d'agression et de vol. Les secteurs les plus exposés sont : "
                                              "[À COMPLÉTER]."}}


def contenu(donnees=None, nom_a="001 - Porte 10.34.0.5"):
    """Contenu de version au format 2 (ce que store.contenu_version fige)."""
    return {
        "format": S.FORMAT_VERSION,
        "campagne": {"id": "camp1", "nom": "Modification de l'autorisation 20260007", "unite_compte": "appareil",
                     "donnees": donnees if donnees is not None else dict(DONNEES), "etats": {}},
        "autorisation": {"numero": "20260007", "date": "2026-01-15", "totaux": None},
        "positions": [{"uuid": UUID_A, "cle": "app-a:1", "camera_id": "app-a", "lat": 47.95, "lng": 0.21,
                       "cone": {"az": 90, "fov": 60, "range": 80}},
                      {"uuid": UUID_B, "cle": "app-b:1", "camera_id": "app-b", "lat": 47.951, "lng": 0.212, "cone": None}],
        "secteurs": [{"id": "s1", "nom": "Secteur 1 - Porte", "etat": "propose", "ordre": 0,
                      "camera_ids": ["app-a", "app-b"], "centre": [47.95, 0.21]}],
        "textes": {"affiche": {"relu": False}, "droit_acces": {"relu": False}},
        "faits": {"imports": [{"fichier": "faits.csv", "periode": ["2024-03", "2026-12"], "total": 9}],
                  "lignes": [{"mois": "2025-06", "secteur": "Secteur 1", "type": "Vol", "nombre": 5},
                             {"mois": "2025-06", "secteur": "Secteur 1", "type": "Rixe", "nombre": 1},
                             {"mois": "2025-06", "secteur": "Secteur 2", "type": "Vol", "nombre": 2},
                             {"mois": "2025-06", "secteur": "Secteur 2", "type": "Agression", "nombre": 1}]},
        "cameras_evolution": [{"camera_id": "app-a", "statut": "ajoutee", "motifs": [], "lignes": [], "travaux": None},
                              {"camera_id": "app-b", "statut": "modifiee", "motifs": ["deplacee"],
                               "lignes": [{"ligne": 3, "numero": "3", "nom_2025": "Ancienne 3"}], "travaux": None}],
        "lignes_2025": {"total": 2, "par_statut": {}, "sans_suite": [{"numero": "9", "nom_2025": "Vieille", "statut": "retiree"}]},
        "nombres": {"nombres": {"interieures": 1, "exterieures": 0, "voie_publique": 1, "total": 2}, "complet": True},
        "personnes": [], "epreuves": [], "pieces": [],
        "vues": [{"uuid": UUID_A, "appareil": nom_a, "nom": nom_a, "canal": 1, "site": "Enceinte", "ptz": False,
                  "champs": CHAMPS_VP},
                 {"uuid": UUID_B, "appareil": "002 - Hall", "nom": "002 - Hall", "canal": 1, "site": "Enceinte",
                  "ptz": True, "champs": CHAMPS_INT}],
    }


def _base_verrouillee(c):
    d = FakeDb()
    v = {"_id": "ver1", "campagne_id": "camp1", "numero": 1, "nature": "deposee", "contenu": c,
         "sha256": M.empreinte(c)}
    d["vp_versions"].insert_one(v)
    camp = {"_id": "camp1", "statut": "verrouillee", "verrou": {"version_id": "ver1", "numero": 1},
            "donnees": c["campagne"]["donnees"]}
    d["vp_campagnes"].insert_one(camp)
    return d, camp


# ---------------------------------------------------------------- A1 source figee
def test_tri_modifie_apres_verrou_ne_change_aucun_document(tmp_path, monkeypatch):
    c = contenu()
    d, camp = _base_verrouillee(c)

    def interdit(*a, **k):
        raise AssertionError("campagne verrouillee : l'etat courant du tri ne doit pas etre lu")
    monkeypatch.setattr(S, "contenu_version", interdit)
    monkeypatch.setattr(S, "synchroniser", interdit)
    types = ["affiche", "droit_acces", "plan_masse", "plan_zones", "plan_secteurs"]
    if os.path.exists(C.OFFICIEL):
        types.append("cerfa")
    avant = {t: PR.document(d, str(tmp_path), camp, t, "essai")[1] for t in types}
    # Le tri change apres verrouillage : saisie d'une valeur, donnees de campagne
    d["vp_cameras"].insert_one({"_id": UUID_A, "cle": "app-a:1", "champs": {"regime": {"v": "non_ouvert_public"}}})
    camp["donnees"] = dict(DONNEES, conservation_jours=30)
    apres = {t: PR.document(d, str(tmp_path), camp, t, "essai")[1] for t in types}
    assert avant == apres
    # Un document par type et par version, empreinte gardee et verifiee
    prods = list(d["vp_productions"].find({"version_id": "ver1"}))
    assert sorted(p["type"] for p in prods) == sorted(types)
    for p in prods:
        assert PR.lire_production(str(tmp_path), p) == avant[p["type"]]


def test_version_alteree_ou_ancienne_refusee():
    c = contenu()
    d, camp = _base_verrouillee(c)
    d["vp_versions"].find_one({"_id": "ver1"})["contenu"]["campagne"]["nom"] = "modifie"
    with pytest.raises(PR.Refus):
        PR.source(d, camp)
    ancien = dict(contenu(), format=1)
    with pytest.raises(PR.Refus):
        PR.source_de_contenu(ancien)


def test_document_conserve_altere_refuse(tmp_path):
    d, camp = _base_verrouillee(contenu())
    PR.document(d, str(tmp_path), camp, "affiche", "essai")
    p = d["vp_productions"].find_one({"type": "affiche"})
    chemin = os.path.join(PR.rep_productions(str(tmp_path), "camp1"), p["_id"] + ".pdf")
    with open(chemin, "ab") as s:
        s.write(b"x")
    with pytest.raises(PR.Refus):
        PR.document(d, str(tmp_path), camp, "affiche", "essai")


# ---------------------------------------------------------------- C4 et confidentialite
TECHNIQUES = {"adresse IP", "adresse MAC", "identifiant technique (UUID)", "identifiant technique (base)", "flux video"}


def test_aucune_ip_ni_identifiant_technique_dans_les_pdf(tmp_path):
    """Un nom d'appareil portant une IP et des cles UUID : rien ne sort."""
    src = PR.source_de_contenu(contenu())
    cams = PR.cameras(src)
    f = lambda n: str(tmp_path / (n + ".pdf"))
    PR.rendre_bordereau(src, PR.bordereau(src, cams), f("b"), True, "E")
    PR.rendre_rapport(src, PR.changements(src, cams), f("r"), True, "E")
    PR.rendre_fiches(src, PR.fiches_a_produire(src, cams), {}, f("f"), True, "E")
    PR.rendre_annexes(src, f("a"), True, "E")
    for t in ("plan_masse", "plan_zones", "plan_secteurs", "affiche", "droit_acces"):
        PR.generer(t, src, str(tmp_path / "fonds"), f(t), True)
    for n in os.listdir(tmp_path):
        if not n.endswith(".pdf"):
            continue
        texte = PR.texte_pdf(str(tmp_path / n))
        assert not [t for t in PR.verifier_confidentialite(texte) if t[0] in TECHNIQUES], n
        assert "10.34.0.5" not in texte and UUID_A not in texte and "app-a" not in texte, n


def test_confidentialite_des_pdf_du_dossier(tmp_path):
    """Ni numero de fiche, ni immatriculation, ni patrouille / itineraire /
    effectif, ni secteur sans camera, sur toutes les pieces produites."""
    src = PR.source_de_contenu(contenu())
    cams = PR.cameras(src)
    f = lambda n: str(tmp_path / (n + ".pdf"))
    PR.rendre_bordereau(src, PR.bordereau(src, cams), f("b"), True, "E")
    PR.rendre_rapport(src, PR.changements(src, cams), f("r"), True, "E")
    PR.rendre_fiches(src, PR.fiches_a_produire(src, cams), {}, f("f"), True, "E")
    PR.rendre_annexes(src, f("a"), True, "E")
    for n in "brfa":
        assert PR.verifier_confidentialite(PR.texte_pdf(f(n))) == [], n


@pytest.mark.parametrize("texte, motif", [
    ("camera 192.168.1.20", "adresse IP"), ("cle " + UUID_A, "identifiant technique (UUID)"),
    ("id 64a1b2c3d4e5f6a7b8c9d0e1", "identifiant technique (base)"), ("vu AB-123-CD sur place", "immatriculation"),
    ("voir fiche n° 12345", "numero de fiche"), ("la patrouille passe", "element de patrouille"),
    ("itinéraire de nuit", "element de patrouille"), ("effectif de 12 agents", "element de patrouille"),
    ("zone hors couverture", "secteur sans camera"), ("rtsp://x", "flux video"),
])
def test_verifier_confidentialite_detecte(texte, motif):
    assert motif in {m for m, _ in PR.verifier_confidentialite(texte)}


def test_controle_arrete_la_generation(tmp_path):
    """Un texte saisi portant un element interdit : rien n'est produit."""
    don = dict(DONNEES, rapport_presentation={"risques": "Ronde de nuit avec effectif de 4 agents."})
    d = FakeDb()
    camp = {"_id": "camp1", "statut": "brouillon", "donnees": don}
    import videoprotection.production as mod
    mod_source = mod.source
    try:
        mod.source = lambda d_, c_: (PR.source_de_contenu(contenu(don)), None)
        with pytest.raises(PR.Refus):
            PR.assembler(d, str(tmp_path), camp, "essai")
    finally:
        mod.source = mod_source
    assert list(d["vp_productions"].find({})) == []


# ---------------------------------------------------------------- C1 dossier complet
@pytest.mark.skipif(not os.path.exists(C.OFFICIEL), reason="Cerfa officiel absent")
def test_dossier_complet_projet(tmp_path, monkeypatch):
    don = dict(DONNEES, rapport_presentation={"risques": "Risques d'agression et de vol."})
    d = FakeDb()
    camp = {"_id": "camp1", "statut": "brouillon", "donnees": don}
    monkeypatch.setattr(PR, "source", lambda d_, c_: (PR.source_de_contenu(contenu(don)), None))
    etapes = []
    prod = PR.assembler(d, str(tmp_path), camp, "essai", lambda i, m: etapes.append(i))
    assert prod["projet"] is True and prod["info"]["pages"] > 5
    assert etapes == list(range(len(PR.ETAPES)))
    texte = PR.texte_pdf(os.path.join(PR.rep_productions(str(tmp_path), "camp1"), prod["_id"] + ".pdf"))
    for attendu in ("Bordereau des pièces", "Rapport de présentation", "Changements depuis l'arrêté",
                    "Fiches des caméras", "SITE SOUS VIDÉOPROTECTION", "Procédure d'exercice du droit d'accès",
                    "Annexes", "PROJET - Page 1 /", "Planches des vues des caméras", "Index des vues"):
        # Charte : titres de page en capitales, parfois sur deux lignes (affiche)
        assert attendu.lower() in " ".join(texte.split()).lower(), attendu
    assert "Personnes habilitées à accéder aux images" in texte


# ---------------------------------------------------------------- C2 bordereau
def test_bordereau_r252_3_complet_sans_aipd():
    src = PR.source_de_contenu(contenu())
    b = {x["ref"]: x for x in PR.bordereau(src)}
    for n in range(1, 13):
        assert "R. 252-3 %d°" % n in b
    assert b["AIPD"]["statut"] == "sans_objet" and "non jointe" in b["AIPD"]["note"]
    assert b["R. 252-3 1°"]["statut"] == "incomplet"             # [À COMPLÉTER] dans les risques
    assert b["R. 252-3 2°"]["statut"] == "present"               # une camera voie publique
    assert b["R. 252-3 3°"]["statut"] == "incomplet"             # une vue sans angle
    assert b["R. 252-3 11°"]["statut"] == "manquant"
    assert {x["statut"] for x in b.values()} <= set(PR.STATUTS_PIECE)


# ---------------------------------------------------------------- C3 changements, fiches
def test_changements_et_fiches():
    src = PR.source_de_contenu(contenu())
    ch = PR.changements(src)
    assert [x["statut"] for x in ch["cameras"]] == ["ajoutee", "modifiee"]
    assert ch["cameras"][1]["motifs"] == "Déplacée (plus de 20 m)" and "Ancienne 3" in ch["cameras"][1]["lignes"]
    assert "10.34" not in ch["cameras"][0]["nom"]
    assert len(PR.fiches_a_produire(src)) == 2


# ---------------------------------------------------------------- A4 liste a traiter
def test_a_traiter_voie_publique_d_abord():
    c = contenu()
    c["positions"][0]["cone"] = None
    src = PR.source_de_contenu(c)
    t = PR.a_traiter(src)
    assert [x["categorie"] for x in t["sans_angle"]] == ["voie_publique", "interieure"]
    assert t["sans_angle"][0]["lien"]["url"].startswith("/cameras?q=")
    assert "10.34" not in t["sans_angle"][0]["lien"]["url"]
    assert t["zones_completes"] is False and t["vues_campagne"] == t["vues_plans"] == 2


def test_a_traiter_vues_non_classees_en_premier():
    c = contenu()
    c["positions"][0]["cone"] = None
    uuid_c = "8b3e4c5d-3333-4c4d-9e5f-23456789abcd"
    c["positions"].append({"uuid": uuid_c, "cle": "app-c:1", "camera_id": "app-c", "lat": 47.952, "lng": 0.211,
                           "cone": None})
    c["vues"].append({"uuid": uuid_c, "appareil": "003 - Allee", "nom": "003 - Allee", "canal": 1, "site": "Enceinte",
                      "ptz": False, "champs": {"perimetre": {"v": "circuit", "etat": "valide"},
                                               "en_service": {"v": True, "etat": "valide"}}})
    t = PR.a_traiter(PR.source_de_contenu(c))
    assert t["sans_angle"][0]["categorie"] == "a_classer"
    assert "voie publique : inconnu" in t["sans_angle"][0]["categorie_lib"]
    assert [x["categorie"] for x in t["sans_angle"]][1:] == ["voie_publique", "interieure"]


def test_bordereau_4_et_12_sans_objet_motive():
    src = PR.source_de_contenu(contenu())
    r = PR.bordereau(src)
    b = {x["ref"]: x for x in (r["lignes"] if isinstance(r, dict) else r)}
    assert b["R. 252-3 4°"]["statut"] == "sans_objet" and "commerçants" in b["R. 252-3 4°"]["note"]
    assert b["R. 252-3 12°"]["statut"] == "sans_objet" and "autorités publiques" in b["R. 252-3 12°"]["note"]


# ---------------------------------------------------------------- annexe
def test_croiser_type_annee_et_secteur():
    lignes = [{"mois": "2024-06", "secteur": "S1", "type": "Vol", "nombre": 5},
              {"mois": "2024-06", "secteur": "S1", "type": "Rixe", "nombre": 1},
              {"mois": "2025-06", "secteur": "S2", "type": "Agression", "nombre": 2},
              {"mois": "2025-07", "secteur": "S2", "type": "Agression", "nombre": 2},
              {"mois": "2025-07", "secteur": "S1", "type": "Intrusion", "nombre": 1}]
    a = F.croiser(lignes, "annee")
    assert a["colonnes"] == ["2024", "2025"]
    cases = {r["type"]: r["cases"] for r in a["lignes"]}
    # Vrais nombres : aucun seuil, aucun regroupement, totaux par type exacts
    assert cases["Vol"] == ["5", "-"] and cases["Agression"] == ["-", "4"]
    assert cases["Rixe"] == ["1", "-"] and cases["Intrusion"] == ["-", "1"]
    tot = {r["type"]: r["total"] for r in a["lignes"]}
    assert tot["Total"] == "11" and tot["Rixe"] == "1"
    s = F.croiser(lignes + [{"mois": "2025-08", "secteur": "Lieu non précisé", "type": "Vol", "nombre": 1}], "secteur")
    assert s["colonnes"] == ["S1", "S2", "Lieu non précisé"]
    assert {r["type"]: r["total"] for r in s["lignes"]}["Vol"] == "6"
    for r in a["lignes"] + s["lignes"]:
        for v in r["cases"] + [r["total"]]:
            assert v == "-" or int(v) >= 1
    assert sum(int(r["total"]) for r in s["lignes"] if r["type"] != "Total") == s["total"] == 12

def test_limites_secteurs_et_rattachement():
    cams = [{"id": "a%d" % i, "lat": 47.950 + i * 0.0001, "lng": 0.200} for i in range(3)] + \
           [{"id": "b%d" % i, "lat": 47.950 + i * 0.0001, "lng": 0.220} for i in range(3)]
    secs = [{"id": "s1", "centre": [47.9501, 0.200]}, {"id": "s2", "centre": [47.9501, 0.220]}]
    lim, emprise = P.limites_secteurs(cams, secs)
    assert set(lim) == {"s1", "s2"} and len(emprise) > 3
    # Le rattachement suit la limite (mediatrice), pas la camera la plus proche
    assert P.secteur_du_point(lim, 47.9501, 0.2095) == "s1"
    assert P.secteur_du_point(lim, 47.9501, 0.2105) == "s2"
    assert P.secteur_du_point(lim, 48.2, 0.5) is None


def test_annexe_sans_case_inferieure_a_3():
    lignes = [{"mois": "2025-06", "secteur": "S1", "type": "Vol", "nombre": 5},
              {"mois": "2025-06", "secteur": "S1", "type": "Rixe", "nombre": 1},
              {"mois": "2025-06", "secteur": "S1", "type": "Agression", "nombre": 2},
              {"mois": "2025-06", "secteur": "S2", "type": "Vol", "nombre": 1},
              {"mois": "2025-07", "secteur": "S2", "type": "Vol", "nombre": 1}]
    g = F.regrouper(lignes)
    assert all(x["nombre"] is None or x["nombre"] >= 3 for x in g)
    assert {(x["mois"], x["secteur"], x["type"], x["nombre_lib"]) for x in g} == {
        ("2025-06", "S1", "Vol", "5"), ("2025-06", "S1", F.AUTRES_TYPES, "3"),
        ("2025-06", F.AUTRES_SECTEURS, F.TOUS_TYPES, "< 3"), ("2025-07", F.AUTRES_SECTEURS, F.TOUS_TYPES, "< 3")}


# ---------------------------------------------------------------- A3, A5, textes
def test_remplacee_seulement_avec_une_ligne_2025():
    vues = [{"cle": "n:1", "camera_id": "n", "lat": 47.95, "lng": 0.21, "ptz": False}]
    champs = {"n:1": {"perimetre": {"v": "circuit"}}}
    ev = M.evolutions(vues, champs, [], {"n": {"travaux": "termine"}}, [], "appareil")
    assert ev["cameras"][0]["statut"] == "ajoutee"


def test_secteurs_25_cameras_au_plus():
    cams = [{"id": "c%d" % i, "nom": "%03d - Cam" % i, "lat": 47.95 + (i % 3) * 0.0002, "lng": 0.21 + (i % 2) * 0.0002}
            for i in range(80)]
    s = P.proposer_secteurs(cams, nombre=2)
    assert all(len(x["camera_ids"]) <= P.MAX_PAR_SECTEUR for x in s)
    assert sum(len(x["camera_ids"]) for x in s) == 80


def test_page_web_facultative_et_procedure_multiligne():
    blocs, manques = T.contenu_affiche(DONNEES)
    assert not [m for m in manques if "page web" in m]
    assert dict(blocs)["Informations complètes"] == "Sur simple demande auprès du service suivant : Service Essai."
    blocs, manques = T.contenu_droit_acces(DONNEES)
    assert dict(blocs)["Procédure"] == "1. Reception.\n2. Mise de cote."
    assert "Un mois" in dict(blocs)["Délai de réponse"]


# ---------------------------------------------------------------- sigles et codes techniques
def test_codes_techniques_retires_des_pieces():
    cas = {"091 - [F] - Porte Karting VL": "091 - Porte Karting VL",
           "X201 - FX-50 PEC Expo voitures  QNV-7080R": "X201 - PEC Expo voitures",
           "068 - [F180] Maison Blanche - Gué Gilet": "068 - Maison Blanche - Gué Gilet",
           "152 ([F] - Porte CIK), 153 (Porte Sud)": "152 (Porte CIK), 153 (Porte Sud)",
           "X203 - GPX 150 - MB HIK Camera 26": "X203 - GPX 150 - MB Camera 26",
           "Du 2024-03 au 2026-12 - texte sans code": "Du 2024-03 au 2026-12 - texte sans code"}
    for brut, attendu in cas.items():
        assert M.public(brut) == attendu
        assert not M.CODE_TECHNIQUE.search(M.public(brut))
    # Un code oublie arrete la generation (controle de confidentialite)
    assert any(m == "code technique" for m, _ in PR.verifier_confidentialite("Vue FX-52 PEC Hall"))


def test_sigles_premiere_mention_par_document():
    vus = set()
    a = M.developper("Porte Sud - Voie 6 LAPI, 1 PTZ", vus)
    assert a == ("Porte Sud - Voie 6 lecture automatisée des plaques d'immatriculation (LAPI), "
                 "1 caméra orientable (PTZ)")
    assert M.developper("Voie 5 LAPI, 2 PTZ", vus) == "Voie 5 LAPI, 2 PTZ"
    r = set()
    assert M.developper("071 - RD92/D140BIS", r) == "071 - route départementale 92 (RD92)/D140BIS"
    assert M.developper("082 - RD92", r) == "082 - RD92"
    # Sigle au sens non confirme : jamais developpe
    for s in M.SIGLES_A_PRECISER:
        assert M.developper("Porte %s" % s, set()) == "Porte %s" % s


def test_exploitant_a_confirmer_bloque_jusqu_a_validation():
    vue = {"site": "Enceinte Générale", "nom": "FX-50 PEC Expo", "appareil": "FX-50 PEC Expo", "actif": True,
           "cellulaire": False, "piste": False}
    p = M.propositions(vue, (), {"exploitant": {"motif": "batiment du PEC"}})
    assert p["entite"][0] == "a_confirmer" and p["entite"][2] == "decision"
    champs, _ = M.fusionner({"entite": {"v": "aco", "etat": "valide"}}, p, "t")
    assert champs["entite"]["v"] == "aco"      # une valeur validee n'est jamais remplacee


def test_emplacement_propose_par_decision_jamais_dans_le_cerfa():
    vue = {"site": "Enceinte Générale", "nom": "300 - Caisse", "appareil": "300 - Caisse", "actif": True,
           "cellulaire": False, "piste": False, "cle": "a:1", "camera_id": "a"}
    p = M.propositions(vue, (), {"emplacement": {"valeur": "interieure", "motif": "nom"}})
    assert p["emplacement"][0] == "interieure" and "a confirmer" in p["emplacement"][1].lower()
    champs, _ = M.fusionner({}, p, "t")
    champs.update(perimetre={"v": "circuit", "etat": "valide"}, en_service={"v": True, "etat": "valide"})
    assert champs["emplacement"]["etat"] == "propose"
    n = M.nombres_cerfa([vue], {"a:1": champs}, "appareil")
    assert n["nombres"]["total"] is None and n["provisoires"]["interieures"] == 0   # Cerfa : validees seulement
    n2 = M.nombres_cerfa([vue], {"a:1": champs}, "appareil", avec_propositions=True)
    assert n2["provisoires"]["interieures"] == 1                                  # ecran : indicatif
    champs2, _ = M.fusionner({"emplacement": {"v": "exterieure", "etat": "valide"}}, p, "t")
    assert champs2["emplacement"]["v"] == "exterieure"                           # jamais ecrase
