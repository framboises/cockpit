"""Musee : horaires lus dans Groundmaster (groundmaster_musee_horaires), reglage
de Cockpit en secours, nuits et 24h/24."""

import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import alfred_lieux as L  # noqa: E402
import musee as M  # noqa: E402
from conftest import FakeDb  # noqa: E402
from test_musee_config import _cfg, _p, _releve  # noqa: E402

REGLAGE = {"_id": "musee", "schema": 2, "enabled": True, "area": {"id": "11", "nom": "MUSEE TEST"},
           "horaires": {"ouverture": "10:00", "fermeture": "19:00"},
           "checkpoints": [{"id": "21", "nom": "CP-A", "inclus": True}]}


def _j(o="10:00", c="19:00", source="habituel", **k):
    return {"ferme": False, "is24h": False, "open": o, "close": c, "source": source, "event": "", "libelle": "", **k}


PLEIN = _j(None, None, "jour", is24h=True, event="24H AUTOS")
CAL = {"2027-06-09": _j("09:00", "02:30", "jour", event="24H AUTOS"), "2027-06-10": _j(),
       "2027-06-11": _j("09:00", "00:00", "jour", event="24H AUTOS"), "2027-06-12": PLEIN,
       "2027-06-13": _j(None, None, "semaine", ferme=True), "2027-12-31": _j("10:00", "02:30", "jour")}


def _db(docs=None, **k):
    docs = [{"_id": "2027", "confirme": True, "calendrier": CAL}] if docs is None else docs
    cols = dict(cockpit_settings=[REGLAGE], groundmaster_musee_horaires=docs,
                musee_releves=[], musee_passages=[], musee_jours=[])
    return FakeDb(**{**cols, **k})


def _conf(docs=None, now=None):
    return M.avec_calendrier(_db(docs), M.normalize_config(REGLAGE), now or _p("2027-06-10", "12:00"))


def test_sans_groundmaster_rien_ne_change():
    for docs in ([], [{"_id": "2027"}], [{"_id": "2027", "calendrier": {"2027-06-10": "abime"}}]):
        assert M.horaires_du_jour(_conf(docs), "2027-06-10") == {
            "ferme": False, "ouverture": "10:00", "fermeture": "19:00", "source": "defaut", "libelle": ""}


def test_base_illisible_garde_le_secours():
    class Panne(FakeDb):
        def __getitem__(self, nom):
            if nom == "groundmaster_musee_horaires":
                raise RuntimeError("panne")
            return super().__getitem__(nom)
    cfg = M.get_config(Panne(cockpit_settings=[REGLAGE]))
    assert M.horaires_du_jour(cfg, "2027-06-10")["source"] == "defaut"


def test_lecture_du_calendrier():
    cfg = _conf()
    h = M.horaires_du_jour(cfg, "2027-06-09")
    assert (h["ouverture"], h["fermeture"], h["lendemain"], h["source"], h["libelle"], h["confirme"]) == \
        ("09:00", "02:30", True, "groundmaster", "24H AUTOS", True)
    h = M.horaires_du_jour(cfg, "2027-06-12")
    assert h["is24h"] and (h["ouverture"], h["fermeture"]) == ("00:00", "24:00")
    assert M.horaires_du_jour(cfg, "2027-06-13")["ferme"]
    # jour absent du calendrier : secours
    assert M.horaires_du_jour(cfg, "2027-07-01")["source"] == "defaut"


def test_annee_reprise_de_la_precedente():
    docs = [{"_id": "2026", "confirme": True, "calendrier": {}, "calendrier_suivant": {"2027-06-10": _j("09:30", "18:00")}}]
    h = M.horaires_du_jour(_conf(docs), "2027-06-10")
    assert h["ouverture"] == "09:30" and h["confirme"] is False
    # le document de l'annee, s'il existe, l'emporte
    docs.append({"_id": "2027", "confirme": True, "calendrier": {"2027-06-10": _j("08:00", "18:00")}})
    assert M.horaires_du_jour(_conf(docs), "2027-06-10")["ouverture"] == "08:00"


@pytest.mark.parametrize("jour,hm,code,texte", [
    ("2027-06-09", "08:30", "avant_ouverture", "Ouvre a 09h00"),
    ("2027-06-09", "23:50", "ouvert", "Ouvert jusqu'a 02h30"),
    ("2027-06-10", "01:00", "ouvert", "Ouvert jusqu'a 02h30"),       # la nuit de la veille
    ("2027-06-10", "02:30", "avant_ouverture", "Ouvre a 10h00"),
    ("2027-06-11", "23:59", "ouvert", "Ouvert jusqu'a 00h00"),
    ("2027-06-12", "04:00", "ouvert", "Ouvert 24h/24"),
    ("2027-06-13", "00:30", "ferme_jour", "Ferme aujourd'hui"),
    ("2027-06-10", "19:00", "ferme", "Ferme depuis 19h00"),
])
def test_statut(jour, hm, code, texte):
    assert M.statut_ouverture(_conf(), _p(jour, hm)) == (code, texte)


