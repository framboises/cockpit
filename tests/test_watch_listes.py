"""Listes de la montre : forme des lignes, droits, prise en charge, CSRF."""
import sys
import types
from datetime import datetime, timedelta, timezone

import pytest
from bson import ObjectId

import watch_api
import watch_listes as WL

NOW = datetime(2026, 6, 13, 12, 0, tzinfo=timezone.utc)


def balise(i, **k):
    return dict({"id": "tlt:35%d" % i, "label": "VPSP %d" % i, "lat": 47.95, "lng": 0.22,
                 "en_ligne": True, "gps": True, "activite": "libre",
                 "vu_a": NOW.isoformat(), "fiche_texte": None}, **k)


def test_balises_actives_situees_et_uniques():
    lignes = WL.balises({"groupes": [
        {"libelle": "Medical", "balises": [balise(2), balise(1), balise(3, en_ligne=False),
                                         balise(4, lat=None), balise(5, lat=0, lng=0)]},
        {"libelle": "CAP", "balises": [balise(1), balise(6, activite="engagee", gps=False),
                                    balise(7, activite=None)]}]})
    assert [l[0] for l in lignes] == ["VPSP 1", "VPSP 2", "VPSP 6", "VPSP 7"]
    assert lignes[2][1] == "engagee, sans GPS" and lignes[3][1] == "CAP"
    assert lignes[0][6] == int(NOW.timestamp())
    assert "tlt" not in str(lignes) and "351" not in str(lignes)      # pas d'IMEI


def test_portes_hors_direct_vides():
    assert WL.portes({"disponible": False}) == []
    assert WL.portes({"disponible": True, "direct": False, "portes": [1]}) == []


def test_portes_sens_critique_et_niveau():
    p = {"porte": "PORTE NORD", "fermee": False, "niveau": "saturation", "refus_pct": 4.2,
         "debit": {"entree": 3200, "sortie": 40}, "prevision": {"pire": None},
         "charge": {"entree": 1.12, "sortie": None, "sens_critique": "entree"}}
    l = WL.portes({"disponible": True, "direct": True, "portes": [p, dict(p, fermee=True)]})
    assert len(l) == 1 and l[0][:3] == ["PORTE NORD", "entree 3200/h . 112 %", 3]
    assert "SATUREE" in l[0][7]


def test_parkings_pleins_d_abord_et_sans_compteur_absents():
    g = lambda n, p, c, t: {"name": n, "type": "parking", "present": p, "capacite": c, "taux_capacite": t}
    l = WL.parkings([g("A", 10, 100, 10), g("B", 96, 100, 96), g("C", None, 100, None), g("D", 5, None, None)])
    assert [x[0] for x in l] == ["B", "A", "D"] and l[0][2] == 3


def test_texte_propre():
    assert WL._propre("**Gras**\n- un\n- deux", 80) == "Gras . un . deux"
    assert len(WL._propre("x" * 900, WL.TEXTE_MAX)) == WL.TEXTE_MAX


# --- Routes ---------------------------------------------------------------

class Curseur(list):
    def sort(self, *a): return self
    def limit(self, n): return Curseur(self[:n])


class Col:
    def __init__(self, docs): self.docs = docs
    def create_index(self, *a, **k): pass

    def find_one(self, q=None, *a, **k):
        for d in self.docs:
            if all(d.get(c) == v for c, v in (q or {}).items() if not isinstance(v, dict)):
                return d

    def find(self, q=None, *a): return Curseur(self.docs)

    def update_one(self, q, maj, **k):
        d = self.find_one(q)
        for cle, v in maj.get("$set", {}).items():
            if d is not None and cle.startswith("droits."):
                d.setdefault("droits", {})[cle[7:]] = v
        return types.SimpleNamespace(matched_count=int(d is not None))


SOS = ObjectId()
AUTRE = ObjectId()


