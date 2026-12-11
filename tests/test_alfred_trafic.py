"""cockpit_trafic filtre : axe, type d'alerte, evolution (alfred_trafic.py), sur une base factice."""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import alfred_trafic as AT

PARIS = ZoneInfo("Europe/Paris")
NOW = datetime(2026, 6, 13, 18, 30, tzinfo=PARIS)          # 16:30 UTC
NOW_UTC = NOW.astimezone(timezone.utc).replace(tzinfo=None)
LATEST = NOW_UTC - timedelta(minutes=1)                    # 16:29 UTC = 18:29 Paris

CENTRE = (47.93827, 0.22295)       # dans le cercle de 3,5 km
LOIN = (47.9589, 0.3142)           # A28, ~7 km : hors cercle


# ---------------------------------------------------------------------------
# Mongo minimal : egalite, $gte / $lte ; find_one(sort=...) ; find().sort()
# ---------------------------------------------------------------------------

def _ok(doc, q):
    for k, v in (q or {}).items():
        x = doc.get(k)
        if isinstance(v, dict):
            for op, a in v.items():
                if op == "$lte" and not (x is not None and x <= a):
                    return False
                if op == "$gte" and not (x is not None and x >= a):
                    return False
        elif x != v:
            return False
    return True


class Cur(list):
    def sort(self, key, direction=1):
        super().sort(key=lambda d: d.get(key) or datetime.min, reverse=direction == -1)
        return self


class Col:
    def __init__(self, docs=()):
        self.docs = [dict(d) for d in docs]

    def find(self, q=None, proj=None):
        return Cur(dict(d) for d in self.docs if _ok(d, q))

    def find_one(self, q=None, proj=None, sort=None):
        r = self.find(q)
        if sort:
            r.sort(sort[0][0], sort[0][1])
        return r[0] if r else None


class DB(dict):
    def __getitem__(self, k):
        if k not in self:
            self[k] = Col()
        return dict.__getitem__(self, k)


# ---------------------------------------------------------------------------
# Fabriques
# ---------------------------------------------------------------------------

def alerte(type_, sous_type="", rue=None, ville=None, pos=CENTRE, il_y_a_min=10, **extra):
    pub = (NOW.astimezone(timezone.utc) - timedelta(minutes=il_y_a_min)).timestamp() * 1000
    a = {"type": type_, "subtype": sous_type, "street": rue, "city": ville,
         "location": {"y": pos[0], "x": pos[1]}, "pubMillis": pub, "reliability": 7}
    a.update(extra)
    return a


def trafic(ts, bouchons_m=0, retard_s=0, irregularites=(), ferme_m=4000, routes_en_plus=()):
    return {"fetched_at": ts, "data": {
        "routes": [{"name": "#I# Ouest", "time": 100 + retard_s, "historicTime": 100}] + list(routes_en_plus),
        "lengthOfJams": [{"jamLevel": 1, "jamLength": 50}, {"jamLevel": 2, "jamLength": bouchons_m},
                         {"jamLevel": 3, "jamLength": 0}, {"jamLevel": 4, "jamLength": 0},
                         {"jamLevel": 5, "jamLength": ferme_m}],
        "irregularities": list(irregularites)}}


def base(historique=(), alertes_courantes=(), trafic_courant=None, latest=LATEST, avec_latest=True):
    """historique : [(minutes avant LATEST, kwargs trafic, alertes)]."""
    db = DB()
    th, ah = [], []
    for minutes, kw, als in historique:
        ts = latest - timedelta(minutes=minutes)
        th.append(trafic(ts, **kw))
        ah.append({"fetched_at": ts, "data": list(als)})
    db["waze_trafic_history"] = Col(th)
    db["waze_alerts_history"] = Col(ah)
    if avec_latest:
        t = dict(trafic_courant or trafic(latest))
        t["_id"] = "latest"
        t["fetched_at"] = latest
        db["waze_trafic"] = Col([t])
        db["waze_alerts"] = Col([{"_id": "latest", "fetched_at": latest, "data": list(alertes_courantes)}])
    return db


