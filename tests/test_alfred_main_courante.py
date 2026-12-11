"""Outil Alfred cockpit_main_courante : point de situation, filtres en
langage operateur, detail de fiche, perimetre et masquage."""
import re
from datetime import datetime, timedelta, timezone

import alfred_main_courante as M
import alfred_tools as AT

NOW = datetime(2026, 10, 8, 14, 30, tzinfo=timezone.utc)   # 16:30 a Paris


def _get(doc, key):
    for k in key.split("."):
        doc = doc.get(k) if isinstance(doc, dict) else None
    return doc


def _ok(doc, q):
    for k, v in (q or {}).items():
        if k == "$and":
            if not all(_ok(doc, x) for x in v):
                return False
            continue
        if k == "$or":
            if not any(_ok(doc, x) for x in v):
                return False
            continue
        x = _get(doc, k)
        if isinstance(v, dict):
            for op, a in v.items():
                if op == "$in" and x not in a:
                    return False
                if op == "$ne" and x == a:
                    return False
                if op == "$gte" and not (x is not None and x >= a):
                    return False
                if op == "$lt" and not (x is not None and x < a):
                    return False
                if op == "$exists" and (x is not None) != a:
                    return False
                if op == "$regex":
                    fl = re.I if "i" in v.get("$options", "") else 0
                    if not (isinstance(x, str) and re.search(a, x, fl)):
                        return False
        elif x != v:
            return False
    return True


class Cur(list):
    def sort(self, *a, **k):
        return self

    def limit(self, n):
        return Cur(self[:n])


class Col:
    def __init__(self, docs=()):
        self.docs = list(docs)

    def find(self, q=None, proj=None):
        return Cur(d for d in self.docs if _ok(d, q))

    def find_one(self, q=None, proj=None):
        r = self.find(q)
        return r[0] if r else None

    def count_documents(self, q):
        return len(self.find(q))


class Db(dict):
    def __missing__(self, k):
        self[k] = Col()
        return self[k]


def _t(h, m=0, jours=0):
    """Heure UTC naive (comme pymongo) du 08/10/2026, decalee de `jours`."""
    return datetime(2026, 10, 8, h, m) - timedelta(days=jours)


def _fiche(sql_id, cat, ts, urg=None, clos=False, close_ts=None, texte="", zone="Porte Nord",
           hist=(), event="SAISON", year=2026):
    return {"_id": "id-%s" % sql_id, "sql_id": sql_id, "category": cat, "ts": ts,
            "niveau_urgence": urg, "status_code": 10 if clos else 1, "close_ts": close_ts,
            "text": texte, "area": {"desc": zone}, "event": event, "year": year,
            "operator": "DUPONT Jean [1803-XYZ]",
            "content_category": {"sous_classification": "Intervention Sûreté"},
            "comment_history": [{"ts": t, "operator": "DUPONT Jean [1803-XYZ]", "text": x}
                                for t, x in hist]}


def _db():
    db = Db()
    db["pcorg"] = Col([
        _fiche(1, "PCS.Surete", _t(5), "IMP", texte="Ronde sûreté",
               hist=[(_t(5, 5), "05h00 ronde RAS")]),
        _fiche(2, "PCO.Secours", _t(13, 45), "UA", texte="Malaise spectateur tribune 13",
               hist=[(_t(13, 50), "Appel au 06 12 34 56 78, véhicule AB-123-CD sur place")]),
        _fiche(3, "PCS.Information", _t(9), texte="Prise de service",
               hist=[(_t(9, 1), "Prise de service"), (_t(10), "Statut: En cours -> Pris en compte")]),
        _fiche(4, "PCS.Surete", _t(2), "IMP", clos=True, close_ts=_t(3), texte="Ronde nuit"),
        _fiche(5, "PCS.Surete", _t(10, jours=200), texte="Cadenas oublié"),
        _fiche(6, "PCO.Technique", _t(12), "UR", texte="Panne éclairage", event="IAME"),
    ])
    return db


def _run(monkeypatch, args, ctx=None):
    monkeypatch.setattr(AT, "_event_pairs", lambda db, c: [("SAISON", 2026)])
    return M.t_main_courante(_db(), args, ctx or {}, now=NOW)


