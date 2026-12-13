"""scripts/verif_synchro_groundmaster.py : comparaison et filtre des epreuves passees."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))

import verif_synchro_groundmaster as V  # noqa: E402


def _v(vid, date, start="08:00", activity="Ouverture"):
    return {"_id": vid, "date": date, "start": start, "activity": activity, "place": "P",
            "origin": "parametrage"}


def test_comparer():
    gen = {"a": _v("a", "2027-01-01"), "b": _v("b", "2027-01-01"), "c": _v("c", "2027-01-02")}
    base = {"b": _v("b", "2027-01-01"), "c": _v("c", "2027-01-02", start="09:00"), "z": _v("z", "2027-01-03")}
    assert V.comparer(gen, base) == (["a"], ["z"], ["c"])


class _Cur(list):
    def sort(self, *a, **k):
        return self


class _Params:
    def __init__(self, docs):
        self.docs = docs

    def find(self, *a, **k):
        return _Cur(self.docs)


class _DB:
    def __init__(self, params):
        self.parametrages = _Params(params)


def test_epreuves_passees_ignorees_sauf_toutes(monkeypatch):
    params = [{"event": "PASSEE", "year": "2026", "data": {}},
              {"event": "A VENIR", "year": "2027", "data": {}}]
    gen = {"PASSEE": {"p": _v("p", "2026-06-01")}, "A VENIR": {"f": _v("f", "2027-06-01")}}
    monkeypatch.setattr(V, "vignettes_attendues", lambda db, ev, yr, data: gen[ev])
    monkeypatch.setattr(V, "vignettes_en_base", lambda db, ev, yr: {})
    lignes = []
    assert V.verifier(_DB(params), "2026-12-13", out=lignes.append) == (1, 1, 0)
    assert lignes[0].startswith("DECALE A VENIR 2027")
    assert V.verifier(_DB(params), "2026-12-13", toutes=True, out=lambda s: None) == (2, 2, 0)


def test_recalcul_impossible_compte_en_erreur(monkeypatch):
    def boom(*a):
        raise AttributeError("'list' object has no attribute 'strip'")
    monkeypatch.setattr(V, "vignettes_attendues", boom)
    lignes = []
    assert V.verifier(_DB([{"event": "X", "year": "2027", "data": {}}]), "2026-12-13",
                      out=lignes.append) == (0, 0, 1)
    assert lignes[0].startswith("ERREUR X 2027")
