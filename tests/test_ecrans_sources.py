"""Ecrans personnalises : registre des sources (ecrans_sources.py), droits, cache,
fraicheur et route GET /api/ecrans/donnees, contre un MongoDB local jetable."""
import json
import sys
import threading
import time
import zlib
from array import array
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from bson import ObjectId

import anoloc
import app as A
import detection
import live_frequentation as lf
import ecrans_perso as E
import ecrans_sources as S
import meteo
import meteo_etat
import portes_etat
import presents_etat
import terrains_fill
import traffic
from test_afficheur_tv import _jeton, env  # noqa: F401  (fixture)

TOUTES = ["meteo", "pluie_vent", "radar", "portes", "presents", "parkings", "temps_acces",
          "trafic", "fiches", "intrusions", "timeline", "balises"]
# Toutes sauf « intrusions », reservee au role manager
SANS_MANAGER = [i for i in TOUTES if i != "intrusions"]
ACCES = ["portes", "presents", "parkings"]
# Un point dans le geofence du mur trafic
DANS_ZONE = {"x": 0.223, "y": 47.938}


@pytest.fixture(autouse=True)
def _cache_vide():
    def vider():
        S.vider_cache()
        # Caches de module, indexes sans le nom de la base
        portes_etat.clear_cache()
        portes_etat._SECU_CACHE.clear()
        portes_etat._ACCUEIL_CACHE.clear()
        presents_etat._BASELINE_CACHE.clear()
    vider()
    yield
    vider()


@pytest.fixture(autouse=True)
def _base_balises(env, monkeypatch):
    """anoloc ouvre sa propre connexion : la visibilite des groupes doit lire
    la base jetable."""
    monkeypatch.setattr(anoloc, "_mongo_db", env)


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


EMPRISE = {"west": 0.0, "south": 47.5, "east": 0.5, "north": 48.2}


def _radar_obs(db, age_min):
    db["meteo_grilles"].insert_one({
        "flux": "obs_lame_eau", "valid_at": _utc() - timedelta(minutes=age_min),
        "png_path": "obs_%d.png" % age_min, "max_mmh": 1.5,
        "bbox": EMPRISE})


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
    assert set(S.SOURCES) == set(E.BLOCS)
    assert [s.rythme_s for s in S.SOURCES.values()] == [60, 60, 60, 60, 30, 30, 30, 30,
                                                        15, 10, 60, 10]
    assert all(ident == source.id for ident, source in S.SOURCES.items())


def test_forme_de_la_reponse(env):
    c = _client(env, role="manager")
    _radar_obs(env, 1)
    _waze(env)
    d = _lire(c, *TOUTES)
    assert set(d) == {"event", "year", "maintenant", "sources"}
    assert (d["event"], type(d["year"])) == ("SAISON", int) and d["maintenant"].endswith("Z")
    assert list(sorted(d["sources"])) == sorted(TOUTES)
    for ident, s in d["sources"].items():
        assert set(s) == {"ok", "releve_a", "lu_a", "limite_s", "perime", "mention", "rythme_s",
                          "donnees"}, ident
        assert s["ok"] is True, ident
        assert s["lu_a"].endswith("Z") and s["rythme_s"] == S.SOURCES[ident].rythme_s
    # Le navigateur juge l'age de la mesure avec la limite du serveur
    assert {i: s["limite_s"] for i, s in d["sources"].items() if s["limite_s"] is not None} == {
        "radar": 1200, "temps_acces": 300, "trafic": 300}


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
    ("widget-counters", {"presents"}),
    ("widget-comms", {"fiches"}),
    ("timeline-main", {"timeline"}),
])
def test_droit_par_bloc(env, c, bloc, sources):
    _droits(bloc)
    sources = sources | {"portes", "parkings", "balises"}    # soumises aux pages, ici ouvertes
    assert S.blocs_autorises({"email": "inconnu@test", "app_role": "user"}) == sources
    assert [b["id"] for b in c.get("/api/ecrans").get_json()["catalogue"]] \
        == [i for i in E.BLOCS if i in sources]


def test_catalogue_liste_ordonnee(c):
    catalogue = c.get("/api/ecrans").get_json()["catalogue"]
    assert catalogue == [dict(id=i, **E.BLOCS[i]) for i in SANS_MANAGER]


def test_bloc_sans_source(env, c, monkeypatch):
    monkeypatch.delitem(S.SOURCES, "fiches")
    assert _lire(c, "fiches")["sources"]["fiches"]["erreur"] == "source_inconnue"
    rep = c.post("/api/ecrans", json={"nom": "x", "type": "tele", "version": 0, "blocs": [
        {"bloc": "fiches", "x": 0, "y": 0, "w": 3, "h": 2}]})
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
    lire("d")                             # expirees, mais encore servables
    assert [k[-1] for k in S._cache] == ["a", "b", "c", "d"]
    monkeypatch.setattr(S.time, "monotonic", lambda: horloge + 60 * S.SERVI_MAX_RYTHMES + 1)
    lire("e")
    assert [k[-1] for k in S._cache] == ["d", "e"] and [k[-1] for k in S._verrous] == ["d", "e"]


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

    monkeypatch.setattr(S, "ATTENTE_REQUETE_S", 0.05)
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


class _Recalcul:
    """Source « meteo » de 60 s lue une fois, puis expiree, dont le recalcul est
    retenu dans un autre fil : `avancer` deplace l'horloge du cache."""

    def __init__(self, env, monkeypatch, autorise=lambda p, droits: True, **resultat):
        self.env, self.appels, self.decalage, self.panne = env, 0, 0, False
        self.lance, self.fini = threading.Event(), threading.Event()
        self.t0 = datetime(2026, 7, 15, 12, 0, tzinfo=timezone.utc)
        reelle = time.monotonic
        monkeypatch.setattr(S.time, "monotonic", lambda: reelle() + self.decalage)
        monkeypatch.setattr(S, "ATTENTE_REQUETE_S", 0.05)

        def lire(ctx):
            self.appels += 1
            n = self.appels
            if n > 1:
                self.lance.set()
                assert self.fini.wait(5)
            if self.panne:
                raise RuntimeError("panne")
            return {**_fixe({"n": n}), **resultat}

        monkeypatch.setitem(S.SOURCES, "meteo", S.Source("meteo", lire, autorise, 60))
        assert self.lire()["donnees"] == {"n": 1}

    def lire(self, **payload):
        ctx = S.Contexte(self.env, payload, "SAISON", 2026,
                         self.t0 + timedelta(seconds=self.decalage))
        return S.lire_sources(["meteo"], ctx)["meteo"]

    def lancer(self):
        self.lance.clear()
        self.fini.clear()
        self.recu = []
        self.fil = threading.Thread(target=lambda: self.recu.append(self.lire()))
        self.fil.start()
        assert self.lance.wait(5)

    def finir(self):
        self.fini.set()
        self.fil.join()
        return self.recu[0]


def test_entree_expiree_servie_pendant_le_recalcul(env, monkeypatch):
    """Une seule requete recalcule ; les autres recoivent aussitot l'ancienne
    lecture, avec sa vraie heure et sa fraicheur rejugee."""
    releve = datetime(2026, 7, 15, 11, 59, tzinfo=timezone.utc)
    r = _Recalcul(env, monkeypatch, releve_a=releve, limite_s=100,
                  actualiser=lambda m: {"mention": m.strftime("%H:%M:%S")})
    monkeypatch.setattr(S, "ATTENTE_REQUETE_S", 5)
    r.decalage = 61
    r.lancer()
    debut = time.monotonic()
    ancienne = [r.lire() for _ in range(3)]
    assert time.monotonic() - debut < 2 and r.appels == 2
    for s in ancienne:
        assert (s["ok"], s["donnees"], s["lu_a"], s["releve_a"]) == (
            True, {"n": 1}, "2026-07-15T12:00:00Z", "2026-07-15T11:59:00Z")
        assert (s["mention"], s["perime"]) == ("12:01:01", True)    # 121 s pour 100
    neuve = r.finir()
    assert (neuve["donnees"], neuve["lu_a"]) == ({"n": 2}, "2026-07-15T12:01:01Z")
    assert r.lire()["donnees"] == {"n": 2} and r.appels == 2


def test_entree_trop_ancienne_jamais_servie(env, monkeypatch):
    r = _Recalcul(env, monkeypatch)
    r.decalage = 60 * S.SERVI_MAX_RYTHMES + 1
    r.lancer()
    s = r.lire()
    assert s["erreur"] == "indisponible" and "donnees" not in s
    assert r.finir()["ok"] is True


def test_source_en_panne_ne_sert_plus_son_ancienne_entree(env, monkeypatch):
    r = _Recalcul(env, monkeypatch)
    r.decalage, r.panne = 61, True
    r.lancer()
    assert r.finir()["erreur"] == "indisponible"
    r.lancer()                            # nouvel essai, toujours en panne
    assert r.lire()["erreur"] == "indisponible"
    assert r.finir()["erreur"] == "indisponible"
    r.panne = False
    assert r.lire()["ok"] is True