# ---------------------------------------------------------------------------
# Langage operateur
# ---------------------------------------------------------------------------

def test_categories_urgences_statut_numero():
    assert M.categorie_demandee("la sécu") == "Securite"
    assert M.categorie_demandee("sûreté") == "Surete"
    assert M.categorie_demandee("le médical") == "Secours"
    assert M.categorie_demandee("pompiers") == ""
    assert M.categorie_demandee(None) is None
    assert M.urgences_demandees("les urgentes") == ["EU", "UA"]
    assert M.urgences_demandees("détresse vitale") == ["EU"]
    assert M.urgences_demandees("UR") == ["UR"]
    assert M.statut_demande("les closes") == "closes"
    assert M.statut_demande("toutes") == "toutes"
    assert M.numero_fiche("la fiche n° 46760") == "46760"
    assert M.numero_fiche("82c8fa9b-ee3a-56dd-9fa0-f70ea1738df5") == "82c8fa9b-ee3a-56dd-9fa0-f70ea1738df5"
    assert M.numero_fiche("la grosse") is None


def test_periodes():
    deb, fin, lib = M.periode_demandee("cette nuit", NOW)
    assert deb.astimezone(M.TZ_PARIS).strftime("%d %H") == "07 20"
    assert fin.astimezone(M.TZ_PARIS).strftime("%d %H") == "08 08"
    deb, fin, lib = M.periode_demandee("depuis 2h", NOW)
    assert fin - deb == timedelta(hours=2)
    deb, fin, lib = M.periode_demandee("les 30 dernières minutes", NOW)
    assert fin - deb == timedelta(minutes=30)
    deb, fin, lib = M.periode_demandee("hier", NOW)
    assert lib == "hier" and (fin - deb) == timedelta(days=1)
    assert M.periode_demandee("n'importe", NOW) is None


def test_masquage_telephone_mail_plaque():
    t = M.masquer("Appeler 06 12 34 56 78 ou +33 6 12 34 56 78, a@b.fr, AB-123-CD et AB123CD")
    assert "06 12" not in t and "a@b.fr" not in t and "AB-123-CD" not in t and "AB123CD" not in t
    assert t.count("[tél.]") == 2 and "[immat.]" in t
    assert M.masquer("Porte 13, tribune 2024, 46760") == "Porte 13, tribune 2024, 46760"


# ---------------------------------------------------------------------------
# Vues
# ---------------------------------------------------------------------------

def test_point_de_situation(monkeypatch):
    r = _run(monkeypatch, {})
    assert r["vue"] == "point"
    c = r["compteurs"]
    # En cours : 1, 2, 3, 5 (4 close, 6 hors perimetre IAME)
    assert c["en_cours"] == 4 and c["anciennes_sans_activite"] == 1
    assert c["ouvertes_aujourdhui"] == 4 and c["closes_aujourdhui"] == 1
    assert c["ouvertes_derniere_heure"] == 1
    # Plus urgente d'abord (UA), puis IMP, puis sans urgence ; l'ancienne absente
    assert [f["numero"] for f in r["fiches"]] == [2, 1, 3]
    res = r["resume"]
    assert "4 fiche(s) en cours" in res and "urgence absolue 1" in res
    assert "1 fiche(s) restée(s) ouverte(s) sans activité depuis plus de 30 jours" in res
    assert "06 12" not in res and "AB-123-CD" not in res
    # Ligne de statut Prysm jamais donnee comme derniere action
    f3 = [f for f in r["fiches"] if f["numero"] == 3][0]
    assert "derniere_action" not in f3       # = texte de la fiche, non repete


def test_perimetre_du_jeton_applique(monkeypatch):
    r = _run(monkeypatch, {}, ctx={"cat_query": {"$in": ["PCO.Secours"]}})
    assert r["compteurs"]["en_cours"] == 1 and r["fiches"][0]["numero"] == 2
    r = _run(monkeypatch, {"fiche": "1"}, ctx={"cat_query": {"$in": ["PCO.Secours"]}})
    assert r["trouvee"] is False


