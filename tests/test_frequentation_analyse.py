"""cockpit_frequentation_analyse (frequentation_analyse.py, alfred_frequentation_analyse.py).

Base factice + load_editions remplace par des editions au format reel
(chiffres de la base lus le 11/12/2026 : 24H AUTOS 2026 / 2025, 24H MOTOS
2026, INTER ECURIES 2026), pour que le test ne depende ni de la base ni du
rejeu des archives. La verification en lecture reelle (pics 24H AUTOS 2026,
porte la plus chargee le J+1) est un script hors depot.
"""

import json
import os
from datetime import datetime

import pytest

import alfred_frequentation as AF
import alfred_frequentation_analyse as AFA
import alfred_tools
import frequentation_analyse as FA
import live_frequentation
import scan_frequentation
from conftest import FakeDb  # noqa: E402

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=AFA.TZ_PARIS)


def _day(date, offset, pic=None, heure=None, entrees=None, motif=None):
    mesure = pic is not None and motif is None
    d = {"date": date, "offset": offset, "peak_present": pic if mesure else None,
         "peak_hour": heure if mesure else None, "entrees": entrees if mesure else None,
         "measured": mesure}
    if not mesure:
        d["unmeasured_reason"] = motif or "aucune_mesure"
    return d


def _serie(offset, points, pas=15):
    """points = {'HH:MM': presents} -> hourly de load_editions."""
    out = []
    for hhmm, p in sorted(points.items()):
        h, m = int(hhmm[:2]), int(hhmm[3:])
        out.append({"slot": offset * 96 + h * 4 + m // 15, "offset": offset, "hour": h,
                    "minute": m, "present": p})
    return out


A2026 = {"year": 2026, "race_date": "2026-06-13", "source": "live_controle", "granularity": "15min",
         "doors": 29, "counter_initial": {"current": 2326, "reset_in_window": False},
         "days": [_day("2026-06-03", -10, 2350, "16:13", 970),
                  _day("2026-06-12", -1, 38209, "16:20", 101049),
                  _day("2026-06-13", 0, 141777, "16:08", 247400),
                  _day("2026-06-14", 1, 108247, "00:02", 154548),
                  _day("2026-06-15", 2, 91077, "10:30", None, motif="compteur_fige")],
         "hourly": _serie(0, {"15:00": 130781, "15:45": 139846, "16:00": 141493, "16:15": 141611,
                              "16:30": 141000})}
A2025 = {"year": 2025, "race_date": "2025-06-14", "source": "collecte_temps_reel",
         "granularity": "horaire", "doors": 29,
         "days": [_day("2025-06-13", -1, 37999, "16:00", 83922),
                  _day("2025-06-14", 0, 138600, "16:00", 215698),
                  _day("2025-06-15", 1, 108960, "14:00", 152804)],
         "hourly": _serie(0, {"15:00": 129117, "16:00": 138600})}
A2024 = {"year": 2024, "race_date": "2024-06-15", "source": "collecte_temps_reel",
         "granularity": "horaire", "doors": 26,
         "days": [_day("2024-06-14", -1, 35406, "16:00", 87944),
                  _day("2024-06-15", 0, 127551, "16:00", 201302)],
         "hourly": []}
M2026 = {"year": 2026, "race_date": "2026-04-18", "source": "live_controle", "granularity": "15min",
         "doors": 19, "counter_initial": {"current": 8916, "reset_in_window": False},
         "days": [_day("2026-04-18", 0, 48322, "15:05", 68580),
                  _day("2026-04-19", 1, 39195, "13:41", 37686),
                  _day("2026-04-20", 2, 26076, "10:35", 9)],
         "hourly": []}
M2025 = {"year": 2025, "race_date": "2025-04-19", "source": "collecte_temps_reel",
         "granularity": "horaire", "doors": 18,
         "days": [_day("2025-04-19", 0, 35885, "15:00", 61276),
                  _day("2025-04-20", 1, 27224, "14:00", 38262)], "hourly": []}
IE2026 = {"year": 2026, "race_date": "2026-11-07", "source": "live_controle", "granularity": "15min",
          "doors": 7, "counter_initial": {"current": 16631, "reset_in_window": False},
          "days": [_day("2026-11-07", 0, 17670, "16:10", 2130),
                   _day("2026-11-08", 1, 18563, "15:22", 2683)], "hourly": []}

EDITIONS = {"24H AUTOS": [A2026, A2025, A2024], "24H MOTOS": [M2026, M2025],
            "INTER ÉCURIES": [IE2026]}
