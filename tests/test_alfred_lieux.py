"""cockpit_lieux (alfred_lieux.py) : regles de la VM, corpus porte Nord, defauts corriges.

Les horaires sont ceux du parametrage reel 24H CAMIONS 2026 (PORTE NORD
PIETONS, lus le 07/10/2026), recopies ici pour que le test ne depende pas
de la base.
"""

from datetime import datetime

import alfred_lieux as L
import alfred_tools
from conftest import FakeDb  # noqa: E402

NOW = datetime(2026, 9, 25, 10, 0)
CTX = {"event": "24H CAMIONS", "year": "2026"}


def _j(date, orga=None, public=None, vip=None):
    def b(x):
        if x is None:
            return {"open": None, "close": None, "closed": True, "is24h": False}
        if x == "24h":
            return {"open": "00:00", "close": "23:59", "closed": False, "is24h": True}
        return {"open": x[0], "close": x[1], "closed": False, "is24h": False}
    return {"date": date, "dayControl": "controle", "organisation": b(orga),
            "public": b(public), "vip": b(vip)}


NORD_PIETONS = {"id": "a1", "name": "PORTE NORD PIETONS",
                "access": {"orga": True, "public": True, "vip": True},
                "dates": [_j("2026-09-21", ("06:00", "22:00")), _j("2026-09-22", ("06:00", "22:00")),
                          _j("2026-09-23", ("06:00", "22:00")), _j("2026-09-24", ("06:00", "00:00")),
                          _j("2026-09-25", ("06:00", "23:59")), _j("2026-09-26", "24h", ("07:00", "23:59"),
                                                                    ("07:00", "23:59")),
                          _j("2026-09-27", ("00:00", "21:00"), ("00:00", "19:00"), ("00:00", "19:00"))]}
NORD_VL = {"id": "a2", "name": "PORTE NORD VL", "access": {"orga": True, "public": False, "vip": False},
           "dates": [_j("2026-09-25", ("06:00", "22:00"), ("07:00", "20:00"))]}
EST = {"id": "a3", "name": "PORTE EST", "access": {"orga": False, "public": True},
       "dates": [_j("2026-09-26", ("06:00", "20:00"), ("07:00", "20:00"))]}
CHINETTI = {"id": "p1", "name": "CHINETTI", "access": {"orga": True, "public": True},
            "capacite_theorique": 1200,
            "dates": [_j("2026-09-26", ("06:00", "23:59"), ("06:00", "23:59")),
                      _j("2026-09-27", ("00:00", "20:00"), ("00:00", "20:00"))]}
TRIBUNE = {"id": "t1", "name": "SINGHER", "numero": "13", "access": {"public": True, "vip": True},
           "dates": [{"date": "2026-09-26", "public": {"open": "08:30", "close": "22:30",
                                                       "closed": False, "open24h": False},
                      "vip": {"open": "08:30", "close": "22:30", "closed": False}}]}


def _db(**autres):
    data = {
        "portesHoraires": {"a1": NORD_PIETONS, "a2": NORD_VL, "a3": EST},
        "parkingsHoraires": [CHINETTI],
        "tribunesHoraires": {"t1": TRIBUNE},
        "hospiHoraires": [{"id": "h1", "name": "CLUB DES PILOTES", "access": {"vip": True},
                           "information": "Acces badge"}],
        "globalHoraires": {"centreMedical": [
            {"date": "2026-09-25", "openTime": "12:00", "closeTime": "23:59"},
            {"date": "2026-09-26", "openTime": "00:00", "closeTime": "23:59", "is24h": True},
            {"date": "2026-09-27", "openTime": "00:00", "closeTime": "19:30"}]},
    }
    return FakeDb(parametrages=[{"event": "24H CAMIONS", "year": "2026", "data": data}], **autres)


def lieux(**args):
    return L.t_lieux(_db(), args, CTX, now=NOW)


