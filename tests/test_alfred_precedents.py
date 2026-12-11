"""Outil Alfred cockpit_precedents : cas passes de la main courante, comptes
par Cockpit, donnees personnelles masquees, jamais sur WhatsApp."""
import json
import re
from datetime import datetime, timedelta

import alfred_precedents as P
import alfred_tools as AT
import pcorg_assist as PA


class _Curseur(list):
    def sort(self, cles, *a, **k):
        # Tri par date (mode comptage) ; le score texte n'est pas simule
        if isinstance(cles, list) and cles and cles[0][0] == "ts":
            return _Curseur(sorted(self, key=lambda d: d.get("ts"), reverse=cles[0][1] < 0))
        return self

    def limit(self, n):
        return _Curseur(self[:n])


def _valeur(doc, chemin):
    v = doc
    for p in chemin.split("."):
        v = v.get(p) if isinstance(v, dict) else None
    return v


def _cond(v, c):
    """Sous-ensemble des operateurs Mongo utilises par l'outil."""
    if isinstance(c, dict) and any(k.startswith("$") for k in c):
        if "$in" in c:
            return (any(x in c["$in"] for x in v) if isinstance(v, list) else v in c["$in"])
        if "$regex" in c:
            fl = re.I if "i" in c.get("$options", "") else 0
            vals = v if isinstance(v, list) else [v]
            return any(isinstance(x, str) and re.search(c["$regex"], x, fl) for x in vals)
        raise AssertionError("operateur non simule : %r" % c)
    return (c in v) if isinstance(v, list) else v == c


def _match(doc, q):
    for k, c in q.items():
        if k == "$text":
            continue
        if k == "$and":
            if not all(_match(doc, x) for x in c):
                return False
        elif k == "$or":
            if not any(_match(doc, x) for x in c):
                return False
        elif k == "$nor":
            if any(_match(doc, x) for x in c):
                return False
        elif not _cond(_valeur(doc, k), c):
            return False
    return True


class _Col:
    """Collection simulee : filtre Mongo evalue en Python (la recherche texte
    $text laisse passer tous les documents) ; on garde les requetes pour
    verifier perimetre et filtres."""

    def __init__(self, docs):
        self.docs, self.requetes = docs, []

    def find(self, q, proj=None):
        self.requetes.append(q)
        return _Curseur(d for d in self.docs if _match(d, q))


class _Db:
    def __init__(self, docs, digests=()):
        self.col, self.dg = _Col(docs), _Col(list(digests))

    def __getitem__(self, name):
        assert name in ("pcorg", "pcorg_digests")
        return self.col if name == "pcorg" else self.dg


def _fiche(i, texte, moyens, mins=30, event="24H AUTOS", year=2025, **kw):
    ts = datetime(year, 6, 14, 22, 0) + timedelta(hours=i)
    cc = {"sous_classification": "Secours a victime"}
    for j, m in enumerate(moyens, 1):
        cc["intervenant%d" % j] = m
    d = {"_id": "f%d" % i, "event": event, "year": year, "ts": ts, "close_ts": ts + timedelta(minutes=mins),
         "status_code": 10, "category": kw.get("category", "PCO.Secours"), "text": texte, "content_category": cc,
         "area": {"desc": kw.get("zone", "_MC PCO/Tribune 13")},
         "comment_history": [{"ts": ts, "operator": "Opérateur X", "text": kw.get("fin", "pris en charge CMS")}]}
    return d


CTX = {"event": "IAME", "year": "2026", "cat_query": {"$regex": "^PCO\\."}}


def _run(docs, monkeypatch, ctx=CTX, digests=(), **args):
    monkeypatch.setattr(PA, "ensure_text_index", lambda col: True)
    monkeypatch.setattr(PA, "closing_info", lambda d: {
        "closing_comment": "", "last_entries": [{"text": h["text"]} for h in d.get("comment_history") or []]})
    db = _Db(docs, digests)
    r = P.t_precedents(db, dict({"situation": "homme inconscient en tribune"}, **args), ctx)
    return r, db.col.requetes