PUBLICS = {("24H AUTOS", 2026): ["2026-06-07", "2026-06-12", "2026-06-13", "2026-06-14"]}


def _db(**cols):
    base = dict(
        evenement=[{"nom": "24H AUTOS", "short": "24HA"}, {"nom": "24H MOTOS", "short": "24HM"},
                   {"nom": "INTER ÉCURIES", "short": "IE"}, {"nom": "GPF", "short": "GPF"},
                   {"nom": "24H CAMIONS", "short": "24HC"}],
        parametrages=[])
    base.update(cols)
    return FakeDb(**base)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    AFA.vider_cache()
    appels = []

    def load(db, event, year, back=2, source_priority=None):
        appels.append((event, year))
        return [dict(e) for e in EDITIONS.get(event, []) if e["year"] <= int(year)]
    monkeypatch.setattr(scan_frequentation, "load_editions", load)
    monkeypatch.setattr(live_frequentation, "_public_days",
                        lambda db, ev, y: PUBLICS.get((ev, int(y)), []))
    monkeypatch.setattr(AF, "edition_en_base", lambda db, ev, y: None)
    yield appels
    AFA.vider_cache()


def _call(args, db=None, ctx=None):
    return AFA.t_frequentation_analyse(db or _db(), args, ctx or {}, now=NOW)


# ---------------------------------------------------------------------------
# Lecture des parametres
# ---------------------------------------------------------------------------

def test_lecture_des_mots_de_l_operateur():
    assert FA.lire_heure("16h30") == "16:30"
    assert FA.lire_heure("16:05") == "16:05"
    assert FA.lire_heure("9h") == "09:00"
    assert FA.lire_heure("maintenant", NOW.replace(hour=14, minute=37)) == "14:30"
    assert FA.lire_heure("demain soir") == "invalide"
    assert FA.lire_metrique("pic de présents") == "pic"
    assert FA.lire_metrique("entrées par porte") == "entrees_porte"
    assert FA.lire_metrique("billets vendus") == "billets"
    assert FA.lire_metrique("", heure="16:00") == "presents"
    assert FA.lire_granularite("heure par heure") == "heure"
    assert FA.lire_granularite("par semaine") == "semaine"
    assert FA.lire_perimetre("musée") == "musee"
    assert FA.lire_perimetre("visites libres") == "visites_libres"
    assert FA.lire_agregat("médiane") == "mediane"
    assert FA.lire_ordre("croissant") == "croissant"
    assert FA.lire_top("les 5 premiers") == 5
    assert FA.lire_top("50") == FA.TOP_MAX
    jours = [{"date": "2026-06-12", "offset": -1}, {"date": "2026-06-13", "offset": 0},
             {"date": "2026-06-14", "offset": 1}]
    assert FA.lire_offset("samedi", jours) == 0
    assert FA.lire_offset("J+1", jours) == 1
    assert FA.lire_offset("veille", jours) == -1
    assert FA.lire_offset("jour de course", jours) == 0
    assert FA.lire_offset("2026-06-14", jours) == 1
    assert FA.lire_offset("2026-07-01", jours) == "hors"
    assert FA.lire_offset("n'importe quoi", jours) == "invalide"


# ---------------------------------------------------------------------------
# Enceinte : pics, ecarts, reserves
# ---------------------------------------------------------------------------

def test_pic_par_jour_compare_ecart_calcule_par_cockpit():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "l'an dernier"})
    assert r["disponible"] and r["vue"] == "analyse"
    j0 = next(l for l in r["donnees"]["lignes"] if l["cle"].get("offset") == 0)
    assert j0["valeurs"] == {"2026": 141777, "2025": 138600}
    assert j0["ecart_abs"] == {"2025": 3177}
    assert j0["ecart_pct"] == {"2025": 2.3}
    assert "Pic de l'édition : 2026 141 777 le samedi 13 juin (J0) à 16:08" in r["resume"]
    assert "+3 177 (+2,3 %) vs 2025" in r["resume"]
    # Pic de nuit contre pic de journee : aucun ecart, reserve dite
    j1 = next(l for l in r["donnees"]["lignes"] if l["cle"].get("offset") == 1)
    assert "ecart_abs" not in j1
    assert "pic_apres_minuit" in r["donnees"]["reserves"]
    assert "J+1 2026 à 00:02" in r["resume"]
    # Pas de mesure different (live contre serie horaire) : dit
    assert "pas_mesure_different" in r["donnees"]["reserves"]
    assert "1 à 3 %" in r["resume"]
    assert r["resolu"]["annees"] == ["2026", "2025"]