@pytest.fixture
def monde(monkeypatch):
    from flask import Flask
    from flask_wtf.csrf import CSRFProtect
    cols = {
        "watch_tokens": Col([{"_id": ObjectId(), "label": n, "created_by": "a@b", "droits": d,
                              "token_sha256": watch_api.hash_token(n), "emis_par_admin": True}
                             for n, d in (("nu", {}), ("terrain", {"terrain": True}),
                                          ("prendre", {"terrain": True, "prendre": True}),
                                          ("seul", {"prendre": True}))]),
        "watch_config": Col([{"_id": "watch", "alerts": [{"slug": "field_sos", "level": 3, "label": "SOS"}]}]),
        "cockpit_active_alerts": Col([
            {"_id": SOS, "definition_slug": "field_sos", "title": "SOS - T1", "triggeredAt": NOW,
             "actionData": {"device_name": "T1", "lat": 47.95, "lng": 0.22}}]),
        "cockpit_alert_definitions": Col([]),
    }

    class Db(dict):
        def __missing__(self, k): return Col([])
    db = Db(cols)
    appels = []
    faux = types.ModuleType("app")
    faux.prendre_alerte = lambda *a: (appels.append(a), ({"ok": True}, 200))[1]
    monkeypatch.setitem(sys.modules, "app", faux)
    monkeypatch.setattr(watch_api, "_db", lambda: db)
    watch_api.reset_rate_limit(); watch_api.reset_cache()
    app = Flask(__name__)
    app.config.update(SECRET_KEY="x" * 32)
    CSRFProtect(app)                      # ACTIVE, comme en production
    app.register_blueprint(watch_api.watch_bp)
    yield types.SimpleNamespace(c=app.test_client(use_cookies=False), db=db, appels=appels)
    watch_api.reset_cache()


def entete(nom, **k):
    return dict({"Authorization": "Bearer " + nom}, **k)


@pytest.mark.parametrize("quoi", sorted(watch_api.LISTES_SENSIBLES))
@pytest.mark.parametrize("jeton", ["nu", "seul"])
def test_listes_sensibles_refusees_par_defaut(monde, quoi, jeton):
    assert monde.c.get("/api/v1/watch/liste/" + quoi, headers=entete(jeton)).status_code == 403


def test_le_cache_ne_contourne_pas_le_droit(monde):
    url = "/api/v1/watch/liste/alertes"
    assert monde.c.get(url, headers=entete("terrain")).status_code == 200
    assert monde.c.get(url, headers=entete("nu")).status_code == 403
    assert monde.c.get(url).status_code == 401


def test_alerte_detaillee_et_prenable_selon_le_droit(monde):
    url = "/api/v1/watch/liste/alertes"
    l = monde.c.get(url, headers=entete("terrain")).get_json()["l"][0]
    assert l[0] == "T1" and l[3:6] == [47.95, 0.22, str(SOS)] and l[8] == 0
    assert monde.c.get(url, headers=entete("prendre")).get_json()["l"][0][8] == 1


def test_liste_inconnue(monde):
    assert monde.c.get("/api/v1/watch/liste/users", headers=entete("prendre")).status_code == 404


def _jeton_ecriture(monde, nom="prendre"):
    r = monde.c.get("/api/v1/watch/csrf", headers=entete(nom))
    return r.status_code, r.get_json()


def test_prise_en_charge_complete_avec_csrf_actif(monde):
    code, j = _jeton_ecriture(monde)
    assert code == 200
    r = monde.c.post("/api/v1/watch/alertes/%s/prendre" % SOS,
                     headers=entete("prendre", **{"X-CSRFToken": j["x"], "Cookie": j["c"]}))
    assert r.status_code == 200
    assert monde.appels == [(SOS, "field_sos", "prendre (montre)",
                             "watch:%s" % monde.db["watch_tokens"].docs[2]["_id"])]


@pytest.mark.parametrize("extra", [{}, {"X-CSRFToken": "faux"}, {"sans_cookie": 1}])
def test_prise_en_charge_sans_csrf_valide_refusee(monde, extra):
    if "sans_cookie" in extra:
        extra = {"X-CSRFToken": _jeton_ecriture(monde)[1]["x"]}
    r = monde.c.post("/api/v1/watch/alertes/%s/prendre" % SOS, headers=entete("prendre", **extra))
    assert r.status_code == 400 and monde.appels == []


def test_sans_droit_ni_jeton_csrf_ni_prise_en_charge(monde):
    for nom in ("nu", "terrain", "seul"):
        assert _jeton_ecriture(monde, nom)[0] == 403
    _c, j = _jeton_ecriture(monde)
    r = monde.c.post("/api/v1/watch/alertes/%s/prendre" % SOS,
                     headers=entete("terrain", **{"X-CSRFToken": j["x"], "Cookie": j["c"]}))
    assert r.status_code == 403 and monde.appels == []


def test_alerte_hors_regles_introuvable(monde):
    monde.db["cockpit_active_alerts"].docs.append({"_id": AUTRE, "definition_slug": "secret"})
    _c, j = _jeton_ecriture(monde)
    for cible, attendu in ((AUTRE, 404), ("pas-un-id", 400)):
        r = monde.c.post("/api/v1/watch/alertes/%s/prendre" % cible,
                         headers=entete("prendre", **{"X-CSRFToken": j["x"], "Cookie": j["c"]}))
        assert r.status_code == attendu
    assert monde.appels == []