def test_cockpit_compte_les_moyens_et_cite_les_plus_proches(monkeypatch):
    docs = [_fiche(1, "Homme inconscient tribune 13", ["CMS", "Pompiers"], 25),
            _fiche(2, "Homme inconscient en tribune", ["CMS", "Patrouille securite"], 40),
            _fiche(3, "homme inconscient tribune T22", ["CMS", "Patrouille sécurité", "Autres"], 10),
            _fiche(4, "Homme inconscient au sol en tribune", ["CMS"], 35, event="GPF", year=2024)]
    r, req = _run(docs, monkeypatch)
    assert r["vue"] == "cas" and r["trouves"] == 4
    # Libelles Prysm fusionnes, << Autres >> ignore
    assert r["moyens"] == {"CMS": 4, "Patrouille sécurité": 2, "Pompiers": 1}
    res = r["resume"]
    assert "Moyens engagés sur ces 4 cas : CMS 4, Patrouille sécurité 2, Pompiers 1." in res
    assert "Durée jusqu'à la clôture (4 fiches) : médiane 30 min, la plus longue 40 min." in res
    assert "Par édition : 24H AUTOS 2025 (3), GPF 2024 (1)." in res
    assert r["donnees"]["par_edition"] == {"24H AUTOS 2025": 3, "GPF 2024": 1}
    assert r["donnees"]["duree_mediane_min"] == 30 and r["donnees"]["duree_max_min"] == 40
    assert r["donnees"]["duree_p90_min"] is None and r["donnees"]["mode"] == "recherche"
    assert "Les 3 plus proches :" in res and "issue : « pris en charge CMS »" in res
    assert res.rstrip().endswith("la fiche réflexe du wiki et le PCA priment.")
    # Perimetre : categories du jeton, fiches closes, edition en cours exclue
    q = req[0]
    assert q["category"] == {"$regex": "^PCO\\."} and q["status_code"] == 10
    assert q["$nor"] == [{"event": "IAME", "year": 2026}]
    # Jamais l'appelant, le telephone ni l'operateur
    brut = json.dumps(r, ensure_ascii=False, default=str)
    assert "Opérateur X" not in brut and "appelant" not in brut and "telephone" not in brut


def test_donnees_personnelles_masquees():
    t = P.masquer("Mme Dupont rappelée au 06 12 34 56 78, véhicule AB-123-CD, V. Beausmenil signale, "
                  "accord Tony, enfant Batist 8 ans, envoi Police à la Porte Nord, mail a.b@c.fr")
    for fuite in ("Dupont", "06 12", "AB-123-CD", "Beausmenil", "Tony", "Batist", "a.b@c.fr"):
        assert fuite not in t, (fuite, t)
    assert "Police" in t and "Porte Nord" in t and "8 ans" in t
    t = P.masquer("information transmise à Florent DUPONT, prise de service de MARAND Ulysse, "
                  "porte NORD, appel CMS Panorama")
    assert "DUPONT" not in t and "MARAND" not in t and "Ulysse" not in t, t
    assert "porte NORD" in t and "CMS Panorama" in t


def test_aucun_cas_et_situation_vide(monkeypatch):
    r, _ = _run([], monkeypatch)
    assert r["vue"] == "aucun" and "Ne pas en inventer" in r["resume"]
    r, _ = _run([], monkeypatch, situation="  ")
    assert r["vue"] == "vide"


def test_peu_de_cas_pas_de_tendance(monkeypatch):
    r, _ = _run([_fiche(1, "Homme inconscient tribune", ["CMS"])], monkeypatch)
    assert "Peu de cas comparables" in r["resume"] and "Durée" not in r["resume"]
    assert r["donnees"]["duree_mediane_min"] is None and r["donnees"]["duree_max_min"] is None