def test_jours_les_plus_calmes_sur_les_jours_publics_seulement():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "top": "3", "ordre": "croissant"})
    assert "jours_publics_seuls" in r["donnees"]["reserves"]
    assert "J-10" not in r["resume"].splitlines()[0]
    assert "jours publics seulement" in r["resume"]


def test_jour_non_public_signale_et_sans_ecart_face_a_un_jour_public():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "2025"})
    assert "jour_non_public" in r["donnees"]["reserves"]
    assert "2026 J-10" in r["resume"]
    # Jour sans mesure (compteur fige) : jamais zero
    j2 = [l for l in r["donnees"]["lignes"] if l["cle"].get("offset") == 2]
    assert not j2   # aucune edition ne le mesure : pas de ligne


def test_fausse_journee_ecartee_et_compteur_non_remis_a_zero_sans_ecart():
    r = _call({"evenement": "24H MOTOS", "annee": "2026", "comparer_avec": "2025"})
    j2 = next(l for l in r["donnees"]["lignes"] if l["cle"].get("offset") == 2)
    assert j2["valeurs"]["2026"] is None
    assert "fausse_journee" in r["donnees"]["reserves"]
    assert "26 076 présents pour 9 entrées" in r["resume"]
    # Solde initial 8 916 > 2 % du pic : aucun ecart, reserve dite
    j0 = next(l for l in r["donnees"]["lignes"] if l["cle"].get("offset") == 0)
    assert j0["valeurs"] == {"2026": 48322, "2025": 35885}
    assert "ecart_abs" not in j0
    assert "compteur_non_remis_a_zero" in r["donnees"]["reserves"]
    assert "solde de départ 8 916" in r["resume"]
    # Pic de l'edition : la fausse journee n'y entre pas
    assert r["donnees"]["editions"][0]["reserves"]


def test_inter_ecuries_compteur_non_remis_a_zero_signale():
    r = _call({"evenement": "inter ecuries", "annee": "2026"})
    assert "solde de départ 16 631" in r["resume"]
    assert "compteur_non_remis_a_zero" in r["donnees"]["reserves"]


def test_presents_a_heure_fixe_pas_different_sans_ecart():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "2025",
               "heure": "16:10", "jour": "samedi"})
    assert r["resolu"]["metrique"] == "presents"
    l = r["donnees"]["lignes"][0]
    # dernier point <= 16:10 : 16:00 (141 493) ; 2025 serie horaire : 16:00
    assert l["valeurs"] == {"2026": 141493, "2025": 138600}
    assert "ecart_abs" not in l
    assert "heure_pas_different" in r["donnees"]["reserves"]


def test_presents_a_heure_fixe_meme_pas_ecart():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "heure": "15:00", "jour": "J0"})
    assert r["donnees"]["lignes"][0]["valeurs"] == {"2026": 130781}
    assert "130 781 à 15:00" in r["resume"]


def test_granularite_heure_pic_dans_l_heure():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "granularite": "heure", "jour": "J0"})
    par_h = {l["cle"]["heure"]: l["valeurs"]["2026"] for l in r["donnees"]["lignes"]}
    assert par_h == {"15h": 139846, "16h": 141611}
    assert r["donnees"]["lignes"][1]["heures_pic"]["2026"] == "16:15"


def test_agregat_entre_editions_et_mediane():
    r = _call({"evenement": "24H AUTOS", "comparer_avec": "toutes", "granularite": "edition",
               "agregat": "mediane"})
    assert r["donnees"]["agregat"] == {"valeur": 138600, "n": 3}
    assert "Médiane sur 3 édition(s)" in r["resume"]
    r = _call({"evenement": "24H AUTOS", "comparer_avec": "toutes", "granularite": "edition",
               "agregat": "moyenne"})
    assert r["donnees"]["agregat"]["valeur"] == round((141777 + 138600 + 127551) / 3.0)


def test_top_et_ordre():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "top": "2"})
    ls = r["donnees"]["lignes"]
    assert [l["valeurs"]["2026"] for l in ls] == [141777, 108247]
    assert [l["rang"] for l in ls] == [1, 2]
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "top": "1", "ordre": "croissant"})
    # Jours publics seulement (J-10, 2 350 presents, est un jour de montage)
    assert r["donnees"]["lignes"][0]["valeurs"]["2026"] == 38209


