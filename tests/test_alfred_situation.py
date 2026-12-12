"""cockpit_situation : point de situation redige par Cockpit, vues alertes et
evenement (remplacent cockpit_alertes et cockpit_evenement), LAPI jamais."""
from datetime import datetime, timedelta, timezone

import pytest

import alfred_situation as S
import alfred_tools as AT
import event_courant
from conftest import FakeDb


@pytest.fixture
def sources(monkeypatch):
    monkeypatch.setattr(AT, "t_trafic", lambda *a: {
        "disponible": True, "verdict": "CHARGE", "accidents_en_zone": 1,
        "axes": [{"axe": "D338", "sens": "entrant", "etat": "dense", "retard": "+6 min"},
                 {"axe": "D139", "sens": None, "etat": "fluide", "retard": "+0 s"}]})
    monkeypatch.setattr(AT, "t_meteo", lambda *a: {
        "disponible": True, "actuel": {"temperature_c": 16.2, "vent_moyen_kmh": 19.4, "rafale_kmh": 32.8},
        "pluie": {"attendue": True, "dans_min": 5, "pic_mmh": 5.28}, "consignes": [],
        "contraintes": [{"libelle": "Vent", "niveau": "vigilance", "pic": 43, "unite": "km/h",
                         "pic_heure": "20:00", "consigne": "Surveiller bâches"}]})
    monkeypatch.setattr(AT, "t_presents", lambda *a: {"disponible": True, "presents": 12345})
    monkeypatch.setattr(AT, "t_main_courante", lambda *a: {
        "disponible": True,
        "compteurs": {"en_cours": 3, "par_categorie": {"Secours": 2, "Sûreté": 1}, "par_urgence": {"UA": 1},
                      "ouvertes_aujourdhui": 5, "closes_aujourdhui": 2},
        "fiches": [{"numero": 101, "ouverte": "16:02", "categorie": "Secours", "urgence": "urgence absolue",
                    "texte": "Malaise tribune 13"}]})
    monkeypatch.setattr(AT, "t_agenda", lambda *a: {"disponible": True, "vignettes": [
        {"debut": "18:00", "fin": "19:00", "activity": "Ouverture porte Nord", "place": "Porte Nord"},
        {"journee": True, "activity": "Séminaire"}]})
    monkeypatch.setattr(event_courant, "payload", lambda db, now=None: {
        "current": {"event": "24H AUTOS", "year": 2026, "phase": "public", "kind": "epreuve"},
        "active": [{"event": "24H AUTOS", "year": 2026, "phase": "public", "kind": "epreuve"},
                   {"event": "SAISON", "year": 2026, "phase": None, "kind": "saison"}],
        "conflict": False})
    monkeypatch.setattr(event_courant, "windows", lambda db: [{
        "event": "24H AUTOS", "year": 2026, "start": "2026-06-07 22:00:00+00:00",
        "end": "2026-06-14 22:00:00+00:00", "public_days": {"2026-06-11", "2026-06-13"}, "race": None}])
    import alfred_evenements
    monkeypatch.setattr(alfred_evenements, "contexte", lambda db, ev, yr: (
        {"evenement": ev, "description": "Course d'endurance automobile."} if ev == "24H AUTOS" else None))


def _alerte(slug, titre, msg, minutes=10):
    now = datetime.now(timezone.utc)
    return {"definition_slug": slug, "title": titre, "message": msg,
            "triggeredAt": now - timedelta(minutes=minutes), "expiresAt": now + timedelta(minutes=30)}


def test_point_de_situation_redige_par_cockpit(sources):
    db = FakeDb(cockpit_active_alerts=[_alerte("meteo-vent", "Vent fort", "Rafales 60 km/h")])
    r = S.t_situation(db, {}, {})
    l = r["resume"].split("\n")
    assert l[0].startswith("Point de situation, ") and "24H AUTOS 2026 (épreuve, phase ouverte au public, " \
                                                      "du 08/06 au 14/06/2026, public du 11/06 au 13/06)" in l[0]
    assert l[1] == "Présents sur site : 12 345."
    assert l[2] == "Trafic : charge, 1 accident. Axes chargés : D338 entrant dense (+6 min)."
    assert l[3].startswith("Météo : 16 °C, vent 19 km/h (rafales 33). Pluie attendue dans 5 min (jusqu'à 5,3 mm/h).")
    assert "Vent (vigilance, 43 km/h vers 20:00) : Surveiller bâches" in l[3]
    assert l[4] == "Alertes : 1 active : Vent fort."
    assert l[5] == "Main courante : 3 fiches en cours (Secours 2, Sûreté 1), dont UA 1 ; aujourd'hui 5 ouvertes, 2 closes."
    assert l[6] == "En tête de liste : n°101 16:02, Secours, urgence absolue « Malaise tribune 13 »."
    assert l[7] == "À venir (6 h) : 18:00-19:00 Ouverture porte Nord, Porte Nord."   # journee entiere a part