def test_droit_verifie_avant_l_entree_expiree(env, monkeypatch):
    r = _Recalcul(env, monkeypatch, autorise=lambda p, droits: not p.get("refuse"))
    r.decalage = 61
    r.lancer()
    s = r.lire(refuse=True)
    assert s["erreur"] == "non_autorise" and "donnees" not in s
    assert r.lire()["ok"] is True
    r.finir()


def test_attente_totale_bornee_par_requete(env, monkeypatch):
    """Le delai vaut pour la requete entiere, pas pour chacune de ses sources ;
    une source libre est encore lue une fois le delai epuise."""
    assert S.ATTENTE_REQUETE_S <= 3
    monkeypatch.setattr(S, "ATTENTE_REQUETE_S", 0.3)
    lentes, fini = ["meteo", "pluie_vent", "radar", "portes", "presents", "parkings"], threading.Event()
    lances = []

    def lente(ctx):
        lances.append(1)
        fini.wait(5)
        return _fixe()

    for ident in lentes:
        monkeypatch.setitem(S.SOURCES, ident, S.Source(ident, lente, lambda p, droits: True, 60))
    monkeypatch.setitem(S.SOURCES, "trafic", S.Source(
        "trafic", lambda ctx: _fixe(), lambda p, droits: True, 60))
    lire = lambda ids: S.lire_sources(ids, _ctx(env, datetime.now(timezone.utc)))
    fils = [threading.Thread(target=lire, args=([ident],)) for ident in lentes]
    for f in fils:
        f.start()
    limite = time.monotonic() + 5
    while len(lances) < len(lentes) and time.monotonic() < limite:
        time.sleep(0.005)
    debut = time.monotonic()
    d = lire(lentes + ["trafic"])
    duree = time.monotonic() - debut
    fini.set()
    for f in fils:
        f.join()
    assert [d[i]["erreur"] for i in lentes] == ["indisponible"] * 6 and d["trafic"]["ok"] is True
    assert 0.25 < duree < 0.9             # 1,8 s si chaque source avait son delai


def test_droits_lus_une_fois_par_requete(env, c, monkeypatch):
    appels = []
    reel = A.get_user_allowed_blocks
    pages, reel_pages = [], A._user_allowed_pages
    monkeypatch.setattr(A, "get_user_allowed_blocks", lambda p: appels.append(1) or reel(p))
    monkeypatch.setattr(A, "_user_allowed_pages", lambda p: pages.append(1) or reel_pages(p))
    _lire(c, *TOUTES)
    assert len(appels) == len(pages) == 1
    _lire(c, *TOUTES)                     # relus a la requete suivante, cache chaud
    assert len(appels) == len(pages) == 2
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
    assert d["meteo"]["mention"] == "prévision indisponible"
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


def test_radar_observation_sans_couverture(env, c):
    """Mosaique vide de la collecte (couverture 0 %, max 0) : une absence de
    mesure, et non une absence de pluie."""
    _radar_obs(env, 25)
    maintenant = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    env["meteo_grilles"].update_many({}, {"$set": {"couverture_pct": 100.0}})
    env["meteo_grilles"].insert_many([
        {"flux": "obs_lame_eau", "valid_at": maintenant - timedelta(minutes=age), "png_path": "o%d.png" % age,
         "max_mmh": 0.0, "bbox": EMPRISE, "couverture_pct": 0.0} for age in (8, 3)])
    r = _lire(c, "radar")["sources"]["radar"]
    assert [i["couverture_pct"] for i in r["donnees"]["images"]] == [100.0]
    assert r["perime"] is True               # la derniere vraie mesure a 25 min


def test_radar_couverture_partielle_ou_inconnue(env, c):
    _radar_obs(env, 8)
    maintenant = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    env["meteo_grilles"].insert_one({"flux": "obs_lame_eau", "valid_at": maintenant - timedelta(minutes=3),
                                     "png_path": "o.png", "max_mmh": 0.0, "bbox": EMPRISE, "couverture_pct": 62.5})
    r = _lire(c, "radar")["sources"]["radar"]
    assert [i["couverture_pct"] for i in r["donnees"]["images"]] == [None, 62.5]
    assert r["perime"] is False


def test_peremption_recalculee_sur_le_cache(env):
    _radar_obs(env, 19)
    maintenant = datetime.now(timezone.utc)
    assert S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]["perime"] is False
    plus_tard = S.lire_sources(["radar"], _ctx(env, maintenant + timedelta(minutes=2)))["radar"]
    assert plus_tard["perime"] is True
    assert plus_tard["lu_a"] == meteo._iso_utc(maintenant.replace(microsecond=0))


def _piaf(db, maintenant, age_min, echeances=(5, 60, 240), **plus):
    """Run PIAF calcule il y a `age_min` ; echeances comptees depuis le run."""
    run = maintenant.replace(tzinfo=None, microsecond=0) - timedelta(minutes=age_min)
    db["meteo_grilles"].insert_many([
        {"flux": "piaf", "run_at": run, "echeance_min": n, "valid_at": run + timedelta(minutes=n),
         "png_path": "p%d.png" % n, "max_mmh": 1.0, "bbox": EMPRISE, **plus} for n in echeances])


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


ANCIENNE = {"west": -0.2, "south": 47.6, "east": 0.6, "north": 48.3}


def _obs_emprise(db, maintenant, emprises, **plus):
    """{age en min: emprise}, relevees 2 min apres l'heure de validite."""
    m = maintenant.replace(tzinfo=None, microsecond=0)
    db["meteo_grilles"].insert_many([
        {"flux": "obs_lame_eau", "valid_at": m - timedelta(minutes=age), "bbox": bbox,
         "fetched_at": m - timedelta(minutes=age - 2), "png_path": "o%d.png" % age,
         "max_mmh": 0.0, "couverture_pct": 100.0, **plus} for age, bbox in emprises.items()])


def _montrees(reponse):
    return [i["url"].rsplit("/", 1)[1] for i in reponse["donnees"]["images"]]


def test_radar_emprise_de_la_grille_la_plus_recente(env):
    """L'emprise de la collecte a change il y a longtemps : la plus vieille grille
    en base garde l'ancienne, sur laquelle les images seraient etirees."""
    maintenant = datetime.now(timezone.utc)
    _obs_emprise(env, maintenant, {5000: ANCIENNE, 8: EMPRISE, 3: EMPRISE})
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert r["donnees"]["bbox"] == EMPRISE and _montrees(r) == ["o8.png", "o3.png"]
    assert all("bbox" not in i and "_id" not in i for i in r["donnees"]["images"])


def test_radar_heure_de_transition(env):
    """Ancienne et nouvelle emprises dans la meme fenetre, prevision encore a
    l'ancienne : ses echeances sont dans l'avenir, mais elle a ete relevee avant."""
    maintenant = datetime.now(timezone.utc)
    _obs_emprise(env, maintenant, {13: ANCIENNE, 8: ANCIENNE, 3: EMPRISE})
    _piaf(env, maintenant, 10, bbox=ANCIENNE, fetched_at=_utc() - timedelta(minutes=5))
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert r["donnees"]["bbox"] == EMPRISE and _montrees(r) == ["o3.png"]
    assert r["mention"] == "prévision indisponible"
    assert r["perime"] is False


def test_radar_transition_commencee_par_la_prevision(env):
    """Seule la prevision est a la nouvelle emprise : plus aucune observation
    montrable, et releve_a n'annonce pas celle qui vient d'etre ecartee."""
    maintenant = datetime.now(timezone.utc)
    _obs_emprise(env, maintenant, {8: ANCIENNE, 3: ANCIENNE})
    _piaf(env, maintenant, 6, echeances=(30,), fetched_at=_utc())
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert r["donnees"]["bbox"] == EMPRISE and _montrees(r) == ["p30.png"]
    assert r["releve_a"] is None and r["perime"] is True
    assert r["mention"] == "aucune observation radar"


def test_radar_releve_a_de_la_meme_emprise(env):
    """La derniere observation sortie de la fenetre reste annoncee, a la bonne emprise."""
    maintenant = datetime.now(timezone.utc)
    _obs_emprise(env, maintenant, {90: EMPRISE, 3: ANCIENNE})
    _piaf(env, maintenant, 6, echeances=(30,), fetched_at=_utc())
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert r["releve_a"] == meteo._iso_utc(maintenant.replace(microsecond=0) - timedelta(minutes=90))
    assert r["perime"] is True


def test_radar_mosaique_vide_ne_fixe_pas_l_emprise(env):
    maintenant = datetime.now(timezone.utc)
    _obs_emprise(env, maintenant, {8: EMPRISE})
    _obs_emprise(env, maintenant, {3: ANCIENNE}, couverture_pct=0.0)
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert r["donnees"]["bbox"] == EMPRISE and _montrees(r) == ["o8.png"]


