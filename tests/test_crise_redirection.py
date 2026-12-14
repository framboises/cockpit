"""Exercices de crise partis dans Cerebro : /crise et /crise/* repondent 302
vers la page /crise de Cerebro (crise_redirection.py).

N'importe PAS app.py : son import cree des index et ecrit dans la base de
l'environnement (TITAN_ENV=prod sur le serveur). Le blueprint est monte sur une
application Flask nue ; le branchement dans app.py est verifie sur le texte du
fichier."""
import importlib
import os

import pytest
from flask import Flask

import crise_redirection as CR

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _client(monkeypatch, valeur=None):
    if valeur is None:
        monkeypatch.delenv(CR.VARIABLE, raising=False)
    else:
        monkeypatch.setenv(CR.VARIABLE, valeur)
    module = importlib.reload(CR)
    app = Flask(__name__)
    app.register_blueprint(module.crise_redirection_bp)
    return app.test_client()


@pytest.fixture(autouse=True)
def _remise_a_zero(monkeypatch):
    yield
    monkeypatch.delenv(CR.VARIABLE, raising=False)
    importlib.reload(CR)


@pytest.mark.parametrize("chemin", [
    "/crise",
    "/crise/",
    "/crise/gpmotos2026/",
    "/crise/gpmotos2026/master.html",
    "/crise/gpmotos2026/auth",
    "/crise/gpmotos2026/input/14-tiktok.mp4",
    "/crise/gpmotos2026/livefeed/state?client=tv-1234",
    "/crise/assets/aco-logo-white.png",
])
def test_tout_crise_redirige_vers_cerebro_par_defaut(monkeypatch, chemin):
    rep = _client(monkeypatch).get(chemin)
    assert rep.status_code == 302
    assert rep.headers["Location"] == "https://formation.lemans.org/crise"
    assert rep.headers["Cache-Control"] == "no-store"
    assert "Set-Cookie" not in rep.headers


def test_ni_chemin_ni_requete_repris(monkeypatch):
    """Pas de redirection ouverte : la destination ne depend jamais de la requete."""
    client = _client(monkeypatch)
    for chemin in ("/crise/https:/exemple.test", "/crise/x?next=https://exemple.test"):
        rep = client.get(chemin)
        assert rep.status_code == 302, chemin
        assert rep.headers["Location"] == "https://formation.lemans.org/crise", chemin
    # Double barre : Werkzeug ne la route pas (404) ; jamais une redirection vers l'hote donne
    rep = client.get("/crise/%2F%2Fexemple.test")
    assert "exemple.test" not in rep.headers.get("Location", "")


def test_url_configurable(monkeypatch):
    rep = _client(monkeypatch, "https://cerebro.exemple.test/crise/").get("/crise/x")
    assert rep.status_code == 302
    assert rep.headers["Location"] == "https://cerebro.exemple.test/crise"


@pytest.mark.parametrize("valeur", [
    "javascript:alert(1)",
    "ftp://formation.lemans.org/crise",
    "//formation.lemans.org/crise",
    "https://",
    "https://moi:secret@formation.lemans.org/crise",
    "https://formation.lemans.org/crise#x",
    "https://formation.lemans.org/cri se",
    'https://formation.lemans.org/"crise',
])
def test_url_invalide_remplacee_par_le_defaut(valeur):
    assert CR.url_crise_cerebro(valeur) == CR.URL_DEFAUT


def test_url_vide_ou_absente_donne_le_defaut():
    assert CR.url_crise_cerebro(None) == CR.URL_DEFAUT
    assert CR.url_crise_cerebro("   ") == CR.URL_DEFAUT
    assert CR.url_crise_cerebro("http://127.0.0.1:5012/crise") == "http://127.0.0.1:5012/crise"


def test_ecriture_refusee(monkeypatch):
    """GET seulement : un ancien POST (PIN, regie) ne fait rien."""
    client = _client(monkeypatch)
    assert client.post("/crise/gpmotos2026/auth", json={"pin": "12345678"}).status_code == 405
    assert client.post("/crise/gpmotos2026/livefeed/state", json={"type": "idle"}).status_code == 405


def test_app_branche_la_redirection_et_plus_l_ancien_outil():
    with open(os.path.join(RACINE, "app.py"), encoding="utf-8") as f:
        source = f.read()
    assert "from crise_redirection import crise_redirection_bp" in source
    assert "app.register_blueprint(crise_redirection_bp)" in source
    for ancien in ("crise_auth", "crise_bp", "CRISE_ROOT", "_CRISE_PROTECTED_RE"):
        assert ancien not in source, ancien
    for retire in ("crise_auth.py", os.path.join("templates", "crise_auth.html"),
                   os.path.join("scripts", "init_crise_pin.py")):
        assert not os.path.exists(os.path.join(RACINE, retire)), retire