def appel(db, now=NOW, **args):
    return AT.t_trafic_filtre(db, args, {}, now=now)


def premiere(r):
    return r["resume"].split("\n")[0]


# ---------------------------------------------------------------------------
# Aiguillage et lecture des parametres
# ---------------------------------------------------------------------------

def test_concerne():
    assert not AT.concerne({})
    assert not AT.concerne(None)
    assert not AT.concerne({"axe": "", "type": None, "evolution": False})
    assert AT.concerne({"axe": "D338"})
    assert AT.concerne({"type": "accidents"})
    assert AT.concerne({"evolution": 2})
    assert AT.concerne({"evolution": True})


def test_lire_type_et_evolution():
    assert AT.lire_type("accidents") == "accidents"
    assert AT.lire_type("Accident") == "accidents"
    assert AT.lire_type("embouteillages") == "bouchons"
    assert AT.lire_type("chantier") == "travaux"
    assert AT.lire_type("routes fermées") == "fermetures"
    assert AT.lire_type("neige") == "?"
    assert AT.lire_type(None) is None
    assert AT.lire_evolution(True) == 2
    assert AT.lire_evolution("3 h") == 3
    assert AT.lire_evolution(30) == 12
    assert AT.lire_evolution(None) is None


def test_axes_dits_par_l_operateur():
    rocade = AT.lire_axe("la rocade")
    assert AT._rue_sur_axe(rocade, "D323: Tours")
    assert AT._rue_sur_axe(rocade, "D323")
    assert AT._rue_sur_axe(rocade, "Sortie 5: Tours")
    assert not AT._rue_sur_axe(rocade, "Sortie 24: Parigné l'Évêque")    # A28
    assert not AT._rue_sur_axe(rocade, "D338")
    a11 = AT.lire_axe("l'A11")
    assert a11["libelle"] == "A11" and a11["codes"] == ["a11"]
    assert AT._itineraire_sur_axe(a11, "Porte Sud -> A11")
    assert not AT._itineraire_sur_axe(a11, "#P2# A28")
    d140 = AT.lire_axe("D 140")
    assert AT._rue_sur_axe(d140, "D140")
    assert not AT._rue_sur_axe(d140, "D140b")
    assert not AT._rue_sur_axe(AT.lire_axe("D32"), "D323")
    tours = AT.lire_axe("route de Tours")
    assert AT._rue_sur_axe(tours, "D338")
    mulsanne = AT.lire_axe("Mulsanne")
    assert AT._rue_sur_axe(mulsanne, "Avenue François Mitterrand", "Mulsanne")
    assert AT._rue_sur_axe(mulsanne, "Route de Mulsanne", "Arnage")
    boeufs = AT.lire_axe("chemin aux boeufs")
    assert AT._rue_sur_axe(boeufs, "Chemin aux Bœufs", "Le Mans")


def test_categories_waze_reelles():
    assert AT.categorie({"type": "ACCIDENT", "subtype": "ACCIDENT_MAJOR"}) == "accidents"
    assert AT.categorie({"type": "JAM", "subtype": "JAM_STAND_STILL_TRAFFIC"}) == "bouchons"
    assert AT.categorie({"type": "TRAFFIC_JAM"}) == "bouchons"
    assert AT.categorie({"type": "HAZARD", "subtype": "HAZARD_ON_ROAD_CONSTRUCTION"}) == "travaux"
    assert AT.categorie({"type": "HAZARD", "subtype": "HAZARD_ON_SHOULDER_CAR_STOPPED"}) == "dangers"
    fermee_travaux = {"type": "ROAD_CLOSED", "subtype": "ROAD_CLOSED_CONSTRUCTION"}
    assert AT.correspond_type(fermee_travaux, "fermetures")
    assert AT.correspond_type(fermee_travaux, "travaux")
    assert not AT.correspond_type({"type": "ROAD_CLOSED"}, "travaux")


# ---------------------------------------------------------------------------
# Filtre par type et par axe
# ---------------------------------------------------------------------------