def test_entrees_non_comparables_entre_sources():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "metrique": "entrees",
               "comparer_avec": "2025", "jour": "J0"})
    l = r["donnees"]["lignes"][0]
    assert l["valeurs"] == {"2026": 247400, "2025": 215698}
    assert "ecart_abs" not in l
    assert "entrees_non_comparables" in r["donnees"]["reserves"]


def test_semaine_refusee_hors_musee():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "granularite": "semaine"})
    assert r["resolu"]["granularite"] == "jour"
    assert "musée et aux visites libres" in r["resume"]


def test_comparer_evenement():
    r = _call({"evenement": "24H MOTOS", "annee": "2026", "comparer_evenement": "24H AUTOS",
               "granularite": "edition"})
    assert [e.get("label") for e in r["donnees"]["editions"]] == ["24H MOTOS 2026", "24H AUTOS 2026"]
    assert r["donnees"]["lignes"][0]["valeurs"] == {"24H MOTOS 2026": 48322, "24H AUTOS 2026": 141777}


def test_billets_pas_encore_disponible():
    r = _call({"evenement": "24H AUTOS", "metrique": "billets"})
    assert r["disponible"] is False
    assert "pas encore disponibles dans cet outil" in r["resume"]


def test_evenement_inconnu_et_jour_hors_edition():
    r = _call({"evenement": "fete de la musique"})
    assert r["disponible"] is False
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "jour": "2026-08-01"})
    assert "ne fait pas partie" in r["resume"]


# ---------------------------------------------------------------------------
# Tous les evenements, cache
# ---------------------------------------------------------------------------

def test_toutes_classement_et_cache(monkeypatch, _env):
    import live_scan_units
    monkeypatch.setattr(live_scan_units, "list_live_editions",
                        lambda db, use_cache=True: [("24H AUTOS", 2026), ("24H MOTOS", 2026),
                                                    ("INTER ÉCURIES", 2026)])
    db = _db()
    r = AFA.t_frequentation_analyse(db, {"evenement": "toutes", "annee": "2026"}, {}, now=NOW)
    assert r["vue"] == "classement"
    assert [l["cle"]["evenement"] for l in r["donnees"]["lignes"]] == \
        ["24H AUTOS", "24H MOTOS", "INTER ÉCURIES"]
    assert [l["rang"] for l in r["donnees"]["lignes"]] == [1, 2, 3]
    assert "1. 24H AUTOS : 141 777 le samedi 13 juin (J0) à 16:08" in r["resume"]
    assert "24H MOTOS 2026" in r["resume"] and "INTER ÉCURIES 2026" in r["resume"]
    n = len(_env)
    r2 = AFA.t_frequentation_analyse(db, {"evenement": "toutes", "annee": "2026", "top": "1"},
                                     {}, now=NOW)
    assert len(_env) == n          # cache module : aucun rechargement
    assert len(r2["donnees"]["lignes"]) == 1


# ---------------------------------------------------------------------------
# Entrees par porte
# ---------------------------------------------------------------------------

def _raw_portes():
    t = datetime
    return {"portes": {
        "PORTE NORD PIETONS": {"kind": "porte", "buckets": {
            t(2026, 6, 14, 10, 0): [30000, 500, 10, 0, 50, 0],
            t(2026, 6, 14, 11, 30): [9094, 100, 0, 0, 0, 0]}},
        "PORTE EST": {"kind": "porte", "buckets": {t(2026, 6, 14, 9, 0): [20000, 0, 0, 0, 0, 0]}},
        "ACCES TRIBUNE 08": {"kind": "zone", "buckets": {t(2026, 6, 14, 9, 0): [90000, 0, 0, 0, 0, 0]}},
    }}


def test_porte_la_plus_chargee_du_jour(monkeypatch):
    import portes_etat
    fen = []

    def charger(db, event, year, l0=None, l1=None, use_cache=True):
        fen.append((l0, l1))
        return _raw_portes() if int(year) == 2026 else None
    monkeypatch.setattr(portes_etat, "charger", charger)
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "metrique": "entrees_porte",
               "jour": "J+1", "top": "1"})
    assert r["vue"] == "portes"
    l = r["donnees"]["lignes"][0]
    assert l["cle"]["porte"] == "PORTE NORD PIETONS"
    assert l["valeurs"] == {"2026": 39094}
    assert "1. PORTE NORD PIETONS : 39 094" in r["resume"]
    # Une seule journee lue
    assert fen[0] == (datetime(2026, 6, 14), datetime(2026, 6, 15))