# --- Algorithme de fusion -------------------------------------------------

def test_orga_continu_du_vendredi_06h_au_dimanche_21h():
    r = lieux(nom="Porte Nord Pietons", public="organisation")
    assert ("en continu du vendredi 25 septembre 2026 à 06:00 au dimanche 27 septembre 2026 "
            "à 21:00") in r["resume"]
    assert "jeudi 24 septembre 2026 de 06:00 à minuit (00:00)" in r["resume"]
    # Corpus : jamais 05:00, jamais "a partir de 00:00"
    assert "05:00" not in r["resume"] and "à partir de 00:00" not in r["resume"]


def test_public_samedi_07h_au_dimanche_19h():
    r = lieux(nom="porte nord pietons", public="public")
    assert ("en continu du samedi 26 septembre 2026 à 07:00 au dimanche 27 septembre 2026 "
            "à 19:00") in r["resume"]


def test_fermeture_a_00h_suivie_d_une_ouverture_a_06h_reste_deux_plages():
    plages = L.plages_item(NORD_PIETONS, ["organisation"])["organisation"]["plages"]
    assert (datetime(2026, 9, 24, 6), datetime(2026, 9, 25)) in plages
    assert (datetime(2026, 9, 25, 6), datetime(2026, 9, 27, 21)) in plages


def test_fermeture_le_lendemain():
    d, f = L._intervalle(datetime(2026, 9, 26), {"open": "07:00", "close": "02:00"})
    assert f == datetime(2026, 9, 27, 2)


# --- Publics --------------------------------------------------------------

def test_accredites_est_l_organisation():
    assert L.public_canonique("accrédités") == "organisation"
    assert L.public_canonique("Staff") == "organisation"
    assert L.public_canonique("spectateurs") == "public"


def test_sans_public_les_trois_sont_donnes():
    r = lieux(nom="porte nord pietons")
    assert "organisation (accrédités) :" in r["resume"]
    assert "| public :" in r["resume"] and "VIP :" in r["resume"]


def test_prod_accredites_en_texte_libre_donne_l_orga_pas_le_public():
    # Constate le 07/10/2026 : le modele, force de choisir dans une enum,
    # avait passe public="public" pour "accredites".
    r = lieux(nom="porte nord pietons", public="accrédités")
    assert r["public_demande"] == "organisation"
    assert "organisation (accrédités) : lundi 21 septembre 2026" in r["resume"]
    assert "07:00" not in r["resume"]


def test_public_inconnu_donne_les_trois_avec_une_note():
    r = lieux(nom="porte nord pietons", public="pompiers")
    assert "note_public" in r and "| VIP :" in r["resume"]


def test_publics_separes_par_barre_verticale():
    r = lieux(nom="porte nord pietons")
    assert " | public :" in r["resume"]


def test_defaut_vm_1_access_false_ferme_sur_toutes_les_dates():
    r = lieux(nom="porte est")
    assert "fermé à l'organisation" in r["resume"]
    r = lieux(nom="porte nord vl", public="public")
    assert "fermé au public" in r["resume"] and "07:00" not in r["resume"]


def test_tribune_open24h_et_public_absent_non_concerne():
    r = lieux(nom="singher")
    assert "public : samedi 26 septembre 2026 de 08:30 à 22:30" in r["resume"]
    assert "organisation" not in r["resume"]


# --- Noms -----------------------------------------------------------------

def test_porte_nord_ambigu_renvoie_les_deux_variantes():
    r = lieux(nom="porte nord")
    noms = [x["nom"] for x in r["lieux"]]
    assert noms == ["PORTE NORD PIETONS", "PORTE NORD VL"]


def test_defaut_vm_2_faute_de_frappe_garde_l_ambiguite():
    r = lieux(nom="porte nrod")
    assert {x["nom"] for x in r["lieux"]} == {"PORTE NORD PIETONS", "PORTE NORD VL"}