def test_la_question_entiere_est_reduite_a_la_situation():
    # Live 09/10 : la VM passe la phrase entiere de l'operateur
    assert P.nettoyer("Comment on avait géré les bagarres au camping ?") == "bagarres camping"
    assert P.nettoyer("Est-ce qu'on a déjà eu des colis suspects ?") == "colis suspects"
    assert P.nettoyer("Les odeurs de gaz, c'est déjà arrivé ?") == "odeurs gaz"
    assert P.nettoyer("Les tripodes en panne sur les 24H, ça s'était réglé comment ?",
                      "24H") == "tripodes panne"
    assert P.nettoyer("Un spectateur fait un malaise en tribune 13") == "spectateur malaise tribune 13"
    # La recherche porte sur l'incident : un lieu seul ramenait << vol tribune 13 >>
    assert P.coeur("spectateur malaise tribune 13 bouge plus").split()[0] == "malaise"
    assert "bouge" not in P.coeur("spectateur malaise tribune 13 bouge plus")
    assert "congestion" not in P.coeur("bouchonne parking bleu")
    assert "congestion" in P.coeur("bouchonne parking bleu", synonymes=True)
    assert P.coeur("tribune 13") == "tribune 13"


def test_evenement_limite_la_recherche(monkeypatch):
    _, req = _run([], monkeypatch, evenement="24H")
    assert req[0]["event"] == {"$regex": "24H", "$options": "i"}


def test_jamais_sur_whatsapp_ni_sans_jeton(monkeypatch):
    r, req = _run([_fiche(1, "x", [])], monkeypatch, ctx={"sans_main_courante": True})
    assert r["vue"] == "refus" and not req
    assert "cockpit_precedents" in AT.OUTILS_MAIN_COURANTE
    assert "cockpit_precedents" not in [t["function"]["name"] for t in AT.manifest(sans_main_courante=True)]
    assert "cockpit_precedents" in [t["function"]["name"] for t in AT.manifest()]


# ---------------------------------------------------------------------------
# Filtres annee / categorie / lieu / moyen, mode comptage, durees et delais
# ---------------------------------------------------------------------------

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=P.TZ_PARIS)


def test_annees_en_mots_d_operateur():
    A = lambda s: P.annees_demandees(s, now=NOW)
    assert A("2025") == [2025] and A(2024) == [2024]
    assert A("2023 et 2024") == [2023, 2024] and A("de 2023 à 2025") == [2023, 2024, 2025]
    assert A("l'an dernier") == [2025] and A("l'année dernière") == [2025]
    assert A("l'avant-dernière année") == [2024] and A("il y a deux ans") == [2024]
    assert A("les 2 dernières années") == [2025, 2026] and A("cette année") == [2026]
    assert A(None) is None and A("") is None
    assert A("bientôt") == [] and A("2031") == []


def test_lieu_et_moyen_en_mots_d_operateur():
    L = P.lieu_demande("en tribune 13")
    assert L["libelle"] == "tribune 13"
    assert {"geo.layer": "tribunes", "geo.name": {"$in": ["13", "T13"]}} in L["digests"]
    assert re.search(L["area"], "Tribune 13 Dunlop", re.I) and not re.search(L["area"], "Tribune 130", re.I)
    assert P.lieu_demande("T13")["libelle"] == "tribune 13"
    pn = P.lieu_demande("à la porte nord")
    assert pn["libelle"] == "porte nord"
    assert re.search(pn["digests"][0]["lieu_norm"]["$regex"], "entree nord")
    assert re.search(P.lieu_demande("village")["area"], "Secteur Intérieur Village", re.I)
    assert re.search(P.lieu_demande("beausejour")["area"], "_MC PCO/Interieur Dep./05-Beauséjour", re.I)
    M = lambda s: ([e[0] for e in P.moyens_demandes(s)[0]], P.moyens_demandes(s)[1])
    assert M("CMS et pompiers") == (["CMS", "Pompiers"], False)
    assert M("police ou gendarmerie") == (["Police", "Gendarmerie"], True)
    assert M("les forces de l'ordre") == (["Forces de l'ordre"], False)
    assert M("maître chien") == (["Cynophile"], False) and M("fourrière") == (["Fourrière"], False)
    assert M("patrouille sécu") == (["Patrouille sécurité"], False) and M("SDIS") == (["Pompiers"], False)
    assert P.moyens_demandes("hélicoptère") == ([], False) and P.moyens_demandes("") is None