def test_radar_image_sans_emprise_ecartee(env):
    maintenant = datetime.now(timezone.utc)
    _obs_emprise(env, maintenant, {8: EMPRISE, 3: None})
    assert _montrees(S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]) == ["o8.png"]


def _valeurs(manquants, nx=12, ny=12):
    """Grille compressee de collecte_piaf.py ; bord toujours absent."""
    points = [0.0 if 0 < i % nx < nx - 1 and 0 < i // nx < ny - 1 else -1.0 for i in range(nx * ny)]
    for x, y in manquants:
        points[y * nx + x] = -1.0
    return {"valeurs": zlib.compress(array("f", points).tobytes()), "nx": nx, "ny": ny}


@pytest.mark.parametrize("grille,attendu", [
    (_valeurs([]), [100.0]),                                           # le bord seul
    (_valeurs([(5, 5)]), [99.0]),
    (_valeurs([(x, y) for x in range(12) for y in range(12)]), []),    # aucune mesure : ecartee
    ({}, [None]), ({"valeurs": b"abime", "nx": 12, "ny": 12}, [None]),
    ({**_valeurs([]), "nx": 13}, [None])])
def test_radar_couverture_des_previsions(env, grille, attendu):
    maintenant = datetime.now(timezone.utc)
    _piaf(env, maintenant, 6, echeances=(30,), **grille)
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert [i["couverture_pct"] for i in r["donnees"]["images"]] == attendu


def test_radar_couverture_jamais_arrondie_a_100(env):
    maintenant = datetime.now(timezone.utc)
    _piaf(env, maintenant, 6, echeances=(30,), **_valeurs([(50, 50)], nx=102, ny=102))
    r = S.lire_sources(["radar"], _ctx(env, maintenant))["radar"]
    assert r["donnees"]["images"][0]["couverture_pct"] == 99.9


def test_radar_grilles_lues_une_fois_par_run(env, monkeypatch):
    lues = []
    monkeypatch.setattr(S, "_couverture_grille", lambda d: lues.append(d["_id"]) or 100.0)
    maintenant = datetime.now(timezone.utc)
    _piaf(env, maintenant, 6, echeances=(30, 45), fetched_at=_utc())
    for _ in range(3):
        S.vider_cache()
        S.lire_sources(["radar"], _ctx(env, maintenant))
    assert len(lues) == 2
    env["meteo_grilles"].update_one({"echeance_min": 45}, {"$set": {"fetched_at": _utc() + timedelta(minutes=1)}})
    S.vider_cache()
    S.lire_sources(["radar"], _ctx(env, maintenant))
    assert len(lues) == 3                    # grille recollectee : relue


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
                "url": "/static/meteo/radar/o%d.png" % m, "max_mmh": 0.5, "bbox": bbox}

    def prev(h, m):
        return {"flux": "prevision", "valid_at": "2026-07-15T%s:00Z" % h, "echeance_min": m,
                "url": "/static/meteo/radar/p%d.png" % m, "max_mmh": 1.0, "bbox": bbox}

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
    # Zone de collecte changee : chaque image garde l'emprise de sa grille, et
    # une grille sans emprise n'est pas servie
    env["meteo_grilles"].insert_many([
        {"flux": "obs_lame_eau", "valid_at": base, "png_path": "o0.png", "max_mmh": 0.5, "bbox": ANCIENNE},
        {"flux": "obs_lame_eau", "valid_at": base, "png_path": "sans.png", "max_mmh": 0.5}])
    rendu = client.get("/api/meteo/radar/sequence").get_json()
    assert [i["bbox"] for i in rendu["images"]] == [bbox, bbox, ANCIENNE, bbox, bbox]
    assert rendu["bbox"] == bbox and rendu["n"] == 5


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
         "deltaSeconds": 1200, "partiel": False, "severity": 4},
        {"terrain": "Sud", "direction": "out", "currentTime": 400, "historicTime": 200,
         "deltaSeconds": 200, "partiel": False, "severity": 2},
        {"terrain": "Ouest", "direction": "in", "currentTime": 700, "historicTime": 600,
         "deltaSeconds": 100, "partiel": False, "severity": 0}]}


def test_temps_acces_troncon_sans_mesure(env, c):
    _waze(env, routes=[_route("#I# Ouest", 700, 600), _route("#I2# Ouest", 0, 900)])
    t = _lire(c, "temps_acces")["sources"]["temps_acces"]["donnees"]["terrains"][0]
    assert (t["currentTime"], t["historicTime"], t["partiel"]) == (700, 600, True)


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
        "axes": {"suivis": 1, "evalues": 1},
        "accidents": [{"rue": "D139", "ville": "Le Mans", "signale_a": "2026-07-15T12:00:00Z"}]}


def test_trafic_axes_non_evaluables(env, c):
    """Sans temps habituel ou sans temps releve, un axe vaut 0 pour le verdict
    sans etre fluide pour autant : le bloc doit pouvoir le dire."""
    _waze(env, routes=[_route("#I# Ouest", 700, 0), _route("#O# Sud", 0, 300),
                       _route("#P# Expo", 200, 180), _route("autre", 200, 180)])
    d = _lire(c, "trafic")["sources"]["trafic"]["donnees"]
    assert d["verdict"] == 0 and d["axes"] == {"suivis": 3, "evalues": 1}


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


# ---------------------------------------------------------------------------
# Controle d'acces : portes, presents, parkings
# ---------------------------------------------------------------------------

EPREUVE = "24H AUTOS"
# 14 h a Paris (UTC+2)
MIDI = datetime(2026, 6, 13, 12, 0, tzinfo=timezone.utc)
HORS_DIRECT = ({"direct": False}, "pas de contrôle d'accès en cours")
PORTES_INDISPONIBLES = ({"direct": True, "totaux": None, "alertes": None, "portes": None},
                        "données des portes indisponibles")


def _releve(db, lieu, age_min, current="1200", maintenant=MIDI, **kw):
    db["data_access"].insert_one(dict(
        {"requested_location_id": lieu, "requested_location_type": "Area", "current": current,
         "entries": "5000", "timestamp": maintenant.replace(tzinfo=None) - timedelta(minutes=age_min)},
        **kw))


def _acces(db, evenement=EPREUVE, age_min=2, locations=(("1", "ENCEINTE GENERALE"),), **releve):
    """Live-controle regle sur `evenement`, un releve par compteur."""
    db["data_access"].insert_one({
        "_id": "___GLOBAL___", "evenement": evenement, "compteur_principal_id": locations[0][0],
        "activation_timestamp": MIDI.replace(tzinfo=None) - timedelta(days=1),
        "locations_selectionnees": [{"id": i, "type": "Area", "name": n} for i, n in locations]})
    for lieu, _nom in locations:
        if age_min is not None:
            _releve(db, lieu, age_min, **releve)


def _passages(db, tranche, entrees=150, porte="PORTE NORD"):
    """Une tranche 5 min ; `tranche` en heure de Paris."""
    db["hsh_transactions_agg"].insert_one({
        "evenement": EPREUVE, "tranche": tranche.replace(tzinfo=timezone.utc),
        "checkpoint_id": "cp1", "checkpoint_name": "TRI-1", "gate_name": porte,
        "entrees": entrees, "sorties": 0, "entrees_valides": entrees, "sorties_valides": 0})


def _parametrage(db, **data):
    db["parametrages"].insert_one({
        "event": EPREUVE, "year": "2026", "data": dict({"race": "2026-06-13T16:00:00"}, **data),
        "tickets": {"products": {"P": {"ventes": 100}, "Q": {"ventes": 9000}}}})


def _acces_lire(db, *ids, maintenant=MIDI, event=EPREUVE):
    ctx = S.Contexte(db, {"is_super_admin": True}, event, 2026, maintenant)
    return S.lire_sources(list(ids) or ACCES, ctx)


def test_acces_regle_sur_une_autre_epreuve(env):
    _acces(env, evenement="24H MOTOS")
    _parametrage(env)
    _passages(env, datetime(2026, 6, 13, 13, 55))
    for ident, s in _acces_lire(env).items():
        assert s["ok"] is True, ident
        assert (s["donnees"], s["mention"]) == HORS_DIRECT, ident
        assert (s["releve_a"], s["perime"]) == (None, False), ident


def test_portes_champs_du_bloc_seulement(env):
    _acces(env)
    _parametrage(env)
    for m in (45, 50, 55):
        _passages(env, datetime(2026, 6, 13, 13, m))
    s = _acces_lire(env, "portes")["portes"]
    d = s["donnees"]
    assert set(d) == {"direct", "totaux", "alertes", "portes"} and d["direct"] is True
    assert d["portes"] == [{"porte": "PORTE NORD", "mode": "entree", "niveau": "saturation",
                            "charge": 2.0, "debit": {"entree": 1800, "sortie": 0}, "fermee": False}]
    assert d["totaux"]["debit_entree"] == 1800 and d["totaux"]["portes_actives"] == 1
    assert [a["porte"] for a in d["alertes"]][:1] == ["PORTE NORD"]
    texte = json.dumps(s)
    for interdit in ('"presents"', '"series"', '"fiches"', '"vignettes"'):
        assert interdit not in texte