def test_la_session_remise_ne_porte_que_le_csrf(monde):
    from flask.sessions import SecureCookieSessionInterface
    _c, j = _jeton_ecriture(monde)
    app = monde.c.application
    contenu = SecureCookieSessionInterface().get_signing_serializer(app).loads(j["c"].split("=", 1)[1])
    assert list(contenu) == ["csrf_token"]


def test_groupe_page_montre_ne_donne_pas_de_droit(monde, monkeypatch):
    """Un compte qui n'a que la page Montre ouvre la page, pas les droits."""
    faux = sys.modules["app"]
    faux.CODING, faux.APP_KEY, faux.SUPER_ADMIN_ROLE = False, "cockpit", "super_admin"
    faux.request_admin_grant = lambda p: True
    faux.est_jeton_borne = lambda p: p["email"] == "borne"
    faux.decoder_jeton_portail = lambda t: {"roles_by_app": {"cockpit": "user" if t == "u" else "admin"}, "email": t}
    app = monde.c.application
    app.config["WTF_CSRF_ENABLED"] = False
    ident = str(monde.db["watch_tokens"].docs[0]["_id"])
    url = "/api/v1/watch/admin/tokens/%s/droits" % ident
    corps = {"droit": "terrain", "valeur": True}
    assert monde.c.post(url, json=corps, headers={"Cookie": "access_token=u"}).status_code == 403
    assert monde.c.post(url, json=corps).status_code == 401
    voisin = str(monde.db["watch_tokens"].docs[1]["_id"])
    vue = lambda qui: monde.c.get("/api/v1/watch/admin/listes?montre=" + voisin,
                                  headers={"Cookie": "access_token=" + qui}).get_json()["listes"]
    assert all(vue("u")[q] == "droit" for q in watch_api.LISTES_SENSIBLES)
    assert vue("a")["alertes"][0][0] == "T1"
    assert monde.c.post(url, json={"droit": "tout", "valeur": True}, headers={"Cookie": "access_token=a"}).status_code == 400
    assert monde.c.post(url, json=corps, headers={"Cookie": "access_token=a"}).status_code == 200
    assert monde.db["watch_tokens"].docs[0]["droits"] == {"terrain": True}
    # Afficheur TV, meme porteur du role admin : rien.
    assert monde.c.post(url, json=corps, headers={"Cookie": "access_token=borne"}).status_code == 403
    assert monde.c.get("/api/v1/watch/admin/listes", headers={"Cookie": "access_token=borne"}).status_code == 403
    # Jeton dont un non-administrateur connait le clair : pas de droit, mais retrait possible.
    monde.db["watch_tokens"].docs[0].update(emis_par_admin=False, created_by="u", droits={})
    assert monde.c.post(url, json=corps, headers={"Cookie": "access_token=a"}).status_code == 409
    assert monde.db["watch_tokens"].docs[0]["droits"] == {}
    assert monde.c.post(url, json=dict(corps, valeur=False), headers={"Cookie": "access_token=a"}).status_code == 200
    # Son propre jeton, emis avant ce champ.
    monde.db["watch_tokens"].docs[0].update(created_by="a")
    assert monde.c.post(url, json=corps, headers={"Cookie": "access_token=a"}).status_code == 200
    # Regles d'alerte : un ajout demande l'administrateur et une definition reelle.
    cfg = lambda qui, *sl: monde.c.put("/api/v1/watch/admin/config", headers={"Cookie": "access_token=" + qui},
                                       json={"alerts": [{"slug": x, "level": 1} for x in sl]}).status_code
    monde.db["cockpit_alert_definitions"].docs.append({"slug": "vent"})
    assert cfg("u", "field_sos", "vent") == 403
    assert cfg("a", "field_sos", "inventee") == 400
    assert cfg("a", "field_sos", "vent") == 200
    assert cfg("u", "field_sos") == 200


@pytest.mark.parametrize("direct,attendu", [(True, ("24H CAMIONS", 2026)), (False, ("SAISON", 2026))])
def test_hors_direct_les_listes_suivent_l_evenement_du_cockpit(monkeypatch, direct, attendu):
    import event_courant
    monkeypatch.setattr(watch_api.watch_state, "read_live_active", lambda db: direct)
    monkeypatch.setattr(watch_api, "_evenement_rapporte", lambda db, n: ("24H CAMIONS", 2026))
    monkeypatch.setattr(event_courant, "current_event", lambda db: ("SAISON", 2026))
    assert watch_api._evenement_liste(None, NOW) == attendu
