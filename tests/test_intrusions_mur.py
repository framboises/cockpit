"""Mur TV des intrusions (detection.etat_mur) contre un MongoDB local jetable :
une intrusion du mur est dans le planning ET non filtree par l'IA ; en cours =
message il y a moins de 30 s ; etat des cameras et des zones sur la carte."""
import os
from datetime import datetime, timedelta, timezone

import pytest
from pymongo import MongoClient
from pymongo.errors import PyMongoError

import detection as D

MAINTENANT = datetime(2026, 10, 25, 20, 0, tzinfo=timezone.utc)  # 21:00 a Paris


@pytest.fixture
def db():
    try:
        client = MongoClient(os.getenv("TITAN_TEST_MONGO_URI", "mongodb://localhost:27017/"), serverSelectionTimeoutMS=1500)
        client.server_info()
    except PyMongoError:
        pytest.skip("MongoDB local indisponible")
    name = "titan_test_intrusions_mur_%d" % os.getpid()
    client.drop_database(name)
    yield client[name]
    client.drop_database(name)


def _naif(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _camera(db, nom, lat=47.94, lng=0.22):
    return db.cockpit_cameras.insert_one({
        "name": nom, "ip": "10.0.0.%d" % (db.cockpit_cameras.count_documents({}) + 1), "enabled": True,
        "map": {"lat": lat, "lng": lng},
        "channels": [{"no": 1, "name": nom, "enabled": True, "roles": [{"type": "fielddetection"}]}]}).inserted_id


def _intrusion(db, cam, nom, debut_min, dernier_s, **extra):
    doc = {"camera_id": cam, "channel": 1, "camera_name": nom, "channel_name": nom,
           "started_at": _naif(MAINTENANT - timedelta(minutes=debut_min)),
           "last_at": _naif(MAINTENANT - timedelta(seconds=dernier_s)),
           "target_types": ["human"], "status": "new",
           "cover": {"photo": "intrusions/a.jpg", "thumb": "intrusions/a_t.jpg", "rect": {"x": 0.1, "y": 0.2, "w": 0.05, "h": 0.1}},
           "photos": [{"photo": "intrusions/a.jpg"}, {"photo": "intrusions/b.jpg", "rect": {"x": 0.3, "y": 0.2, "w": 0.05, "h": 0.1}}]}
    doc.update(extra)
    return db.hik_intrusions.insert_one(doc).inserted_id


def test_en_cours_a_traiter_et_comptes(db):
    houx, bleu, nord = _camera(db, "Porte Houx"), _camera(db, "Parking Bleu"), _camera(db, "Tribune Nord")
    _intrusion(db, houx, "Porte Houx", 2, 5, ai={"status": "confirmed", "label": "personne", "real_conf": 0.9})
    _intrusion(db, bleu, "Parking Bleu", 40, 2000, target_types=["vehicle"])
    _intrusion(db, bleu, "Parking Bleu", 90, 5000, status="closed")
    # Filtree par l'IA et hors planning : comptees, jamais montrees
    _intrusion(db, nord, "Tribune Nord", 1, 3, ai={"status": "filtered", "label": "oiseau"})
    _intrusion(db, nord, "Tribune Nord", 1, 3, armed=False)
    d = D.etat_mur(db, MAINTENANT)

    assert [e["camera"] for e in d["en_cours"]] == ["Porte Houx"]
    e = d["en_cours"][0]
    assert e["photo_der"] == "/api/intrusions/photo?p=intrusions/b.jpg" and e["rect_der"]["x"] == 0.3
    assert e["ia"]["label"] == "personne"
    assert [e["camera"] for e in d["a_traiter"]] == ["Parking Bleu"]
    assert d["a_traiter"][0]["type"] == "vehicle"
    # Derniere intrusion du mur calme : la plus recente, ecartee comprise
    # (l'oiseau de Tribune Nord), affichee avec sa vraie nature
    assert d["derniere"]["camera"] == "Tribune Nord"
    assert d["derniere"]["nature"]["label"] == "oiseau" and d["derniere"]["nature"]["fausse"] and d["derniere"]["ecartee"]
    assert d["totaux"] == {"intrusions": 3, "human": 2, "vehicle": 1, "a_traiter": 2,
                           "filtrees": 1, "hors_planning": 1}
    assert d["par_heure"][20] == 2 and d["par_heure"][19] == 1  # heures de Paris (20:58, 20:20, 19:30)
    cams = {c["nom"]: c for c in d["cameras"]}
    assert cams["Porte Houx"]["actif"] and not cams["Tribune Nord"]["actif"]
    assert cams["Parking Bleu"]["a_traiter"] == 1


def test_planning_et_zones(db):
    houx, village = _camera(db, "Porte Houx"), _camera(db, "Village")
    _camera(db, "Sans position")
    db.cockpit_cameras.update_one({"name": "Sans position"}, {"$unset": {"map": 1}})
    db.detection_groups.insert_one({"name": "Village", "members": [{"camera_id": village, "channel": 1}],
                                    "arming": {"mode": "off"}})
    z = db.detection_zones.insert_one({"name": "Cloture", "color": "#d97706",
                                       "polygon": [[47.9, 0.2], [47.91, 0.2], [47.91, 0.21]],
                                       "links": [{"camera_id": houx, "channel": 1, "regions": []}]}).inserted_id
    assert D.etat_mur(db, MAINTENANT)["zones"][0]["actif"] is False
    _intrusion(db, houx, "Porte Houx", 1, 2)
    d = D.etat_mur(db, MAINTENANT)
    assert d["zones"][0]["actif"] is True
    assert d["en_cours"][0]["zones"][0]["id"] == str(z)
    cams = {c["nom"]: c for c in d["cameras"]}
    # Canal dans aucun groupe : toujours actif ; groupe en pause : hors planning
    assert cams["Porte Houx"]["arme"] and not cams["Village"]["arme"]
    assert "Sans position" not in cams
    assert d["groupes"] == [{"nom": "Village", "couleur": "#2563eb", "arme": False, "libelle": "En pause"}]


def test_portee_des_intrusions():
    assert D.portee({}) == "alerte"
    assert D.portee({"ai": {"status": "confirmed"}}) == "alerte"
    assert D.portee({"ai": {"status": "unverified"}}) == "alerte"
    oiseau = {"ai": {"status": "filtered", "guess": [{"label": "oiseau", "p": 0.8}, {"label": "personne", "p": 0.2}]}}
    assert D.portee(oiseau) == "ecartee"
    assert D.portee({"ai": {"status": "filtered", "guess": [{"label": "personne", "p": 0.6}]}}) == "doute"
    # L'avis de l'operateur l'emporte. Pouce = l'IA a-t-elle eu raison ?
    assert D.portee(dict(oiseau, ai_vote={"vote": "up"})) == "ecartee"     # filtree a raison
    assert D.portee(dict(oiseau, ai_vote={"vote": "down"})) == "alerte"    # filtree a tort
    assert D.portee({"ai": {"status": "confirmed"}, "ai_vote": {"vote": "down"}}) == "ecartee"
    assert D.portee({"ai": {"status": "confirmed"}, "ai_vote": {"vote": "up"}}) == "alerte"
    # Reponse (ce qu'est la cible) : seule une personne / un vehicule / un velo alerte
    assert D.portee(dict(oiseau, ai_vote={"vote": "up", "truth": "branche"})) == "ecartee"
    assert D.portee({"ai": {"status": "confirmed"}, "ai_vote": {"vote": "down", "truth": "oiseau"}}) == "ecartee"
    assert D.portee(dict(oiseau, ai_vote={"vote": "down", "truth": "personne"})) == "alerte"


def test_douteuse_a_traiter_jamais_en_cours(db):
    cam = _camera(db, "Porte Houx")
    _intrusion(db, cam, "Porte Houx", 1, 2, ai={"status": "filtered", "guess": [{"label": "personne", "p": 0.7}]})
    d = D.etat_mur(db, MAINTENANT)
    assert d["en_cours"] == [] and [e["camera"] for e in d["a_traiter"]] == ["Porte Houx"]
    assert d["totaux"]["filtrees"] == 0 and d["totaux"]["a_traiter"] == 1


def test_overview_sans_les_ecartees(db, monkeypatch):
    # Compteurs et pastilles de la page Detection : un oiseau n'allume rien
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    cam = _camera(db, "Porte Houx")
    maintenant = datetime.now(timezone.utc)
    for ai in ({"status": "filtered", "guess": [{"label": "oiseau", "p": 0.9}]},
               {"status": "filtered", "guess": [{"label": "personne", "p": 0.7}]},
               {"status": "confirmed"}):
        db.hik_intrusions.insert_one({"camera_id": cam, "channel": 1, "camera_name": "Porte Houx",
                                      "started_at": _naif(maintenant - timedelta(seconds=20)),
                                      "last_at": _naif(maintenant - timedelta(seconds=5)),
                                      "target_types": ["human"], "status": "new", "ai": ai})
    rep = A.app.test_client().get("/api/detection/overview?period=today")
    t, c = rep.get_json()["totals"], rep.get_json()["by_channel"]["%s:1" % cam]
    assert (t["active"], t["new"], t["ecartees"], t["doutes"]) == (1, 2, 1, 1)
    # Meme perimetre que la liste : l'ecartee n'est comptee que dans "ecartees"
    assert c["new"] == 2 and c["n"] == 2 and t["human"] == 2
    m = rep.get_json()["masquees"]
    assert m == {"hors_planning": 0, "ecartees": 1, "cloturees": 0}


def test_journal_jour_nuit_et_masquees(db, monkeypatch):
    # Une nuit (18 h - 8 h) tient en une page ; les comptes de la bande et des
    # masquees sont ceux de la liste
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    cam = _camera(db, "Porte Houx")
    oiseau = {"ai": {"status": "filtered", "guess": [{"label": "oiseau", "p": 0.9}]}}
    # Heures UTC (Paris = +1 h en decembre)
    for nom, debut, extra in (("soir", (30, 22), {}), ("matin", (31, 1), {"status": "closed"}), ("bureau", (31, 9), {}),
                              ("hors", (30, 23), {"armed": False}), ("hors_oiseau", (30, 23), dict(oiseau, armed=False)),
                              ("oiseau", (30, 21), oiseau)):
        dt = datetime(2026, 12, debut[0], debut[1], 30)
        db.hik_intrusions.insert_one(dict({"camera_id": cam, "channel": 1, "camera_name": nom, "started_at": dt, "last_at": dt,
                                           "target_types": ["human"], "status": "new"}, **extra))
    c = A.app.test_client()

    def noms(q):
        return sorted(e["camera_name"] for e in c.get("/api/detection/episodes?" + q).get_json()["items"])

    def masq(q):
        return c.get("/api/detection/overview?" + q).get_json()["masquees"]

    def bande(q):
        return {d["date"]: (d["n"], d["hors"]) for d in c.get("/api/detection/days?end=2026-12-31&n=3" + q).get_json()["days"]}
    nuit = "period=night&date=2026-12-30"
    assert noms("period=day&date=2026-12-30") == ["soir"]
    assert noms("period=day&date=2026-12-31") == ["bureau", "matin"]
    assert noms(nuit) == ["matin", "soir"]
    assert masq(nuit) == {"hors_planning": 1, "ecartees": 1, "cloturees": 0}
    # Le clic "afficher" ajoute exactement le nombre annonce
    assert noms(nuit + "&planning=all") == ["hors", "matin", "soir"]
    assert masq(nuit + "&status=open")["cloturees"] == 1 and noms(nuit + "&status=open") == ["soir"]
    # 23 h 30 UTC = 0 h 30 a Paris : le 31 en mode jour, la nuit du 30 en mode nuit
    assert bande("") == {"2026-12-29": (0, 0), "2026-12-30": (1, 0), "2026-12-31": (2, 1)}
    assert bande("&mode=night") == {"2026-12-29": (0, 0), "2026-12-30": (2, 1), "2026-12-31": (0, 0)}
    assert bande("&type=vehicle")["2026-12-30"] == (0, 0)


def test_liste_sans_les_ecartees_par_defaut(db, monkeypatch):
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    cam = _camera(db, "Porte Houx")
    maintenant = datetime.now(timezone.utc)
    cas = {"oiseau": {"ai": {"status": "filtered", "guess": [{"label": "oiseau", "p": 0.9}]}},
           "doute": {"ai": {"status": "filtered", "guess": [{"label": "personne", "p": 0.7}]}},
           "faux": {"ai": {"status": "confirmed"}, "ai_vote": {"vote": "down"}},
           "rachete": {"ai": {"status": "filtered", "guess": []}, "ai_vote": {"vote": "down"}},
           "branche_ok": {"ai": {"status": "filtered", "guess": []}, "ai_vote": {"vote": "up", "truth": "branche"}},
           "oiseau_alerte": {"ai": {"status": "confirmed"}, "ai_vote": {"vote": "down", "truth": "oiseau"}},
           "pieton": {"ai": {"status": "filtered", "guess": []}, "ai_vote": {"vote": "down", "truth": "personne"}},
           "alerte": {"ai": {"status": "confirmed"}},
           "sans_ia": {}}
    for nom, extra in cas.items():
        db.hik_intrusions.insert_one(dict({"camera_id": cam, "channel": 1, "camera_name": nom,
                                           "started_at": _naif(maintenant - timedelta(minutes=5)),
                                           "last_at": _naif(maintenant - timedelta(minutes=4)),
                                           "target_types": ["human"], "status": "new"}, **extra))
    c = A.app.test_client()

    def noms(ai):
        return sorted(e["camera_name"] for e in c.get("/api/detection/episodes?ai=" + ai).get_json()["items"])
    assert noms("") == ["alerte", "doute", "pieton", "rachete", "sans_ia"]
    assert noms("ecartees") == ["branche_ok", "faux", "oiseau", "oiseau_alerte"]
    assert len(noms("all")) == 9
    # Meme partage que portee()
    assert sorted(n for n, x in cas.items() if D.portee(x) == "ecartee") == ["branche_ok", "faux", "oiseau", "oiseau_alerte"]


def test_intrusion_de_test_sur_le_mur(db, monkeypatch):
    # Bouton "Tester sur le mur TV" : en cours sur le mur (TEST), jamais dans
    # hik_intrusions (ni alerte, ni liste, ni compteurs)
    import app as A
    monkeypatch.setattr(D, "_db", db)
    monkeypatch.setattr(A, "CODING", True)
    monkeypatch.setitem(A.app.config, "WTF_CSRF_ENABLED", False)
    cam = _camera(db, "Porte Houx")
    _intrusion(db, cam, "Porte Houx", 300, 17000, status="closed", target_types=["vehicle"])
    sans = D.etat_mur(db)["totaux"]
    rep = A.app.test_client().post("/api/detection/test-mur", json={"camera_id": str(cam)})
    assert rep.status_code == 200 and rep.get_json()["photo"] is True
    assert db.hik_intrusions.count_documents({}) == 1
    d = D.etat_mur(db)
    t = d["en_cours"][0]
    assert t["test"] and t["camera"] == "Porte Houx" and t["type"] == "vehicle"
    assert t["photo"] == "/api/intrusions/photo?p=intrusions/a.jpg"
    assert d["cameras"][0]["actif"] and d["totaux"] == sans  # hors comptes
    # Fini apres TEST_MUR_S
    assert D.etat_mur(db, datetime.now(timezone.utc) + timedelta(seconds=D.TEST_MUR_S + 1))["en_cours"] == []
    assert A.app.test_client().post("/api/detection/test-mur", json={"camera_id": "x"}).status_code == 404


def test_derniere_intrusion_avec_sa_vraie_nature(db):
    # Camera "pieton", IA sur le cadre orange : oiseau. Ecartee (filtree) :
    # jamais en cours ni a traiter, mais gardee comme derniere intrusion
    # du mur calme, affichee OISEAU
    cam = _camera(db, "Porte Houx")
    oiseau = {"status": "filtered", "photo": "intrusions/b.jpg", "guess": [{"label": "oiseau", "p": 0.81}]}
    _intrusion(db, cam, "Porte Houx", 10, 500, ai=oiseau,
               photos=[{"photo": "intrusions/b.jpg", "rect": {"x": 0.3, "y": 0.2, "w": 0.05, "h": 0.1},
                        "ai": {"guess": [{"label": "oiseau", "p": 0.81}], "detections": []}}])
    d = D.etat_mur(db, MAINTENANT)
    assert d["en_cours"] == [] and d["a_traiter"] == []
    n = d["derniere"]["nature"]
    assert (n["label"], n["mot"], n["source"], n["fausse"]) == ("oiseau", "Oiseau", "ia", True)
    # L'avis de l'operateur l'emporte sur l'IA
    db.hik_intrusions.update_one({}, {"$set": {"ai_vote": {"vote": "down", "truth": "grillage"}}})
    n = D.etat_mur(db, MAINTENANT)["derniere"]["nature"]
    assert (n["label"], n["source"]) == ("grillage", "operateur")
    # Vraie personne vue par l'IA : pas une fausse alerte
    db.hik_intrusions.delete_many({})
    _intrusion(db, cam, "Porte Houx", 10, 500, ai={"status": "confirmed", "photo": "intrusions/b.jpg"},
               photos=[{"photo": "intrusions/b.jpg", "rect": {"x": 0.3, "y": 0.2, "w": 0.05, "h": 0.1},
                        "ai": {"detections": [{"category": "personne", "conf": 0.9,
                                               "box": {"x": 0.3, "y": 0.2, "w": 0.05, "h": 0.1}}]}}])
    n = D.etat_mur(db, MAINTENANT)["a_traiter"][0]["nature"]
    assert (n["label"], n["fausse"]) == ("personne", False)


def test_cloturee_jamais_en_cours(db):
    """Cloturee par l'operateur alors que la camera envoie encore des messages
    (episode prolonge) : ni en cours, ni a traiter, camera eteinte."""
    cam = _camera(db, "Camera 901")
    _intrusion(db, cam, "Camera 901", 10, 5, status="closed")
    d = D.etat_mur(db, MAINTENANT)
    assert d["en_cours"] == [] and d["a_traiter"] == []
    c = {c["nom"]: c for c in d["cameras"]}["Camera 901"]
    assert not c["actif"] and c["a_traiter"] == 0


def test_surveillance_du_mur(db):
    """Toutes les cameras de detection, placees sur la carte ou non : sans
    camera active, "aucune intrusion" ne voudrait rien dire."""
    assert D.etat_mur(db, MAINTENANT)["surveillance"] == {"actives": 0, "total": 0}
    pause = _camera(db, "En pause")
    db.detection_groups.insert_one({"name": "G", "members": [{"camera_id": pause, "channel": 1}],
                                    "arming": {"mode": "off"}})
    assert D.etat_mur(db, MAINTENANT)["surveillance"] == {"actives": 0, "total": 1}
    sans = _camera(db, "Sans position")
    db.cockpit_cameras.update_one({"_id": sans}, {"$unset": {"map": 1}})
    d = D.etat_mur(db, MAINTENANT)
    assert d["surveillance"] == {"actives": 1, "total": 2} and len(d["cameras"]) == 1
    db.cockpit_cameras.update_one({"_id": sans}, {"$set": {"channels.0.enabled": False}})
    assert D.etat_mur(db, MAINTENANT)["surveillance"]["actives"] == 0


def test_surveillance_inconnue_sans_camera_connue(db):
    # Une intrusion sans aucune camera connue prouve qu'une autre surveille
    cam = _camera(db, "Supprimee")
    _intrusion(db, cam, "Supprimee", 40, 2000)
    db.cockpit_cameras.delete_many({})
    assert D.etat_mur(db, MAINTENANT)["surveillance"] is None