def test_portes_sans_donnee_inconnu_et_non_zero(env):
    _acces(env)
    _parametrage(env)
    s = _acces_lire(env, "portes")["portes"]
    assert s["donnees"] == {"direct": True, "totaux": None, "alertes": None, "portes": None}
    assert s["mention"] == "données des portes indisponibles"


def test_portes_en_direct_active_au_montage(env):
    """Controle d'acces active 30 j avant la course, jamais reactive."""
    _acces(env)
    env["data_access"].update_one({"_id": "___GLOBAL___"}, {"$set": {
        "activation_timestamp": datetime(2026, 5, 14)}})
    _parametrage(env)
    _passages(env, datetime(2026, 6, 13, 13, 55))
    s = _acces_lire(env, "portes")["portes"]
    assert [p["porte"] for p in s["donnees"]["portes"]] == ["PORTE NORD"]


def test_portes_archive_jamais_servie_comme_direct(env):
    """Garde passee (activation absente) mais portes_etat sans direct : l'archive
    n'est pas servie comme du direct."""
    _acces(env)
    env["data_access"].update_one({"_id": "___GLOBAL___"}, {"$set": {
        "activation_timestamp": None}})
    _parametrage(env)
    env["hsh_archive_tx_" + lf.archive_tag(EPREUVE, 2026)].insert_one({
        "tranche": datetime(2026, 6, 13, 13, 0, tzinfo=timezone.utc), "checkpoint_id": "cp1",
        "gate_name": "PORTE NORD", "entrees": 10, "sorties": 0})
    s = _acces_lire(env, "portes")["portes"]
    assert (s["donnees"], s["mention"]) == PORTES_INDISPONIBLES


@pytest.mark.parametrize("age,perime", [(2, False), (11, True)])
def test_nuit_sans_passage(env, age, perime):
    """Derniere tranche de 3 h : c'est le compteur qui dit si la collecte vit."""
    _acces(env, age_min=age)
    _parametrage(env)
    _passages(env, datetime(2026, 6, 13, 11, 0))
    d = _acces_lire(env, "portes", "presents")
    for ident, s in d.items():
        assert s["ok"] is True and s["perime"] is perime, ident
        assert s["releve_a"] == meteo._iso_utc(MIDI - timedelta(minutes=age)), ident


def test_sans_aucun_releve(env):
    _acces(env, age_min=None)
    _parametrage(env)
    _passages(env, datetime(2026, 6, 13, 13, 55))
    d = _acces_lire(env, "portes", "presents")
    for ident, s in d.items():
        assert s["perime"] is True and s["releve_a"] is None, ident
        assert s["mention"] == "aucun relevé du compteur", ident
    assert d["presents"]["donnees"] == {"direct": True, "valeur": None, "maximum": None}


@pytest.mark.parametrize("current,limite,valeur,maximum", [
    ("1200", "150000", 1200, 150000), ("1200", "0", 1200, None), ("0", None, 0, None),
    ("N/A", "-1", None, None), ("", "", None, None)])
def test_presents_valeur_et_maximum(env, current, limite, valeur, maximum):
    _acces(env, current=current, upper_limit=limite)
    s = _acces_lire(env, "presents")["presents"]
    assert s["donnees"] == {"direct": True, "valeur": valeur, "maximum": maximum}


def test_presents_vehicules_retires(env):
    """Le meme calcul que l'accueil (presents_etat)."""
    _acces(env, current="1200")
    env["data_access"].update_one({"_id": "___GLOBAL___"}, {"$set": {
        "corrections_compteurs": {"1": 100}}})
    env["hsh_structure"].insert_one({"location_type": "Checkpoint", "location_id": "v1",
                                     "parent_area": {"id": "1"}})
    env["hsh_transactions_agg"].insert_one({
        "checkpoint_id": "v1", "tranche": datetime(2026, 6, 13, 9, 0, tzinfo=timezone.utc),
        "entrees_vehicules": 70, "sorties_vehicules": 20})
    assert _acces_lire(env, "presents")["presents"]["donnees"]["valeur"] == 1050


def _terrains(db, *terrains, **acces):
    """terrains : (nom, cle, capacite, presents)."""
    locations = [("1", "ENCEINTE GENERALE")] + [
        (str(10 + n), t[0]) for n, t in enumerate(terrains) if t[3] is not None]
    _acces(db, locations=locations, age_min=None, **acces)
    for n, (_nom, _cle, _cap, presents) in enumerate(terrains):
        if presents is not None:
            _releve(db, str(10 + n), 2 + n, current=str(presents))
    data = {"parkingsHoraires": [], "campingsHoraires": []}
    for n, (nom, cle, capacite, _p) in enumerate(terrains):
        data[cle].append({"id": n, "name": nom, "capacite": capacite,
                          "ticketing": [{"product": "Q" if nom == "BLEU" else "P"}]})
    _parametrage(db, **data)


def test_parkings_tries_par_occupation_sans_vente(env):
    # Les ventes rangeraient BLEU (9000) apres les autres : ordre par occupation
    _terrains(env, ("VERT", "parkingsHoraires", 100, 79), ("ROUGE", "campingsHoraires", 100, 95),
              ("BLEU", "parkingsHoraires", 100, 80), ("GRIS", "parkingsHoraires", 0, 500),
              ("NOIR", "campingsHoraires", 200, None))
    s = _acces_lire(env, "parkings")["parkings"]
    def t(nom, genre, occupe, capacite, taux, niveau, age):
        return {"nom": nom, "type": genre, "occupe": occupe, "capacite": capacite, "taux": taux,
                "niveau": niveau, "perime": age is None,
                "releve_a": None if age is None else meteo._iso_utc(MIDI - timedelta(minutes=age))}

    assert s["donnees"] == {"direct": True, "terrains": [
        t("ROUGE", "camping", 95, 100, 95, "critique", 3),
        t("BLEU", "parking", 80, 100, 80, "vigilance", 4),
        t("VERT", "parking", 79, 100, 79, "normal", 2),
        t("GRIS", "parking", 500, None, None, None, 5),
        t("NOIR", "camping", None, 200, None, None, None)]}
    # Le releve le plus recent des terrains
    assert s["releve_a"] == meteo._iso_utc(MIDI - timedelta(minutes=2)) and s["perime"] is False
    plus_tard = _acces_lire(env, "parkings", maintenant=MIDI + timedelta(minutes=9))["parkings"]
    assert plus_tard["perime"] is True


def test_parkings_sans_releve(env):
    _terrains(env, ("VERT", "parkingsHoraires", 100, None))
    s = _acces_lire(env, "parkings")["parkings"]
    assert s["perime"] is True and s["releve_a"] is None
    assert s["mention"] == "aucun relevé des parkings"
    assert s["donnees"]["terrains"][0]["occupe"] is None
    assert s["donnees"]["terrains"][0]["perime"] is True


@pytest.mark.parametrize("pages,sources", [
    (["portes"], {"portes"}), (["parkings"], {"parkings"}), (["cockpit"], set())])
def test_droit_par_page_avec_cache_chaud(env, c, pages, sources):
    _droits("widget-counters")
    avant = _lire(c, *ACCES)["sources"]
    assert all(s["ok"] for s in avant.values())
    A.COL_GROUPS.update_one({"name": A.DEFAULT_GROUP_NAME}, {"$set": {"allowed_pages": pages}})
    d = _lire(c, *ACCES)["sources"]
    for ident in ("portes", "parkings"):
        if ident in sources:
            assert d[ident]["ok"] is True
        else:
            assert d[ident]["erreur"] == "non_autorise" and "donnees" not in d[ident]
    assert d["presents"]["ok"] is True


# -- Edition du live-controle ----------------------------------------------

def _edition(db, activation, evenement=EPREUVE):
    _terrains(db, ("VERT", "parkingsHoraires", 100, 50), evenement=evenement)
    db["data_access"].update_one({"_id": "___GLOBAL___"},
                                 {"$set": {"activation_timestamp": activation}})
    _releve(db, "1", 2)


def test_meme_nom_edition_precedente(env):
    """Live-controle reste regle sur le meme nom depuis l'an dernier."""
    _edition(env, datetime(2025, 6, 12, 8, 0))
    for ident, s in _acces_lire(env).items():
        assert s["ok"] is True, ident
        assert (s["donnees"], s["mention"]) == HORS_DIRECT, ident