def test_periode_nuit_inclut_les_closes(monkeypatch):
    r = _run(monkeypatch, {"periode": "cette nuit"})
    assert r["vue"] == "liste" and r["resolu"]["statut"] == "toutes"
    assert sorted(f["numero"] for f in r["fiches"]) == [1, 4]
    assert "cette nuit" in r["resume"]


def test_filtres_categorie_urgence_texte(monkeypatch):
    assert [f["numero"] for f in _run(monkeypatch, {"categorie": "sûreté"})["fiches"]] == [1, 5]
    assert [f["numero"] for f in _run(monkeypatch, {"urgence": "urgentes"})["fiches"]] == [2]
    assert [f["numero"] for f in _run(monkeypatch, {"texte": "tribune 13"})["fiches"]] == [2]
    r = _run(monkeypatch, {"categorie": "pompiers"})
    assert r["fiches"] == [] and "inconnue" in r["resume"]


def test_detail_fiche_masque_et_sans_matricule(monkeypatch):
    r = _run(monkeypatch, {"fiche": "fiche 2"})
    assert r["trouvee"] and r["fiche"]["ouverte_par"] == "DUPONT Jean"
    assert r["fiche"]["chronologie"][0]["par"] == "DUPONT Jean"
    assert "[tél.]" in r["resume"] and "[immat.]" in r["resume"]
    assert _run(monkeypatch, {"fiche": "99999"})["trouvee"] is False


# ---------------------------------------------------------------------------
# Manifeste et presentation
# ---------------------------------------------------------------------------

def test_manifeste_et_presentation():
    noms = [t["function"]["name"] for t in AT.manifest()]
    assert "cockpit_main_courante" in noms
    for ancien in ("cockpit_main_courante_fiches", "cockpit_main_courante_fiche",
                   "cockpit_main_courante_compteurs", "cockpit_presents"):
        assert ancien not in noms and ancien in AT.TOOLS
    p = AT.presentation()
    assert p["nom"] == "Alfred" and len(p["sait_faire"]) == len(noms)
    assert any("main courante" in s for s in p["sait_faire"])
    assert "lecture seule" in p["texte"]


# ---------------------------------------------------------------------------
# Jamais de main courante par la vue complete (WhatsApp)
# ---------------------------------------------------------------------------

def test_vue_complete_sans_main_courante(monkeypatch):
    import json
    from flask import Flask
    import alfred_chat
    noms = [t["function"]["name"] for t in AT.manifest(sans_main_courante=True)]
    assert "cockpit_main_courante" not in noms and "cockpit_meteo" in noms

    monkeypatch.setattr(alfred_chat, "_db", lambda: _db())
    monkeypatch.setattr(alfred_chat, "_ensure_indexes", lambda db: None)
    vus = []
    monkeypatch.setattr(alfred_chat.alfred_tools, "call",
                        lambda db, name, args, ctx: (vus.append(ctx) or True, {"ok": 1}))
    app = Flask(__name__)

    def appel(tool, mode, scope=None):
        monkeypatch.setattr(alfred_chat, "_tools_auth", lambda: (None, mode))
        body = {"tool": tool, "args": {}}
        if scope:
            body["scope"] = scope
        with app.test_request_context(data=json.dumps(body), method="POST",
                                      content_type="application/json"):
            r = alfred_chat.tools_call()
        return r[1] if isinstance(r, tuple) else 200

    for t in AT.OUTILS_MAIN_COURANTE:
        assert appel(t, "unscoped") == 403
    assert not vus
    assert appel("cockpit_situation", "unscoped") == 200
    assert vus[-1] == {"sans_main_courante": True}

    monkeypatch.setattr(AT, "t_trafic", lambda *a: {"disponible": False})
    monkeypatch.setattr(AT, "t_meteo", lambda *a: {"disponible": False})
    monkeypatch.setattr(AT, "t_alertes", lambda *a: {"disponible": False})
    monkeypatch.setattr(AT, "t_timeline", lambda *a: {"disponible": False})
    monkeypatch.setattr(AT, "t_evenement", lambda *a: {})
    monkeypatch.setattr(AT, "t_presents", lambda *a: {"disponible": False})
    s = AT.t_situation(_db(), {}, {"sans_main_courante": True})
    assert "Main courante : non consultable sur ce canal." in s["resume"]
    assert "En tête de liste" not in s["resume"]


