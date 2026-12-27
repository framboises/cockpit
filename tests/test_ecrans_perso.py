"""Ecrans personnalises : stockage et API (ecrans_perso.py), sur la vraie
application et ses hooks, contre un MongoDB local jetable."""
import json
import re

import pytest

import app as A
import ecrans_perso as E
import ecrans_sources as S
import meteo
from test_afficheur_tv import _jeton, env  # noqa: F401  (fixture)


def _client(db, **kw):
    """Client connecte avec un compte neuf (document users cree par _jeton)."""
    c = A.app.test_client()
    c.set_cookie("access_token", _jeton(db, **dict({"borne": False}, **kw)))
    return c


def _bloc(bloc="meteo", x=0, y=0, w=3, h=2, **kw):
    return dict({"bloc": bloc, "x": x, "y": y, "w": w, "h": h}, **kw)


def _ecran(**kw):
    return dict({"nom": "PC course", "type": "tele", "blocs": [_bloc()]}, **kw)


def _lire(c):
    rep = c.get("/api/ecrans")
    assert rep.status_code == 200, rep.get_data(as_text=True)
    return rep.get_json()


def _creer(c, **kw):
    return c.post("/api/ecrans", json=dict(_ecran(**kw), version=_lire(c)["version"]))


def _catalogue(d):
    return [b["id"] for b in d["catalogue"]]


def _erreur(rep, statut, code):
    assert rep.status_code == statut, rep.get_data(as_text=True)
    assert rep.get_json() == {"ok": False, "erreur": code}


def test_catalogue():
    assert list(E.BLOCS) == ["meteo", "pluie_vent", "radar", "portes", "presents", "parkings",
                             "temps_acces", "trafic", "fiches", "intrusions", "timeline",
                             "balises"]
    for ident, bloc in E.BLOCS.items():
        assert set(bloc) == {"label", "icone", "min_w", "min_h"}
        assert (bloc["min_w"], bloc["min_h"]) == ((4, 3) if ident == "radar" else (3, 2))


def test_liste_vide(env):
    d = _lire(_client(env))
    assert d["version"] == 0 and d["ecrans"] == []
    # Simple utilisateur sans restriction de groupe : tout, sauf les intrusions
    # (role manager)
    assert _catalogue(d) == [i for i in E.BLOCS if i != "intrusions"]


def test_creation_des_trois_types_puis_limite(env):
    c = _client(env)
    for n, (kw, grille) in enumerate([
            ({"type": "tele"}, "12x6"),
            ({"type": "ordinateur"}, "12x8"),
            ({"type": "petit", "grille": "2x1",
              "blocs": [_bloc(w=1, h=1), _bloc("radar", x=1, w=1, h=1)]}, "2x1")], start=1):
        rep = _creer(c, nom="  Ecran %d  " % n, **kw)
        assert rep.status_code == 200, rep.get_data(as_text=True)
        d = rep.get_json()
        assert d["ok"] is True and d["version"] == n
        assert d["ecran"]["nom"] == "Ecran %d" % n and d["ecran"]["grille"] == grille
    ecrans = _lire(c)["ecrans"]
    assert [e["type"] for e in ecrans] == ["tele", "ordinateur", "petit"]
    assert len({e["id"] for e in ecrans}) == 3
    assert ecrans[0]["blocs"] == [dict(_bloc(), options={})]
    _erreur(_creer(c), 409, "limite_atteinte")
    assert len(_lire(c)["ecrans"]) == 3
    assert env["ecrans_perso"].count_documents({}) == 1
    assert any(i.get("unique") and i["key"] == [("user_id", 1)]
               for i in env["ecrans_perso"].index_information().values())


ZONE = {"west": 0.1, "south": 47.8, "east": 0.4, "north": 48.0}


def _radar(zone, **kw):
    return [_bloc("radar", w=4, h=3, options={"zone": zone}, **kw)]


