"""alfred_meteo : meteo d'un jour (observee, prevue, tendance, releve quotidien) et sujets pluie / orage / chaleur."""

from datetime import date, datetime

from conftest import FakeDb

import alfred_meteo as am

# Vendredi 11/12/2026 a 10 h (heure de Paris).
MAINTENANT = datetime(2026, 12, 11, 10, 0)
AUJOURDHUI = MAINTENANT.date()


def _h(heure, t, pluie=0.0, **autres):
    return dict({"Heure": heure, "Température (°C)": t, "Pluviométrie (mm)": pluie}, **autres)


def _db():
    hier = [_h("%02d:00" % i, 8 + i / 4, 0.0, **{"Vent rafale (km/h)": 20 + i, "Humidité (%)": 80,
                                                  "Temps present (WW)": 0}) for i in range(1, 24)]
    hier[13]["Pluviométrie (mm)"] = 1.2          # 14h
    hier[14]["Pluviométrie (mm)"] = 0.4          # 15h
    hier[18]["Temps present (WW)"] = 95          # orage observe a 19h
    aujourdhui_obs = [_h("%02d:00" % i, 5 + i, 0.0) for i in range(0, 6)]
    prev_aujourdhui = [_h("%02d:00" % i, 6 + i / 2, 0.0, source="AROME", **{"Humidité (%)": 85})
                       for i in range(0, 24)]
    prev_demain = [_h("%02d:00" % i, 6 + i / 3, 0.0, source="AROME",
                      **{"Humidité (%)": 90, "Vent rafale (km/h)": 30, "CAPE (J/kg)": 50,
                         "Foudre (impacts/km2)": 0.0}) for i in range(0, 24)]
    prev_demain[14]["Pluviométrie (mm)"] = 2.5   # demain 14h
    prev_demain[15]["Pluviométrie (mm)"] = 0.6   # demain 15h
    prev_demain[15]["Foudre (impacts/km2)"] = 0.8
    prev_ancienne = [_h("00:00", 7.0, 0.0, source="AROME")]
    tendance = [_h("%02d:00" % i, 12 + i / 6, 0.1 if i in (9, 10) else 0.0,
                   **{"Probabilité pluie (%)": 40, "Code temps (WMO)": 51 if i in (9, 10) else 3,
                      "Ressenti (°C)": 10 + i / 6, "Humidité (%)": 70}) for i in range(0, 24)]
    return FakeDb(
        meteo_observations=[{"Date": "2026-12-10", "Heures": hier},
                            {"Date": "2026-12-11", "Heures": aujourdhui_obs}],
        meteo_previsions=[{"Date": "2026-12-10", "Heures": prev_ancienne},
                          {"Date": "2026-12-11", "Heures": prev_aujourdhui},
                          {"Date": "2026-12-12", "Heures": prev_demain}],
        meteo_tendances=[{"Date": "2026-12-20", "Heures": tendance}],
        donnees_meteo=[{"Date": datetime(2024, 7, 14), "Température min (°C)": 10.7,
                        "Température max (°C)": 25.0, "Précipitations (mm)": 3.2, "Rafale max (km/h)": 45.0,
                        "Orage": 1.0}],
    )


def _appel(args):
    return am.t_meteo_jour(_db(), args, {}, now=MAINTENANT)


# --- jour cite --------------------------------------------------------------

def test_jours_demandes():
    j = lambda s: am.jours_demandes(s, AUJOURDHUI)[0]
    assert j("demain") == [date(2026, 12, 12)]
    assert j("hier") == [date(2026, 12, 10)]
    assert j("avant-hier") == [date(2026, 12, 9)]
    assert j("aujourd'hui") == [AUJOURDHUI]
    assert j("samedi") == [date(2026, 12, 12)]
    assert j("vendredi") == [AUJOURDHUI]
    assert j("vendredi prochain") == [date(2026, 12, 18)]
    assert j("dimanche dernier") == [date(2026, 12, 6)]
    assert j("vendredi dernier") == [date(2026, 12, 4)]
    assert j("2026-12-24") == [date(2026, 12, 24)]
    assert j("24/12") == [date(2026, 12, 24)]
    assert j("15 novembre") == [date(2026, 11, 15)]
    assert j("3 janvier") == [date(2027, 1, 3)]              # le plus proche, pas janvier 2026
    assert j("14/07/2024") == [date(2024, 7, 14)]
    assert j("il y a 3 jours") == [date(2026, 12, 8)]
    assert j("ce week-end") == [date(2026, 12, 12), date(2026, 12, 13)]
    assert j("le week-end dernier") == [date(2026, 12, 5), date(2026, 12, 6)]
    assert j("patate") == []
    d, alerte = am.jours_demandes("mardi 14", AUJOURDHUI)
    assert d == [date(2026, 12, 14)] and "lundi" in alerte


def test_hier_observe_avec_orage_et_heure_sans_mesure():
    r = _appel({"jour": "hier"})
    d = r["donnees"]
    assert r["disponible"] and d["jour"] == "2026-12-10"
    assert d["fiabilite"] == "observe" and d["heures_sans_mesure"] == 1    # 00h : ancienne prevision
    assert d["pluie_mm"] == 1.6 and d["heures_pluie"] == 2
    assert d["orage"] is True and d["rafale_max_kmh"] == 43
    assert "Météo d'hier (jeudi 10/12) au circuit, OBSERVÉE" in r["resume"]
    assert "14h à 16h (1,6 mm)" in r["resume"] and "ORAGE observé à 19h" in r["resume"]
    assert "observé (station Météo-France du Mans) : 23 h" in r["resume"]


