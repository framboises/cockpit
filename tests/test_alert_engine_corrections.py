"""Corrections de la centrale d'alerte du 01/01/2027 (docs/claude/alertes.md).

Double Mongo local, jamais la vraie base, jamais d'envoi WhatsApp.
"""

import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from pymongo.errors import DuplicateKeyError

os.environ.setdefault("TITAN_ENV", "dev")
import alert_engine as AE  # noqa: E402
import pcorg_history as PH  # noqa: E402
import whatsapp as W  # noqa: E402
from test_alert_engine_door_saturation import Coll as _Coll, _match  # noqa: E402

PARIS = ZoneInfo("Europe/Paris")
PLUIE = "Pluviom\u00e9trie (mm)"
VENT = "Vent rafale (km/h)"


class Coll(_Coll):
    def update_one(self, query, update, upsert=False):
        inconnus = set(update) - {"$set", "$setOnInsert"}
        if inconnus:
            raise NotImplementedError(inconnus)
        res = type("R", (), {"modified_count": 0})()
        for d in self.docs:
            if _match(d, query):
                d.update(update.get("$set", {}))
                res.modified_count = 1
                return res
        if upsert:
            if "_id" in query and any(d.get("_id") == query["_id"] for d in self.docs):
                raise DuplicateKeyError("E11000")
            new = {k: v for k, v in query.items() if not k.startswith("$")}
            new.update(update.get("$setOnInsert", {}))
            new.update(update.get("$set", {}))
            self.docs.append(new)
        return res


class DB(dict):
    def __init__(self, **cols):
        super().__init__({k: Coll(v) for k, v in cols.items()})

    def __missing__(self, name):
        self[name] = Coll()
        return self[name]


@pytest.fixture
def base(monkeypatch):
    def faire(**cols):
        db = DB(**cols)
        monkeypatch.setattr(AE, "get_db", lambda: db)
        return db
    return faire


def paris(j, h, m=0):
    return datetime(2027, 1, j, h, m, tzinfo=PARIS).astimezone(timezone.utc)


def prevision(jour, cle, valeurs, defaut=0.0):
    return {"Date": "2027-01-%02d" % jour,
            "Heures": [{"Heure": "%02d:00" % h, cle: valeurs.get(h, defaut)} for h in range(24)]}