@pytest.mark.parametrize("modif,code", [
    ({"nom": "   "}, "nom_invalide"),
    ({"nom": "x" * 41}, "nom_invalide"),
    ({"nom": 12}, "nom_invalide"),
    ({"nom": "PC \ud800"}, "nom_invalide"),           # demi-paire : illisible en UTF-8
    ({"nom": "\ude00 PC"}, "nom_invalide"),
    ({"nom": "PC\x00Nord"}, "nom_invalide"),
    ({"nom": "PC\tNord"}, "nom_invalide"),
    ({"nom": "PC\nNord"}, "nom_invalide"),
    ({"nom": "PC\x7fNord"}, "nom_invalide"),
    ({"nom": "PC\x9bNord"}, "nom_invalide"),
    ({"nom": "PC\u2028Nord"}, "nom_invalide"),
    ({"nom": "PC \u202edroN"}, "nom_invalide"),       # sens d'ecriture force
    ({"nom": "PC \u2066Nord\u2069"}, "nom_invalide"),
    ({"type": "projecteur"}, "type_invalide"),
    ({"type": ["tele"]}, "type_invalide"),
    ({"type": "petit", "blocs": []}, "grille_invalide"),
    ({"type": "petit", "grille": "3x3", "blocs": []}, "grille_invalide"),
    ({"grille": "12x8"}, "grille_invalide"),
    ({"type": "petit", "grille": "4x2", "blocs": [_bloc(w=2, h=1)]}, "grille_invalide"),
    ({"blocs": [_bloc("billetterie")]}, "bloc_inconnu"),
    ({"blocs": [_bloc(["meteo"])]}, "bloc_inconnu"),
    ({"blocs": "meteo"}, "bloc_inconnu"),
    ({"blocs": [_bloc(), _bloc(x=3)]}, "bloc_en_double"),
    ({"blocs": [_bloc(x=10)]}, "hors_grille"),
    ({"blocs": [_bloc(y=5)]}, "hors_grille"),
    ({"blocs": [_bloc(x=-1)]}, "hors_grille"),
    ({"blocs": [_bloc(x=1.5)]}, "hors_grille"),
    ({"blocs": [_bloc(w=True)]}, "hors_grille"),
    ({"type": "petit", "grille": "1x1", "blocs": [_bloc(x=1, w=1, h=1)]}, "hors_grille"),
    ({"blocs": [_bloc(), _bloc("trafic", x=2, y=1)]}, "chevauchement"),
    ({"blocs": [_bloc(w=2)]}, "trop_petit"),
    ({"blocs": [_bloc(h=1)]}, "trop_petit"),
    ({"blocs": [_bloc("radar", w=3, h=3)]}, "trop_petit"),
    ({"blocs": [_bloc(options={"zone": ZONE})]}, "zone_invalide"),
    ({"blocs": _radar(dict(ZONE, west=0.4))}, "zone_invalide"),
    ({"blocs": _radar(dict(ZONE, south=48.5))}, "zone_invalide"),
    ({"blocs": _radar(dict(ZONE, east=float("inf")))}, "zone_invalide"),
    ({"blocs": _radar(dict(ZONE, north=float("nan")))}, "zone_invalide"),
    ({"blocs": _radar(dict(ZONE, north=10 ** 400))}, "zone_invalide"),
    ({"blocs": _radar(dict(ZONE, west="0.1"))}, "zone_invalide"),
    ({"blocs": _radar({"west": 0.1})}, "zone_invalide"),
    ({"blocs": _radar([0.1, 47.8, 0.4, 48.0])}, "zone_invalide"),
    ({"blocs": [_bloc("radar", w=4, h=3, options="zone")]}, "zone_invalide"),
])
def test_refus_400(env, modif, code):
    c = _client(env)
    _erreur(_creer(c, **modif), 400, code)
    assert _lire(c)["ecrans"] == []


@pytest.mark.parametrize("nom", [
    "Écran d'été, Noël à Maçon", "e\u0301cran", "PC \U0001f3c1",
    "\U0001f469\u200d\U0001f692 \u2764\ufe0f \U0001f1eb\U0001f1f7"])
def test_nom_accents_et_emojis_acceptes(env, nom):
    c = _client(env)
    rep = _creer(c, nom=nom)
    assert rep.status_code == 200, rep.get_data(as_text=True)
    assert _lire(c)["ecrans"][0]["nom"] == nom


def test_nom_refuse_a_la_modification(env):
    c = _client(env)
    ident = _creer(c).get_json()["ecran"]["id"]
    rep = c.put("/api/ecrans/" + ident, json={"version": 1, "nom": "PC \ud800"})
    _erreur(rep, 400, "nom_invalide")
    assert _lire(c)["version"] == 1


def test_zone_du_radar_acceptee(env):
    rep = _creer(_client(env), blocs=_radar(dict(ZONE, autre=1)))
    assert rep.status_code == 200, rep.get_data(as_text=True)
    assert rep.get_json()["ecran"]["blocs"][0]["options"] == {"zone": ZONE}


def test_droit_exige_sauf_pour_un_bloc_deja_present():
    data = _ecran()
    assert E.valider_ecran(data, set()) == (None, "bloc_non_autorise")
    ecran, erreur = E.valider_ecran(data, set(), {"meteo"})
    assert erreur is None and ecran["blocs"][0]["bloc"] == "meteo"


