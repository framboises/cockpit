"""Ecrans personnalises : registre des sources (ecrans_sources.py), droits, cache,
fraicheur et route GET /api/ecrans/donnees, contre un MongoDB local jetable."""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

import app as A
import ecrans_perso as E
import ecrans_sources as S
import meteo
import meteo_etat
import traffic
from test_afficheur_tv import _jeton, env  # noqa: F401  (fixture)

TOUTES = ["meteo", "pluie_vent", "radar", "temps_acces", "trafic"]
# Un point dans le geofence du mur trafic
DANS_ZONE = {"x": 0.223, "y": 47.938}


@pytest.fixture(autouse=True)
def _cache_vide():
    S.vider_cache()
    yield
    S.vider_cache()


@pytest.fixture
def c(env):
    client = A.app.test_client()
    client.set_cookie("access_token", _jeton(env, borne=False))
    return client


def _utc():
    """Maintenant, naif UTC : la forme des dates Mongo."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _lire(c, *ids):
    rep = c.get("/api/ecrans/donnees?sources=" + ",".join(ids))
    assert rep.status_code == 200, rep.get_data(as_text=True)
    return rep.get_json()


def _droits(*blocs):
    A.COL_GROUPS.delete_many({})
    A.COL_GROUPS.insert_one({"name": A.DEFAULT_GROUP_NAME, "allowed_blocks": list(blocs)})


def _radar_obs(db, age_min):
    db["meteo_grilles"].insert_one({
        "flux": "obs_lame_eau", "valid_at": _utc() - timedelta(minutes=age_min),
        "png_path": "obs_%d.png" % age_min, "max_mmh": 1.5,
        "bbox": {"west": 0.0, "south": 47.5, "east": 0.5, "north": 48.2}})


def _waze(db, age_routes_s=10, age_alertes_s=10, routes=(), alertes=()):
    maintenant = _utc()
    db["waze_trafic"].insert_one({"_id": "latest", "data": {"routes": list(routes)},
                                  "fetched_at": maintenant - timedelta(seconds=age_routes_s)})
    db["waze_alerts"].insert_one({"_id": "latest", "data": list(alertes),
                                  "fetched_at": maintenant - timedelta(seconds=age_alertes_s)})


def _route(nom, temps, historique):
    return {"name": nom, "time": temps, "historicTime": historique}


def _ctx(db, maintenant, **kw):
    return S.Contexte(db, {"is_super_admin": True}, "SAISON", 2026, maintenant, **kw)


# ---------------------------------------------------------------------------
# Registre et route
# ---------------------------------------------------------------------------

def test_registre():
    assert list(S.SOURCES) == TOUTES and set(S.SOURCES) <= set(E.BLOCS)
    assert [s.rythme_s for s in S.SOURCES.values()] == [60, 60, 60, 30, 30]
    assert all(ident == source.id for ident, source in S.SOURCES.items())


def test_forme_de_la_reponse(env, c):
    _radar_obs(env, 1)
    _waze(env)
    d = _lire(c, *TOUTES)
    assert set(d) == {"event", "year", "maintenant", "sources"}
    assert (d["event"], type(d["year"])) == ("SAISON", int) and d["maintenant"].endswith("Z")
    assert list(sorted(d["sources"])) == sorted(TOUTES)
    for ident, s in d["sources"].items():
        assert set(s) == {"ok", "releve_a", "lu_a", "perime", "mention", "rythme_s", "donnees"}, ident
        assert s["ok"] is True, ident
        assert s["lu_a"].endswith("Z") and s["rythme_s"] == S.SOURCES[ident].rythme_s


def test_source_en_panne_isolee_et_non_mise_en_cache(env, c, monkeypatch):
    _waze(env)
    appels = []

    def casse(ctx):
        appels.append(1)
        raise RuntimeError("panne")

    monkeypatch.setitem(S.SOURCES, "meteo", S.Source("meteo", casse, lambda p, droits: True, 60))
    for _ in range(2):
        d = _lire(c, "meteo", "trafic")["sources"]
        assert d["meteo"]["ok"] is False and d["meteo"]["erreur"] == "indisponible"
        assert "donnees" not in d["meteo"] and d["trafic"]["ok"] is True
    assert len(appels) == 2


def test_droit_retire_avec_cache_chaud(env, c):
    _waze(env)
    assert _lire(c, "trafic", "meteo")["sources"]["trafic"]["ok"] is True
    _droits("widget-right-1")
    d = _lire(c, "trafic", "meteo")["sources"]
    assert d["trafic"]["ok"] is False and d["trafic"]["erreur"] == "non_autorise"
    assert "donnees" not in d["trafic"] and d["meteo"]["ok"] is True


@pytest.mark.parametrize("bloc,sources", [
    ("widget-right-1", {"meteo", "pluie_vent", "radar"}),
    ("widget-parkings", {"temps_acces"}),
    ("widget-traffic", {"trafic"}),
    ("timeline-main", set()),
])
def test_droit_par_bloc(env, c, bloc, sources):
    _droits(bloc)
    assert S.blocs_autorises({"email": "inconnu@test", "app_role": "user"}) == sources
    assert [b["id"] for b in c.get("/api/ecrans").get_json()["catalogue"]] \
        == [i for i in E.BLOCS if i in sources]


def test_catalogue_liste_ordonnee(c):
    catalogue = c.get("/api/ecrans").get_json()["catalogue"]
    assert catalogue == [dict(id=i, **E.BLOCS[i]) for i in TOUTES]


def test_bloc_sans_source(env, c):
    assert _lire(c, "portes")["sources"]["portes"]["erreur"] == "source_inconnue"
    rep = c.post("/api/ecrans", json={"nom": "x", "type": "tele", "version": 0, "blocs": [
        {"bloc": "portes", "x": 0, "y": 0, "w": 3, "h": 2}]})
    assert rep.status_code == 403 and rep.get_json()["erreur"] == "bloc_non_autorise"


def test_cache_un_seul_appel_puis_expiration(c, monkeypatch):
    appels = []

    def lire(ctx):
        appels.append(1)
        return {"donnees": {"n": len(appels)}, "releve_a": None, "limite_s": None, "mention": None}

    monkeypatch.setitem(S.SOURCES, "meteo", S.Source("meteo", lire, lambda p, droits: True, 60))
    premier = _lire(c, "meteo")["sources"]["meteo"]
    second = _lire(c, "meteo")["sources"]["meteo"]
    assert len(appels) == 1 and second == premier
    horloge = time.monotonic()
    monkeypatch.setattr(S.time, "monotonic", lambda: horloge + 61)
    assert _lire(c, "meteo")["sources"]["meteo"]["donnees"] == {"n": 2}


def test_cle_du_cache(env, monkeypatch):
    appels = []

    def lire(ctx):
        appels.append(ctx.payload["email"])
        return {"donnees": {"qui": ctx.payload["email"]}, "releve_a": None, "limite_s": None,
                "mention": None}

    monkeypatch.setitem(S.SOURCES, "meteo", S.Source(
        "meteo", lire, lambda p, droits: True, 60, cle=lambda ctx: ctx.payload["email"]))
    maintenant = datetime.now(timezone.utc)
    for email, annee in (("a", 2026), ("b", 2026), ("a", 2026), ("a", 2027)):
        ctx = S.Contexte(env, {"email": email}, "SAISON", annee, maintenant)
        assert S.lire_sources(["meteo"], ctx)["meteo"]["donnees"] == {"qui": email}
    assert appels == ["a", "b", "a"]


def test_un_seul_calcul_pour_des_appels_simultanes(env, monkeypatch):
    appels = []

    def lire(ctx):
        appels.append(1)
        time.sleep(0.1)
        return {"donnees": {}, "releve_a": None, "limite_s": None, "mention": None}

    monkeypatch.setitem(S.SOURCES, "meteo", S.Source("meteo", lire, lambda p, droits: True, 60))
    fils = [threading.Thread(target=S.lire_sources,
                             args=(["meteo"], _ctx(env, datetime.now(timezone.utc))))
            for _ in range(4)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    assert len(appels) == 1


def _fixe(donnees=None):
    return {"donnees": donnees or {}, "releve_a": None, "limite_s": None, "mention": None}


def test_purge_des_entrees_expirees(env, monkeypatch):
    monkeypatch.setitem(S.SOURCES, "meteo", S.Source(
        "meteo", lambda ctx: _fixe(), lambda p, droits: True, 60, cle=lambda ctx: ctx.payload["email"]))

    def lire(email):
        ctx = S.Contexte(env, {"email": email}, "SAISON", 2026, datetime.now(timezone.utc))
        return S.lire_sources(["meteo"], ctx)

    for email in "abc":
        lire(email)
    assert len(S._cache) == len(S._verrous) == 3
    horloge = time.monotonic()
    monkeypatch.setattr(S.time, "monotonic", lambda: horloge + 61)
    lire("d")
    assert [k[-1] for k in S._cache] == ["d"] and [k[-1] for k in S._verrous] == ["d"]


def test_purge_garde_le_calcul_en_cours(env, monkeypatch):
    """La purge d'une autre requete ne retire pas le verrou d'un calcul en cours."""
    appels, lance, fini = [], threading.Event(), threading.Event()

    def lente(ctx):
        appels.append(1)
        lance.set()
        fini.wait(5)
        return _fixe()

    monkeypatch.setitem(S.SOURCES, "meteo", S.Source("meteo", lente, lambda p, droits: True, 60))
    monkeypatch.setitem(S.SOURCES, "trafic", S.Source(
        "trafic", lambda ctx: _fixe(), lambda p, droits: True, 60))
    lire = lambda ident: S.lire_sources([ident], _ctx(env, datetime.now(timezone.utc)))
    fils = [threading.Thread(target=lire, args=("meteo",)) for _ in range(2)]
    fils[0].start()
    assert lance.wait(5)
    lire("trafic")                        # declenche une purge pendant le calcul
    fils[1].start()
    time.sleep(0.1)
    fini.set()
    for f in fils:
        f.join()
    assert len(appels) == 1


def test_attente_du_verrou_bornee(env, monkeypatch):
    lance, fini = threading.Event(), threading.Event()

    def lente(ctx):
        lance.set()
        fini.wait(5)
        return _fixe()

    monkeypatch.setattr(S, "ATTENTE_VERROU_S", 0.05)
    monkeypatch.setitem(S.SOURCES, "meteo", S.Source("meteo", lente, lambda p, droits: True, 60))
    lire = lambda: S.lire_sources(["meteo"], _ctx(env, datetime.now(timezone.utc)))["meteo"]
    premier = threading.Thread(target=lire)
    premier.start()
    assert lance.wait(5)
    debut = time.monotonic()
    r = lire()
    assert r["erreur"] == "indisponible" and time.monotonic() - debut < 2
    fini.set()
    premier.join()
    assert lire()["ok"] is True


def test_droits_lus_une_fois_par_requete(env, c, monkeypatch):
    appels = []
    reel = A.get_user_allowed_blocks
    monkeypatch.setattr(A, "get_user_allowed_blocks", lambda p: appels.append(1) or reel(p))
    _lire(c, *TOUTES)
    assert len(appels) == 1
    _lire(c, *TOUTES)                     # relus a la requete suivante, cache chaud
    assert len(appels) == 2
    c.get("/api/ecrans")
    assert len(appels) == 3


def test_dates_a_la_seconde(env, c):
    _radar_obs(env, 2)
    _waze(env)
    d = _lire(c, "radar", "trafic")["sources"]
    for s in d.values():
        for cle in ("releve_a", "lu_a"):
            assert len(s[cle]) == len("2026-07-15T12:00:00Z"), s[cle]


def test_meteo_et_pluie_vent_un_seul_etat_mur(c, monkeypatch):
    appels = []
    reel = meteo_etat.etat_mur
    monkeypatch.setattr(meteo_etat, "etat_mur", lambda *a: appels.append(1) or reel(*a))
    d = _lire(c, "meteo", "pluie_vent")["sources"]
    assert d["meteo"]["ok"] and d["pluie_vent"]["ok"] and len(appels) == 1


def test_reponse_bornee(c):
    ids = ["inconnue%d" % n for n in range(40)]
    d = _lire(c, *ids)["sources"]
    assert sorted(d) == sorted(ids[:12])
    assert all(s["erreur"] == "source_inconnue" and s["ok"] is False for s in d.values())
    # Les doublons ne comptent qu'une fois ; aucune source demandee = rien
    assert list(_lire(c, *["trafic"] * 20)["sources"]) == ["trafic"]
    assert c.get("/api/ecrans/donnees").get_json()["sources"] == {}


def test_afficheur_refuse(env):
    client = A.app.test_client()
    client.set_cookie("access_token", _jeton(env))
    rep = client.get("/api/ecrans/donnees?sources=meteo")
    assert rep.status_code == 403 and rep.get_json() == {"ok": False, "erreur": "borne_refusee"}


# ---------------------------------------------------------------------------
# Meteo
# ---------------------------------------------------------------------------

def _heure(h, **kw):
    return dict({"Heure": "%02d:00" % h, "Température (°C)": h, "Humidité (%)": 60,
                 "Pluviométrie (mm)": 0, "Vent moyen (km/h)": 12, "Vent rafale (km/h)": 33,
                 "Direction vent": "SO", "Direction vent (°)": 225,
                 "Nebulosite (%)": 10}, **kw)


# 14 h 30 a Paris : UTC+1 en hiver, UTC+2 en ete
SAISONS = [("2026-01-15", datetime(2026, 1, 15, 13, 30, tzinfo=timezone.utc)),
           ("2026-07-15", datetime(2026, 7, 15, 12, 30, tzinfo=timezone.utc))]


def _meteo(db, jour, maintenant):
    db["meteo_previsions"].insert_one({"Date": jour, "Heures": [_heure(h) for h in range(12, 18)]})
    reference = maintenant.replace(tzinfo=None)
    db["meteo_grilles"].insert_many([
        {"flux": "piaf", "run_at": reference - timedelta(minutes=10), "echeance_min": n,
         "valid_at": reference + timedelta(minutes=n), "max_mmh": mmh}
        for n, mmh in ((15, 0.0), (30, 2.0), (45, 0.0))])
    db["meteo_vigilance"].insert_one({
        "departement": "72", "update_time": maintenant.isoformat(), "texte": "a ne pas rendre",
        "periodes": [{"debut": (maintenant - timedelta(hours=1)).isoformat(),
                      "fin": (maintenant + timedelta(hours=1)).isoformat(),
                      "couleur_max": "jaune", "phenomenes": [{"nom": "Orages"}]}]})


@pytest.mark.parametrize("jour,maintenant", SAISONS)
def test_meteo_hiver_et_ete(env, jour, maintenant):
    _meteo(env, jour, maintenant)
    d = S.lire_sources(["meteo", "pluie_vent"], _ctx(env, maintenant))
    m = d["meteo"]
    assert m["donnees"] == {
        "temperature_c": 14, "picto": "clair", "jour": True, "date": jour, "heure": "14:00",
        "vigilance": {"couleur_jour": "jaune", "couleur_max": "jaune",
                      "phenomenes_jour": ["Orages"], "phenomenes_max": ["Orages"],
                      "perime": False, "retard_collecte": False}}
    assert (m["mention"], m["releve_a"], m["perime"]) == ("prévision de 14 h", None, False)
    p = d["pluie_vent"]
    utc = lambda n: (maintenant + timedelta(minutes=n)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert p["donnees"] == {
        "date": jour, "heure": "14:00", "rafale_kmh": 33, "vent_kmh": 12, "direction": "SO",
        "direction_deg": 225, "seuils": [40, 60, 80],
        "prochaine_pluie": {"en_cours": False, "attendue": True, "dans_min": 30, "a": utc(30),
                            "fin_dans_min": None, "fin_a": None, "intensite_mmh": 2.0,
                            "horizon_min": 45}}
    assert p["perime"] is False and p["mention"] == "prévision de 14 h"


def test_pluie_vent_perime_quand_piaf_en_retard(env):
    jour, maintenant = SAISONS[1]
    _meteo(env, jour, maintenant)
    env["meteo_grilles"].update_many({}, {"$set": {
        "run_at": maintenant.replace(tzinfo=None) - timedelta(minutes=31)}})
    d = S.lire_sources(["meteo", "pluie_vent"], _ctx(env, maintenant))
    assert d["pluie_vent"]["perime"] is True and d["meteo"]["perime"] is False


def test_meteo_d_un_autre_jour(env):
    jour, maintenant = SAISONS[1]                # 15/07 a 14 h 30
    env["meteo_previsions"].insert_one({"Date": "2026-07-17", "Heures": [_heure(0)]})
    d = S.lire_sources(["meteo", "pluie_vent"], _ctx(env, maintenant))
    for s in d.values():
        assert s["mention"] == "prévision du 17/07 à 0 h"
        assert (s["donnees"]["date"], s["donnees"]["heure"]) == ("2026-07-17", "00:00")


def test_pluie_vent_peremption_recalculee_sur_le_cache(env):
    jour, maintenant = SAISONS[1]
    _meteo(env, jour, maintenant)                # run PIAF de 10 min
    lire = lambda m: S.lire_sources(
        ["pluie_vent"], _ctx(env, maintenant + timedelta(minutes=m)))["pluie_vent"]
    assert lire(19)["perime"] is False
    tard = lire(21)
    assert tard["perime"] is True and tard["lu_a"] == lire(19)["lu_a"]


def test_meteo_sans_donnees(c):
    d = _lire(c, "meteo", "pluie_vent")["sources"]
    assert d["meteo"]["donnees"] == {"temperature_c": None, "picto": None, "jour": None,
                                     "date": None, "heure": None, "vigilance": None}
    assert d["meteo"]["mention"] is None
    # Pas de PIAF : inconnu, et non « pas de pluie »
    assert d["pluie_vent"]["donnees"]["prochaine_pluie"] is None
    assert d["pluie_vent"]["perime"] is True


# ---------------------------------------------------------------------------
# Radar
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("age,perime", [(19, False), (21, True), (180, True)])
def test_radar_perime(env, c, age, perime):
    _radar_obs(env, age)
    r = _lire(c, "radar")["sources"]["radar"]
    assert r["perime"] is perime and r["releve_a"].endswith("Z")
    ecart = datetime.now(timezone.utc) - datetime.fromisoformat(r["releve_a"].replace("Z", "+00:00"))
    assert abs(ecart.total_seconds() - age * 60) < 30
    assert set(r["donnees"]) == {"images", "bbox"}
    assert len(r["donnees"]["images"]) == (1 if age <= 60 else 0)


def test_radar_sans_observation(c):
    r = _lire(c, "radar")["sources"]["radar"]
    assert r["donnees"] == {"images": [], "bbox": None}
    assert r["perime"] is True and r["releve_a"] is None


def test_peremption_recalculee_sur_le_cache(env):
    _radar_obs(env, 19)
    maintenant = datetime.now(timezone.utc)
    assert S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]["perime"] is False
    plus_tard = S.lire_sources(["radar"], _ctx(env, maintenant + timedelta(minutes=2)))["radar"]
    assert plus_tard["perime"] is True
    assert plus_tard["lu_a"] == meteo._iso_utc(maintenant.replace(microsecond=0))


def _piaf(db, maintenant, age_min, echeances=(5, 60, 240)):
    """Run PIAF calcule il y a `age_min` ; echeances comptees depuis le run."""
    run = maintenant.replace(tzinfo=None, microsecond=0) - timedelta(minutes=age_min)
    db["meteo_grilles"].insert_many([
        {"flux": "piaf", "run_at": run, "echeance_min": n, "valid_at": run + timedelta(minutes=n),
         "png_path": "p%d.png" % n, "max_mmh": 1.0} for n in echeances])


def _previsions(reponse):
    return [i["echeance_min"] for i in reponse["donnees"]["images"] if i["flux"] == "prevision"]


@pytest.mark.parametrize("age,attendu,mention", [
    (29, [60, 240], None),           # +5 min est deja passee
    (31, [], "prévision indisponible"),
    (180, [], "prévision indisponible")])
def test_radar_prevision_selon_l_age_du_run(env, age, attendu, mention):
    maintenant = datetime.now(timezone.utc)
    _radar_obs(env, 2)
    _piaf(env, maintenant, age)
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert _previsions(r) == attendu and r["mention"] == mention
    assert r["perime"] is False and r["donnees"]["images"][0]["flux"] == "observation"


def test_radar_prevision_retiree_depuis_le_cache(env):
    maintenant = datetime.now(timezone.utc)
    _radar_obs(env, 2)
    _piaf(env, maintenant, 29.5, echeances=(30, 60))
    lire = lambda s: S.lire_sources(["radar"], _ctx(env, maintenant + timedelta(seconds=s)))["radar"]
    assert _previsions(lire(0)) == [30, 60]      # +30 : dans 30 s
    assert _previsions(lire(40)) == []           # le run a passe 30 min
    assert lire(40)["mention"] == "prévision indisponible"


def test_radar_mentions_cumulees(c):
    r = _lire(c, "radar")["sources"]["radar"]
    assert r["mention"] == "aucune observation radar ; prévision indisponible"


def test_sequence_radar_reponse_identique(env, c, monkeypatch):
    """Caracterisation de /api/meteo/radar/sequence, octet pour octet."""
    fige = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)

    class Horloge(datetime):
        @classmethod
        def now(cls, tz=None):
            return fige

    monkeypatch.setattr(meteo, "datetime", Horloge)
    base = datetime(2026, 7, 15, 12, 0)
    bbox = {"west": 0.0, "south": 47.5, "east": 0.5, "north": 48.2}
    env["meteo_grilles"].insert_many(
        [{"flux": "obs_lame_eau", "valid_at": base - timedelta(minutes=m), "png_path": "o%d.png" % m,
          "max_mmh": 0.5, "bbox": bbox, "valeurs": b"x"} for m in (90, 10, 5)]
        + [{"flux": "piaf", "run_at": base, "echeance_min": m, "valid_at": base + timedelta(minutes=m),
            "png_path": "p%d.png" % m, "max_mmh": 1.0, "bbox": bbox} for m in (10, 5)])

    def obs(h, m):
        return {"flux": "observation", "valid_at": "2026-07-15T%s:00Z" % h,
                "url": "/static/meteo/radar/o%d.png" % m, "max_mmh": 0.5}

    def prev(h, m):
        return {"flux": "prevision", "valid_at": "2026-07-15T%s:00Z" % h, "echeance_min": m,
                "url": "/static/meteo/radar/p%d.png" % m, "max_mmh": 1.0}

    images = [obs("11:50", 10), obs("11:55", 5), prev("12:05", 5), prev("12:10", 10)]
    client = A.app.test_client()
    client.set_cookie("access_token", _jeton(env, borne=False, role="manager"))
    for requete, attendu in (("", images), ("?minutes=abc", images),
                             ("?minutes=120", [obs("10:30", 90)] + images)):
        rep = client.get("/api/meteo/radar/sequence" + requete)
        assert rep.status_code == 200
        assert rep.get_data() == (json.dumps(
            {"images": attendu, "bbox": bbox, "n": len(attendu)},
            sort_keys=True, separators=(",", ":")) + "\n").encode()


# ---------------------------------------------------------------------------
# Trafic
# ---------------------------------------------------------------------------

def test_temps_acces_pire_en_premier(env, c):
    _waze(env, routes=[_route("#I# Ouest", 700, 600), _route("#I# Nord", 1500, 300),
                       _route("#O# Sud", 400, 200), _route("#P# Parking", 9000, 100)])
    t = _lire(c, "temps_acces")["sources"]["temps_acces"]
    assert t["perime"] is False and t["releve_a"].endswith("Z")
    assert t["donnees"] == {"terrains": [
        {"terrain": "Nord", "direction": "in", "currentTime": 1500, "historicTime": 300,
         "deltaSeconds": 1200, "severity": 4},
        {"terrain": "Sud", "direction": "out", "currentTime": 400, "historicTime": 200,
         "deltaSeconds": 200, "severity": 2},
        {"terrain": "Ouest", "direction": "in", "currentTime": 700, "historicTime": 600,
         "deltaSeconds": 100, "severity": 0}]}


def test_trafic(env, c):
    accident = {"type": "ACCIDENT", "location": DANS_ZONE, "street": "D139", "city": "Le Mans",
                "pubMillis": 1784116800000}
    _waze(env, routes=[_route("#I# Ouest", 700, 600)], alertes=[
        accident, {"type": "TRAFFIC_JAM", "location": DANS_ZONE},
        {"type": "ACCIDENT", "location": {"x": 1.5, "y": 48.9}}])
    t = _lire(c, "trafic")["sources"]["trafic"]
    assert t["perime"] is False
    assert t["donnees"] == {
        "verdict": 3, "comptes": {"ACCIDENT": 1, "JAM": 1, "HAZARD": 0, "total": 2},
        "accidents": [{"rue": "D139", "ville": "Le Mans", "signale_a": "2026-07-15T12:00:00Z"}]}


@pytest.mark.parametrize("routes_s,alertes_s,perime", [
    (10, 600, True), (600, 10, True), (10, 320, True), (320, 10, True), (10, 280, False)])
def test_trafic_perime_sur_la_plus_ancienne(env, c, routes_s, alertes_s, perime):
    _waze(env, age_routes_s=routes_s, age_alertes_s=alertes_s)
    t = _lire(c, "trafic")["sources"]["trafic"]
    assert t["perime"] is perime
    ecart = datetime.now(timezone.utc) - datetime.fromisoformat(t["releve_a"].replace("Z", "+00:00"))
    assert abs(ecart.total_seconds() - max(routes_s, alertes_s)) < 30
    a = _lire(c, "temps_acces")["sources"]["temps_acces"]
    assert a["perime"] is (routes_s > 300)
    assert S.TRAFIC_LIMITE_S is traffic.MONGO_MAX_AGE_SECONDS


@pytest.mark.parametrize("absente,sources", [
    ("waze_trafic", ["temps_acces", "trafic"]), ("waze_alerts", ["trafic"])])
def test_trafic_sans_releve_indisponible(env, c, absente, sources):
    _waze(env)
    env[absente].delete_many({})
    d = _lire(c, *sources)["sources"]
    assert [d[i]["erreur"] for i in sources] == ["indisponible"] * len(sources)