def test_whatsapp_sans_main_courante(sources):
    r = S.t_situation(FakeDb(), {}, {"sans_main_courante": True})
    assert "Main courante : non consultable sur ce canal." in r["resume"]
    assert "Malaise" not in r["resume"]


def test_alertes_jamais_lapi_et_plaques_masquees(sources):
    db = FakeDb(cockpit_active_alerts=[
        _alerte("anpr-watchlist", "Plaque surveillée AB-123-CD", "Vu porte Nord"),
        _alerte("traffic-cluster", "Bouchon D338", "Véhicule AB-123-CD arrêté", minutes=5)])
    r = S.t_situation(db, {"sujet": "alertes"}, {})
    assert r["vue"] == "alertes" and r["nombre"] == 1
    assert "AB-123-CD" not in r["resume"] and "surveillée" not in r["resume"]
    assert r["resume"].startswith("Alertes actives de la centrale (") and "Bouchon D338" in r["resume"]
    # L'ancien outil (masque) applique la meme regle
    assert AT.t_alertes(db, {}, {})["nombre"] == 1
    r = S.t_situation(FakeDb(), {"sujet": "alertes"}, {})
    assert r["resume"].startswith("Aucune alerte active")


def test_vue_evenement(sources):
    r = S.t_situation(FakeDb(), {"sujet": "evenement"}, {})
    assert r["resume"].split("\n") == [
        "Événement en cours : 24H AUTOS 2026 (épreuve, phase ouverte au public, du 08/06 au 14/06/2026, "
        "public du 11/06 au 13/06).",
        "Aussi actif : SAISON 2026 (main courante permanente du site, hors épreuve).",
        "24H AUTOS : Course d'endurance automobile."]


def test_sujet_en_mots_d_operateur():
    assert S.sujet_demande("les alertes") == "alertes"
    assert S.sujet_demande("centrale d'alerte") == "alertes"
    assert S.sujet_demande("événement") == "evenement"
    assert S.sujet_demande("") is None and S.sujet_demande("météo") is None


def test_manifeste_neuf_outils():
    noms = [t["function"]["name"] for t in AT.manifest()]
    assert "cockpit_alertes" not in noms and "cockpit_evenement" not in noms
    assert "cockpit_alertes" in AT.TOOLS and "cockpit_evenement" in AT.TOOLS     # encore executables
    # 10 depuis cockpit_frequentation_analyse (11/12/2026, valide avec le wrapper),
    # 11 avec cockpit_annuaire (12/12/2026), absent de la vue sans jeton
    assert len(noms) == 11
    assert "cockpit_annuaire" not in [t["function"]["name"] for t in AT.manifest(sans_main_courante=True)]
    sit = next(t for t in AT.manifest() if t["function"]["name"] == "cockpit_situation")
    enum = sit["function"]["parameters"]["properties"]["sujet"]["enum"]
    assert enum[:2] == ["alertes", "evenement"] and set(enum) <= set(S.SUJETS)


# ---------------------------------------------------------------------------
# A venir
# ---------------------------------------------------------------------------

def test_sujets_nouveaux_en_mots_d_operateur():
    assert S.sujet_demande("a_venir") == "a_venir" and S.sujet_demande("à venir") == "a_venir"
    assert S.sujet_demande("qu'est-ce qui est prévu") == "a_venir"
    assert S.sujet_demande("moyens") == "moyens" and S.sujet_demande("les patrouilles") == "moyens"
    assert S.sujet_demande("tablettes disponibles") == "moyens"


def test_horizon_borne():
    assert S.horizon(None) == 6 and S.horizon("") == 6 and S.horizon("abc") == 6
    assert S.horizon(12) == 12 and S.horizon("3") == 3 and S.horizon(0) == 1 and S.horizon(99) == 48


