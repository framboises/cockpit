"""Alfred : effectif Momentus dans cockpit_agenda, << vendredi 13 >>, et vue
occupation de cockpit_lieux (base factice, aucune lecture Mongo)."""
from datetime import datetime, timezone

import alfred_agenda as A
import alfred_occupation as O
import alfred_tools as AT
import momentus_timeline as MT

NOW = datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc)   # vendredi 11/12, 10:00 a Paris


# --- base factice ---------------------------------------------------------

def _match(d, q):
    for k, v in q.items():
        cur = d
        for part in k.split("."):
            cur = cur.get(part) if isinstance(cur, dict) else None
        if isinstance(v, dict):
            for op, x in v.items():
                if op == "$in" and cur not in x:
                    return False
                if op == "$ne" and cur == x:
                    return False
                if op == "$lte" and not (cur is not None and cur <= x):
                    return False
                if op == "$gte" and not (cur is not None and cur >= x):
                    return False
                if op == "$elemMatch":
                    if not any(_match(e, x) for e in (cur or [])):
                        return False
        elif cur != v:
            return False
    return True


class Cur(list):
    def sort(self, *a, **k):
        return self


class Col:
    def __init__(self, docs=()):
        self.docs = list(docs)

    def find(self, q=None, proj=None):
        return Cur(d for d in self.docs if _match(d, q or {}))

    def find_one(self, q=None, proj=None):
        r = self.find(q)
        return r[0] if r else None


class Db(dict):
    def __missing__(self, k):
        self[k] = Col()
        return self[k]


def _room(rid, name, venue="CIRCUIT RECEPTIFS", conflits=()):
    return {"_id": rid, "name": name, "venueName": venue, "isActive": True,
            "conflictingRoomIds": list(conflits)}


def _ev(eid, name, spaces, type_="Séminaire", **kw):
    d = {"_id": eid, "name": name, "accountName": "CLIENT " + name, "eventTypeName": type_,
         "isDefinite": True, "bookedSpaces": spaces, "contactRoles": [{"email": "x@y.fr"}]}
    d.update(kw)
    return d


def _bs(rid, rname, a, b, usage="moveIn", s=None, e=None):
    return {"roomId": rid, "roomName": rname, "startDate": a, "endDate": b, "usageType": usage,
            "isAllDay": s is None, "startTime": s, "endTime": e}


def _db():
    db = Db()
    db["momentus_rooms"] = Col([
        _room("g1", "Garden 1"), _room("g2", "Garden 2"), _room("g3", "Garden 3"),
        _room("t3", "Terrace 3", conflits=["tt"]), _room("tt", "Totalité des Terraces", conflits=["t3"]),
        _room("i1", "Indianapolis", venue="PEC"), _room("i2", "Indianapolis", venue="CIRCUIT ZONING"),
        dict(_room("old", "Garden 9"), isActive=False),
    ])
    db["momentus_events"] = Col([
        _ev("e1", "FRANCE ARMOR", [_bs("g2", "Garden 2", "2026-12-11", "2026-12-11", s="08:30", e="17:00")],
            estimatedTotalAttendance=80),
        _ev("e2", "OPTION CLIENT", [_bs("g3", "Garden 3", "2026-12-11", "2026-12-12")],
            isDefinite=False, isTentative=True),
        _ev("e3", "PROSPECT", [_bs("g1", "Garden 1", "2026-12-11", "2026-12-11")],
            isDefinite=False, isProspect=True),
        _ev("e4", "GRAND DINER", [_bs("tt", "Totalité des Terraces", "2026-12-13", "2026-12-13", usage="event")]),
        _ev("e5", "ANNULE", [_bs("g1", "Garden 1", "2026-12-11", "2026-12-11")], isCanceled=True),
    ])
    db["momentus_functions"] = Col([
        {"_id": "f1", "eventId": "e1", "roomId": "g2", "roomName": "Garden 2", "startDate": "2026-12-11",
         "endDate": "2026-12-11", "startTime": "09:00", "endTime": "12:00", "name": "Plénière",
         "expectedAttendance": 120},
        {"_id": "f2", "eventId": "e1", "roomId": "g2", "roomName": "Garden 2", "startDate": "2026-12-11",
         "endDate": "2026-12-11", "startTime": "14:00", "endTime": "17:30", "name": "Ateliers",
         "expectedAttendance": 60},
    ])
    db["momentus_sync_state"] = Col([{"_id": "state", "last_success_at": datetime(2026, 12, 11, 8, 5)}])
    return db


def _occ(args, ctx=None):
    return O.t_occupation(_db(), args, {} if ctx is None else ctx, now=NOW)