def test_comptage_sans_situation(monkeypatch):
    # << combien de cas CMS aux 24H camions 2025 >> : aucun mot d'incident ->
    # comptage de toutes les fiches closes du filtre, sans recherche texte
    docs = [_fiche(i, "Malaise spectateur", ["CMS"], 20 + i, event="24H CAMIONS", year=2025) for i in range(1, 12)]
    docs += [_fiche(20, "Chute", ["Pompiers"], 30, event="24H CAMIONS", year=2025),
             _fiche(21, "Malaise", ["CMS"], 30, event="24H CAMIONS", year=2024),
             _fiche(22, "Malaise", ["CMS"], 30, event="24H AUTOS", year=2025)]
    dg = [{"_id": "f%d" % i, "event": "24H CAMIONS", "year": 2025,
           "delais": {"engagement": i, "sur_place": 10 + i, "fin": None}} for i in range(1, 12)]
    r, req = _run(docs, monkeypatch, digests=dg, situation="combien de cas CMS", evenement="24H CAMIONS",
                  annee="2025", moyen="CMS")
    assert r["vue"] == "comptage" and r["trouves"] == 11
    assert all("$text" not in q for q in req)
    q = req[0]
    assert q["year"] == {"$in": [2025]} and q["status_code"] == 10 and q["$nor"] == [{"event": "IAME", "year": 2026}]
    res = r["resume"]
    assert res.startswith("Fiches de la main courante (autres éditions de « 24H CAMIONS », année 2025, "
                          "moyen CMS, fiches closes) : 11 trouvées.")
    assert "Par édition : 24H CAMIONS 2025 (11)." in res
    # durees 21..31 : mediane 26, 9 sur 10 en 30 min ou moins, max 31
    assert "Durée jusqu'à la clôture (11 fiches) : médiane 26 min, 9 sur 10 en 30 min ou moins, " \
           "la plus longue 31 min." in res
    assert "Délais médians depuis le signalement : engagement 6 min (11 fiches), " \
           "arrivée sur place 16 min (11 fiches)." in res
    assert "Les 3 plus récentes :" in res and "11. 24H" not in res
    d = r["donnees"]
    assert d["trouves"] == 11 and d["par_edition"] == {"24H CAMIONS 2025": 11} and d["moyens"] == {"CMS": 11}
    assert (d["duree_mediane_min"], d["duree_p90_min"], d["duree_max_min"]) == (26, 30, 31)
    assert d["delais_medians_min"] == {"engagement": 6, "sur_place": 16, "fin": None}
    assert d["filtres"] == {"annee": [2025], "moyen": ["CMS"], "evenement": "24H CAMIONS"}
    # Cas cites : les plus recents d'abord
    assert [c["date"] for c in r["cas"]] == [P._date(docs[i]["ts"]) for i in (10, 9, 8)]


def test_moyen_releve_dans_la_fiche_structuree_sans_nom(monkeypatch):
    # Aucun cynophile en intervenant : seulement dans le deroule structure,
    # qui porte aussi des noms (filtre seulement, jamais rendus)
    docs = [_fiche(1, "Colis suspect", ["Patrouille securite"]), _fiche(2, "Colis suspect", ["CMS"]),
            _fiche(3, "Colis suspect", [])]
    dg = [{"_id": "f1", "event": "24H AUTOS", "year": 2025, "moyens_engages": ["brigade cynophile", "DUPOND Marc"]},
          {"_id": "f3", "event": "24H AUTOS", "year": 2025, "services_exterieurs": ["Agent Cyno"]}]
    r, _ = _run(docs, monkeypatch, digests=dg, situation="", moyen="cynophile")
    assert r["trouves"] == 2 and {c["texte"] for c in r["cas"]} == {"Colis suspect"}
    brut = json.dumps(r, ensure_ascii=False, default=str)
    assert "DUPOND" not in brut and "Marc" not in brut
    assert "dans les intervenants de la fiche ou dans son déroulé" in r["resume"]


