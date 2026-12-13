"""merge.update_timetable_document : deux vignettes du meme parametre, meme
activite, meme jour (deux fermetures d'une porte a 00:00 et 22:00) restent
deux vignettes. Le repli par (param_id, activity) ne reprend qu'une ANCIENNE
vignette, jamais une soeur de la meme generation."""
import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import merge  # noqa: E402
import timeline_tasks  # noqa: E402


class Col:
    def __init__(self, doc=None):
        self.doc = copy.deepcopy(doc)

    def find_one(self, q, proj=None):
        return copy.deepcopy(self.doc)

    def update_one(self, q, upd, upsert=False):
        new = copy.deepcopy(upd.get("$set") or {})
        new["version"] = (self.doc or {}).get("version", 0) + 1
        self.doc = new


class DB:
    def __init__(self, doc=None):
        self.timetable = Col(doc)


def _fermeture(vid, end):
    return {"_id": vid, "date": "2026-11-08", "start": "", "end": end,
            "activity": "Fermeture Porte PORTE SUD - Organisation", "place": "PORTE SUD",
            "category": "Porte", "type": "Fermeture", "origin": "parametrage",
            "param_id": "P1", "remark": "", "preparation_checked": "non"}


def _ids(db):
    return sorted(i["_id"] for items in db.timetable.doc["data"].values() for i in items)


def _run(db, vignettes, monkeypatch):
    monkeypatch.setattr(timeline_tasks, "ensure_migrated", lambda *a, **k: None)
    monkeypatch.setattr(timeline_tasks, "apply_merge", lambda *a, **k: None)
    merge.update_timetable_document("INTER ECURIES", "2026", copy.deepcopy(vignettes), db=db)


def test_deux_fermetures_le_meme_jour_creees(monkeypatch):
    db = DB()
    _run(db, [_fermeture("A", "00:00"), _fermeture("B", "22:00")], monkeypatch)
    assert _ids(db) == ["A", "B"]


def test_soeur_manquante_recreee_sans_ecraser_l_existante(monkeypatch):
    # Etat laisse par l'ancien merge : seule B existe en base
    db = DB({"event": "INTER ECURIES", "year": "2026", "version": 3,
             "data": {"2026-11-08": [_fermeture("B", "22:00")]}})
    _run(db, [_fermeture("A", "00:00"), _fermeture("B", "22:00")], monkeypatch)
    items = {i["_id"]: i for i in db.timetable.doc["data"]["2026-11-08"]}
    assert sorted(items) == ["A", "B"]
    assert items["A"]["end"] == "00:00" and items["B"]["end"] == "22:00"


def test_todo_ancien_format_liste_ne_fait_plus_echouer_le_merge(monkeypatch):
    # GP EXPLORER 2025 : todo en liste de chaines (ancien format) en base
    ancien = _fermeture("B", "22:00")
    ancien["todo"] = ["Vérifier présence PDA", "Fermer la porte"]
    db = DB({"event": "INTER ECURIES", "year": "2026", "version": 1,
             "data": {"2026-11-08": [ancien]}})
    neuf = _fermeture("B", "22:00")
    neuf["todo"] = "- [ ] Fermer la porte"
    _run(db, [neuf], monkeypatch)
    todo = db.timetable.doc["data"]["2026-11-08"][0]["todo"]
    assert todo.split("\n") == ["- [ ] Fermer la porte", "- [ ] Vérifier présence PDA"]
