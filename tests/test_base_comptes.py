"""Comptes du portail lus dans la base nommee par MONGO_DB_COMPTES (homev2, runbook 13)."""
import re
import sys
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[1]
if str(RACINE) not in sys.path:
    sys.path.insert(0, str(RACINE))

from base_comptes import base_comptes  # noqa: E402

ACCES_DIRECT = re.compile(
    r"""(?<!base_comptes\(db\))(?:\bdb|get_db\(\)|_db\(\)|base\(\)|\))"""
    r"""(?:\.(?:users|applications)\b(?!\()|\[(?:["'](?:users|applications|home_\w+)["']|C\.USERS|COLLECTION_COMPTES)\])""")
EXCLUS = {"tests", "scripts", "archives", "node_modules", ".venv", "venv"}


class Client(dict):
    def __missing__(self, nom):
        self[nom] = Base(nom, self)
        return self[nom]


class Base:
    def __init__(self, nom, client):
        self.name, self.client = nom, client


def _base(nom):
    return Client()[nom]


def test_sans_variable_la_base_commune(monkeypatch):
    monkeypatch.delenv("MONGO_DB_COMPTES", raising=False)
    db = _base("titan")
    assert base_comptes(db) is db


def test_la_base_nommee_en_production(monkeypatch):
    monkeypatch.setenv("MONGO_DB_COMPTES", " titan_portail ")
    assert base_comptes(_base("titan")).name == "titan_portail"


@pytest.mark.parametrize("commune", ["titan_dev", "titan_test", "titan_test_a"])
def test_les_comptes_de_production_ignores_ailleurs(monkeypatch, commune):
    monkeypatch.setenv("MONGO_DB_COMPTES", "titan_portail")
    db = _base(commune)
    assert base_comptes(db) is db


def test_la_production_ignore_une_base_de_test(monkeypatch):
    monkeypatch.setenv("MONGO_DB_COMPTES", "titan_test_portail")
    db = _base("titan")
    assert base_comptes(db) is db


def test_aucun_acces_direct_aux_comptes():
    """Tout acces passe par base_comptes() : un acces direct lirait une copie figee apres le deplacement."""
    fautes = []
    for f in RACINE.rglob("*.py"):
        rel = f.relative_to(RACINE)
        if EXCLUS & set(rel.parts[:-1]) or f.name.startswith("test_"):
            continue
        for n, ligne in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            nette = re.sub(r"base_comptes\((?:[^()]|\([^()]*\))*\)", "COMPTES", ligne)
            if ACCES_DIRECT.search(nette) and "update_one" not in nette:
                fautes.append(f"{rel}:{n} {ligne.strip()}")
    assert not fautes, "\n".join(fautes)