def test_mot_de_type_hors_nom_filtre_la_categorie():
    r = lieux(nom="parking chinetti")
    assert r["lieux"][0]["nom"] == "CHINETTI"
    assert r["lieux"][0]["infos"]["capacite_theorique"] == 1200


def test_tribune_affichee_avec_son_numero():
    r = lieux(nom="singher")
    assert r["resume"].startswith("SINGHER (n°13) (tribune, 24H CAMIONS 2026)")
    assert r["lieux"][0]["numero"] == "13"


def test_tribune_trouvee_par_son_numero_comme_a_la_radio():
    for q in ("tribune 13", "T13", "la 13", "tribune numéro 13", "singher", "tribune 13 ouvrait"):
        r = lieux(nom=q)
        assert r.get("trouve") and r["lieux"][0]["nom"] == "SINGHER (n°13)", q


def test_horaires_du_musee_depuis_sa_configuration():
    db = _db(cockpit_settings=[{"_id": "musee", "schema": 2, "enabled": True, "horaires": {
        "ouverture": "10:00", "fermeture": "19:00", "semaine": {"lun": {"ferme": True}},
        "exceptions": [{"date": "2026-09-27", "ferme": True, "libelle": "24H CAMIONS"}]}}])
    r = L.t_lieux(db, {"nom": "musée"}, CTX, now=datetime(2026, 9, 25, 9, 30))
    assert r["vue"] == "musee"
    res = r["resume"]
    assert "le vendredi 25 septembre 2026 : ouvert de 10:00 à 19:00" in res
    assert "En ce moment (09:30) : FERMÉ, ouvre à 10:00" in res
    assert "dimanche 27/09 fermé (24H CAMIONS)" in res and "lundi 28/09 fermé" in res
    r = L.t_lieux(db, {"nom": "le musée des 24 heures", "jour": "27/09"}, CTX, now=NOW)
    assert "le dimanche 27 septembre 2026 : fermé (24H CAMIONS)" in r["resume"]
    # La porte du musee reste un lieu du parametrage
    assert not L.demande_musee("porte musée")
    # Sans configuration : le dire
    assert "non configurés" in L.t_lieux(_db(), {"nom": "musée"}, CTX, now=NOW)["resume"]


def test_visites_libres_et_guidees_par_jour():
    from conftest import FakeDb
    saison = {"event": "SAISON", "year": "2026", "data": {"globalHoraires": {"dates": [
        {"date": "2026-11-05", "openTime": "10:00", "closeTime": "19:00"},
        {"date": "2026-11-06", "openTime": "10:00", "closeTime": "19:00",
         "visite_libre": True, "visite_guidee": False}]}}}
    db = FakeDb(parametrages=[saison])
    now = datetime(2026, 11, 5, 9, 0)
    r = L.t_lieux(db, {"nom": "visites"}, {}, now=now)
    assert r["vue"] == "visites"
    res = r["resume"]
    assert "le jeudi 5 novembre 2026 : ouvert aux visites de 10:00 à 19:00, libres et guidées" in res
    assert "En ce moment (09:00) : FERMÉ, ouvre à 10:00" in res
    assert "vendredi 06/11 : ouvert aux visites de 10:00 à 19:00 : visites libres seulement (pas de visites guidées)" in res
    assert "du samedi 07/11 au jeudi 12/11 : pas de visites" in res
    r = L.t_lieux(db, {"nom": "visites guidées", "jour": "2026-10-20"}, {}, now=now)
    assert "pas de visites" in r["resume"] and "Prochain jour de visites : le jeudi 5 novembre 2026" in r["resume"]
    # Les visites du musee restent au musee
    assert not L.demande_visites("visite du musée")