def test_accidents_dans_le_cercle_et_hors_cercle():
    db = base(alertes_courantes=[
        alerte("ACCIDENT", "", "Chemin du Gaillardier", "Arnage", il_y_a_min=35),
        alerte("ACCIDENT", "ACCIDENT_MAJOR", "A28", None, pos=LOIN, il_y_a_min=5),
        alerte("JAM", "JAM_HEAVY_TRAFFIC", "D338"),
    ])
    r = appel(db, type="accidents")
    assert r["disponible"]
    assert premiere(r) == ("1 accident signalé par Waze dans un rayon de 3,5 km du circuit "
                           "(relevé de 18:29).")
    assert "- accident, Chemin du Gaillardier (Arnage), depuis 17:55 (il y a 35 min)" in r["resume"]
    assert "Hors de ce rayon, dans le reste du secteur Waze : 1 accident (A28 depuis 18:25)." in r["resume"]
    d = r["donnees"]
    assert d["type"] == "accidents" and d["nb_alertes"] == 1 and d["nb_hors_zone"] == 1
    assert d["alertes"][0]["depuis"] == "17:55"


def test_aucun_accident():
    r = appel(base(alertes_courantes=[alerte("HAZARD", "HAZARD_ON_ROAD_OBJECT", "D338")]), type="accidents")
    assert premiere(r) == "Aucun accident signalé par Waze dans un rayon de 3,5 km du circuit (relevé de 18:29)."
    assert r["donnees"]["nb_alertes"] == 0


def test_axe_alertes_bouchons_itineraires_sans_texte_libre():
    db = base(
        alertes_courantes=[
            alerte("ACCIDENT", "ACCIDENT_MAJOR", "D338", None, pos=LOIN, il_y_a_min=12,
                   reportDescription="Plaque AB-123-CD, M. Dupont"),
            alerte("HAZARD", "HAZARD_ON_SHOULDER_CAR_STOPPED", "D338", "Mulsanne", il_y_a_min=40),
            alerte("ACCIDENT", "", "A28"),
        ],
        trafic_courant=trafic(LATEST, irregularites=[
            {"name": "D338,Mulsanne", "length": 1200, "jamLevel": 3, "time": 400, "historicTime": 150},
            {"name": "Avenue Georges Durand,Le Mans", "length": 900, "jamLevel": 2, "time": 200,
             "historicTime": 100}],
            routes_en_plus=[{"name": "Tertre rouge -> D338 Mulsanne", "time": 300, "historicTime": 240}]))
    r = appel(db, axe="D338")
    assert premiere(r) == ("D338 : 2 alertes Waze en cours (accident grave : 1, véhicule arrêté sur le "
                           "bas-côté : 1) ; 1,2 km de bouchon détecté (relevé de 18:29).")
    assert "- accident grave, D338, depuis 18:18 (il y a 12 min)" in r["resume"]
    assert "- bouchon de 1,2 km, D338 (Mulsanne), +4 min 10 s" in r["resume"]
    assert "Itinéraire Tertre rouge -> D338 Mulsanne : 5 min 00 s, +1 min 00 s sur l'habituel." in r["resume"]
    assert "Georges Durand" not in r["resume"]
    texte = r["resume"] + json.dumps(r["donnees"], ensure_ascii=False)
    assert "AB-123-CD" not in texte and "Dupont" not in texte
    d = r["donnees"]
    assert d["axe"] == "D338" and d["nb_alertes"] == 2 and d["axe_dans_le_flux"]
    # l'accident hors cercle compte quand un axe est donne
    assert d["alertes"][0]["en_zone"] is False


def test_fermetures_regroupees():
    pts = [alerte("ROAD_CLOSED", "", "Avenue Félix Geneslay", "Le Mans", il_y_a_min=3 * 24 * 60)
           for _ in range(3)]
    pts.append(alerte("ROAD_CLOSED", "ROAD_CLOSED_CONSTRUCTION", "Rue de Laigné", "Le Mans", il_y_a_min=20))
    db = base(alertes_courantes=pts)
    r = appel(db, axe="avenue Felix Geneslay", type="fermetures")
    assert premiere(r) == ("3 routes fermées signalées par Waze sur avenue Felix Geneslay "
                           "(relevé de 18:29).")
    assert "- route fermée, Avenue Félix Geneslay (Le Mans), depuis le 10/06 18:30 (3 signalements)" in r["resume"]
    assert r["donnees"]["nb_alertes"] == 3 and len(r["donnees"]["alertes"]) == 1
    t = appel(db, type="travaux")
    assert premiere(t).startswith("1 chantier de travaux signalé par Waze dans un rayon de 3,5 km")
    f = appel(db, type="fermetures")
    assert f["donnees"]["nb_alertes"] == 4