def test_mot_range_dans_le_mauvais_champ(monkeypatch):
    # Vu en direct : le modele a envoye urgence="secours"
    r = _run(monkeypatch, {"urgence": "secours"})
    assert r["resolu"]["categorie"] == "Secours" and [f["numero"] for f in r["fiches"]] == [2]
    r = _run(monkeypatch, {"urgence": "bizarre"})
    assert "Non compris, ignoré : urgence « bizarre »" in r["resume"]
    r = _run(monkeypatch, {"periode": "a la saint glinglin"})
    assert r["vue"] == "point" and "période « a la saint glinglin »" in r["resume"]


def test_admin_voit_tout_le_pc(monkeypatch):
    import event_courant
    import alfred_chat
    monkeypatch.setattr(event_courant, "active_pairs",
                        lambda db, include_previous_saison=False: [("IAME", 2026), ("SAISON", 2026)])
    # Operateur (regle de l'ecran, IAME en PCO seulement) : la seule fiche PCO d'IAME
    monkeypatch.setattr(AT, "_event_pairs", lambda db, c: [("IAME", 2026)])
    r = M.t_main_courante(_db(), {}, {"cat_query": {"$regex": "^PCO"}}, now=NOW)
    assert r["compteurs"]["en_cours"] == 1 and r["fiches"][0]["numero"] == 6
    # Admin : epreuve + SAISON, PCO et PCS
    r = M.t_main_courante(_db(), {}, {"cat_query": {"$regex": "^PC[OS]\\."}, "mc_tout": True}, now=NOW)
    assert r["compteurs"]["en_cours"] == 5 and r["resolu"]["vue_admin"]
    # Le drapeau voyage signe dans le jeton, jamais revendique par la VM
    monkeypatch.setattr(alfred_chat, "TOOLS_SECRET", "s" * 40)
    tok = alfred_chat.make_scope("a@b.fr", "IAME", "2026", {"$regex": "^PC[OS]\\."}, None, mc_tout=True)
    assert alfred_chat.read_scope(tok)["mc_tout"] is True
    tok = alfred_chat.make_scope("a@b.fr", "IAME", "2026", {"$regex": "^PCO"}, None)
    assert alfred_chat.read_scope(tok)["mc_tout"] is False


def test_synthese_trois_lignes(monkeypatch):
    r = _run(monkeypatch, {"periode": "aujourd'hui"})
    l = r["synthese"].split("\n")
    assert len(l) == 3
    assert l[0].startswith("4 fiche(s) :") and "1 close(s), 3 en cours" in l[0]
    assert l[1].startswith("Urgences : n°2") and "urgence absolue" in l[1]
    assert "06 12" not in r["synthese"]