def test_type_et_jour_sans_nom_repond_pour_ce_jour():
    r = lieux(type="parking", jour="26/09")
    assert r["vue"] == "etat_jour"
    assert r["resume"].startswith("Le samedi 26 septembre 2026, 24H CAMIONS 2026 :")
    assert "CHINETTI (parking, capacité 1200)" in r["resume"] and "En ce moment" not in r["resume"]
    r = lieux(type="parking", jour="2026-10-15")
    assert "AUCUN lieu ouvert ce jour-là" in r["resume"] and "Horaires renseignés du samedi 26 septembre" in r["resume"]


def test_jour_en_jj_mm_ou_en_toutes_lettres():
    for j in ("26/09", "26 septembre", "le samedi 26 septembre"):
        r = lieux(nom="tribune 13", jour=j)
        assert "le samedi 26 septembre 2026" in r["resume"], j


def test_alias_numero_avec_zero_et_bis():
    assert set(L._alias_numero("03 bis").split()) >= {"03", "3", "bis", "t03", "t3"}
    assert "t13" in L._alias_numero("13").split()


def test_lieu_inconnu_propose_les_lieux_du_meme_type():
    r = lieux(nom="porte du tertre")
    # Jamais rapprochee de PORTE EST par le seul mot "porte"
    assert r["trouve"] is False and "PORTE EST" not in str(r.get("lieux"))
    assert "PORTE NORD PIETONS" in r["lieux_du_meme_type"]


# --- Jour, maintenant, services --------------------------------------------

def test_jour_vendredi_donne_la_plage_continue_qui_le_couvre():
    r = lieux(nom="porte nord pietons", public="accrédités", jour="vendredi")
    assert "le vendredi 25 septembre 2026" in r["resume"]
    assert "de 06:00 à minuit (00:00)" in r["resume"]
    assert "au dimanche 27 septembre 2026 à 21:00" in r["resume"]


def test_maintenant():
    r = lieux(nom="porte nord pietons", maintenant=True)
    assert ("organisation (accrédités) : OUVERT jusqu'au dimanche 27 septembre 2026 à 21:00"
            in r["resume"])
    assert "public : FERMÉ, ouvre le samedi 26 septembre 2026 à 07:00" in r["resume"]


def test_sans_nom_etat_a_l_instant_pendant_l_evenement():
    r = lieux(type="porte")
    assert r["vue"] == "etat_maintenant"
    assert "PORTE NORD PIETONS (porte) : organisation (accrédités) jusqu'au dimanche" in r["resume"]
    assert "PORTE EST" not in r["resume"]  # fermee a 10:00 le 25 : pas listee comme ouverte


def test_prod_sans_nom_apres_l_evenement_rien_n_est_ouvert():
    # Constate le 07/10/2026 : la liste des lieux avait ete lue comme "ouverts".
    r = L.t_lieux(_db(), {}, CTX, now=datetime(2026, 10, 7, 20, 27))
    assert r["lieux_ouverts"] == 0
    assert "AUCUN lieu n'est ouvert : l'événement est terminé" in r["resume"]
    assert "dernière fermeture le dimanche 27 septembre 2026 à 21:00" in r["resume"]


def test_sans_nom_avant_l_evenement_prochaine_ouverture():
    r = L.t_lieux(_db(), {}, CTX, now=datetime(2026, 9, 1, 8, 0))
    assert "AUCUN lieu n'est ouvert. Prochaine ouverture : PORTE NORD PIETONS" in r["resume"]


# --- Controle d'acces ---------------------------------------------------------

def test_prod_tribune_controlee_lue_dans_daycontrol():
    # Constate le 07/10/2026 : "controlee en temps reel via Cockpit", invente.
    tri = dict(TRIBUNE, dates=[dict(e, dayControl="controle") for e in TRIBUNE["dates"]])
    texte, info = L.controle_item(tri)
    assert texte.startswith("contrôle d'accès : contrôlé le samedi 26 septembre 2026")
    assert "moyen de contrôle non précisé" in texte
    assert info["jours_controles"] == ["2026-09-26"]


