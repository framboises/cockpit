"""Caracterisation de /api/pcorg/live (fiches ouvertes), avant et apres
l'extraction de son filtre pour les ecrans personnalises."""
from datetime import datetime, timedelta, timezone

import app as A
from test_afficheur_tv import _jeton, env  # noqa: F401  (fixture)


def _fiche(db, ident, event, year, age_j=1, status=0, category="PCO.Secours"):
    ts = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=age_j)
    db["pcorg"].insert_one({"_id": ident, "event": event, "year": year, "ts": ts,
                            "close_ts": ts if status == 10 else None, "status_code": status,
                            "category": category, "text": ident})


def _live(db, event, year, extra=""):
    client = A.app.test_client()
    client.set_cookie("access_token", _jeton(db, borne=False))
    rep = client.get("/api/pcorg/live?event=%s&year=%d%s" % (event, year, extra))
    assert rep.status_code == 200
    d = rep.get_json()
    ids = lambda cle: [f["id"] for f in d.pop(cle)]
    return ids("open"), ids("closed"), d


def test_saison(env):
    annee = datetime.now().year
    _fiche(env, "recente", "SAISON", annee)
    _fiche(env, "pcs", "SAISON", annee, age_j=2, category="PCS.Surete")
    _fiche(env, "veille", "SAISON", annee - 1, age_j=3)
    _fiche(env, "vieille", "SAISON", annee, age_j=45)
    _fiche(env, "close", "SAISON", annee, status=10)
    ouvertes, closes, reste = _live(env, "SAISON", annee)
    assert ouvertes == ["recente", "pcs", "veille"] and closes == ["close"]
    assert reste == {"counts": {"open": 3, "closed": 1, "closed_total": 1},
                     "closed_page_size": 100, "older_open": 1, "all_open": False,
                     "open_window_days": 30}
    assert _live(env, "SAISON", annee, "&all_open=1")[0] == ["recente", "pcs", "veille", "vieille"]


def test_epreuve(env):
    _fiche(env, "recente", "24H AUTOS", 2026)
    _fiche(env, "vieille", "24H AUTOS", 2026, age_j=45)
    _fiche(env, "pcs", "24H AUTOS", 2026, category="PCS.Surete")
    _fiche(env, "autre_annee", "24H AUTOS", 2025)
    _fiche(env, "close", "24H AUTOS", 2026, status=10)
    ouvertes, closes, reste = _live(env, "24H AUTOS", 2026)
    assert ouvertes == ["recente", "vieille"] and closes == ["close"]
    assert reste == {"counts": {"open": 2, "closed": 1, "closed_total": 1},
                     "closed_page_size": 100, "older_open": 0, "all_open": False,
                     "open_window_days": None}