def test_entrees_par_porte_jamais_comparees_entre_editions(monkeypatch):
    import portes_etat
    monkeypatch.setattr(portes_etat, "charger",
                        lambda db, e, y, l0=None, l1=None, use_cache=True: _raw_portes())
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "metrique": "entrees_porte",
               "granularite": "edition", "comparer_avec": "2025"})
    assert all("ecart_abs" not in l for l in r["donnees"]["lignes"])
    assert "entrees_porte_non_comparables" in r["donnees"]["reserves"]
    # Les zones (tribunes) ne sont pas des portes de l'enceinte
    assert all(l["cle"].get("porte") != "ACCES TRIBUNE 08" for l in r["donnees"]["lignes"])


# ---------------------------------------------------------------------------
# Musee et visites libres
# ---------------------------------------------------------------------------

def _musee_db():
    jours = []
    for i, v in enumerate([50, 60, 70, 80, 90, 100, 110]):
        d = "2026-11-%02d" % (30 + i) if i == 0 else "2026-12-%02d" % i
        jours.append({"_id": d, "date": d, "visiteurs": v, "source": "compteur",
                      "visiteurs_compteur": v, "visiteurs_tx": v, "tx_complet": True,
                      "pic_heure": {"heure": "14", "n": v // 4}, "par_heure": {"14": v // 4}})
    site = [{"_id": "2026-11-19", "date": "2026-11-19", "entrees": 34246, "entrees_compteur": 34246,
             "entrees_tx": 3, "tx_complet": True, "source": "compteur",
             "presents_max": {"n": 34246, "heure": "11:36"}},
            {"_id": "2026-11-21", "date": "2026-11-21", "entrees": 321, "entrees_compteur": 321,
             "entrees_tx": 320, "tx_complet": True, "source": "compteur",
             "presents_max": {"n": 120, "heure": "16:26"}}]
    jours.append({"_id": "2026-12-11", "date": "2026-12-11", "visiteurs": 12, "source": "compteur",
                  "tx_complet": True, "pic_heure": {"heure": "10", "n": 12},
                  "dernier_releve": datetime(2026, 12, 11, 8, 56)})
    return _db(musee_jours=jours, musee_site_jours=site)


def test_musee_par_semaine_et_journee_en_cours():
    r = _call({"perimetre": "musée", "granularite": "semaine", "du": "2026-11-30"},
              db=_musee_db())
    assert r["vue"] == "musee"
    ls = r["donnees"]["lignes"]
    assert ls[0]["valeurs"]["2026"] == 50 + 60 + 70 + 80 + 90 + 100 + 110   # 30/11 -> 06/12
    assert ls[1]["valeurs"]["2026"] == 12                                   # 07/12 -> 11/12
    assert "journee_en_cours" in r["donnees"]["reserves"]
    assert "projection" in r["resume"]
    assert "periode_incomplete" in r["donnees"]["reserves"]


def test_musee_aujourd_hui_heure_du_releve_a_paris():
    r = _call({"perimetre": "musee", "jour": "aujourd'hui"}, db=_musee_db())
    assert r["donnees"]["lignes"][0]["valeurs"] == {"2026": 12}
    assert "en cours à 09:56" in r["resume"]          # 08:56 UTC = 09:56 a Paris


def test_visites_libres_compteur_aberrant_ecarte():
    r = _call({"perimetre": "visites libres", "du": "2026-11-19", "au": "2026-11-21",
               "metrique": "entrees", "top": "1"}, db=_musee_db())
    assert r["donnees"]["lignes"][0]["valeurs"]["2026"] == 321
    assert "compteur_aberrant" in r["donnees"]["reserves"]
    assert "34 246 au compteur pour 3 passages" in r["resume"]


def test_musee_comparaison_sans_historique():
    r = _call({"perimetre": "musee", "jour": "2026-12-01", "comparer_avec": "l'an dernier"},
              db=_musee_db())
    l = r["donnees"]["lignes"][0]
    assert l["valeurs"] == {"2026": 60, "2025": None}
    assert "historique_court" in r["donnees"]["reserves"]


# ---------------------------------------------------------------------------
# Premiere ligne = reponse directe, reserve qui compte comprise
# ---------------------------------------------------------------------------

def _l1(r):
    lignes = r["resume"].split("\n")
    assert "heures de Paris" in lignes[1]          # puis l'entete de portee
    return lignes[0]


def test_premiere_ligne_comparaison_pic_de_l_edition():
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "2025"})
    l1 = _l1(r)
    assert l1.startswith("24H AUTOS : Pic de l'édition : 2026 141 777 le samedi 13 juin (J0) à 16:08"
                         " | 2025 138 600 le samedi 14 juin (J0) à 16:00 ; écart 2026 : +3 177 (+2,3 %)")
    assert "série horaire contre mesure fine" in l1


def test_premiere_ligne_garde_la_reserve_majore_et_fausse_journee():
    l1 = _l1(_call({"evenement": "24H MOTOS", "annee": "2026", "comparer_avec": "2025"}))
    assert "2026 majoré : compteur non remis à zéro, sans écart" in l1
    assert "écart" not in l1.split("(")[0]
    l1 = _l1(_call({"evenement": "24H MOTOS", "annee": "2026", "jour": "J+2"}))
    assert "écarté (fausse journée)" in l1 and "fausse journée écartée" in l1


def test_premiere_ligne_pic_de_nuit():
    l1 = _l1(_call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "2025",
                    "jour": "J+1"}))
    assert "2026 108 247 à 00:02" in l1
    assert "2026 pic de nuit, pas l'affluence de la journée" in l1