def test_nuit_du_31_decembre():
    now = _p("2028-01-01", "01:00")
    assert M.statut_ouverture(_conf(now=now), now)[0] == "ouvert"


# --- Comptage --------------------------------------------------------------

def _compte(jour, *releves):
    cfg = _conf()
    return M.compute_day(_db(musee_releves=[_releve(jour, h, n) for h, n in releves]), jour, cfg)


def test_24h_compte_des_minuit():
    d = _compte("2027-06-12", ("00:03", 1000), ("05:00", 1020), ("12:00", 1100))
    assert (d["visiteurs"], d["source"]) == (100, "compteur")


def test_lendemain_d_une_nuit_compte_des_minuit():
    d = _compte("2027-06-10", ("00:03", 1000), ("01:00", 1030), ("09:55", 1030), ("12:00", 1060))
    assert (d["visiteurs"], d["source"]) == (60, "compteur")


def test_24h_collecte_demarree_tard_reste_partielle():
    d = _compte("2027-06-12", ("09:00", 1000), ("12:00", 1100))
    assert (d["source"], d["partiel_depuis"]) == ("compteur_partiel", "09:00")


def test_fermeture_a_minuit_ne_change_pas_le_lendemain():
    cfg = _conf([{"_id": "2027", "confirme": True, "calendrier": {
        "2027-06-09": _j("10:00", "00:00"), "2027-06-10": _j()}}])
    assert M.heure_base(cfg, "2027-06-10") == "10:00"


def test_axe_des_heures():
    def heures(jour):
        st = M.build_state(_db(), now=_p(jour, "15:00"), cfg=_conf())
        return [r["heure"] for r in st["par_heure"]]
    assert len(heures("2027-06-12")) == 24
    assert heures("2027-06-09")[0] == "09" and heures("2027-06-09")[-1] == "23"
    assert heures("2027-06-11")[-1] == "23"
    assert heures("2027-06-13") == []


def test_comparaison_meme_heure_un_jour_de_nuit():
    db = _db(musee_jours=[{"_id": "2027-06-02", "visiteurs": 30, "source": "compteur"}],
             musee_releves=[_releve("2027-06-02", "09:50", 100), _releve("2027-06-02", "14:00", 130)])
    st = M.build_state(db, now=_p("2027-06-09", "15:00"), cfg=_conf())
    assert st["comparaisons"]["semaine_derniere"]["a_meme_heure"] == 30


# --- Onglet Musee et Alfred ------------------------------------------------

def test_onglet_et_accueil_donnent_le_meme_horaire(monkeypatch):
    from flask import Flask
    import musee_api as A
    db = _db()
    monkeypatch.setattr(A, "_db", lambda: db)
    monkeypatch.setattr(A, "_site_info", lambda *a: {})
    monkeypatch.setattr(M, "now_utc", lambda: _p("2027-06-09", "12:00").astimezone(M.UTC))
    with Flask(__name__).test_request_context("/api/musee/config"):
        d = A.api_get_config.__wrapped__().get_json()
    etat = M.build_state(db)
    assert d["aujourdhui"]["horaires"] == etat["horaires_jour"]
    assert d["aujourdhui"]["horaires"]["fermeture"] == "02:30"
    assert d["groundmaster"] == [{"annee": "2027", "confirme": True}]
    assert d["config"]["horaires"]["fermeture"] == "19:00"       # le secours reste celui du formulaire


def test_alfred():
    def dire(now, jour=None, docs=None):
        return L.horaires_musee(_db(docs), jour, now)[0]
    t = dire(datetime(2027, 6, 10, 1, 0))
    assert "En ce moment (01:00) : OUVERT jusqu'à 02:30" in t
    t = dire(datetime(2027, 6, 9, 12, 0))
    assert "ouvert de 09:00 à 02:30 le lendemain (24H AUTOS)" in t and "samedi 12/06 ouvert 24h/24 (24H AUTOS)" in t
    assert "non confirmé" in t                     # 14 et 15 juin : secours de Cockpit
    t = dire(datetime(2027, 6, 13, 0, 30))
    assert "fermé" in t and "En ce moment" not in t
    plein = [{"_id": "2027", "confirme": True, "calendrier": {"2027-06-%02d" % i: _j() for i in range(1, 30)}}]
    assert "non confirmé" not in dire(datetime(2027, 6, 9, 12, 0), docs=plein)


def test_alfred_jour_saisi_dans_une_annee_non_confirmee():
    jours = {"2027-06-%02d" % i: _j() for i in range(1, 30)}
    jours["2027-06-09"] = CAL["2027-06-09"]
    t = L.horaires_musee(_db([{"_id": "2027", "confirme": False, "calendrier": jours}]), None,
                         datetime(2027, 6, 9, 12, 0))[0]
    assert "non confirmé dans Groundmaster : 10/06, 11/06" in t and "toutes" not in t