def test_a_venir_reprend_l_agenda(monkeypatch):
    vu = []

    def agenda(db, args, ctx):
        vu.append((args, ctx))
        return {"disponible": True, "resolu": {"fenetre": "prochaines 12 heures", "perimetre": "SAISON 2026"},
                "vignettes": [{"date": "2026-12-11", "debut": "18:00", "fin": "19:00", "journee": False,
                               "en_cours": False, "activity": "Ouverture porte Nord", "place": "Porte Nord",
                               "famille": "ouvertures"}],
                "resume": "Agenda SAISON 2026, prochaines 12 heures : 1 vignette(s).\n- 18:00-19:00 Ouverture"}
    monkeypatch.setattr(AT, "t_agenda", agenda)
    ctx = {"sans_main_courante": True}
    r = S.t_situation(FakeDb(), {"sujet": "a_venir", "horizon_h": 12}, ctx)
    assert vu == [({"quand": "prochaines 12 heures"}, ctx)]      # contexte transmis (Momentus masque)
    assert r["vue"] == "a_venir" and r["resume"].startswith("Agenda SAISON 2026, prochaines 12 heures")
    assert r["donnees"]["horizon_h"] == 12 and r["donnees"]["nombre"] == 1
    assert r["donnees"]["vignettes"][0]["activity"] == "Ouverture porte Nord"
    assert "famille" not in r["donnees"]["vignettes"][0]
    # Sans horizon : 6 h
    S.t_situation(FakeDb(), {"sujet": "a_venir"}, {})
    assert vu[-1][0] == {"quand": "prochaines 6 heures"}
    # Agenda en panne : indisponible, pas d'exception
    monkeypatch.setattr(AT, "t_agenda", lambda *a: 1 / 0)
    r = S.t_situation(FakeDb(), {"sujet": "a_venir"}, {})
    assert r["disponible"] is False


def test_a_venir_fenetre_reelle_de_l_agenda():
    """Le libelle passe a t_agenda est bien compris par alfred_agenda.fenetre."""
    import alfred_agenda
    now = datetime(2026, 12, 11, 14, 0, tzinfo=timezone.utc)
    for h in (1, 6, 24, 48):
        d, f, lib = alfred_agenda.fenetre("prochaines %d heures" % h, now)
        assert f - d == timedelta(hours=h)


def test_point_general_horizon(sources, monkeypatch):
    vu = []
    monkeypatch.setattr(AT, "t_agenda", lambda db, args, ctx: vu.append(args) or {"disponible": True, "vignettes": [
        {"debut": "18:00", "fin": "19:00", "activity": "Ouverture porte Nord", "place": "Porte Nord"}]})
    r = S.t_situation(FakeDb(), {"horizon_h": 3}, {})
    assert vu == [{"quand": "prochaines 3 heures"}]
    assert r["resume"].split("\n")[-1] == "À venir (3 h) : 18:00-19:00 Ouverture porte Nord, Porte Nord."
    assert r["donnees"]["horizon_h"] == 3 and r["donnees"]["fiches_en_cours"] == 3


# ---------------------------------------------------------------------------
# Moyens
# ---------------------------------------------------------------------------

import alfred_moyens as MO


def _moyens_db():
    now = datetime.now(timezone.utc)
    vu = lambda s: (now - timedelta(seconds=s)).replace(tzinfo=None)      # naif UTC, comme pymongo
    return FakeDb(
        field_devices=[
            {"_id": "aaaa0001", "name": "PS NORD", "event": "SAISON", "year": "2026", "status": "intervention",
             "status_since": vu(25 * 60), "active_fiche_id": "f1", "last_seen": vu(10),
             "categories": ["PCO.Securite"], "beacon_group_id": "grp-a"},
            {"_id": "aaaa0002", "name": "cap 1", "event": "SAISON", "year": "2026", "status": None,
             "last_seen": vu(30), "category": "PCO.Flux", "categories": [], "active_patrol_run": "r1",
             "beacon_group_id": "grp-a"},
            {"_id": "aaaa0003", "name": "Julien Martin", "event": "SAISON", "year": "2026", "status": "pause",
             "status_since": vu(3 * 3600), "last_seen": vu(3600), "categories": ["*"], "beacon_group_id": "grp-a"},
            {"_id": "aaaa0004", "name": "REVOQUEE", "event": "SAISON", "year": "2026", "revoked": True,
             "last_seen": vu(5), "categories": ["*"]},
            {"_id": "aaaa0005", "name": "DECLARANT 1", "event": "SAISON", "year": "2026", "last_seen": vu(5),
             "categories": ["*"], "beacon_group_id": "grp-decl"},
            {"_id": "aaaa0006", "name": "AUTOS 1", "event": "24H AUTOS", "year": "2025", "last_seen": vu(5),
             "categories": ["*"]},
        ],
        anoloc_config=[{"_id": "global", "beacon_groups": [{"id": "grp-a"}, {"id": "grp-decl", "declarant": True}]}],
        parametrages=[{"event": "24H AUTOS", "year": "2025",
                       "data": {"globalHoraires": {"demontage": {"end": "2025-06-20"}}}}],
        pcorg=[{"_id": "f1", "sql_id": 4321, "category": "PCO.Securite"}],
        patrol_runs=[{"_id": "r1", "state": "running", "scenario": {"name": "Ronde sûreté 45 min"},
                      "steps": [{"state": "done"}, {"state": "done"}, {"state": "pending"}]}])


