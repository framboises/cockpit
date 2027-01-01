"""Detail des alertes au poignet, et surtout ce qui n'en sort pas."""
import json
from datetime import datetime, timezone

import pytest
import watch_alertes as A
import watch_state
from conftest import FakeDb

T = datetime(2026, 12, 26, 17, 44)          # naif UTC, 18:44 a Paris
OID = "6b2ffce249178b06540613c0"


def doc(slug, **kw):
    return dict({"_id": OID, "definition_slug": slug, "triggeredAt": T}, **kw)


def habille(detection, d, db=None, prenables=(), **definition):
    return A.habiller(db or FakeDb(), d, dict({"detection_type": detection}, **definition), prenables)


INTRUSION = doc("campus", title="Intrusion", message="Pieton detecte sur EXT 21", actionData={
    "target_type": "human", "camera_label": "EXT 21", "zones": ["Parking B"], "event_label": "Intrusion de zone"})


def test_intrusion_detaillee_mais_privee():
    a = habille("detection_intrusion", INTRUSION)
    assert (a["k"], a["h"]) == ("int", "INTRUSION")
    assert "d" not in a and a["_x"]["d"] == ["Pieton", "EXT 21", "Zone : Parking B"]
    assert a["_x"]["s"] == 1


@pytest.mark.parametrize("terrain", [False, None, 1, "true"])
def test_sans_droit_terrain_rien_de_sensible_ne_sort(terrain):
    a = dict(habille("detection_intrusion", INTRUSION), l=3, m="Campus")
    brut = json.dumps(A.pour([a], terrain, True))
    for secret in ("EXT 21", "Parking B", "Pieton", OID, "_x"):
        assert secret not in brut


def test_avec_droit_terrain_et_sans_toucher_au_payload_partage():
    a = dict(habille("detection_intrusion", INTRUSION, prenables={"campus"}), l=3, m="Campus")
    servi = A.pour([a], True, True)[0]
    assert servi["d"][0] == "Pieton" and servi["r"] == 1 and servi["o"] == OID and "_x" not in servi
    assert "r" not in A.pour([a], True, False)[0]
    assert "d" not in a and "_x" in a


def test_type_inconnu_sensible_par_defaut():
    a = habille("detecteur_de_demain", doc("z", title="Titre", message="M. Dupont au stand 4"), name="Nouveau")
    assert a["h"] == "NOUVEAU" and "Dupont" not in json.dumps(A.pour([a], False))


def test_sos_et_main_courante():
    sos = habille("field_sos", doc("field_sos", title="SOS - Patrouille 12", actionData={
        "device_name": "Patrouille 12", "battery": 64, "lat": 47.95, "lng": 0.22}))
    assert sos["_x"]["d"] == ["Patrouille 12", "Batterie 64 %"] and sos["_x"]["p"] == [47.95, 0.22]
    f = habille("pcorg_urgency", doc("pcorg-secours-ua", actionData={
        "category": "PCO.Secours", "niveau_urgence": "UA", "zone": "Tribune 12", "text": "Malaise", "pcorg_id": "f1"}),
        db=FakeDb(pcorg=[{"_id": "f1", "gps": {"coordinates": [0.21, 47.94]}}]))
    assert (f["k"], f["h"]) == ("med", "SECOURS")
    assert f["_x"]["d"] == ["UA . Tribune 12", "Malaise"] and f["_x"]["p"] == [47.94, 0.21]


def test_pluie_debut_intensite_fin():
    heures = [{"Heure": "%02d:00" % h, "Pluviom\u00e9trie (mm)": mm}
              for h, mm in ((17, 0.0), (18, 0.0), (19, 4.2), (20, 1.0), (21, 0.0))]
    db = FakeDb(meteo_previsions=[{"Date": "2026-12-26", "Heures": heures}])
    d = doc("pluie", message="Pluie prevue a 19:00 (4.2 mm) - actuellement sec")
    assert habille("meteo_rain_onset", d, db=db)["d"] == ["Debut 19:00", "4.2 mm/h, moderee", "Fin vers 21:00"]
    # Sans prevision, aucune fin inventee.
    assert habille("meteo_rain_onset", d)["d"] == ["Debut 19:00", "4.2 mm/h, moderee"]