def test_lieu_par_fiche_structuree_ou_zone_prysm(monkeypatch):
    docs = [_fiche(1, "Malaise", ["CMS"], zone="_MC PCO"), _fiche(2, "Malaise", ["CMS"], zone="_MC PCO"),
            _fiche(3, "Malaise", ["CMS"], zone="Tribune 13 Dunlop"), _fiche(4, "Malaise", ["CMS"], zone="_MC PCO")]
    dg = [{"_id": "f1", "event": "24H AUTOS", "year": 2025, "lieu_norm": "13",
           "geo": {"layer": "tribunes", "name": "13"}},
          {"_id": "f2", "event": "24H AUTOS", "year": 2025, "lieu_norm": "bungalow tribune 13"},
          {"_id": "f4", "event": "24H AUTOS", "year": 2025, "lieu_norm": "tribune 130"}]
    r, _ = _run(docs, monkeypatch, digests=dg, situation="malaise en tribune 13", lieu="tribune 13")
    # f1 (couche tribunes), f2 (lieu cite), f3 (zone Prysm) ; jamais la 130
    assert r["vue"] == "cas" and r["trouves"] == 3
    assert "lieu « tribune 13 »" in r["resume"] and r["donnees"]["filtres"]["lieu"] == "tribune 13"
    # Le lieu passe en filtre ne pese plus dans la recherche texte
    assert "Cas passés proches de « malaise »" in r["resume"]


def test_categorie_annee_et_moyen_inconnus_sont_dits(monkeypatch):
    for k, v, attendu in (("categorie", "météo", "Catégorie « météo » inconnue"),
                          ("annee", "bientôt", "Année « bientôt » non comprise"),
                          ("moyen", "hélicoptère", "Moyen « hélicoptère » non reconnu")):
        r, req = _run([_fiche(1, "Malaise", ["CMS"])], monkeypatch, **{k: v})
        assert r["vue"] == "inconnu" and attendu in r["resume"] and not req, (k, r)


def test_categorie_filtre_dans_le_perimetre(monkeypatch):
    docs = [_fiche(1, "Malaise", ["CMS"]), _fiche(2, "Feu poubelle", ["Pompiers"], category="PCO.Securite")]
    r, req = _run(docs, monkeypatch, situation="", categorie="sécu", annee="2025")
    assert r["trouves"] == 1 and r["donnees"]["filtres"]["categorie"] == "Sécurité"
    q = req[0]
    assert q["category"] == {"$regex": "^PCO\\."}       # perimetre du jeton garde
    assert {"category": {"$regex": "^PC[OS]\\.Securite$"}} in q["$and"]
    # Sans filtre ni situation : on redemande
    r, _ = _run(docs, monkeypatch, situation="combien de fois ?")
    assert r["vue"] == "vide" and "filtre" in r["resume"]


def test_aucun_cas_filtre_rend_donnees(monkeypatch):
    r, _ = _run([_fiche(1, "Malaise", ["CMS"], year=2024)], monkeypatch, situation="", annee="2023 et 2025")
    assert r["vue"] == "aucun" and "années 2023 et 2025" in r["resume"] and "Ne pas en inventer" in r["resume"]
    assert r["donnees"]["trouves"] == 0 and r["donnees"]["filtres"]["annee"] == [2023, 2025]


def test_masquer_nom_devant_une_fonction():
    import alfred_precedents as P
    assert 'Lottier' not in P.masquer('Lottier Agent cyno sur place')
    assert 'Lottier' not in P.masquer('M. Jean Lottier Agent cyno')
    assert P.masquer('Police Agent present') == 'Police Agent present'