# --- << vendredi 13 >> ----------------------------------------------------

def test_jour_et_numero():
    d, f, lib = A.fenetre("vendredi 18", NOW)
    assert d.strftime("%d/%m") == "18/12" and "attention" not in lib
    d, f, lib = A.fenetre("vendredi 13", NOW)
    assert d.strftime("%d/%m") == "13/12"
    assert "le 13/12 est un dimanche, pas un vendredi" in lib
    # Numero passe : le mois suivant
    d, f, lib = A.fenetre("jeudi 10", NOW)
    assert d.strftime("%d/%m/%Y") == "10/01/2027"
    # Une heure n'est pas un numero de jour
    d, f, lib = A.fenetre("samedi 6 h", NOW)
    assert d.strftime("%d/%m") == "12/12"
    # Sans numero : inchange
    d, f, lib = A.fenetre("samedi", NOW)
    assert d.strftime("%d/%m") == "12/12" and "attention" not in lib


# --- b) effectif dans l'agenda -------------------------------------------

def test_personnes_timeline():
    assert MT._personnes(120) == 120 and MT._personnes("80.0") == 80
    assert MT._personnes(0) is None and MT._personnes(None) is None and MT._personnes("x") is None


def test_personnes_agenda(monkeypatch):
    import event_courant
    monkeypatch.setattr(event_courant, "active_pairs", lambda db, **k: [("SAISON", 2026)])

    def it(act, s, e, place, pers=None, **kw):
        d = {"date": "2026-12-11", "activity": act, "start": s, "end": e, "place": place,
             "origin": "momentus", "department": "Séminaire"}
        if pers is not None:
            d["momentus_personnes"] = pers
        d.update(kw)
        return d
    db = Db()
    db["timetable"] = Col([{"event": "SAISON", "year": "2026", "data": {"2026-12-11": [
        it("FRANCE ARMOR", "09:00", "12:00", "Garden 2", 120),
        it("FRANCE ARMOR", "14:00", "17:30", "Garden 1", 60),
        it("SANS EFFECTIF", "10:00", "11:00", "PEC", momentus_status="option"),
        {"date": "2026-12-11", "activity": "Ouverture", "start": "08:00", "end": "", "place": "P1",
         "origin": "parametrage", "department": "SAFE", "momentus_personnes": 999},
    ]}}])
    r = A.t_agenda(db, {"quand": "aujourd'hui"}, {}, now=NOW)
    res = r["resume"]
    # Maximum des creneaux regroupes, jamais la somme (180)
    assert "Réservation séminaire, Garden 2, Garden 1, 120 pers." in res and "180" not in res
    assert "Réservation séminaire, PEC, 1" not in res
    assert "pers. [option" not in res.split("PEC")[1].split("\n")[0]
    assert "999" not in res
    v = {x["place"]: x for x in r["vignettes"]}
    assert v["Garden 2, Garden 1"]["personnes"] == 120 and v["PEC"]["personnes"] is None


# --- agenda : filtres dedies (statut, type, lieu, du / au) ---------------

def _agenda(monkeypatch, args, ctx=None):
    import event_courant
    monkeypatch.setattr(event_courant, "active_pairs", lambda db, **k: [("SAISON", 2026)])

    def it(date, act, s, place, dep, **kw):
        d = {"date": date, "activity": act, "start": s, "end": "", "place": place,
             "origin": "momentus", "department": dep}
        d.update(kw)
        return d
    db = Db()
    db["timetable"] = Col([{"event": "SAISON", "year": "2026", "data": {
        "2026-12-11": [it("2026-12-11", "A", "09:00", "Garden 2", "Séminaire"),
                       it("2026-12-11", "B", "10:00", "Piste MAISON BLANCHE", "Roulage Piste",
                          momentus_status="option")],
        "2026-12-15": [it("2026-12-15", "C", "09:00", "PEC", "Séminaire", momentus_status="option")],
        "2026-12-20": [it("2026-12-20", "D", "09:00", "Garden 1", "Séminaire")],
    }}])
    return A.t_agenda(db, args, {"admin": True} if ctx is None else ctx, now=NOW)