def test_parametres_comptage_en_langage_operateur():
    assert M.regroupement_demande("par tribune") == ("lieu", "tribune")
    assert M.regroupement_demande("lieu") == ("lieu", None)
    assert M.regroupement_demande("heure")[0] == "heure"
    assert M.regroupement_demande("catégorie")[0] == "categorie"
    assert M.regroupement_demande("moyens")[0] == "moyen"
    assert M.regroupement_demande("secteur")[0] == "secteur"
    assert M.regroupement_demande("couleur")[0] == ""
    assert M.tri_demande("les plus récentes") == "recentes"
    assert M.tri_demande("anciennes") == "anciennes"
    assert M.tri_demande("urgence") == "urgence"
    assert M.limite_demandee("5") == 5 and M.limite_demandee(40) == 25 and M.limite_demandee("0") == 1
    assert M.limite_demandee("trois") == 3 and M.limite_demandee(None) is None
    assert M.comparaison_demandee("hier") == "hier"
    assert M.comparaison_demandee("l'édition précédente") == "edition"
    assert M.comparaison_demandee("l'an dernier") == "edition"
    assert M.comparaison_demandee("la semaine dernière") == ""
    assert M.moyens_demandes("le CMS") == ["CMS"]
    assert M.moyens_demandes("SDIS") == ["Pompiers"] and M.moyens_demandes("les pompiers") == ["Pompiers"]
    assert M.moyens_demandes("forces de l'ordre") == ["Gendarmerie", "Police"]
    assert M.moyens_demandes("maître-chien") == ["Cynophile"]
    assert M.moyens_demandes("la fourrière") == ["Fourrière"]
    assert M.moyens_demandes("patrouille") == ["Patrouille sécurité"]
    assert M.moyens_demandes("truc") == ""
    # Noms de personnes du champ moyens_engages du digest : jamais repris
    doc = {"content_category": {"intervenant1": "Patrouille securite", "intervenant2": "Autres",
                                "intervenant3": "Prodevent"}}
    dig = {"moyens_engages": ["VALLIENNE BENJAMIN", "S.E.R.I", "Patrouille 2"], "services_exterieurs": ["SAMU"]}
    assert M.moyens_fiche(doc, dig) == {"Patrouille sécurité", "Prodevent", "SERI", "SAMU / SMUR"}


def _cc(*moyens):
    return {"sous_classification": "Malaise", **{"intervenant%d" % (i + 1): m for i, m in enumerate(moyens)}}


def _db_lieux():
    """Fiches de secours de la nuit (02:30 a 05:00 a Paris) et leurs digests."""
    db = _db()
    nuit = [
        _fiche(11, "PCO.Secours", _t(0, 30), "UR", texte="Malaise T13", zone="_MC PCO/Interieur Dep./02-Village"),
        _fiche(12, "PCO.Secours", _t(1), texte="Chute escalier", zone="_MC PCO"),
        _fiche(13, "PCO.Secours", _t(2), clos=True, close_ts=_t(3), texte="Coupure doigt",
               zone="_MC PCO/Interieur Dep./04-Tribune 13"),
        _fiche(14, "PCO.Secours", _t(3), texte="Malaise porte", zone="_MC PCO"),
        _fiche(15, "PCO.Flux", _t(2), texte="Bouchon", zone="_MC PCO"),
        _fiche(16, "PCO.Secours", _t(12), texte="Piqure guepe", zone="_MC PCO"),
    ]
    nuit[0]["content_category"] = _cc("CMS")
    nuit[1]["content_category"] = _cc("Patrouille securite")
    nuit[3]["content_category"] = _cc("CMS", "Patrouille sécurité")
    db["pcorg"].docs += nuit
    db["pcorg_digests"] = Col([
        {"_id": "id-11", "geo": {"name": "13"}, "lieu": "Tribune 13", "zone": {"name": "Secteur Tribunes Centres"},
         "moyens_engages": ["CMS"], "services_exterieurs": []},
        {"_id": "id-12", "geo": None, "lieu": "T34", "zone": None, "moyens_engages": ["Dupont Marcel"],
         "services_exterieurs": ["SDIS"]},
        {"_id": "id-14", "geo": {"name": "PORTE SUD"}, "lieu": "Porte Sud",
         "zone": {"name": "Secteur Tribunes Centres"}},
        {"_id": "id-15", "geo": None, "lieu": "Tribune 13", "zone": None},
        {"_id": "id-16", "geo": None, "lieu": "non precise", "zone": {"name": "Secteur"}},
    ])
    return db


def _run_lieux(monkeypatch, args):
    monkeypatch.setattr(AT, "_event_pairs", lambda db, c: [("SAISON", 2026)])
    return M.t_main_courante(_db_lieux(), args, {}, now=NOW)