def test_activation_absente_garde_sur_le_nom(env):
    _edition(env, None)
    d = _acces_lire(env, "presents", "parkings")
    assert [s["donnees"]["direct"] for s in d.values()] == [True, True]


def test_activation_illisible_garde_sur_le_nom(env):
    """La garde ne masque rien ; presents_etat, lui, ne sait pas calculer
    depuis cette valeur : « indisponible », pas « hors direct »."""
    _edition(env, "illisible")
    d = _acces_lire(env, "presents", "parkings")
    assert d["parkings"]["donnees"]["direct"] is True
    assert d["presents"]["erreur"] == "indisponible"


@pytest.mark.parametrize("activation", [
    datetime(2025, 8, 17, 16, 1),     # juste apres course - 300 j
    datetime(2026, 5, 14, 8, 0),      # montage, 30 j avant la course
    datetime(2026, 6, 12, 8, 0),
    datetime(2026, 6, 16, 16, 0)])    # course + 3 j
def test_edition_courante_en_direct(env, activation):
    _edition(env, activation)
    d = _acces_lire(env, "presents", "parkings")
    assert d["presents"]["donnees"] == {"direct": True, "valeur": 1200, "maximum": None}
    assert d["parkings"]["donnees"]["terrains"][0]["occupe"] == 50


@pytest.mark.parametrize("activation", [
    datetime(2025, 8, 17, 16, 0), datetime(2026, 6, 16, 16, 1)])
def test_activation_hors_edition(env, activation):
    _edition(env, activation)
    for ident, s in _acces_lire(env).items():
        assert (s["donnees"], s["mention"]) == HORS_DIRECT, ident


@pytest.mark.parametrize("evenement", ["SAISON", "SANS DATE"])
def test_edition_sans_fenetre_garde_sur_le_nom(env, evenement):
    """Compteurs permanents (SAISON) ou epreuve sans date : le nom seul, meme
    active l'annee d'avant."""
    _acces(env, evenement=evenement)
    env["data_access"].update_one({"_id": "___GLOBAL___"}, {"$set": {
        "activation_timestamp": datetime(2025, 3, 1)}})
    env["parametrages"].insert_one({"event": evenement, "year": "2026", "data": {}})
    d = _acces_lire(env, event=evenement)
    assert d["presents"]["donnees"]["valeur"] == 1200
    assert d["parkings"]["donnees"]["direct"] is True
    assert (d["portes"]["donnees"], d["portes"]["mention"]) == PORTES_INDISPONIBLES


# -- Parkings : valeur illisible, releve par terrain ------------------------

@pytest.mark.parametrize("current", [None, "", "N/A"])
def test_parking_sans_valeur_inconnu(env, current):
    _terrains(env, ("VERT", "parkingsHoraires", 100, 50), ("ROUGE", "parkingsHoraires", 100, 40))
    env["data_access"].update_one({"requested_location_id": "11"}, {"$set": {"current": current}})
    s = _acces_lire(env, "parkings")["parkings"]
    assert s["ok"] is True
    vert, rouge = s["donnees"]["terrains"]
    assert (vert["nom"], vert["occupe"], vert["taux"], vert["niveau"]) == ("VERT", 50, 50, "normal")
    assert (rouge["nom"], rouge["occupe"], rouge["taux"], rouge["niveau"]) \
        == ("ROUGE", None, None, None)


def test_remplissage_par_defaut_inchange(env):
    """Sans l'option, /api/terrains/fill et Alfred repondent comme avant."""
    _terrains(env, ("VERT", "parkingsHoraires", 100, 50))
    lire = lambda **kw: terrains_fill.remplissage(env, EPREUVE, "2026", **kw)[0]["occupe"]
    valeur = lambda v: env["data_access"].update_one(
        {"requested_location_id": "10"}, {"$set": {"current": v}})
    for v in ("", None):
        valeur(v)
        assert lire() == 0 and lire(illisible_inconnu=True) is None
    valeur("N/A")
    assert lire(illisible_inconnu=True) is None
    with pytest.raises(ValueError):
        lire()
    with pytest.raises(ValueError):
        terrains_fill.calculer(env, EPREUVE, "2026")
    valeur("0")
    assert lire() == 0 and lire(illisible_inconnu=True) == 0


def test_parking_arrete_signale_par_terrain(env):
    _terrains(env, ("VERT", "parkingsHoraires", 100, 50), ("ROUGE", "parkingsHoraires", 100, 40))
    env["data_access"].update_one({"requested_location_id": "11"}, {"$set": {
        "timestamp": MIDI.replace(tzinfo=None) - timedelta(minutes=30)}})

    def lire(minutes):
        s = _acces_lire(env, "parkings", maintenant=MIDI + timedelta(minutes=minutes))["parkings"]
        return s, {t["nom"]: t["perime"] for t in s["donnees"]["terrains"]}

    premier, perimes = lire(0)                    # VERT : releve de 2 min
    assert perimes == {"VERT": False, "ROUGE": True} and premier["perime"] is False
    apres, perimes = lire(9)                      # depuis le cache : VERT a 11 min
    assert perimes == {"VERT": True, "ROUGE": True} and apres["perime"] is True
    assert apres["lu_a"] == premier["lu_a"]
    # La reponse deja rendue et le cache ne sont pas modifies
    assert premier["donnees"]["terrains"][0]["perime"] is False
    assert lire(0)[1] == {"VERT": False, "ROUGE": True}


def test_aucun_parking_suivi(env):
    _acces(env)
    _parametrage(env, parkingsHoraires=[{"id": 1, "name": "SANS BILLET", "capacite": 10}])
    s = _acces_lire(env, "parkings")["parkings"]
    assert s["donnees"] == {"direct": True, "terrains": []}
    assert (s["mention"], s["perime"], s["releve_a"]) == ("aucun parking suivi", False, None)


# -- Portes : charge affichee ------------------------------------------------

@pytest.mark.parametrize("mode,fermee,entree,sortie,charge", [
    ("entree", False, 0.5, 0.9, 0.5),
    ("sortie", False, 0.5, 0.9, 0.9),
    ("mixte", False, 0.5, 0.9, 0.9),
    ("mixte", False, 1.1, None, 1.1),
    ("mixte", False, None, None, None),
    (None, True, 0.5, 0.9, None)])
def test_porte_charge_selon_le_mode(mode, fermee, entree, sortie, charge):
    p = S._porte({"porte": "PORTE EST", "mode": mode, "niveau": "normal", "fermee": fermee,
                  "charge": {"entree": entree, "sortie": sortie},
                  "debit": {"entree": 10, "sortie": 20, "entree_personnes": 10}})
    assert p == {"porte": "PORTE EST", "mode": mode, "niveau": "normal", "charge": charge,
                 "debit": {"entree": 10, "sortie": 20}, "fermee": fermee}


# ---------------------------------------------------------------------------
# Fiches, intrusions, timeline et balises
# ---------------------------------------------------------------------------

AUCUNE_DONNEE = "aucune donnée pour cet événement"


def _client(db, role="user", **groupe):
    """Client d'un nouvel utilisateur, avec son propre groupe si `groupe`."""
    jeton = _jeton(db, role=role, borne=False)
    if groupe:
        uid = ObjectId(jwt.decode(jeton, options={"verify_signature": False})["user_id"])
        gid = ObjectId()
        A.COL_GROUPS.insert_one(dict(groupe, _id=gid, name=str(gid)))
        A.COL_USER_GROUPS.insert_one({"user_id": uid, "groups": [gid]})
    client = A.app.test_client()
    client.set_cookie("access_token", jeton)
    return client


def _source(c, ident, extra=""):
    return _lire(c, ident + extra)["sources"][ident]


def _fiche(db, ident, age_min=5, event="SAISON", year=None, **kw):
    ts = _utc().replace(microsecond=0) - timedelta(minutes=age_min)
    db["pcorg"].insert_one(dict(
        {"_id": ident, "event": event, "year": year or datetime.now().year, "ts": ts,
         "status_code": 0, "category": "PCO.Secours", "text": ident, "area": {"desc": "Nord"}},
        **kw))


def test_fiches_total_urgences_et_dix_plus_recentes(env, c):
    for n in range(12):
        _fiche(env, "f%02d" % n, age_min=n + 1, niveau_urgence="EU" if n < 2 else None)
    _fiche(env, "ua", age_min=100, niveau_urgence="UA", text="", area=None,
           content_category={"sous_classification": "Malaise " + "x" * 100})
    _fiche(env, "close", status_code=10, niveau_urgence="EU")
    env["pcorg"].update_one({"_id": "f02"}, {"$set": {"niveau_urgence": "??"}})
    s = _source(c, "fiches")
    assert (s["ok"], s["releve_a"], s["perime"], s["mention"]) == (True, None, False, None)
    d = s["donnees"]
    assert d["plus_anciennes"] == 0
    assert d["total"] == 13 and d["urgences"] == {"EU": 2, "UA": 1, "UR": 0, "IMP": 0, "aucune": 10}
    assert [f["id"] for f in d["fiches"]] == ["f%02d" % n for n in range(10)]
    ts = env["pcorg"].find_one({"_id": "f00"})["ts"]
    assert d["fiches"][0] == {"id": "f00", "ouverte_a": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                              "categorie": "PCO.Secours", "urgence": "EU", "texte": "f00",
                              "zone": "Nord"}
    assert d["fiches"][2]["urgence"] is None
    env["pcorg"].delete_many({"_id": {"$regex": "^f"}})
    S.vider_cache()
    ua = _source(c, "fiches")["donnees"]["fiches"][0]
    assert ua["texte"] == ("Malaise " + "x" * 100)[:80] and ua["zone"] == ""