def test_controle_libre_creneaux_et_moyen():
    item = {"controle": {"type": "PDA", "number": "3"}, "dates": [
        {"date": "2026-09-25", "dayControl": "libre"},
        {"date": "2026-09-26", "dayControl": "controle",
         "dayControlSlots": [{"start": "06:00", "end": "14:00", "type": "controle"}]}]}
    texte, _ = L.controle_item(item)
    assert "accès libre (sans contrôle) le vendredi 25 septembre 2026" in texte
    assert "le samedi 26 septembre 2026 : contrôlé de 06:00 à 14:00" in texte
    assert "moyen de contrôle : PDA x3" in texte


def test_controle_dans_le_resume_d_un_lieu_jours_consecutifs_groupes():
    r = lieux(nom="porte nord pietons")
    assert ("contrôle d'accès : contrôlé du lundi 21 septembre 2026 au dimanche 27 septembre 2026"
            in r["resume"])


def test_jours_groupes():
    d = lambda j: datetime(2026, 9, j)
    assert L.jours_groupes([d(21), d(22), d(23), d(26)]) == (
        "du lundi 21 septembre 2026 au mercredi 23 septembre 2026, le samedi 26 septembre 2026")


def test_controle_non_renseigne():
    texte, _ = L.controle_item({"dates": [{"date": "2026-09-26"}]})
    assert texte == "contrôle d'accès non renseigné dans le paramétrage"


def test_service_centre_medical():
    r = lieux(nom="centre médical")
    assert ("en continu du vendredi 25 septembre 2026 à 12:00 au dimanche 27 septembre 2026 "
            "à 19:30") in r["resume"]


def test_hospitalite_sans_horaires():
    r = lieux(nom="club des pilotes")
    assert "pas d'horaires" in r["resume"]


def test_evenement_sans_parametrage():
    r = L.t_lieux(_db(), {"nom": "porte nord", "evenement": "24H CAMIONS", "annee": "2031"},
                  CTX, now=NOW)
    assert r["disponible"] is False


# --- Heure (instant choisi) ----------------------------------------------------

def test_resoudre_heure():
    cas = {"6h": (6, 0), "06:00": (6, 0), "22h30": (22, 30), "22 h 30": (22, 30),
           "à 6 heures": (6, 0), "8h du soir": (20, 0), "midi": (12, 0), "minuit": (0, 0),
           "6": (6, 0), "25h": None, "tantôt": None}
    for s, attendu in cas.items():
        assert L.resoudre_heure(s) == attendu, s
    # Heure glissee dans le jour : "h" ou ":" exiges, jamais le 26 de 26/09
    assert L.resoudre_heure("samedi 6h", strict=True) == (6, 0)
    assert L.resoudre_heure("26/09 22:30", strict=True) == (22, 30)
    assert L.resoudre_heure("26/09", strict=True) is None
    assert L.resoudre_heure("2026-09-26", strict=True) is None


def test_quelles_portes_ouvertes_samedi_a_6h():
    r = lieux(type="porte", jour="samedi", heure="6h")
    assert r["vue"] == "etat_instant"
    res = r["resume"]
    assert res.startswith("Le samedi 26 septembre 2026 à 06:00, 24H CAMIONS 2026 :")
    assert "En ce moment" not in res
    assert "PORTE NORD PIETONS (porte) : organisation (accrédités) jusqu'au dimanche" in res
    # PORTE EST : public a 07:00, organisation fermee : pas ouverte a 06:00
    assert "PORTE EST" not in res
    assert r["donnees"]["instant"] == "2026-09-26T06:00"
    assert r["donnees"]["ouverts"] == ["PORTE NORD PIETONS"]
    # Meme reponse avec l'heure glissee dans le jour
    assert lieux(type="porte", jour="samedi 6h")["resume"] == res