def test_secours_par_tribune_cette_nuit(monkeypatch):
    r = _run_lieux(monkeypatch, {"categorie": "secours", "regrouper_par": "tribune", "periode": "cette nuit"})
    d = r["donnees"]
    # 11 (lieu du digest), 12 (T34), 13 (sans digest : zone de saisie) ; 14 est une
    # porte du secteur Tribunes Centres, 15 est du Flux, 16 de l'apres-midi
    assert d["total"] == 3 and d["closes"] == 1 and d["en_cours"] == 2
    assert d["repartition"] == {"par": "lieu", "comptes": {"Tribune 13": 2, "T34": 1}, "par_zone_de_saisie": 1}
    assert d["filtres"]["lieu"] == "tribune" and d["filtres"]["categorie"] == "Secours"
    assert "Par lieu : Tribune 13 2, T34 1." in r["resume"]
    assert "1 fiche(s) située(s) par leur seule zone de saisie" in r["resume"]
    assert len(r["fiches"]) == 3


def test_filtre_lieu_reel_puis_zone_de_saisie(monkeypatch):
    # Un lieu cite cherche aussi le secteur du digest : 14 (Porte Sud) y est
    r = _run_lieux(monkeypatch, {"lieu": "tribune 13", "statut": "toutes"})
    assert sorted(f["numero"] for f in r["fiches"]) == [11, 13, 15]
    r = _run_lieux(monkeypatch, {"lieu": "porte sud", "statut": "toutes"})
    assert [f["numero"] for f in r["fiches"]] == [14]
    # area.desc ne sert pas quand le digest situe la fiche (11 saisie au Village)
    r = _run_lieux(monkeypatch, {"lieu": "village", "statut": "toutes"})
    assert r["donnees"]["total"] == 0 and "Aucune fiche située à « village »" in r["resume"]


def test_filtre_moyen_et_regroupement_par_moyen(monkeypatch):
    r = _run_lieux(monkeypatch, {"moyen": "CMS", "statut": "toutes"})
    assert sorted(f["numero"] for f in r["fiches"]) == [11, 14]
    assert "moyen engagé CMS" in r["resume"]
    r = _run_lieux(monkeypatch, {"moyen": "pompiers", "statut": "toutes"})
    assert [f["numero"] for f in r["fiches"]] == [12]
    r = _run_lieux(monkeypatch, {"periode": "cette nuit", "regrouper_par": "moyen"})
    rep = r["donnees"]["repartition"]
    assert rep["comptes"] == {"CMS": 2, "Patrouille sécurité": 2, "Pompiers": 1}
    assert rep["sans_valeur"] == 4          # 1, 4, 13 et 15
    assert "Une fiche peut compter pour plusieurs moyens" in r["resume"]
    assert "Dupont" not in r["resume"] and "Dupont" not in str(r["donnees"])
    # Moyen inconnu : liste des moyens ; << secours >> est une categorie
    r = _run_lieux(monkeypatch, {"moyen": "truc"})
    assert "Moyen « truc » inconnu" in r["resume"] and "CMS" in r["resume"]
    r = _run_lieux(monkeypatch, {"moyen": "secours", "periode": "cette nuit"})
    assert r["resolu"]["categorie"] == "Secours" and r["donnees"]["total"] == 4


def test_prises_en_charge_cms_24h_camions(monkeypatch):
    import alfred_evenements
    import event_courant
    db = _db()
    cam = [_fiche(30 + i, "PCO.Secours", _t(10 + i, jours=12), clos=True, close_ts=_t(11 + i, jours=12),
                  texte="Malaise", event="24H CAMIONS") for i in range(4)]
    cam[0]["content_category"] = _cc("CMS")
    cam[1]["content_category"] = _cc("Patrouille securite", "CMS")
    cam[3]["content_category"] = _cc("Fourrière")
    db["pcorg"].docs += cam
    db["pcorg_digests"] = Col([{"_id": "id-32", "services_exterieurs": ["CMS"]},
                               {"_id": "id-33", "moyens_engages": ["VALLIENNE BENJAMIN"]}])
    db["parametrages"] = Col([{"event": "24H CAMIONS", "year": "2026"}])
    monkeypatch.setattr(alfred_evenements, "resoudre_nom", lambda db, t: ("24H CAMIONS", []))
    monkeypatch.setattr(event_courant, "active_pairs",
                        lambda db, include_previous_saison=False: [("IAME", 2026)])
    r = M.t_main_courante(db, {"evenement": "24h camions", "moyen": "CMS", "statut": "toutes"}, {}, now=NOW)
    assert r["donnees"]["total"] == 3 and r["donnees"]["closes"] == 3
    assert r["resume"].startswith("Main courante 24H CAMIONS 2026") and "moyen engagé CMS" in r["resume"]
    assert ": 3." in r["resume"].split("\n")[0]