def test_fiches_meme_fenetre_que_l_accueil(env, c):
    annee = datetime.now().year
    _fiche(env, "recente")
    _fiche(env, "pcs", category="PCS.Surete")
    _fiche(env, "veille", year=annee - 1)
    _fiche(env, "vieille", age_min=45 * 24 * 60)
    live = c.get("/api/pcorg/live?event=SAISON&year=%d" % annee).get_json()
    d = _source(c, "fiches")["donnees"]
    assert sorted(f["id"] for f in d["fiches"]) == sorted(f["id"] for f in live["open"]) \
        == ["pcs", "recente", "veille"]
    assert d["total"] == 3 and d["plus_anciennes"] == live["older_open"] == 1


def test_fiches_d_une_epreuve_sans_fenetre(env):
    _fiche(env, "vieille", age_min=45 * 24 * 60, event=EPREUVE, year=2026)
    _fiche(env, "pcs", event=EPREUVE, year=2026, category="PCS.Surete")
    ctx = S.Contexte(env, {"is_super_admin": True}, EPREUVE, 2026, datetime.now(timezone.utc))
    d = S.lire_sources(["fiches"], ctx)["fiches"]["donnees"]
    assert [f["id"] for f in d["fiches"]] == ["vieille"] and d["total"] == 1
    assert d["plus_anciennes"] is None


def test_fiches_chacun_les_siennes_avec_cache_chaud(env):
    _fiche(env, "secours")
    _fiche(env, "technique", category="PCO.Technique")
    secours = _client(env, allowed_categories=["PCO.Secours"])
    technique = _client(env, allowed_categories=["PCO.Technique"])
    for client, attendu in ((secours, "secours"), (technique, "technique"),
                            (secours, "secours"), (technique, "technique")):
        d = _source(client, "fiches")["donnees"]
        assert [f["id"] for f in d["fiches"]] == [attendu] and d["total"] == 1


def test_fiches_aucune_donnee_et_vrai_zero(env, c):
    s = _source(c, "fiches")
    assert s["ok"] is True and s["mention"] == AUCUNE_DONNEE
    assert s["donnees"] == {"total": None, "urgences": None, "fiches": None,
                            "plus_anciennes": None}
    _fiche(env, "close", status_code=10)
    S.vider_cache()
    s = _source(c, "fiches")
    assert s["mention"] is None and s["donnees"] == {
        "total": 0, "urgences": {"EU": 0, "UA": 0, "UR": 0, "IMP": 0, "aucune": 0}, "fiches": [],
        "plus_anciennes": 0}


def test_fiches_plus_anciennes_selon_les_categories(env):
    age = 45 * 24 * 60
    _fiche(env, "secours", age_min=age)
    for n in range(2):
        _fiche(env, "tech%d" % n, age_min=age, category="PCO.Technique")
    _fiche(env, "close", age_min=age, status_code=10)
    secours = _client(env, allowed_categories=["PCO.Secours"])
    technique = _client(env, allowed_categories=["PCO.Technique"])
    for client, attendu in ((secours, 1), (technique, 2), (secours, 1)):
        d = _source(client, "fiches")["donnees"]
        assert (d["total"], d["plus_anciennes"]) == (0, attendu)


@pytest.mark.parametrize("ts", ["2026-12-25 10:00", 12, None])
def test_fiches_ts_illisible(env, ts):
    _fiche(env, "cassee", event=EPREUVE, year=2026)
    env["pcorg"].update_one({"_id": "cassee"}, {"$set": {"ts": ts}})
    ctx = S.Contexte(env, {"is_super_admin": True}, EPREUVE, 2026, datetime.now(timezone.utc))
    s = S.lire_sources(["fiches"], ctx)["fiches"]
    assert s["ok"] is True and s["donnees"]["fiches"][0]["ouverte_a"] is None


# -- Intrusions ------------------------------------------------------------

@pytest.mark.parametrize("role,pages,autorise", [
    ("user", None, False), ("user", ["intrusions_mur"], False), ("manager", ["portes"], False),
    ("manager", ["intrusions_mur"], True), ("manager", None, True), ("admin", None, True)])
def test_intrusions_role_et_page(env, role, pages, autorise):
    client = _client(env, role=role, allowed_pages=pages)
    # Cache chaud par un autre utilisateur autorise
    assert _source(_client(env, role="manager"), "intrusions")["ok"] is True
    s = _source(client, "intrusions")
    assert s["ok"] is autorise
    assert ("donnees" in s) is autorise
    if not autorise:
        assert s["erreur"] == "non_autorise"
    catalogue = [b["id"] for b in client.get("/api/ecrans").get_json()["catalogue"]]
    assert ("intrusions" in catalogue) is autorise


def _intrusion(db, camera, age_s, maintenant=None, **kw):
    debut = (maintenant or _utc().replace(microsecond=0)) - timedelta(seconds=age_s)
    db["hik_intrusions"].insert_one(dict(
        {"camera_id": camera, "camera_name": camera, "channel": 1, "started_at": debut,
         "last_at": debut, "status": "new", "armed": True, "target_types": ["human"],
         "photos": [{"photo": "intrusions/secret.jpg"}],
         "cover": {"photo": "intrusions/secret.jpg"}}, **kw))
    return debut


def test_intrusions_comptes_et_liste_sans_photo(env):
    midi = MIDI.replace(tzinfo=None, microsecond=123000)   # figee : « du jour » sans minuit
    vu = _intrusion(env, "CAM-B", 40, midi)
    _intrusion(env, "CAM-A", 2, midi, target_types=["vehicle"])
    _intrusion(env, "CAM-C", 45, midi, status="closed")
    _intrusion(env, "CAM-D", 50, midi, armed=False)
    env["detection_tests"].insert_one({
        "camera_id": "T", "camera_name": "TEST", "started_at": midi,
        "until": midi + timedelta(seconds=60)})
    ctx = S.Contexte(env, {"app_role": "admin"}, "SAISON", 2026, MIDI)
    s = S.lire_sources(["intrusions"], ctx)["intrusions"]
    assert (s["ok"], s["releve_a"], s["perime"], s["mention"]) == (True, None, False, None)
    d = s["donnees"]
    assert set(d) == {"en_cours", "a_traiter", "totaux", "liste", "surveillance"}
    assert (d["en_cours"], d["a_traiter"]) == (1, 1)    # l'exercice ne compte pas
    assert d["totaux"] == {"intrusions": 3, "human": 2, "vehicle": 1, "filtrees": 0,
                           "hors_planning": 1}
    assert [(i["camera"], i["nature"], i["statut"]) for i in d["liste"]] == [
        ("CAM-A", "Véhicule", "en_cours"), ("CAM-B", "Piéton", "a_traiter")]
    assert d["liste"][1] == {"camera": "CAM-B", "debut": vu.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             "nature": "Piéton", "statut": "a_traiter"}
    assert "secret" not in json.dumps(s) and "photo" not in json.dumps(s)


def test_intrusions_a_traiter_au_dela_de_la_liste(env):
    env["cockpit_cameras"].insert_one({
        "_id": "cam", "name": "CAM", "enabled": True, "channels": [{
            "no": 1, "roles": [{"type": "fielddetection", "enabled": True}],
            "map": {"lat": 47.9, "lng": 0.2}}]})
    for n in range(10):
        _intrusion(env, "cam", 40 + n)
    d = _source(_client(env, role="manager"), "intrusions")["donnees"]
    assert d["a_traiter"] == 10 and len(d["liste"]) == detection.MUR_A_TRAITER_MAX


def _camera(db, ident, groupe=None, carte=True, **kw):
    """Camera de detection ; groupe : son champ arming, sans groupe si None."""
    db["cockpit_cameras"].insert_one(dict({
        "_id": ident, "name": ident, "enabled": True, "channels": [{
            "no": 1, "roles": [{"type": "fielddetection", "enabled": True}],
            **({"map": {"lat": 47.9, "lng": 0.2}} if carte else {})}]}, **kw))
    if groupe is not None:
        db["detection_groups"].insert_one({"name": "G " + ident, "arming": groupe,
                                           "members": [{"camera_id": ident, "channel": 1}]})


