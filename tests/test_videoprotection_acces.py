"""Acces au module videoprotection : liste nominative, refus par defaut
(admins de Cockpit compris), consultations et refus traces dans vp_audit.
Application Flask minimale : app.role_required est remplace par un double
qui pose le jeton simule (en-tete X-Test-Email)."""
import sys
import types

import pytest
from flask import Flask, request, send_file
import io

from conftest import FakeDb
from videoprotection import routes as RT
from videoprotection import store as S


@pytest.fixture
def client(monkeypatch):
    faux = types.ModuleType("app")

    def role_required(_role):
        def deco(f):
            def g(*a, **k):
                request.user_payload = {"email": request.headers.get("X-Test-Email", ""),
                                        "roles": ["user", "manager", "admin"], "firstname": "Test"}
                return f(*a, **k)
            return g
        return deco
    faux.role_required = role_required
    monkeypatch.setitem(sys.modules, "app", faux)
    d = FakeDb(vp_roles=[{"email": "lecteur@exemple.org", "roles": ["lecture"]}])
    monkeypatch.setattr(S, "db", lambda: d)
    app = Flask(__name__)

    @app.route("/videoprotection/essai.pdf")
    @RT._acces("lecture")
    def essai_pdf():
        return send_file(io.BytesIO(b"%PDF-1.4"), mimetype="application/pdf")

    @app.route("/api/videoprotection/essai")
    @RT._acces("lecture")
    def essai_json():
        return {"ok": True}

    @app.route("/api/videoprotection/ecrire", methods=["POST"])
    @RT._acces("saisie")
    def essai_ecrire():
        return {"ok": True}
    return app.test_client(), d


def test_admin_de_cockpit_hors_liste_refuse_et_trace(client):
    c, d = client
    r = c.get("/api/videoprotection/essai", headers={"X-Test-Email": "admin@exemple.org"})
    assert r.status_code == 403
    r = c.get("/videoprotection/essai.pdf", headers={"X-Test-Email": "admin@exemple.org"})
    assert r.status_code == 403
    refus = [x for x in d["vp_audit"].find({"action": "acces_refuse"})]
    assert len(refus) == 2 and refus[0]["detail"]["email"] == "admin@exemple.org"


def test_personne_de_la_liste_lit_et_la_consultation_est_tracee(client):
    c, d = client
    r = c.get("/videoprotection/essai.pdf", headers={"X-Test-Email": "Lecteur@Exemple.org"})
    assert r.status_code == 200
    cons = list(d["vp_audit"].find({"action": "consultation"}))
    assert len(cons) == 1 and cons[0]["cible"] == "/videoprotection/essai.pdf"
    assert cons[0]["detail"]["email"] == "lecteur@exemple.org"
    # Un appel JSON n'est pas trace comme une consultation de piece
    assert c.get("/api/videoprotection/essai", headers={"X-Test-Email": "lecteur@exemple.org"}).status_code == 200
    assert len(list(d["vp_audit"].find({"action": "consultation"}))) == 1


def test_lecture_seule_ne_peut_pas_ecrire(client):
    c, _ = client
    r = c.post("/api/videoprotection/ecrire", headers={"X-Test-Email": "lecteur@exemple.org"})
    assert r.status_code == 403


def test_sans_courriel_refuse(client):
    c, _ = client
    assert c.get("/videoprotection/essai.pdf").status_code == 403