def test_bloc_non_autorise_par_la_route(env, monkeypatch):
    c = _client(env)
    ident = _creer(c).get_json()["ecran"]["id"]
    monkeypatch.setattr(E, "_blocs_autorises", lambda payload: {"trafic"})
    assert _catalogue(_lire(c)) == ["trafic"]
    _erreur(_creer(c), 403, "bloc_non_autorise")
    # Droit retire : le bloc deja pose reste, un nouveau est refuse
    rep = c.put("/api/ecrans/" + ident, json={"version": 1, "nom": "Renomme"})
    assert rep.status_code == 200, rep.get_data(as_text=True)
    assert [b["bloc"] for b in rep.get_json()["ecran"]["blocs"]] == ["meteo"]
    _erreur(c.put("/api/ecrans/" + ident, json={
        "version": 2, "blocs": [_bloc(), _bloc("portes", x=3)]}), 403, "bloc_non_autorise")


def test_modification_et_suppression(env):
    c = _client(env)
    premier = _creer(c).get_json()["ecran"]
    second = _creer(c, nom="Autre").get_json()["ecran"]
    rep = c.put("/api/ecrans/" + premier["id"], json={
        "version": 2, "nom": "Nouveau", "blocs": [_bloc("trafic", x=9)]})
    assert rep.status_code == 200, rep.get_data(as_text=True)
    ecran = rep.get_json()["ecran"]
    assert rep.get_json()["version"] == 3 and ecran["id"] == premier["id"]
    assert ecran["type"] == "tele" and ecran["blocs"][0]["bloc"] == "trafic"
    assert _lire(c)["ecrans"] == [ecran, second]
    rep = c.delete("/api/ecrans/" + premier["id"], json={"version": 3})
    assert rep.get_json() == {"ok": True, "version": 4, "ecran": ecran}
    assert _lire(c)["ecrans"] == [second]


def test_changement_de_type_refuse(env):
    c = _client(env)
    ident = _creer(c).get_json()["ecran"]["id"]
    _erreur(c.put("/api/ecrans/" + ident, json={"version": 1, "type": "ordinateur"}),
            400, "type_invalide")
    assert _lire(c)["ecrans"][0]["type"] == "tele"


def test_deux_put_avec_la_meme_version(env):
    c = _client(env)
    ident = _creer(c).get_json()["ecran"]["id"]
    url = "/api/ecrans/" + ident
    assert c.put(url, json={"version": 1, "nom": "Onglet A"}).status_code == 200
    _erreur(c.put(url, json={"version": 1, "nom": "Onglet B"}), 409, "version_perimee")
    _erreur(c.delete(url, json={"version": 1}), 409, "version_perimee")
    _erreur(c.post("/api/ecrans", json=dict(_ecran(), version=1)), 409, "version_perimee")
    _erreur(c.put(url, json={"nom": "Sans version"}), 409, "version_perimee")
    assert [e["nom"] for e in _lire(c)["ecrans"]] == ["Onglet A"]


@pytest.mark.parametrize("deja", [0, 1])
def test_ecriture_concurrente_entre_lecture_et_enregistrement(env, monkeypatch, deja):
    """L'autre onglet ecrit apres la lecture du document : l'ecriture
    conditionnelle refuse, rien n'est ecrase (premiere creation comprise)."""
    c = _client(env)
    for _ in range(deja):
        _creer(c, nom="Initial")
    valider = E.valider_ecran

    def valider_apres_l_autre(*args, **kwargs):
        monkeypatch.setattr(E, "valider_ecran", valider)
        assert _creer(c, nom="Autre onglet").status_code == 200
        return valider(*args, **kwargs)

    monkeypatch.setattr(E, "valider_ecran", valider_apres_l_autre)
    _erreur(c.post("/api/ecrans", json=dict(_ecran(nom="Perdant"), version=deja)),
            409, "version_perimee")
    assert [e["nom"] for e in _lire(c)["ecrans"]] == ["Initial"] * deja + ["Autre onglet"]
    assert env["ecrans_perso"].count_documents({}) == 1