def test_premiere_ligne_top_porte_sans_doublon(monkeypatch):
    import portes_etat
    monkeypatch.setattr(portes_etat, "charger",
                        lambda db, e, y, l0=None, l1=None, use_cache=True: _raw_portes())
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "metrique": "entrees_porte",
               "jour": "J+1", "top": "1"})
    assert _l1(r) == "24H AUTOS, entrées par porte : 1. PORTE NORD PIETONS : 39 094"
    assert r["resume"].count("PORTE NORD PIETONS") == 1


def test_premiere_ligne_presents_a_une_heure_et_agregat():
    l1 = _l1(_call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "2025",
                    "heure": "16:10", "jour": "samedi"}))
    assert l1.startswith("24H AUTOS, présents à 16:10 : samedi, J0 (jour de course) 16:10 : "
                         "2026 141 493 à 16:00 | 2025 138 600 à 16:00")
    assert "pas de mesure différent à heure fixe, sans écart" in l1
    r = _call({"evenement": "24H AUTOS", "comparer_avec": "toutes", "granularite": "edition",
               "agregat": "mediane"})
    assert _l1(r).startswith("24H AUTOS : Médiane sur 3 édition(s) (2026, 2025, 2024) : "
                             "138 600 personnes présentes")
    assert r["resume"].count("Médiane") == 1


def test_premiere_ligne_semaine_la_plus_forte():
    l1 = _l1(_call({"perimetre": "musee", "granularite": "semaine", "du": "2026-11-30"},
                   db=_musee_db()))
    assert l1.startswith("Musée des 24 Heures, visiteurs : Semaine la plus forte : "
                         "semaine du lundi 30 novembre au dimanche 6 décembre : 560")


# ---------------------------------------------------------------------------
# Taille, forme, regles du depot
# ---------------------------------------------------------------------------

def test_taille_bornee_resume_intact(monkeypatch):
    from datetime import date, timedelta
    longue = dict(A2026, days=[_day((date(2026, 4, 23) + timedelta(days=i)).isoformat(), i - 51,
                                    1000 + i, "12:00", 900 + i) for i in range(40)] + A2026["days"])
    monkeypatch.setitem(EDITIONS, "24H AUTOS", [longue, A2025, A2024])
    r = _call({"evenement": "24H AUTOS", "annee": "2026", "comparer_avec": "toutes"})
    assert len(r["resume"]) <= FA.RESUME_MAX
    assert len(json.dumps(r, ensure_ascii=False, default=str)) <= FA.RESULTAT_MAX
    b = alfred_tools._borner(r)
    assert b["resume"] == r["resume"] and not b.get("tronque")
    assert "Réserves :" in r["resume"]


def test_aucun_guillemet_typographique_dans_le_code():
    racine = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for nom in ("frequentation_analyse.py", "alfred_frequentation_analyse.py",
                os.path.join("tests", "test_frequentation_analyse.py")):
        with open(os.path.join(racine, nom), encoding="utf-8") as f:
            txt = f.read()
        for c in (chr(0x2018), chr(0x2019), chr(0x201C), chr(0x201D)):
            assert c not in txt, (nom, c)