def _surveillance(db, maintenant=MIDI):
    ctx = S.Contexte(db, {"app_role": "admin"}, "SAISON", 2026, maintenant)
    s = S.lire_sources(["intrusions"], ctx)["intrusions"]
    assert s["ok"] is True
    return s["donnees"]["surveillance"]


def _semaine(debut, fin):
    """Tous les jours de `debut` a `fin` heures (Paris)."""
    jour = "0" * (4 * debut) + "1" * (4 * (fin - debut)) + "0" * (96 - 4 * fin)
    return {"mode": "schedule", "weeks": [{"id": "w1", "name": "S", "grid": [jour] * 7}],
            "default_week": "w1"}


@pytest.mark.parametrize("cameras,attendu", [
    ([], (0, 0)),
    ([dict(groupe={"mode": "off"})], (0, 1)),                       # groupe en pause
    ([dict(enabled=False)], (0, 1)),                                # camera desactivee
    ([dict()], (1, 1)),                                             # sans groupe : toujours active
    ([dict(groupe={"mode": "always"}), dict(groupe={"mode": "off"}), dict()], (2, 3)),
])
def test_intrusions_surveillance(env, cameras, attendu):
    for n, camera in enumerate(cameras):
        _camera(env, "C%d" % n, **camera)
    assert _surveillance(env) == dict(zip(("actives", "total"), attendu))


def test_intrusions_surveillance_suit_le_planning_et_le_forcage(env):
    """Meme regle que le mur : detection_arming, a l'instant de la lecture."""
    heure = MIDI.astimezone(S.PARIS).hour
    _camera(env, "JOUR", _semaine(heure - 1, heure + 1))
    _camera(env, "NUIT", _semaine(0, 2))
    assert _surveillance(env) == {"actives": 1, "total": 2}
    assert _surveillance(env, MIDI + timedelta(hours=3)) == {"actives": 1, "total": 2}   # en cache
    S.vider_cache()
    assert _surveillance(env, MIDI + timedelta(hours=3)) == {"actives": 0, "total": 2}
    S.vider_cache()
    env["detection_groups"].update_one({"name": "G NUIT"}, {"$set": {"arming.override": {
        "state": "on", "until": MIDI.replace(tzinfo=None) + timedelta(hours=1)}}})
    assert _surveillance(env) == {"actives": 2, "total": 2}


def test_intrusions_surveillance_inconnue_hors_de_la_carte(env):
    """Une camera active non placee sur la carte du mur compte quand meme ; une
    intrusion sans aucune camera connue prouve qu'une autre surveille."""
    _camera(env, "SANS POSITION", carte=False)
    _camera(env, "EN PAUSE", {"mode": "off"})
    assert _surveillance(env) == {"actives": 1, "total": 2}
    S.vider_cache()
    env["cockpit_cameras"].delete_many({})
    _intrusion(env, "SUPPRIMEE", 40, MIDI.replace(tzinfo=None))
    assert _surveillance(env) is None


# -- Timeline ----------------------------------------------------------------

def _timeline(db, data, event="SAISON", year="2026"):
    db["timetable"].insert_one({"event": event, "year": year, "data": data})


def _timeline_lire(db, maintenant):
    return S.lire_sources(["timeline"], _ctx(db, maintenant))["timeline"]


def _v(start, activity, **kw):
    return dict({"start": start, "end": "", "activity": activity, "place": "Paddock",
                 "category": "Controle"}, **kw)


def test_timeline_huit_prochains(env):
    maintenant = datetime(2026, 6, 13, 12, 0, 30, tzinfo=timezone.utc)    # 14 h a Paris
    _timeline(env, {
        "2026-06-14": [_v("09:%02d" % n, "demain %d" % n) for n in range(10)],
        "2026-06-12": [_v("23:00", "hier")],
        "2026-06-13": [_v("18:00", "soir"), _v("13:59", "passe"), _v("14:00", "en ce moment"),
                       _v("9h30", "matin"), _v("15h30", "porte A / detail", end="17:00"),
                       _v("", "Fermeture porte B", end="17:00", phase="close"),
                       _v("TBC", "a confirmer"), _v("TBC", "a confirmer", end="TBC"),
                       _v(None, "vide"), _v("25:00", "impossible")]})
    s = _timeline_lire(env, maintenant)
    assert (s["ok"], s["releve_a"], s["perime"], s["mention"]) == (True, None, False, None)
    elements = s["donnees"]["elements"]
    assert [e["titre"] for e in elements] == [
        "en ce moment", "porte A", "Fermeture porte B", "soir"] + [
            "demain %d" % n for n in range(4)]
    assert elements[1] == {"date": "2026-06-13", "heure": "15:30", "debut": "2026-06-13T13:30:00Z",
                           "fin": "17:00", "titre": "porte A", "lieu": "Paddock",
                           "categorie": "Controle", "fermeture": False}
    assert elements[2] == {"date": "2026-06-13", "heure": "17:00", "debut": "2026-06-13T15:00:00Z",
                           "fin": None, "titre": "Fermeture porte B", "lieu": "Paddock",
                           "categorie": "Controle", "fermeture": True}


def test_timeline_fermetures_comme_l_accueil(env):
    """getItemSortMinute : une fermeture se range a son heure de fin, meme avec
    un debut ; les autres a leur debut, a defaut a leur fin."""
    _timeline(env, {"2026-06-13": [
        _v("15:00", "Fermeture phase", end="21:00", phase="close"),
        _v("15:00", "Fermeture tribune", end="20:00"),
        _v("16:00", "Ouverture et fermeture guichets", end="19:00"),
        _v("17:00", "Bascule", end="18:00", phase="switch_control"),
        _v("TBC", "Sans debut", end="18:30"),
        _v("22:00", "Fermeture sans fin", phase="close")]})
    elements = _timeline_lire(env, datetime(2026, 6, 13, 12, 0, tzinfo=timezone.utc))[
        "donnees"]["elements"]
    assert [(e["titre"], e["heure"], e["fin"], e["fermeture"]) for e in elements] == [
        ("Ouverture et fermeture guichets", "16:00", "19:00", False),
        ("Bascule", "17:00", "18:00", False),
        ("Sans debut", "18:30", None, True),
        ("Fermeture tribune", "20:00", None, True),
        ("Fermeture phase", "21:00", None, True),
        ("Fermeture sans fin", "22:00", None, False)]


@pytest.mark.parametrize("annees", [("2026", "2027"), ("2026",), ("2027",), ()])
def test_timeline_saison_lit_l_annee_suivante(env, annees):
    jours = {"2026": {"2026-12-30": [_v("23:00", "decembre")]},
             "2027": {"2027-01-02": [_v("10:00", "janvier")]}}
    for annee in annees:
        _timeline(env, jours[annee], year=annee)
    s = _timeline_lire(env, datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc))
    if not annees:
        assert (s["mention"], s["donnees"]) == (AUCUNE_DONNEE, {"elements": None})
        return
    titres = {"2026": "decembre", "2027": "janvier"}
    assert s["mention"] is None
    assert [e["titre"] for e in s["donnees"]["elements"]] == [titres[a] for a in annees]


def test_timeline_epreuve_ne_lit_pas_l_annee_suivante(env):
    _timeline(env, {"2027-06-12": [_v("10:00", "edition suivante")]}, event=EPREUVE, year="2027")
    ctx = S.Contexte(env, {"is_super_admin": True}, EPREUVE, 2026,
                     datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc))
    s = S.lire_sources(["timeline"], ctx)["timeline"]
    assert (s["mention"], s["donnees"]) == (AUCUNE_DONNEE, {"elements": None})


def test_timeline_annee_en_chaine_et_cache_sans_passe(env):
    maintenant = datetime(2026, 1, 15, 13, 0, tzinfo=timezone.utc)        # 14 h a Paris
    _timeline(env, {"2026-01-15": [_v("14:00", "a"), _v("15:00", "b")]})
    _timeline(env, {"2026-01-15": [_v("16:00", "annee en entier")]}, year=2026)
    titres = lambda m: [e["titre"] for e in _timeline_lire(env, m)["donnees"]["elements"]]
    assert titres(maintenant) == ["a", "b"]
    assert titres(maintenant + timedelta(seconds=90)) == ["b"]            # depuis le cache


def test_timeline_documents_malformes(env):
    maintenant = datetime(2026, 6, 13, 12, 0, tzinfo=timezone.utc)
    _timeline(env, {"2026-06-13": "pas une liste", "pas une date": [_v("23:00", "x")],
                    "2026-06-14": [None, "texte", {"start": 1400}, {"start": "10:00", "end": "TBC"},
                                   {"start": "11:00", "activity": 12, "place": None, "end": "9h05"}]})
    s = _timeline_lire(env, maintenant)
    assert s["ok"] is True
    assert [(e["heure"], e["titre"], e["lieu"], e["fin"]) for e in s["donnees"]["elements"]] == [
        ("10:00", "", "", None), ("11:00", "12", "", "09:05")]


