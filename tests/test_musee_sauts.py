"""cumul_compteur : reculs, sauts et remises a zero, d'apres les cas releves en 2026."""
import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import musee

T0 = datetime(2026, 11, 19, 10, 0)


def cumul(*valeurs, pas=5):
    total, deltas, resets, sauts = musee.cumul_compteur(
        [(T0 + timedelta(minutes=pas * i), v) for i, v in enumerate(valeurs)])
    assert total == sum(d for _t, d in deltas)
    return total, resets, len(sauts)


@pytest.mark.parametrize("valeurs,attendu", [
    ((100, 103, 110), (10, 0, 0)),
    # 19/11 : recul d'une unite, puis reprise. Donnait 34 246.
    ((34243, 34242, 34245), (2, 0, 0)),
    ((34243, 34242), (0, 0, 0)),
    ((176, 175, 176, 180), (4, 0, 0)),          # 02/11, petit compteur
    # 22/10 : valeurs de deux compteurs echangees le temps d'un releve.
    ((28164, 113025, 28164, 28170), (6, 0, 0)),
    ((55943, 28164, 55944), (1, 0, 0)),
    ((0, 28917, 0, 2), (2, 0, 0)),
    # Le meme saut vu en direct, quand le releve suivant n'existe pas encore.
    ((28164, 113025), (0, 0, 1)),
    # Saut qui dure : on repart du nouveau niveau.
    ((500, 90500, 90502, 90505), (5, 0, 1)),
    # Vraie remise a zero, et affluence reelle maximale (63 en 5 min).
    ((5000, 4, 10), (10, 1, 0)),
    ((1000, 1063, 1126), (126, 0, 0)),
    ((), (0, 0, 0)),
])
def test_cumul(valeurs, attendu):
    assert cumul(*valeurs) == attendu


def test_panne_de_collecte_l_increment_suit_le_temps_ecoule():
    # Quatre heures sans releve : 2 000 entrees restent plausibles.
    assert cumul(1000, 3000, pas=240) == (2000, 0, 0)