def naif(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


# --- Meteo : seuils ---------------------------------------------------------

DEF_VENT = {"slug": "meteo-vent", "params": {"field": "vent_rafale", "warn": 60, "alert": 80, "unit": "km/h"}}
TEMPETE = {7: 58, 8: 68, 9: 81, 10: 95, 11: 90, 12: 100, 13: 99, 14: 98, 15: 91, 16: 78, 17: 61, 18: 46}


class TestMeteoSeuil:
    def lancer(self, now):
        return AE.detect_meteo_threshold(DEF_VENT, {"now": now})

    def test_tempete_du_01_01(self, base):
        base(meteo_previsions=[prevision(1, VENT, TEMPETE)])
        assert self.lancer(paris(1, 0)) is None          # plus d'alerte a minuit
        vig = self.lancer(paris(1, 5))
        assert vig["title"] == "VIGILANCE VENT" and "68 km/h prevues a 08:00" in vig["message"]
        assert self.lancer(paris(1, 5, 30)) is None
        al = self.lancer(paris(1, 6))
        assert al["title"] == "ALERTE VENT"
        assert al["message"] == "Rafales de 81 km/h prevues a 09:00, maximum 100 km/h a 12:00"
        assert al["expiresAt"] == paris(1, 18)           # fin de l'episode (17 h incluse)
        assert al["actionData"]["persistent"] is True
        assert self.lancer(paris(1, 11)) is None

    def test_l_alerte_remplace_la_vigilance(self, base):
        db = base(meteo_previsions=[prevision(1, VENT, TEMPETE)],
                  cockpit_active_alerts=[{"dedup_key": "meteo-vent-2027-01-01-vigilance", "expiresAt": paris(1, 18)}])
        self.lancer(paris(1, 6))
        assert db["cockpit_active_alerts"].docs[0]["expiresAt"] == paris(1, 6)

    def test_episode_a_cheval_sur_minuit_une_seule_alerte(self, base):
        base(meteo_previsions=[prevision(1, VENT, {23: 85}), prevision(2, VENT, {0: 85, 1: 85})])
        assert self.lancer(paris(1, 20))
        assert self.lancer(paris(2, 0)) is None

    def test_annonce_la_veille_au_soir(self, base):
        base(meteo_previsions=[prevision(1, VENT, {}), prevision(2, VENT, {0: 90})])
        assert self.lancer(paris(1, 22))["timeStr"] == "00:00"

    def test_sans_prevision_ni_depassement(self, base):
        base()
        assert self.lancer(paris(1, 6)) is None
        base(meteo_previsions=[prevision(1, VENT, {8: 59})])
        assert self.lancer(paris(1, 6)) is None


# --- Meteo : pluie imminente -------------------------------------------------

class TestPluieImminente:
    def lancer(self, now, **params):
        return AE.detect_meteo_rain_onset({"slug": "pluie", "params": params}, {"now": now})

    def test_bruine_ignoree(self, base):
        base(meteo_previsions=[prevision(1, PLUIE, {12: 0.1, 15: 0.4, 18: 0.5})])
        assert self.lancer(paris(1, 11, 30)) is None
        assert self.lancer(paris(1, 14, 30)) is None
        assert self.lancer(paris(1, 17, 30))["message"] == "Pluie prevue a 18:00 (0.5 mm) - actuellement sec"

    def test_n_affirme_pas_sec_apres_une_bruine(self, base):
        base(meteo_previsions=[prevision(1, PLUIE, {11: 0.2, 12: 1.0})])
        assert "sec" not in self.lancer(paris(1, 11, 30))["message"]

    def test_passage_de_minuit(self, base):
        base(meteo_previsions=[prevision(1, PLUIE, {23: 2.0}), prevision(2, PLUIE, {0: 2.0})])
        assert self.lancer(paris(2, 0)) is None          # il pleuvait deja a 23 h
        base(meteo_previsions=[prevision(1, PLUIE, {}), prevision(2, PLUIE, {0: 2.0})])
        assert self.lancer(paris(1, 23, 30))["message"].startswith("Pluie prevue a 00:00")


# --- Trafic ------------------------------------------------------------------

def accidents(lat, n=4):
    return [{"type": "ACCIDENT", "location": {"x": 0.2, "y": lat}, "street": "A28"} for _ in range(n)]


class TestTrafic:
    NOW = paris(1, 12)

    def lancer(self, base, data, age=1, active=None):
        actives = []
        if active is not None:
            actives = [{"definition_slug": "t", "triggeredAt": naif(self.NOW - timedelta(minutes=6)),
                        "actionData": {"pins": [{"lat": active, "lon": 0.2}]}}]
        base(waze_alerts=[{"_id": "latest", "data": data, "fetched_at": naif(self.NOW - timedelta(minutes=age))}],
             cockpit_active_alerts=actives)
        return AE.detect_traffic_cluster({"slug": "t", "params": {"radius_m": 500, "threshold": 11}},
                                         {"now": self.NOW})

    def test_alerte(self, base):
        assert self.lancer(base, accidents(47.95))["title"] == "ALERTE TRAFIC"

    def test_repit_meme_si_le_centre_bouge(self, base):
        assert self.lancer(base, accidents(47.9506), active=47.9504) is None

    def test_autre_zone_signalee_pendant_le_repit(self, base):
        r = self.lancer(base, accidents(47.95, 5) + accidents(48.05), active=47.95)
        assert r["actionData"]["pins"][0]["lat"] == 48.05

    def test_releve_perime(self, base):
        assert self.lancer(base, accidents(47.95), age=20) is None


# --- Main courante -----------------------------------------------------------

class TestUrgence:
    NOW = paris(1, 12)
    DEF = {"slug": "secours", "params": {"category": "PCO.Secours", "min_level": "UA"}}

    def fiche(self, **k):
        return dict({"_id": "f1", "category": "PCO.Secours", "niveau_urgence": "UA", "status_code": 0,
                     "ts": naif(self.NOW - timedelta(hours=3)), "text": "Malaise"}, **k)

    def lancer(self):
        return AE.detect_pcorg_urgency(self.DEF, {"now": self.NOW})

    def test_fiche_ancienne_sans_changement(self, base):
        base(pcorg=[self.fiche()])
        assert self.lancer() is None

    @pytest.mark.parametrize("champ", ["created_at", "urgence_maj_at"])
    def test_antidatee_ou_relevee(self, base, champ):
        base(pcorg=[self.fiche(**{champ: naif(self.NOW - timedelta(seconds=20))})])
        assert len(self.lancer()) == 1
        assert self.lancer() is None                     # une seule fois

    @pytest.mark.parametrize("avant,sets,marque", [
        ({"niveau_urgence": "UR"}, {"niveau_urgence": "UA"}, True),
        ({"niveau_urgence": None}, {"niveau_urgence": "IMP"}, True),
        ({"niveau_urgence": "EU"}, {"niveau_urgence": "UA"}, False),
        ({"niveau_urgence": "UA"}, {"niveau_urgence": None}, False),
        ({"niveau_urgence": "UA", "category": "PCO.Flux"}, {"category": "PCO.Secours"}, True),
        ({"category": "PCO.Flux"}, {"category": "PCO.Secours"}, False),
        ({"niveau_urgence": "UA"}, {"text": "x"}, False),
    ])
    def test_marquage(self, avant, sets, marque):
        assert ("urgence_maj_at" in PH.marquer_urgence(sets, avant)) is marque


# --- SOS WhatsApp, verrou, porte ---------------------------------------------

class TestSosWhatsApp:
    NOW = paris(1, 12)

    def sos(self, age=1):
        return {"_id": "s1", "definition_slug": "field_sos", "title": "SOS - Alpha 1", "message": "Assistance",
                "triggeredAt": naif(self.NOW - timedelta(minutes=age)), "actionData": {"lat": 47.95, "lng": 0.2}}

    def test_une_seule_fois(self):
        db = DB(cockpit_active_alerts=[self.sos()])
        defs = [{"slug": "field_sos", "whatsapp": {"enabled": True}}]
        (a, d), = AE.sos_whatsapp_batch(db, defs, self.NOW)
        assert "SOS - Alpha 1" in a["message"] and "47.95000, 0.20000" in a["message"] and d is defs[0]
        assert AE.sos_whatsapp_batch(db, defs, self.NOW) == []

    def test_option_decochee_ou_sos_ancien(self):
        db = DB(cockpit_active_alerts=[self.sos(age=30)])
        assert AE.sos_whatsapp_batch(db, [{"slug": "field_sos", "whatsapp": {"enabled": True}}], self.NOW) == []
        db = DB(cockpit_active_alerts=[self.sos()])
        assert AE.sos_whatsapp_batch(db, [{"slug": "field_sos"}], self.NOW) == []


def test_verrou():
    db = DB()
    t = AE.acquire_cycle_lock(db)
    assert t and AE.acquire_cycle_lock(db) is None
    AE.release_cycle_lock(db, "autre")
    assert AE.acquire_cycle_lock(db) is None             # seul le detenteur le rend
    AE.release_cycle_lock(db, t)
    assert AE.acquire_cycle_lock(db)
    db["cockpit_alert_engine_state"].docs[0]["at"] = datetime.now(timezone.utc) - timedelta(minutes=5)
    assert AE.acquire_cycle_lock(db)                     # cycle tue en route


def test_porte_relue_dans_l_historique():
    now = paris(1, 12)
    db = DB(cockpit_alert_history=[{"type": "p", "actionData": {"door_key": "K"},
                                    "createdAt": naif(now - timedelta(minutes=50))}])
    assert AE._last_door_alert(db, "p", "K", now - timedelta(minutes=120))["triggeredAt"]
    assert AE._last_door_alert(db, "p", "K", now - timedelta(minutes=30)) is None


def test_motif_du_refus_waha_conserve(monkeypatch):
    svc = W.WhatsAppService.__new__(W.WhatsAppService)
    svc.db, svc._last_error = None, None
    monkeypatch.setattr(svc, "_headers", lambda: {}, raising=False)
    monkeypatch.setattr(svc, "_base_url", lambda: "http://x", raising=False)
    monkeypatch.setattr(svc, "_session", lambda: "s", raising=False)
    monkeypatch.setattr(svc, "_on_send_error", lambda: None, raising=False)
    monkeypatch.setattr(W.requests, "post", lambda *a, **k: type("R", (), {"status_code": 422, "text": "bad chat"})())
    assert svc._send_text("g@g.us", "x") is None
    assert svc._last_error == "HTTP 422 bad chat"


@pytest.mark.skipif(not shutil.which("node"), reason="node absent")
def test_file_d_affichage_du_poste():
    ici = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([shutil.which("node"), os.path.join(ici, "alert_poller_file.js")],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
