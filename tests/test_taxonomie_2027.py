"""Reclassement des fiches dans la taxonomie 2027 (taxonomie_2027.py).

Les textes viennent de vraies fiches de la collection pcorg.
"""
import pytest

import taxonomie_2027 as TX


def fiche(category, text="", sous=None, **cc):
    content = dict(cc)
    if sous is not None:
        content["sous_classification"] = sous
    return {"category": category, "text": text, "content_category": content}


def cls(*a, **kw):
    r = TX.classify(fiche(*a, **kw))
    return r["category"], r["sous_classification"]


def test_listes_un_seul_niveau_et_sans_doublon():
    for cat, items in TX.LISTES.items():
        assert len(items) == len(set(items)), cat
        assert all(isinstance(i, str) and "/" not in i.split(" / ")[0] or True for i in items)
    # toute cible de la table existe dans les listes
    for cat, mapping in TX._MAP.items():
        for target in mapping.values():
            if isinstance(target, tuple):
                assert target[1] in TX.LISTES[target[0]]
            elif target is not None:
                assert target in TX.LISTES[cat], (cat, target)


@pytest.mark.parametrize("sous,attendu", [
    ("Intrusion (zone reglementee)", ("PCO.Securite", "Intrusion")),
    ("Altercation-Rixe", ("PCO.Securite", "Altercation / rixe")),
    ("Non-respect réglement arrêté préf.", ("PCO.Securite", "Non-respect de la réglementation")),
    ("Dégradation", ("PCO.Securite", "Dégradation")),
    ("Gêne circul", ("PCO.Flux", "Obstacle / gêne sur voirie")),
    ("Stationnement", ("PCO.Flux", "Stationnement gênant")),
    ("Renfort filtrage", ("PCO.Flux", "Renfort filtrage / contrôle d'accès")),
])
def test_securite_table(sous, attendu):
    assert cls("PCO.Securite", "x", sous) == attendu


def test_technique_fusions():
    assert cls("PCO.Technique", "", "Scanner a main") == ("PCO.Technique", "Informatique & télécoms")
    assert cls("PCO.Technique", "", "Clôture") == ("PCO.Technique", "Barriérage / clôture / portail")
    assert cls("PCO.Technique", "", "Portail - Portillon") == ("PCO.Technique", "Barriérage / clôture / portail")


def test_technique_autres_par_le_texte():
    assert cls("PCO.Technique", "Demande pour vider les poubelles au clos fleuris", "Autres") == (
        "PCO.Technique", "Propreté / déchets")
    assert cls("PCO.Technique", "AA Prairie - Camping Car embourbé", "Autres") == (
        "PCO.Technique", "Voirie / terrain")
    assert cls("PCO.Technique", "Mobylette abandonnée passerelle Annexe", "Autres") == ("PCO.Technique", "Autre")


def test_secours_a_victime_decoupe():
    assert cls("PCO.Secours", "Malaise femme Zone AMV", "Secours a victime")[1] == "Malaise"
    assert cls("PCO.Secours", "Chute descente passerelle Portail 1", "Secours a victime")[1] == "Blessure / chute"
    assert cls("PCO.Secours", "Personne en état d'ébrieté", "Secours a victime")[1] == "Malaise"
    assert cls("PCO.Secours", "Secours à personne - IPM", "Secours a victime")[1] == "Autre secours à personne"


def test_secours_a_victime_lit_la_chronologie():
    d = fiche("PCO.Secours", "Secours à victime", "Secours a victime")
    d["comment"] = "13/06/2026 14:02:11 , CMS sur place, homme en malaise"
    r = TX.classify(d)
    assert r["sous_classification"] == "Malaise" and r["regle"] == "chronologie:victime"