def test_heure_sans_jour_aujourd_hui():
    r = lieux(type="porte", heure="23h")
    assert r["resume"].startswith("Le vendredi 25 septembre 2026 à 23:00")


def test_porte_ouverte_demain_a_22h30_avec_sa_plage():
    r = lieux(nom="porte nord pietons", jour="demain", heure="22h30")
    res = r["resume"]
    assert res.startswith("PORTE NORD PIETONS (porte, 24H CAMIONS 2026) — le samedi 26 septembre "
                          "2026 à 22:30 :")
    assert ("organisation (accrédités) : OUVERT (plage : en continu du vendredi 25 septembre 2026 "
            "à 06:00 au dimanche 27 septembre 2026 à 21:00)") in res
    assert "public : OUVERT (plage : en continu du samedi 26 septembre 2026 à 07:00" in res
    assert r["donnees"]["lieux"][0]["ouvert"] == {"organisation": True, "public": True, "vip": True}
    assert r["donnees"]["instant"] == "2026-09-26T22:30"


def test_porte_fermee_a_l_instant_dit_depuis_quand_et_la_suite():
    r = lieux(nom="porte est", jour="samedi", heure="21h")
    res = r["resume"]
    assert ("public : FERMÉ à cette heure (fermé depuis le samedi 26 septembre 2026 à 20:00), "
            "plus d'ouverture prévue ensuite") in res
    assert "fermé à l'organisation" in res
    assert r["donnees"]["lieux"][0]["ouvert"] == {"organisation": False, "public": False,
                                                  "vip": False}
    r = lieux(nom="porte est", jour="samedi", heure="5h")
    assert "FERMÉ à cette heure, ouvre le samedi 26 septembre 2026 à 07:00" in r["resume"]


def test_instant_apres_l_evenement():
    r = lieux(jour="2026-10-15", heure="10h")
    assert "AUCUN lieu n'est ouvert à cette heure-là : l'événement est terminé" in r["resume"]


def test_heure_incomprise_ou_jour_incompris():
    r = lieux(nom="porte nord pietons", heure="tantôt")
    assert "note_heure" in r and "— le " not in r["resume"]
    r = lieux(type="porte", jour="la saint glinglin", heure="6h")
    assert "Jour « la saint glinglin » non compris" in r["note_heure"]
    assert r["vue"] == "etat_maintenant"


# --- Capacites dans la vue d'ensemble --------------------------------------------

def test_capacites_dans_la_vue_d_un_type():
    r = lieux(type="parking", jour="26/09")
    assert "CHINETTI (parking, capacité 1200)" in r["resume"]
    assert "Capacité totale des 1 lieu(x) ouvert(s) : 1200." in r["resume"]
    assert r["donnees"]["capacite_totale_ouverts"] == 1200
    r = lieux(type="parking", jour="samedi", heure="12h")
    assert "CHINETTI (parking, capacité 1200) : " in r["resume"]
    # Pas pour les portes, ni sans type
    assert "capacité" not in lieux(type="porte")["resume"]
    assert "capacité" not in lieux(jour="26/09")["resume"]


def test_capacite_pratique_et_chaines():
    assert L.capacite_lieu({"capacite": None, "capacite_theorique": "1 200",
                            "capacite_pratique": "550"}) == (1200, 550)
    assert L.capacite_lieu({"capacite_theorique": "", "capacity": "185"}) == (185, None)
    assert L._txt_capacite({"capacite": 691, "capacite_pratique": "550"}) == "capacité 691, pratique 550"


def test_capacites_ne_font_pas_exploser_le_resume():
    pk = [dict(CHINETTI, id="p%d" % i, name="PARKING NUMERO %03d LONG NOM" % i, capacite=100 + i)
          for i in range(150)]
    data = {"parkingsHoraires": pk}
    db = FakeDb(parametrages=[{"event": "24H CAMIONS", "year": "2026", "data": data}])
    r = L.t_lieux(db, {"type": "parking", "jour": "26/09"}, CTX, now=NOW)
    assert len(r["resume"]) <= L.RESUME_MAX + 60
    assert "Capacité totale des 150 lieu(x) ouvert(s) : %d." % sum(100 + i for i in range(150)) in r["resume"]
    assert len(r["donnees"]["ouverts"]) == 40