@pytest.mark.parametrize("role", ["user", "admin"])
def test_ecran_d_autrui_introuvable(env, role):
    proprietaire = _client(env)
    ident = _creer(proprietaire).get_json()["ecran"]["id"]
    intrus = _client(env, role=role)
    assert _lire(intrus)["ecrans"] == []
    url = "/api/ecrans/" + ident
    _erreur(intrus.put(url, json={"version": 0, "nom": "Vol"}), 404, "ecran_inconnu")
    _erreur(intrus.delete(url, json={"version": 0}), 404, "ecran_inconnu")
    assert [e["nom"] for e in _lire(proprietaire)["ecrans"]] == ["PC course"]


def test_afficheur_refuse(env):
    c = A.app.test_client()
    c.set_cookie("access_token", _jeton(env))
    _erreur(c.get("/api/ecrans"), 403, "borne_refusee")
    assert c.post("/api/ecrans", json=dict(_ecran(), version=0)).status_code == 403
    assert env["ecrans_perso"].count_documents({}) == 0


def test_mode_coding_sans_document_users(env, monkeypatch):
    """CODING seulement : le compte simule sans document users a un identifiant fixe."""
    monkeypatch.setattr(A, "CODING", True)
    c = A.app.test_client()
    assert env["users"].count_documents({}) == 0
    assert _creer(c).status_code == 200
    assert env["ecrans_perso"].find_one({})["user_id"] == E.ID_CODING
    assert c.get("/api/ecrans/donnees?sources=meteo").status_code == 200
    # Des que le compte simule a un document, c'est le sien qui sert
    env["users"].insert_one({"email": "bruce@wayneenterprise.com"})
    assert _lire(c)["ecrans"] == []


def test_compte_sans_document_users(env):
    c = _client(env)
    # Jeton valide (compte connu par son _id) mais aucun document a cet e-mail.
    # Sans document du tout, role_required ferme deja la session (revocation).
    env["users"].update_many({}, {"$set": {"email": "ailleurs@test"}})
    _erreur(c.get("/api/ecrans"), 404, "utilisateur_inconnu")
    _erreur(c.post("/api/ecrans", json=dict(_ecran(), version=0)), 404, "utilisateur_inconnu")


def test_csrf_actif(env, monkeypatch):
    monkeypatch.setitem(A.app.config, "WTF_CSRF_ENABLED", True)
    c = _client(env)
    corps = dict(_ecran(), version=0)
    rep = c.post("/api/ecrans", json=corps)
    assert rep.status_code == 400 and rep.get_json()["code"] == "csrf"
    assert c.put("/api/ecrans/x", json=corps).status_code == 400
    assert c.delete("/api/ecrans/x", json=corps).status_code == 400
    jeton = c.get("/api/csrf-token").get_json()["csrf_token"]
    rep = c.post("/api/ecrans", json=corps, headers={"X-CSRFToken": jeton})
    assert rep.status_code == 200, rep.get_data(as_text=True)


def _restreindre(pages):
    A.COL_GROUPS.delete_many({})
    A.COL_GROUPS.insert_one({"name": A.DEFAULT_GROUP_NAME, "allowed_pages": pages})


def test_page_ouverte_a_un_groupe_restreint(env):
    """Hors de PAGE_REGISTRY : une restriction de pages ne la ferme pas."""
    c = _client(env)
    _restreindre(["cockpit"])
    assert c.get("/doors").status_code == 302       # la restriction agit bien
    rep = c.get("/mes-ecrans")
    assert rep.status_code == 200
    html = rep.get_data(as_text=True)
    assert "js/mes_ecrans.js" in html and 'name="csrf-token"' in html
    # L'editeur connait aussi les blocs dont le droit a ete retire
    catalogue = json.loads(re.search(r"window\.__ecranBlocs = (.*);", html).group(1))
    assert catalogue == E.BLOCS


def test_lien_de_la_barre_laterale(env):
    c = _client(env)
    _restreindre(["cockpit"])
    html = c.get("/mes-ecrans").get_data(as_text=True)
    assert html.count('href="/mes-ecrans"') == 1
    assert 'href="/mes-ecrans" class="nav-btn is-active"' in html
    # Juste apres Cockpit, avant le groupe << Ecrans TV >>
    assert html.index('href="/"') < html.index('href="/mes-ecrans"') < html.index('href="/?tv=1"')
    # Lien present aussi pour un groupe sans la page Cockpit
    _restreindre(["portes"])
    assert 'href="/mes-ecrans"' in c.get("/mes-ecrans").get_data(as_text=True)


