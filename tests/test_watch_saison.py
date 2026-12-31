"""Bloc SAISON de la montre : quand il s'affiche, et jamais de chiffre invente."""
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import watch_saison

NOW = datetime(2026, 12, 31, 14, 0, tzinfo=timezone.utc)


def etat(**k):
    base = {"configure": True, "enabled": True, "visiteurs": 997, "releve_perime": False,
            "partiel_depuis": None, "age_releve_s": 60,
            "site": {"visible": True, "presents": 120, "entrees": 312, "releve_perime": False,
                     "partiel_depuis": None, "age_releve_s": 240}}
    base.update(k)
    return base


@pytest.fixture
def monde(monkeypatch):
    m = {"courant": ("SAISON", 2026), "etat": etat()}
    monkeypatch.setattr(watch_saison.event_courant, "current_event", lambda db, now=None: m["courant"])
    monkeypatch.setattr(watch_saison.musee, "build_state", lambda db, now=None: m["etat"])
    return m


def test_les_deux_chiffres_du_bloc_musee(monde):
    b = watch_saison.bloc(None, False, "24H CAMIONS", NOW)
    assert (b["n"], b["v"], b["p"], b["e"], b["s"]) == ("SAISON 26", 997, 120, 312, 1)
    # Le releve le plus ancien des deux : c'est lui qui dit la fraicheur.
    assert b["t"] == int(NOW.timestamp()) - 240


def test_l_annee_suit_la_saison(monde):
    monde["courant"] = ("SAISON", 2027)
    assert watch_saison.bloc(None, False, None, NOW)["n"] == "SAISON 27"


def test_une_epreuve_garde_l_ecran(monde):
    assert watch_saison.bloc(None, True, "24H MOTOS", NOW) is None
    assert watch_saison.bloc(None, True, "SAISON", NOW) is not None
    monde["courant"] = ("24H MOTOS", 2027)
    assert watch_saison.bloc(None, False, None, NOW) is None


def test_sans_visite_libre_le_musee_seul(monde):
    monde["etat"] = etat(site={"visible": False, "releve_perime": True, "presents": 5})
    b = watch_saison.bloc(None, False, None, NOW)
    assert (b["s"], b["p"], b["e"], b["pp"], b["v"]) == (0, None, None, 0, 997)


def test_donnee_absente_ou_perimee_jamais_zero(monde):
    monde["etat"] = etat(visiteurs=None, releve_perime=True, age_releve_s=None,
                         site={"visible": True, "presents": None, "entrees": None,
                               "releve_perime": True, "age_releve_s": None})
    b = watch_saison.bloc(None, False, None, NOW)
    assert (b["v"], b["p"], b["e"], b["vp"], b["pp"], b["t"]) == (None, None, None, 1, 1, None)


@pytest.mark.parametrize("cle", ["configure", "enabled"])
def test_musee_non_configure_ou_coupe(monde, cle):
    monde["etat"] = etat(**{cle: False})
    assert watch_saison.bloc(None, False, None, NOW) is None