def test_regrouper_heure_urgence_tri_limite(monkeypatch):
    r = _run(monkeypatch, {"periode": "aujourd'hui", "regrouper_par": "heure"})
    assert r["donnees"]["repartition"]["comptes"] == {"04h-05h": 1, "07h-08h": 1, "11h-12h": 1, "15h-16h": 1}
    assert "Par tranche horaire : 04h-05h 1, 07h-08h 1, 11h-12h 1, 15h-16h 1." in r["resume"]
    r = _run(monkeypatch, {"periode": "aujourd'hui", "regrouper_par": "urgence"})
    assert r["donnees"]["repartition"]["comptes"] == {"impliqué": 2, "sans niveau d'urgence": 1,
                                                      "urgence absolue": 1}
    r = _run(monkeypatch, {"periode": "aujourd'hui", "tri": "les plus récentes", "limite": "2"})
    assert [f["numero"] for f in r["fiches"]] == [2, 3]
    assert "Les plus récentes d'abord :" in r["resume"] and "... et 2 autre(s) non détaillée(s)." in r["resume"]
    r = _run(monkeypatch, {"periode": "aujourd'hui", "tri": "anciennes", "limite": 1})
    assert [f["numero"] for f in r["fiches"]] == [4]
    r = _run(monkeypatch, {"periode": "aujourd'hui", "regrouper_par": "catégorie"})
    assert r["donnees"]["repartition"]["comptes"] == {"Sûreté": 2, "Information": 1, "Secours": 1}
    assert r["resume"].count("Par catégorie") == 1


def test_comparer_avec_hier(monkeypatch):
    db = _db()
    db["pcorg"].docs += [_fiche(20, "PCS.Surete", _t(10, jours=1), texte="Hier matin"),
                         _fiche(21, "PCS.Surete", _t(15, jours=1), texte="Hier 17h")]
    monkeypatch.setattr(AT, "_event_pairs", lambda db, c: [("SAISON", 2026)])
    r = M.t_main_courante(db, {"comparer_avec": "hier"}, {}, now=NOW)
    c = r["donnees"]["comparaison"]
    # Aujourd'hui 00:00-16:30 : 1, 2, 3, 4 ; hier meme tranche : 20 (21 a 17:00)
    assert (c["n_a"], c["n_b"], c["ecart"], c["ecart_pct"]) == (4, 1, 3, 300)
    assert c["periode_a"] == "aujourd'hui (le 08/10/2026 de 00:00 à 16:30)"
    assert c["periode_b"] == "la veille, même tranche horaire (le 07/10/2026 de 00:00 à 16:30)"
    assert "Soit 3 de plus (+300 %)." in r["resume"]
    assert r["donnees"]["total"] == 4 and r["resolu"]["periode"] == "aujourd'hui"
    # Avec une periode : la nuit precedente
    r = M.t_main_courante(db, {"comparer_avec": "hier", "periode": "cette nuit"}, {}, now=NOW)
    c = r["donnees"]["comparaison"]
    assert (c["n_a"], c["n_b"], c["ecart_pct"]) == (2, 0, None)
    assert "pourcentage non calculable" in r["resume"]