@pytest.mark.parametrize("data", [None, "illisible", []])
def test_timeline_sans_document(env, data):
    maintenant = datetime(2026, 6, 13, 12, 0, tzinfo=timezone.utc)
    if data is not None:
        _timeline(env, data)
    s = _timeline_lire(env, maintenant)
    assert (s["ok"], s["mention"], s["donnees"]) == (True, AUCUNE_DONNEE, {"elements": None})


def test_timeline_rien_a_venir(env):
    _timeline(env, {"2026-06-12": [_v("10:00", "hier")]})
    s = _timeline_lire(env, datetime(2026, 6, 13, 12, 0, tzinfo=timezone.utc))
    assert (s["mention"], s["donnees"]) == (None, {"elements": []})


# Cas communs avec tests/js/timeline_paires.test.js, qui les joue sur la vraie
# removeRedundantOpenClosePairs de l'accueil
PAIRES = json.loads((Path(__file__).parent / "js" / "timeline_paires.json").read_text("utf-8"))


@pytest.mark.parametrize("cas", PAIRES["cas"], ids=lambda cas: cas["nom"])
def test_timeline_paires_redondantes_comme_l_accueil(env, cas):
    env["merge_config"].insert_many([dict(t, cluster_enabled=True) for t in PAIRES["types"]])
    _timeline(env, cas["jours"])
    elements = _timeline_lire(env, datetime(2026, 6, 13, 0, 0, tzinfo=timezone.utc))[
        "donnees"]["elements"]
    assert sorted(e["titre"] for e in elements) == sorted(cas["restent"])


def test_timeline_paires_types_groupes_seulement(env):
    """/api/cluster-config ne rend que les types groupes sur l'accueil."""
    env["merge_config"].insert_one(dict(PAIRES["types"][0], cluster_enabled=False))
    _timeline(env, PAIRES["cas"][0]["jours"])
    s = _timeline_lire(env, datetime(2026, 6, 13, 0, 0, tzinfo=timezone.utc))
    assert len(s["donnees"]["elements"]) == 2


# -- Balises -----------------------------------------------------------------

def _balises(db, visibilite=None):
    db["anoloc_config"].insert_one({"_id": "global", "enabled": True,
                                    "group_visibility": visibilite or {}, "beacon_groups": [
        {"id": "secours", "label": "Secours", "color": "#ff0000", "icon": "emergency",
         "anoloc_device_ids": ["a1", "a2"], "device_labels": {"a2": "VL 2"}},
        {"id": "surete", "label": "Surete", "color": "#00ff00", "icon": "shield",
         "anoloc_device_ids": ["b1"]}]})
    maintenant = datetime.now(timezone.utc).replace(tzinfo=None)
    db["anoloc_latest"].insert_one({"_id": "a1", "label": "VL 1", "lat": 47.9, "lng": 0.2,
                                    "status": "running", "last_real_at": maintenant,
                                    "sent_at": maintenant, "collected_at": maintenant})
    db["pcorg"].insert_one({"_id": "f1", "event": "SAISON", "year": datetime.now().year,
                            "ts": maintenant, "close_ts": None, "text": "texte secret",
                            "content_category": {"patrouille": "VL 1"}})


def test_balises_champs_du_bloc(env, c):
    _balises(env)
    s = _source(c, "balises")
    assert (s["ok"], s["releve_a"], s["perime"], s["mention"]) == (True, None, False, None)
    assert s["donnees"] == {"groupes": [
        {"nom": "Secours", "couleur": "#ff0000", "icone": "emergency", "total": 2, "en_ligne": 1,
         "engagees": 1, "libres": 0, "unites": [
             {"ref": 1, "nom": "VL 1", "en_ligne": True, "activite": "engagee"},
             {"ref": 2, "nom": "VL 2", "en_ligne": False, "activite": None}]},
        {"nom": "Surete", "couleur": "#00ff00", "icone": "shield", "total": 1, "en_ligne": 0,
         "engagees": 0, "libres": 0,
         "unites": [{"ref": 3, "nom": "b1", "en_ligne": False, "activite": None}]}]}
    texte = json.dumps(s)
    for interdit in ("fiche_texte", "texte secret", '"lat"', '"lng"', '"trace"'):
        assert interdit not in texte


def test_balises_reference_opaque(env, c):
    """`ref` distingue deux balises homonymes et reconnait celle de deux
    groupes, sans exposer l'identifiant (IMEI pour les Teltonika)."""
    imei = "tlt:350000000000017"
    env["anoloc_config"].insert_one({"_id": "global", "enabled": True, "beacon_groups": [
        {"id": "g1", "label": "G1", "anoloc_device_ids": ["a1", imei],
         "device_labels": {"a1": "VL", imei: "VL"}},
        {"id": "g2", "label": "G2", "anoloc_device_ids": [imei], "device_labels": {imei: "VL"}}]})
    s = _source(c, "balises")
    refs = [[u["ref"] for u in g["unites"]] for g in s["donnees"]["groupes"]]
    assert refs == [[1, 2], [2]]
    assert "350000000000017" not in json.dumps(s)


def test_balises_groupes_visibles_avec_cache_chaud(env):
    secours = _client(env, allowed_pages=None)
    surete = _client(env, allowed_pages=None)
    gids = [str(g["_id"]) for g in A.COL_GROUPS.find().sort("_id", 1)]
    _balises(env, {gids[0]: ["secours"], gids[1]: ["surete"]})
    noms = lambda cl: [g["nom"] for g in _source(cl, "balises")["donnees"]["groupes"]]
    for _ in range(2):
        assert noms(secours) == ["Secours"] and noms(surete) == ["Surete"]
    # Visibilite retiree : effet immediat, le cache ne la garde pas
    env["anoloc_config"].update_one({"_id": "global"}, {"$set": {
        "group_visibility.%s" % gids[0]: []}})
    s = _source(secours, "balises")
    assert s["donnees"] == {"groupes": []} and s["mention"] == "aucun groupe de balises visible"


def test_balises_insensibles_aux_parametres_du_client(env, monkeypatch):
    client = _client(env, allowed_pages=None)
    gid = str(A.COL_GROUPS.find_one()["_id"])
    _balises(env, {gid: ["secours"]})
    vus = []
    monkeypatch.setattr(anoloc, "_field_tablets_seeing_pair_by_group",
                        lambda db, event, year: vus.append((event, year)) or {})
    d = _lire(client, "balises&event=24H%20AUTOS&year=1999&groupes=surete")
    assert [g["nom"] for g in d["sources"]["balises"]["donnees"]["groupes"]] == ["Secours"]
    assert vus == [(d["event"], d["year"])]


def test_balises_limitees_aux_groupes_de_la_cle(env, c, monkeypatch):
    """Visibilite elargie entre la cle et le calcul : rien hors de la cle."""
    _balises(env)
    lectures = iter([{"secours"}])
    monkeypatch.setattr(anoloc, "_get_user_visible_groups", lambda config: next(lectures, None))
    assert [g["nom"] for g in _source(c, "balises")["donnees"]["groupes"]] == ["Secours"]


@pytest.mark.parametrize("config", [None, {"enabled": False, "beacon_groups": []}])
def test_balises_desactivees(env, c, config):
    if config:
        env["anoloc_config"].insert_one(dict(config, _id="global"))
    s = _source(c, "balises")
    assert (s["ok"], s["mention"], s["donnees"]) == (True, "balises GPS désactivées",
                                                     {"groupes": None})


def test_balises_droit_par_page(env):
    assert _source(_client(env, allowed_pages=["suivi_gps"]), "balises")["ok"] is True
    s = _source(_client(env, allowed_pages=["portes"]), "balises")
    assert s["erreur"] == "non_autorise" and "donnees" not in s


def test_radar_couvertures_requete_concurrente(monkeypatch):
    """Une requete d'un autre evenement remplace la memoire du module juste
    apres son ecriture : la reponse en cours garde ses propres couvertures."""
    monkeypatch.setattr(S, "_couvertures", {})
    monkeypatch.setattr(S, "_couverture_grille", lambda d: 100.0)

    class Grilles:
        def find(self, *args):
            return [{"_id": 1}]

    depart, code = S._couvertures, S._couvertures_previsions.__code__

    def autre_requete(frame, evenement, arg):
        if frame.f_code is not code:
            return None
        if evenement == "line" and S._couvertures is not depart:
            S._couvertures = {}
        return autre_requete

    ancienne = sys.gettrace()
    sys.settrace(autre_requete)
    try:
        lues = S._couvertures_previsions({"meteo_grilles": Grilles()}, [{"_id": 1, "fetched_at": None}])
    finally:
        sys.settrace(ancienne)
    assert S._couvertures == {}              # la course a bien eu lieu
    assert lues == {(1, None): 100.0}