@pytest.mark.parametrize("chemin", ["/", "/doors"])
def test_lien_absent_pour_un_compte_borne(env, chemin):
    """Un compte borne n'a pas d'ecrans : le lien menerait a un refus. Le reste
    de la barre laterale est le meme que pour un humain de meme role."""
    args = "?event=SAISON&year=2026"
    humain = _client(env).get(chemin + args)
    c = A.app.test_client()
    c.set_cookie("access_token", _jeton(env))
    borne = c.get(chemin + args)
    assert humain.status_code == borne.status_code == 200

    def liens(rep):
        html = rep.get_data(as_text=True)
        nav = html[html.index('<nav class="sidebar-nav">'):html.index("</nav>")]
        return re.findall(r'<a href="([^"]+)"', nav)
    assert "/mes-ecrans" in liens(humain) and "/mes-ecrans" not in liens(borne)
    assert [h for h in liens(humain) if h != "/mes-ecrans"] == liens(borne)


def test_page_refusee_a_un_afficheur(env):
    c = A.app.test_client()
    c.set_cookie("access_token", _jeton(env))
    _erreur(c.get("/mes-ecrans"), 403, "borne_refusee")


def test_page_sans_jeton_renvoyee_au_portail(env):
    rep = A.app.test_client().get("/mes-ecrans", headers={"Accept": "text/html"})
    assert rep.status_code == 302 and "mes-ecrans" in rep.location


def _dans_l_ordre(html, *noms):
    rangs = [html.find(n) for n in noms]
    assert -1 not in rangs and rangs == sorted(rangs), dict(zip(noms, rangs))


def test_page_porte_le_choix_de_la_zone_du_radar(env):
    html = _client(env).get("/mes-ecrans").get_data(as_text=True)
    _dans_l_ordre(html, "libs/leaflet/leaflet.js", "js/tuiles_ign.js", "js/ecrans_blocs.js",
                  "js/ecrans_instruments.js", "js/ecrans_radar.js", "js/ecrans_moteur.js", "js/mes_ecrans.js")
    enceinte = re.search(r"__radarEnceinte = (\{.*?\});", html).group(1)
    assert json.loads(enceinte) == meteo.BBOX_SITE_DEFAUT


# ---------------------------------------------------------------------------
# Affichage d'un ecran : /mes-ecrans/<id>
# ---------------------------------------------------------------------------

def _page(c, ident):
    rep = c.get("/mes-ecrans/" + ident)
    return rep.status_code, rep.get_data(as_text=True)


@pytest.mark.parametrize("type_,echelle", [("tele", True), ("ordinateur", False)])
def test_page_d_un_ecran(env, type_, echelle):
    """Type et disposition viennent du serveur ; seule la tele suit mur_echelle."""
    c = _client(env)
    ident = _creer(c, type=type_, nom="PC </script> course").get_json()["ecran"]["id"]
    _restreindre(["portes"])        # hors de PAGE_REGISTRY, comme /mes-ecrans
    statut, html = _page(c, ident)
    assert statut == 200
    assert "js/ecrans_moteur.js" in html and "js/ecrans_blocs.js" in html
    assert ("css/mur_echelle.css" in html) is echelle
    assert 'class="ecran ecran-%s"' % type_ in html and '"id": "%s"' % ident in html
    assert "PC </script> course" not in html
    assert "js/ecrans_instruments.js" not in html
    _dans_l_ordre(html, "libs/leaflet/leaflet.js", "js/tuiles_ign.js", "js/ecrans_blocs.js",
                  "js/ecrans_radar.js", "js/ecrans_moteur.js")


def test_page_d_un_petit_afficheur(env):
    """Glisser mene aux autres petits ecrans du compte : la page les porte."""
    c = _client(env)
    petit = dict(type="petit", grille="2x1", blocs=[_bloc(w=1, h=1)])
    un = _creer(c, nom="Poste A", **petit).get_json()["ecran"]["id"]
    _creer(c, nom="Mur salle")
    deux = _creer(c, nom="Poste B", **petit).get_json()["ecran"]["id"]
    statut, html = _page(c, un)
    assert statut == 200 and "js/ecrans_instruments.js" in html
    assert un in html and deux in html and "Mur salle" not in html


@pytest.mark.parametrize("role", ["user", "admin"])
def test_page_de_l_ecran_d_autrui(env, role):
    ident = _creer(_client(env)).get_json()["ecran"]["id"]
    statut, html = _page(_client(env, role=role), ident)
    assert statut == 404
    assert "PC course" not in html and "js/ecrans_moteur.js" not in html
    assert 'href="/mes-ecrans"' in html


def test_page_d_un_ecran_refusee_a_un_afficheur(env):
    c = A.app.test_client()
    c.set_cookie("access_token", _jeton(env))
    _erreur(c.get("/mes-ecrans/abc"), 403, "borne_refusee")