def test_demain_prevu_arome_avec_foudre():
    r = _appel({"jour": "demain"})
    d = r["donnees"]
    assert d["fiabilite"] == "prevu" and d["source"].startswith("prévision Météo-France AROME")
    assert d["pluie_mm"] == 3.1 and d["heures_pluie"] == 2 and d["orage"] is True
    assert "Météo de demain (samedi 12/12)" in r["resume"] and "ORAGE prévu à 15h" in r["resume"]


def test_aujourdhui_mixte():
    d = _appel({"jour": "aujourd'hui"})["donnees"]
    assert d["fiabilite"] == "mixte"
    assert "observé (station Météo-France du Mans) : 6 h, de 00h à 05h" in d["source"]
    assert "AROME (fiable sur 48 h) : 18 h, de 06h à 23h" in d["source"]


def test_tendance_ecmwf():
    r = _appel({"jour": "2026-12-20"})
    d = r["donnees"]
    assert d["fiabilite"] == "tendance" and d["proba_pluie_max_pct"] == 40
    assert d["heures_pluie"] == 2 and d["orage"] is False
    assert "tendance ECMWF (indicative, à reconfirmer" in r["resume"]


def test_releve_quotidien_avant_2025():
    r = _appel({"jour": "14/07/2024"})
    d = r["donnees"]
    assert d["fiabilite"] == "observe" and d["tmax"] == 25.0 and d["orage"] is True
    assert d["pluie_mm"] == 3.2 and d["heures_pluie"] is None
    # 06 h UTC en ete = 8 h a Paris : la fenetre de la pluie quotidienne est dite
    assert "relevé de 8h ce jour-là à 8h le lendemain" in r["resume"]
    assert "relevé quotidien de la station Météo-France du Mans" in r["resume"]


def test_jour_hors_couverture_et_incompris():
    r = _appel({"jour": "2027-02-01"})
    assert r["disponible"] is False
    assert "les prévisions vont jusqu'au 20/12/2026" in r["resume"] and "Ne pas l'estimer" in r["resume"]
    r = _appel({"jour": "patate"})
    assert r["disponible"] is False and "non compris" in r["resume"]


def test_lieu_signale_point_unique():
    assert "pas de détail par lieu" in _appel({"jour": "demain", "lieu": "tribune 13"})["resume"]


# --- horizon -------------------------------------------------------------------

def test_pluie_horizon_debut_et_cumul():
    r = _appel({"sujet": "pluie", "horizon_h": 36})
    d = r["donnees"]
    assert d["debut"] == "10h" and d["fin"] == "demain 21h"
    assert d["debut_pluie"] == "demain 14h" and d["pluie_mm"] == 3.1 and d["heures_pluie"] == 2
    assert "début de la pluie prévu : demain 14h" in r["resume"]
    assert "max 2,5 mm/h à demain 14h" in r["resume"]
    assert [x["heure"] for x in d["serie"]] == ["demain 14h", "demain 15h"]


def test_pluie_horizon_court_sans_pluie():
    r = _appel({"sujet": "pluie", "horizon_h": 6})
    assert r["donnees"]["heures_pluie"] == 0 and r["donnees"]["debut_pluie"] is None
    assert "pas de pluie prévue" in r["resume"]


def test_orage_horizon():
    r = _appel({"sujet": "orage", "horizon_h": 48})
    d = r["donnees"]
    assert d["orage"] is True and d["debut_orage"] == "demain 15h" and d["foudre_max"] == 0.8
    assert "ORAGE prévu à partir de demain 15h" in r["resume"]


def test_chaleur_horizon():
    r = _appel({"sujet": "chaleur", "horizon_h": 24})
    d = r["donnees"]
    assert d["tmax"] is not None and d["wbgt_max_c"] is not None and d["wbgt_niveau"] == "normal"
    assert r["resume"].startswith("Chaleur au circuit, prochaines 24 h")


def test_horizon_borne():
    r = _appel({"sujet": "pluie", "horizon_h": 500})
    assert r["donnees"]["horizon_h"] == 96 and "Horizon ramené à 96 h" in r["resume"]


def test_aiguillage():
    assert am.concerne({"jour": "demain"})
    assert am.concerne({"sujet": "pluie", "horizon_h": 6})
    assert am.concerne({"sujet": "Orage"})
    assert am.concerne({"jour": "samedi", "sujet": "vent"})
    assert not am.concerne({"sujet": "vent", "horizon_h": 6})
    assert not am.concerne({"jour": "demain", "seuil_rafale_kmh": 60})
    assert not am.concerne({"jour": "  "})
    assert not am.concerne({})


def test_base_en_panne():
    class Panne:
        def __getitem__(self, nom):
            raise RuntimeError("mongo")
    r = am.t_meteo_jour(Panne(), {"jour": "demain"}, {}, now=MAINTENANT)
    assert r["disponible"] is False and "ne pas l'estimer" in r["resume"]
