"""Atelier de l'affichette (20/12/2026) : textes modifiables par bloc, retour
au modele, empreinte changee (a relire), affiche A4 paysage."""
import fitz

from videoprotection import textes as T

DON = {"declarant": {"raison_sociale": "Responsable essai"}, "finalites": [], "conservation_jours": 15,
       "droit_acces": {"service": "Service essai", "mail": "essai@example.org"}}


def test_bloc_modifie_et_retour_au_modele():
    at = T.atelier_affiche(DON)
    cle = at["blocs"][0]["cle"]
    don = dict(DON, affiche_perso={"blocs": {cle: {"titre": "Qui filme", "texte": "Texte libre"}}})
    blocs, _ = T.contenu_affiche(don)
    assert blocs[0] == ("Qui filme", "Texte libre")
    at2 = T.atelier_affiche(don)
    assert at2["blocs"][0]["titre"] == "Qui filme" and at2["blocs"][0]["titre_modele"] == cle
    assert T.contenu_affiche(DON)[0][0][0] == cle                       # sans perso : texte du modele


def test_empreinte_change_si_affiche_modifiee():
    e0 = T.empreinte_modele("affiche", DON)
    assert e0 == T.empreinte_modele("affiche") == T.empreinte_modele("affiche", dict(DON, affiche_perso={"blocs": {}}))
    e1 = T.empreinte_modele("affiche", dict(DON, affiche_perso={"entete": {"lieu": "Autre lieu"}}))
    assert e1 != e0
    assert T.empreinte_modele("droit_acces", dict(DON, affiche_perso={"entete": {"lieu": "x"}})) == T.empreinte_modele("droit_acces")


def test_perso_propre_ignore_le_modele_et_les_inconnus():
    from videoprotection import routes_documents as RD
    at = T.atelier_affiche(DON)
    b0 = at["blocs"][0]
    p = RD._perso_propre(DON, {"blocs": {b0["cle"]: {"titre": b0["titre_modele"], "texte": b0["texte_modele"]},
                                         "Bloc invente": {"titre": "x", "texte": "y"}},
                               "entete": {"l1": "SITE SOUS", "lieu": "Paddock"}})
    assert p == {"blocs": {}, "entete": {"lieu": "Paddock"}}


def test_affiche_paysage_avec_entete(tmp_path):
    sortie = str(tmp_path / "a.pdf")
    T.rendre("affiche", dict(DON, affiche_perso={"entete": {"l2": "Vidéo", "lieu": "Village"}}), sortie)
    with fitz.open(sortie) as d:
        assert len(d) == 1 and d[0].rect.width > d[0].rect.height
        texte = " ".join(d[0].get_text().split())
    assert "VIDÉO" in texte and "Village" in texte