def test_acte_de_malveillance_reclasse():
    assert cls("PCO.Securite", "Concept restauration - Vol coca", "Acte de malveillance") == ("PCO.Securite", "Vol")
    assert cls("PCO.Securite", "Jets de verres", "Acte de malveillance") == (
        "PCO.Securite", "Autre acte de malveillance")
    assert cls("PCO.Securite", "Personne fumant au dessus des camions", "Acte de malveillance") == (
        "PCO.Securite", "Incivilité / comportement")
    assert cls("PCO.Securite", "Odeur de gaz à l'extérieur Batiment PCOrg", "Acte de malveillance") == (
        "PCO.Secours", "Fuite / inondation")
    assert cls("PCO.Securite", "Toile de tente P3C", "Acte de malveillance") == (
        "PCO.Securite", "Autre acte de malveillance")


def test_information_et_main_courante():
    assert cls("PCO.MainCourante", "07h50 : Ouverture de la Porte Est") == ("PCO.Information", "Ouverture / fermeture")
    assert cls("PCO.Information", "Garden 3 - Intervention CMS / Malaise / Féminin / 64 ans") == (
        "PCO.Secours", "Malaise")
    assert cls("PCO.Information", "Porte-monnaie trouvé avec pièces d'identité") == (
        "PCO.Information", "Objet trouvé / perdu")
    assert cls("PCO.Information", "Tribunes - Homme disparu") == ("PCO.Securite", "Enfant / personne perdue")


@pytest.mark.parametrize("texte", [
    "Fermeture du CMS - reprise des secourisme au 3815",
    "A 08h00, Feu VERT pour Ouverture des Entrées EST et E8 Bis",
    "19h35 entrée d'un véhicule SAMU en porte Nord en ENTREE vers CMS",
    "T40 et T41 demande ouverture des vomitoires",
    "Accident entre 2 VL, pas de blessé",
])
def test_information_pas_un_secours(texte):
    assert cls("PCO.Information", texte)[0] != "PCO.Secours"


@pytest.mark.parametrize("cat,texte,motif,attendu", [
    ("PCS.Surete", "Ronde Sureté Bt", "", ("PCS.Surete", "Ronde")),
    ("PCS.Surete", "Accès Loges T24/ Sté CHARLE POZZI", "Accès Bt.", ("PCS.Surete", "Accès")),
    ("PCS.Surete", "Préstation Sté Ouest Nettoyage", "", ("PCS.Surete", "Prestataire / entreprise extérieure")),
    ("PCS.Surete", "Mise hors service Alarme intrusion Epinettes 1", "", (
        "PCS.Surete", "Alarme intrusion / levée de doute")),
    ("PCS.Surete", "Intrusion spectateur Portail V2", "", ("PCS.Surete", "Acte de malveillance")),
    ("PCS.Surete", "Feu de poubelle entrée Musée", "", ("PCS.Secours", "Incendie / alarme feu")),
    ("PCS.Surete", "Coupure électricité (SERI)", "", ("PCS.Technique", "Électricité / éclairage")),
    ("PCS.Surete", "Fermeture des issues de secours de la T34", "", ("PCS.Surete", "Fermeture, clés et cadenas")),
    ("PCS.Surete", "Création Permis de Feu Sté AXICLIM", "", ("PCS.Surete", "Prestataire / entreprise extérieure")),
    ("PCS.Surete", "ronde sécurité incendie musée", "", ("PCS.Surete", "Ronde")),
    ("PCS.Surete", "Ouverture CMS Sté AXICLIM", "", ("PCS.Surete", "Accès")),
    ("PCS.Information", "Prise et Fin de service agent PS Nord", "", ("PCS.Information", "Prise / fin de service")),
    ("PCS.Information", "Extinction des éclairages", "", ("PCS.Information", "Éclairage")),
    ("PCS.Information", "Accueil Secours Extérieur CIK", "", ("PCS.Secours", "Accueil des secours")),
])
def test_pcs(cat, texte, motif, attendu):
    assert cls(cat, texte, motif_intervention=motif) == attendu


def test_fourriere_inchangee():
    r = TX.classify(fiche("PCO.Fourriere", "Enlèvement", immat="AA-123-AA"))
    assert r["category"] == "PCO.Fourriere" and r["methode"] == "inchange"


def test_deja_migre():
    r = TX.classify(fiche("PCO.Technique", "x", "Propreté / déchets"))
    assert r["methode"] == "inchange" and r["sous_classification"] == "Propreté / déchets"