# --- Remplissage en direct (calcul de l'ecran Terrains) ---------------------------

def _tk(*p):
    return [{"days": "all", "product": x} for x in p]


def _db_rempl(evenement="24H CAMIONS", actif=True, sans_compteur=False):
    data = {"portesHoraires": {"a3": EST},
            "parkingsHoraires": [
                dict(CHINETTI, ticketing=_tk("24C P Chinetti")),
                {"id": "pr1", "name": "PRAIRIE 1", "capacite": 600, "ticketing": _tk("24C P Prairie"),
                 "access": {"public": True}, "dates": CHINETTI["dates"]},
                {"id": "pr2", "name": "PRAIRIE 2", "capacite": 400, "ticketing": _tk("24C P Prairie"),
                 "access": {"public": True}, "dates": CHINETTI["dates"]},
                {"id": "ka", "name": "KARTING SUD", "capacite": 804, "access": {"public": True},
                 "dates": CHINETTI["dates"]}],
            "campingsHoraires": [{"id": "hx", "name": "HOUX", "capacite": 1523,
                                  "ticketing": _tk("24C AA Houx")}]}
    param = {"event": "24H CAMIONS", "year": "2026", "data": data,
             "tickets": {"lastUpdate": "x", "products": {"24C P Chinetti": {"ventes": 4321},
                                                         "24C P Prairie": {"ventes": 777}}}}
    glob = {"_id": "___GLOBAL___", "evenement": evenement, "live_controle_actif": actif,
            "activation_timestamp": datetime(2026, 9, 20, 6, 0),
            "locations_selectionnees": [{"id": 7, "type": "Area", "name": "Parking CHINETTI"},
                                        {"id": 8, "type": "Area", "name": "PRAIRIE"}],
            "corrections_compteurs": {"8": 10}}
    cpt = [] if sans_compteur else [
        # Heures UTC en base : 08:00 UTC = 10:00 a Paris
        {"requested_location_id": "7", "requested_location_type": "Area", "current": "300",
         "upper_limit": "N/A", "timestamp": datetime(2026, 9, 26, 8, 0)},
        {"requested_location_id": "8", "requested_location_type": "Area", "current": "760",
         "upper_limit": "N/A", "timestamp": datetime(2026, 9, 26, 7, 58)}]
    return FakeDb(parametrages=[param], data_access=[glob] + cpt)


NOW_LIVE = datetime(2026, 9, 26, 10, 10)


def test_parking_nomme_porte_son_remplissage_d_office():
    r = L.t_lieux(_db_rempl(), {"nom": "parking chinetti"}, CTX, now=NOW_LIVE)
    res = r["resume"]
    assert ("remplissage (en direct, relevé le samedi 26 septembre 2026 à 10:00) : CHINETTI : "
            "occupation 300 / capacité 1200 (25 %).") in res
    assert r["lieux"][0]["remplissage"] == {"nom": "Parking CHINETTI", "occupe": 300, "capacite": 1200,
                                            "taux": 25, "en_direct": True}
    assert r["donnees"]["lieux"][0]["remplissage"]["occupe"] == 300
    # Jamais de ventes ni de produits
    import json
    brut = json.dumps(r, ensure_ascii=False, default=str)
    assert "4321" not in brut and "ventes" not in brut and "24C P" not in brut


def test_parcelles_d_un_compteur_commun():
    r = L.t_lieux(_db_rempl(), {"nom": "prairie 2"}, CTX, now=NOW_LIVE)
    assert ("PRAIRIE (compteur commun à PRAIRIE 1, PRAIRIE 2) : occupation 750 / capacité 1000 (75 %)"
            in r["resume"])