def test_axe_absent_du_flux():
    r = appel(base(), axe="A11")
    assert premiere(r) == "A11 : aucune alerte Waze en cours ni bouchon détecté (relevé de 18:29)."
    assert "A11 n'apparaît dans aucune alerte Waze des dernières 24 h" in r["resume"]
    assert r["donnees"]["axe_dans_le_flux"] is False


def test_bouchons_sans_axe_niveaux_2_a_4():
    r = appel(base(trafic_courant=trafic(LATEST, bouchons_m=1800, ferme_m=9000)), type="bouchons")
    assert premiere(r) == ("Aucun bouchon signalé par Waze dans un rayon de 3,5 km du circuit (relevé de "
                           "18:29) ; bouchons détectés sur le secteur : 1,8 km.")
    lw = r["donnees"]["longueurs_waze_m"]
    assert lw == {"ralenti_niveau_1": 50, "bouchons_niveaux_2_a_4": 1800, "bloque_niveau_5_fermetures": 9000}


def test_type_incompris():
    r = appel(base(), type="neige")
    assert r["trouve"] is False and "accidents, bouchons" in r["resume"]


# ---------------------------------------------------------------------------
# Evolution
# ---------------------------------------------------------------------------

def _hist(mesures):
    """mesures : [(minutes avant LATEST, bouchons_m, retard_s, nb accidents en zone)]."""
    return [(m, {"bouchons_m": b, "retard_s": rt}, [alerte("ACCIDENT", "", "D92")] * n)
            for m, b, rt, n in mesures]


def test_evolution_se_degrade():
    mesures = [(m, 300 + (150 - m) * 20, 60 + (150 - m) * 3, 0 if m > 60 else 4)
               for m in range(150, -1, -15)]
    db = base(historique=_hist(mesures),
              trafic_courant=trafic(LATEST, bouchons_m=3300, retard_s=510),
              alertes_courantes=[alerte("ACCIDENT", "", "D92")] * 4)
    r = appel(db, evolution=2)
    assert premiere(r) == (
        "Autour du circuit : le trafic se dégrade depuis 2 h (16:29 -> 18:29) : bouchons 900 m -> 3,3 km "
        "(+2,4 km), retard cumulé des axes du mur 2 min 30 s -> 8 min 30 s (+6 min 00 s), alertes du mur "
        "en zone 0 -> 4 (+4).")
    ev = r["donnees"]["evolution"]
    assert ev["sens"] == "se degrade" and ev["debut"] == "16:29" and ev["fin"] == "18:29"
    assert ev["valeurs"][0]["bouchons_m"] == 900 and ev["valeurs"][-1]["bouchons_m"] == 3300
    assert len(ev["valeurs"]) == 9
    assert "Pire moment : 18:29" in r["resume"]
    # evolution seule : pas de liste d'alertes dans le texte
    assert "- accident" not in r["resume"]


def test_evolution_stable_sous_les_seuils():
    mesures = [(m, 1000 + (120 - m), 200, 1) for m in range(120, -1, -15)]
    db = base(historique=_hist(mesures), trafic_courant=trafic(LATEST, bouchons_m=1120, retard_s=200),
              alertes_courantes=[alerte("ACCIDENT", "", "D92")])
    r = appel(db, evolution=2)
    assert "le trafic est stable depuis 2 h" in premiere(r)
    assert r["donnees"]["evolution"]["sens"] == "stable"