def test_agenda_filtres_dedies(monkeypatch):
    r = _agenda(monkeypatch, {"statut": "option", "quand": "cette semaine"})
    acts = [v["activity"] for v in r["vignettes"]]
    assert acts == ["B", "C"] and "non confirmées" in r["resume"]
    r = _agenda(monkeypatch, {"statut": "confirme", "quand": "aujourd'hui"})
    assert [v["activity"] for v in r["vignettes"]] == ["A"]
    r = _agenda(monkeypatch, {"type": "roulage", "quand": "aujourd'hui"})
    assert [v["activity"] for v in r["vignettes"]] == ["B"]
    r = _agenda(monkeypatch, {"lieu": "garden"})          # sans quand : recherche devant (A deja commencee)
    assert [v["activity"] for v in r["vignettes"]] == ["D"]
    # Plage du / au (au compris)
    r = _agenda(monkeypatch, {"du": "15/12", "au": "20/12"})
    assert [v["activity"] for v in r["vignettes"]] == ["C", "D"]
    assert "du mardi 15/12 au dimanche 20/12" in r["resume"]
    r = _agenda(monkeypatch, {"du": "15", "au": "20"})          # numeros seuls : mois courant
    assert [v["activity"] for v in r["vignettes"]] == ["C", "D"]
    p = A.plage_du_au("3", "10 janvier", NOW)                  # mois de au
    assert (p[0].month, p[0].day, p[1].day) == (1, 3, 11)
    # Filtre dedie sans resultat : pas le message sur les noms de clients
    r = _agenda(monkeypatch, {"statut": "option", "lieu": "garden", "quand": "aujourd'hui"}, ctx={})
    assert r["vignettes"] == [] and "ne sont pas communiqués" not in r["resume"]


# --- c) occupation --------------------------------------------------------

def test_occupation_un_jour_non_admin():
    r = _occ({"occupation": "les gardens", "quand": "aujourd'hui"})
    res = r["resume"]
    assert r["vue"] == "occupation"
    assert res.startswith("Occupation Momentus « les gardens », aujourd'hui (vendredi 11/12) : 3 espaces.")
    # Prospect et annule ecartes ; inactif ignore
    assert "- Garden 1 : libre." in res and "Garden 9" not in res
    # Horaires des fonctions, effectif max, client masque
    assert "- Garden 2 : réservé 09:00-17:30, Réservation séminaire, 120 pers." in res
    assert "- Garden 3 : réservé toute la journée, Réservation séminaire [option, non confirmé]" in res
    for interdit in ("FRANCE ARMOR", "CLIENT", "x@y.fr", "OPTION CLIENT", "PROSPECT"):
        assert interdit not in res and interdit not in str(r["donnees"])
    assert "« Libre » = aucune réservation Momentus" in res
    assert "Données Momentus du 11/12 à 09:05." in res


def test_occupation_admin_nom_sans_compte():
    r = _occ({"occupation": "garden 2"}, ctx={"admin": True})
    assert "FRANCE ARMOR" in r["resume"] and "CLIENT FRANCE ARMOR" not in r["resume"]
    assert "x@y.fr" not in str(r)


def test_occupation_periode_et_espace_englobant():
    r = _occ({"occupation": "terrace 3", "quand": "ce week-end"})
    res = r["resume"]
    assert "Dimanche 13/12 :" in res
    assert "- Terrace 3 : exploitation toute la journée, Réservation séminaire, via « Totalité des Terraces »" in res


def test_occupation_homonymes_et_inconnu():
    r = _occ({"occupation": "indianapolis"})
    assert "Indianapolis (PEC)" in r["resume"] and "Indianapolis (CIRCUIT ZONING)" in r["resume"]
    r = _occ({"occupation": "chapiteau"})
    assert r["vue"] == "occupation_inconnue" and "Garden 1" in r["espaces_connus"]


def test_occupation_ambigu(monkeypatch):
    monkeypatch.setattr(O, "ESPACES_MAX", 2)
    r = _occ({"occupation": "garden"})
    assert r["vue"] == "occupation_ambigu" and len(r["candidats"]) == 2


def test_occupation_canal_cockpit_seulement():
    r = _occ({"occupation": "gardens"}, ctx={"sans_main_courante": True})
    assert r["vue"] == "hors_canal" and "Garden" not in r["resume"]
    lieux = lambda m: next(t for t in m if t["function"]["name"] == "cockpit_lieux")["function"]
    complet = lieux(AT.manifest(sans_main_courante=True))
    assert "occupation" not in complet["parameters"]["properties"]
    assert "quand" not in complet["parameters"]["properties"]
    assert "OCCUPATION" not in complet["description"] and "Recopier le champ resume" in complet["description"]
    cockpit = lieux(AT.manifest())
    assert {"occupation", "quand"} <= set(cockpit["parameters"]["properties"])
    assert "OCCUPATION D'UN ESPACE" in cockpit["description"]


def test_aiguillage_par_t_lieux():
    import alfred_lieux
    r = alfred_lieux.t_lieux(_db(), {"occupation": "garden 2", "nom": "porte nord"}, {})
    assert r["vue"] == "occupation"