def test_vue_remplissage_de_tous_les_terrains():
    r = L.t_lieux(_db_rempl(), {"remplissage": True}, CTX, now=NOW_LIVE)
    assert r["vue"] == "remplissage"
    res = r["resume"]
    assert res.startswith("Remplissage des parkings et campings, 24H CAMIONS 2026 (en direct, relevé "
                          "le samedi 26 septembre 2026 à 10:00) :")
    assert "Total des 2 terrain(s) avec compteur : occupation 1050 / capacité 2200 (48 %)." in res
    # Plus rempli d'abord
    assert res.index("PRAIRIE (compteur commun") < res.index("- CHINETTI : occupation 300")
    assert "Sans compteur associé : HOUX." in res
    assert "KARTING" not in res   # sans billetterie : hors ecran Terrains
    assert r["donnees"]["terrains"][0] == {"nom": "PRAIRIE", "occupe": 750, "capacite": 1000, "taux": 75}
    assert r["donnees"]["en_direct"] is True and r["donnees"]["occupe_total"] == 1050
    r = L.t_lieux(_db_rempl(), {"remplissage": "oui", "type": "camping"}, CTX, now=NOW_LIVE)
    assert r["resume"].startswith("Remplissage des campings") and "CHINETTI" not in r["resume"]


def test_remplissage_pas_en_direct_le_dit():
    r = L.t_lieux(_db_rempl(), {"remplissage": True}, CTX, now=datetime(2026, 9, 26, 12, 0))
    assert "PAS EN DIRECT : dernier relevé le samedi 26 septembre 2026 à 10:00" in r["resume"]
    r = L.t_lieux(_db_rempl(actif=False), {"remplissage": True}, CTX, now=NOW_LIVE)
    assert "PAS EN DIRECT" in r["resume"] and r["donnees"]["en_direct"] is False


def test_remplissage_d_un_autre_evenement_jamais_donne():
    db = _db_rempl(evenement="INTER ÉCURIES")
    r = L.t_lieux(db, {"nom": "parking chinetti"}, CTX, now=NOW_LIVE)
    assert "remplissage" not in r["resume"] and "300" not in r["resume"]
    r = L.t_lieux(db, {"nom": "parking chinetti", "remplissage": True}, CTX, now=NOW_LIVE)
    assert "réglés sur INTER ÉCURIES, pas sur 24H CAMIONS 2026 : non disponible" in r["resume"]
    r = L.t_lieux(db, {"remplissage": True}, CTX, now=NOW_LIVE)
    assert r["vue"] == "remplissage" and "non disponible" in r["resume"]
    assert r["donnees"] == {"statut": "autre_evenement"}


def test_remplissage_terrain_non_suivi_ou_porte():
    r = L.t_lieux(_db_rempl(), {"nom": "karting sud", "remplissage": True}, CTX, now=NOW_LIVE)
    assert "terrain non suivi (pas relié à la billetterie)" in r["resume"]
    r = L.t_lieux(_db_rempl(), {"nom": "porte est"}, CTX, now=NOW_LIVE)
    assert "remplissage" not in r["resume"]


# --- Taille ------------------------------------------------------------------

def test_resultat_borne_sans_casser_le_json():
    gros = {"disponible": True, "resume": "x" * 100, "lieux": [{"nom": "L%d" % i, "pad": "y" * 200}
                                                              for i in range(200)]}
    out = alfred_tools._borner(gros)
    import json
    assert len(json.dumps(out, ensure_ascii=False)) <= alfred_tools.RESULT_MAX_CHARS
    assert out["resume"] == "x" * 100 and out["tronque"] is True


def test_outil_present_au_manifeste():
    noms = {t["function"]["name"] for t in alfred_tools.manifest()}
    assert "cockpit_lieux" in noms