def test_vent_trafic_porte():
    v = habille("meteo_threshold", doc("v", title="ALERTE VENT", message="Rafales de 72 km/h prevues a 16:00"))
    assert (v["k"], v["h"], v["d"]) == ("ven", "ALERTE VENT", ["Rafales de 72 km/h", "prevues a 16:00"])
    p = habille("meteo_threshold", doc("p", title="VIGILANCE PLUIE", message="Precipitations de 8.0 mm prevues a 16:00"),
                params={"field": "pluviometrie"})
    assert p["k"] == "plu"
    t = habille("traffic_cluster", doc("t", message="Zone critique : 6 bouchons -- Rue Henri Champion", actionData={
        "pins": [{"lat": 47.98, "lon": 0.24}, {"lat": 47.99, "lon": 0.25}, {"lat": 47.985, "lon": 0.245}]}))
    assert t["d"] == ["Rue Henri Champion", "6 bouchons"] and t["p"] == [47.985, 0.245]
    s = habille("door_saturation_forecast", doc("s", message="x", actionData={
        "door": "PORTE EST", "predicted_rate": 1800, "predicted_at": "10:05", "agents_needed": 2}))
    assert s["d"] == ["PORTE EST", "1800/h vers 10:05", "Prevoir +2 agents"]


def test_une_alerte_illisible_part_quand_meme():
    db = FakeDb(cockpit_alert_definitions=[{"slug": "a", "detection_type": "traffic_cluster"}])
    mauvais = doc("a", message=12)
    sortie = watch_state.select_alerts([mauvais], [{"slug": "a", "level": 2, "label": "Trafic"}], A.habilleur(db, [mauvais]))
    assert sortie[0]["l"] == 2 and sortie[0]["m"] == "Trafic"


def test_essais_tous_annonces_comme_essais():
    for nom, (genre, titre, lignes) in A.EXEMPLES.items():
        assert len(titre) <= A.TITRE_MAX and len(lignes) <= A.LIGNES_MAX
        assert "ssai" in lignes[0] or "Test" in lignes[0], nom


def _heures(*paires):
    return [{"Heure": "%02d:00" % h, "Pluviom\u00e9trie (mm)": mm} for h, mm in paires]


def test_pluie_de_minuit_annoncee_la_veille():
    db = FakeDb(meteo_previsions=[
        {"Date": "2026-12-26", "Heures": _heures((0, 0.0), (1, 0.0), (23, 0.0))},
        {"Date": "2026-12-27", "Heures": _heures((0, 1.0), (1, 2.0), (2, 0.5), (3, 0.0))}])
    d = doc("pluie", message="Pluie prevue a 00:00 (1.0 mm) - actuellement sec")
    d["triggeredAt"] = datetime(2026, 12, 26, 22, 30)       # 23:30 a Paris
    assert habille("meteo_rain_onset", d, db=db)["d"][2] == "Fin vers 03:00"


def test_pluie_qui_passe_minuit():
    db = FakeDb(meteo_previsions=[
        {"Date": "2026-12-26", "Heures": _heures((19, 1.0), (23, 1.0))},
        {"Date": "2026-12-27", "Heures": _heures((0, 1.0), (1, 0.0))}])
    d = doc("pluie", message="Pluie prevue a 19:00 (1.0 mm)")
    assert habille("meteo_rain_onset", d, db=db)["d"][2] == "Fin vers 01:00"


def test_vent_avec_maximum():
    v = habille("meteo_threshold", doc("v", title="ALERTE VENT",
                message="Rafales de 72 km/h prevues a 12:00, maximum 90 km/h a 14:00"))
    assert v["d"] == ["Rafales de 72 km/h", "prevues a 12:00", "Maximum 90 km/h a 14:00"]