def test_evolution_contrastee_et_amelioration():
    mesures = [(120, 500, 900, 0), (60, 1000, 500, 0), (0, 2000, 100, 0)]
    db = base(historique=_hist(mesures), trafic_courant=trafic(LATEST, bouchons_m=2000, retard_s=100))
    assert appel(db, evolution=2)["donnees"]["evolution"]["sens"] == "contraste"
    mesures = [(120, 4000, 900, 5), (60, 2000, 500, 2), (0, 300, 100, 0)]
    db = base(historique=_hist(mesures), trafic_courant=trafic(LATEST, bouchons_m=300, retard_s=100))
    r = appel(db, evolution=2)
    assert "le trafic s'améliore depuis 2 h" in premiere(r)


def test_evolution_accidents_au_moindre_ecart():
    mesures = [(m, 1000, 200, 0 if m > 30 else 1) for m in range(180, -1, -15)]
    db = base(historique=_hist(mesures), trafic_courant=trafic(LATEST, bouchons_m=1000, retard_s=200),
              alertes_courantes=[alerte("ACCIDENT", "", "D92", il_y_a_min=20)])
    r = appel(db, evolution=3, type="accidents")
    assert premiere(r).startswith("Autour du circuit : accidents en hausse depuis 3 h (15:29 -> 18:29) : "
                                  "accidents 0 -> 1 (+1)")
    assert r["donnees"]["evolution"]["seuils"] == {"alertes": 1}
    assert "1 accident signalé par Waze dans un rayon de 3,5 km du circuit" in r["resume"]


def test_evolution_par_axe():
    def h(m, longueur, temps):
        return (m, {"irregularites": [{"name": "D338,Mulsanne", "length": longueur, "jamLevel": 3,
                                       "time": 300, "historicTime": 200}],
                    "routes_en_plus": [{"name": "Tertre rouge -> D338", "time": temps, "historicTime": 200}]},
                [alerte("JAM", "", "D338")])
    hist = [h(120, 2500, 800), h(60, 1500, 500), h(0, 200, 230)]
    db = base(historique=hist, trafic_courant=trafic(LATEST, irregularites=[
        {"name": "D338,Mulsanne", "length": 200, "jamLevel": 3, "time": 300, "historicTime": 200}],
        routes_en_plus=[{"name": "Tertre rouge -> D338", "time": 230, "historicTime": 200}]),
        alertes_courantes=[alerte("JAM", "", "D338")])
    r = appel(db, axe="D338", evolution=2)
    assert premiere(r) == ("D338 : le trafic s'améliore depuis 2 h (16:29 -> 18:29) : bouchons 2,5 km -> "
                           "200 m (-2,3 km), retard cumulé des itinéraires surveillés 10 min 00 s -> 30 s "
                           "(-9 min 30 s), alertes 1 -> 1 (0).")


def test_evolution_sans_historique():
    r = appel(base(), evolution=4)
    assert premiere(r) == "Évolution sur 4 h indisponible : pas de relevé Waze historique à cette heure."


# ---------------------------------------------------------------------------
# Fraicheur, indisponibilite, rejeu
# ---------------------------------------------------------------------------

def test_releve_perime_dit_en_premier():
    r = appel(base(), now=NOW + timedelta(minutes=20), type="accidents")
    assert premiere(r) == "Relevé Waze périmé (dernier à 18:29, il y a 21 min) : état actuel non affirmable."
    assert r["donnees"]["releve_perime"] is True


def test_sans_releve():
    r = appel(base(avec_latest=False), type="accidents")
    assert r["disponible"] is False


def test_rejeu_dans_le_passe_lit_l_historique():
    hist = [(m, {"bouchons_m": 100}, [alerte("ACCIDENT", "", "D92")] if m == 60 else [])
            for m in range(180, -1, -15)]
    db = base(historique=hist, alertes_courantes=[])
    r = appel(db, now=NOW - timedelta(minutes=60), type="accidents")
    assert premiere(r).startswith("1 accident signalé par Waze dans un rayon de 3,5 km du circuit "
                                  "(relevé de 17:29)")
    assert r["donnees"]["releve_historique"] is True and r["donnees"]["releve_perime"] is False