def test_moyens_resume_et_donnees():
    r = S.t_situation(_moyens_db(), {"sujet": "moyens"}, {})
    l = r["resume"].split("\n")
    assert r["vue"] == "moyens"
    assert l[0].startswith("Moyens Field (") and l[0].endswith(
        ") : 3 tablettes d'équipe, 2 en ligne (en intervention 1, disponibles 1), 1 hors ligne.")
    assert l[1] == "En intervention : 1 : PS NORD (Sécurité, depuis 25 min, fiche n°4321)."
    assert l[2].startswith("Disponibles : 1 : cap 1 (Flux, ") and \
        "patrouille « Ronde sûreté 45 min » en cours, 2/3 points" in l[2]
    assert l[3].startswith("Hors ligne (plus de 2 min sans contact) : 1 : tablette #0003 (vue à ")
    assert l[3].endswith(", dernier statut en pause).")
    # Jamais un prenom, ni revoquee, ni declarante, ni epreuve terminee
    for absent in ("Julien", "Martin", "REVOQUEE", "DECLARANT", "AUTOS"):
        assert absent not in r["resume"] and absent not in str(r["donnees"])
    d = r["donnees"]
    assert (d["total"], d["en_ligne"], d["hors_ligne"]) == (3, 2, 1)
    assert d["par_statut"] == {"intervention": 1, "disponible": 1}
    ps = next(m for m in d["moyens"] if m["id"] == "PS NORD")
    assert ps["fiche"] == 4321 and ps["depuis_min"] == 25 and ps["en_ligne"] is True


def test_moyens_whatsapp_sans_numero_de_fiche():
    r = S.t_situation(_moyens_db(), {"sujet": "moyens"}, {"sans_main_courante": True})
    assert "4321" not in r["resume"] and "fiche" not in str(r["donnees"]["moyens"])
    assert "En intervention : 1 : PS NORD (Sécurité, depuis 25 min)." in r["resume"]
    assert r["resume"].endswith("Fiches liées : non consultables sur ce canal.")


def test_moyens_perimetre_operateur():
    r = S.t_situation(_moyens_db(), {"sujet": "moyens"}, {"cat_query": {"$in": ["PCO.Flux"]}})
    ids = [m["id"] for m in r["donnees"]["moyens"]]
    assert ids == ["cap 1", "tablette #0003"]                   # Flux + << toutes categories >>
    assert "PS NORD" not in r["resume"]
    # Fiche hors perimetre : pas de numero meme si la tablette est visible
    db = _moyens_db()
    db["field_devices"].docs[1]["active_fiche_id"] = "f1"
    r = S.t_situation(db, {"sujet": "moyens"}, {"cat_query": {"$in": ["PCO.Flux"]}})
    assert "4321" not in r["resume"]
    # Admin : tout
    r = S.t_situation(_moyens_db(), {"sujet": "moyens"},
                      {"cat_query": {"$regex": "^PC[OS]\\."}, "mc_tout": True})
    assert r["donnees"]["total"] == 3


def test_moyens_aucune_tablette():
    r = S.t_situation(FakeDb(), {"sujet": "moyens"}, {})
    assert r["resume"].startswith("Moyens Field (") and "aucune tablette" in r["resume"]
    assert r["donnees"]["total"] == 0


def test_identifiant_sans_nom_de_personne():
    for nom in ("PS NORD", "cap 1", "TEST ANDROID", "Porte Nord", "VL 3", "PCO Sécurité"):
        assert MO.identifiant({"_id": "x1234", "name": nom}) == nom
    for nom in ("Julien", "Julien Martin", "julien 2", "Équipe de Julien", "", None, "06 12 34 56 78"):
        assert MO.identifiant({"_id": "x1234", "name": nom}) == "tablette #1234"


def test_duree():
    assert MO.duree(0) == "moins d'1 min" and MO.duree(12) == "12 min"
    assert MO.duree(60) == "1 h" and MO.duree(130) == "2 h 10" and MO.duree(3000) == "2 j"