def test_comparer_avec_edition_precedente_alignee(monkeypatch):
    import alfred_evenements
    import event_courant
    import live_frequentation
    db = _db()
    db["pcorg"].docs += [
        _fiche(40, "PCO.Secours", _t(8), texte="A", event="24H CAMIONS"),
        _fiche(41, "PCO.Secours", _t(13), texte="B", event="24H CAMIONS"),
        # 2025 : course le 27/09, J-1 = 26/09 (12:00 a Paris) ; le 27/09 hors fenetre
        _fiche(42, "PCO.Secours", datetime(2025, 9, 26, 10), texte="C", event="24H CAMIONS", year=2025),
        _fiche(43, "PCO.Secours", datetime(2025, 9, 27, 10), texte="D", event="24H CAMIONS", year=2025),
    ]
    db["parametrages"] = Col([{"event": "24H CAMIONS", "year": "2026"}, {"event": "24H CAMIONS", "year": "2025"}])
    monkeypatch.setattr(alfred_evenements, "resoudre_nom", lambda db, t: ("24H CAMIONS", []))
    monkeypatch.setattr(event_courant, "active_pairs",
                        lambda db, include_previous_saison=False: [("24H CAMIONS", 2026)])
    courses = {2026: datetime(2026, 10, 9, 14, tzinfo=timezone.utc),
               2025: datetime(2025, 9, 27, 14, tzinfo=timezone.utc)}
    monkeypatch.setattr(live_frequentation, "race_moment", lambda db, e, y: (courses.get(int(y)), "course"))
    r = M.t_main_courante(db, {"evenement": "24h camions", "comparer_avec": "édition précédente"}, {}, now=NOW)
    c = r["donnees"]["comparaison"]
    assert (c["n_a"], c["n_b"], c["ecart"], c["ecart_pct"]) == (2, 1, 1, 100)
    assert c["periode_a"].startswith("24H CAMIONS 2026, J-1 de la course (le 08/10/2026 de 00:00 à 16:30)")
    assert c["periode_b"] == "24H CAMIONS 2025, J-1 de la course (le 26/09/2025 de 00:00 à 16:30)"
    assert "Soit 1 de plus (+100 %)." in r["resume"]
    # Edition terminee, sans periode : les deux editions entieres
    monkeypatch.setattr(event_courant, "active_pairs", lambda db, include_previous_saison=False: [])
    r = M.t_main_courante(db, {"evenement": "24h camions", "comparer_avec": "l'an dernier"}, {}, now=NOW)
    c = r["donnees"]["comparaison"]
    assert (c["periode_a"], c["n_a"], c["n_b"]) == ("toute l'édition 24H CAMIONS 2026", 2, 2)
    assert "Soit autant." in r["resume"]
    # Pas de date de course : le dire
    monkeypatch.setattr(event_courant, "active_pairs",
                        lambda db, include_previous_saison=False: [("24H CAMIONS", 2026)])
    monkeypatch.setattr(live_frequentation, "race_moment", lambda db, e, y: (None, None))
    r = M.t_main_courante(db, {"evenement": "24h camions", "comparer_avec": "édition précédente"}, {}, now=NOW)
    assert "impossible" in r["donnees"]["comparaison"]
    assert "alignement sur le jour de course impossible" in r["resume"]


def test_comparer_edition_saison_impossible(monkeypatch):
    r = _run(monkeypatch, {"comparer_avec": "édition précédente"})
    assert "Comparaison impossible : la SAISON" in r["resume"]
    r = _run(monkeypatch, {"comparer_avec": "le mois dernier"})
    assert "comparaison « le mois dernier »" in r["resume"]


def test_point_de_situation_inchange_et_donnees(monkeypatch):
    r = _run(monkeypatch, {})
    assert r["vue"] == "point" and r["donnees"]["en_cours"] == 4


def test_edition_terminee_cherche_aussi_les_closes(monkeypatch):
    import alfred_evenements
    import event_courant
    db = _db()
    db["pcorg"].docs.append(_fiche(7, "PCO.Flux", _t(10, jours=12), "UA", clos=True,
                                   close_ts=_t(11, jours=12), texte="Giratoire", event="24H CAMIONS"))
    db["parametrages"] = Col([{"event": "24H CAMIONS", "year": "2026"}])
    monkeypatch.setattr(alfred_evenements, "resoudre_nom", lambda db, t: ("24H CAMIONS", []))
    monkeypatch.setattr(event_courant, "active_pairs",
                        lambda db, include_previous_saison=False: [("IAME", 2026)])
    r = M.t_main_courante(db, {"evenement": "24h camions", "urgence": "UA"}, {}, now=NOW)
    assert r["resolu"]["edition_terminee"] and r["resolu"]["statut"] == "toutes"
    assert [f["numero"] for f in r["fiches"]] == [7]
