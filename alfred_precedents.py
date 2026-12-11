"""Outil Alfred `cockpit_precedents` : les cas passes de la main courante
proches d'une situation (autres editions, fiches closes).

Principe (decision d'exploitation du 09/10/2026, plutot que d'entrainer le
modele sur les 30 000 fiches) : COCKPIT retrouve les cas et compte ce qui a
ete fait ; le modele recopie. Recherche = celle du bloc << Precedents >> des
fiches (pcorg_assist : index texte `pca_text`, TF-IDF + Jaccard). Cockpit
compte les moyens engages (champs intervenant1..5 de Prysm), la duree
jusqu'a la cloture, et cite les 3 cas les plus proches avec leur cloture.

Un cas passe n'est pas une consigne : la fiche reflexe du wiki et le PCA
priment, le resume le dit.

Filtres (11/12/2026), en mots d'operateur traduits ICI :
- `annee` : << 2025 >>, << 2023 et 2024 >>, << l'an dernier >> -> `year` ;
- `categorie` : << secours >>, << secu >>... (alfred_main_courante.categorie_demandee,
  categorie PCO.x / PCS.x) ; mot inconnu = le resume le dit, rien n'est compte ;
- `lieu` : << tribune 13 >>, << porte nord >> -> lieu reel de la fiche structuree
  (pcorg_digests : lieu_norm, lieu, geo.name, zone.name, tribune numerotee de la
  couche << tribunes >>) ou, en repli, area.desc de la fiche ;
- `moyen` : << CMS >>, << pompiers >>, << cynophile >>... -> intervenant1..5 de la
  fiche (table MOYENS_DEMANDES) ou moyens / services releves dans la fiche
  structuree (pcorg_digests.moyens_engages / services_exterieurs, qui portent
  aussi des noms : servent au filtre, ne sortent jamais).
Situation vide (ou reduite aux mots des filtres) et au moins un de ces filtres :
mode COMPTAGE, sans recherche texte, sur toutes les fiches closes du filtre (les
3 plus recentes citees). Sinon recherche texte comme avant, filtres compris.
Statistiques : repartition complete par edition, duree jusqu'a la cloture
(mediane et max des 3 cas, p90 des 10 cas, plafond 7 j), delais medians
signalement -> engagement / sur place / fin (pcorg_digests.delais, 3 valeurs
au moins). Champ `donnees` : valeurs cles pour la VM.

Perimetre : categories du jeton de portee (ctx.cat_query), jamais sur le
chemin sans jeton (WhatsApp). Donnees personnelles : telephones, e-mails,
immatriculations masques (alfred_main_courante.masquer) et noms precedes
d'une civilite (M., Mme...) ; les champs appelant / telephone / operateur ne
sortent jamais. Lecture seule.
"""

import math
import re
import statistics
from collections import Counter
from datetime import datetime
from zoneinfo import ZoneInfo

TZ_PARIS = ZoneInfo("Europe/Paris")
STATUT_CLOS = 10
CANDIDATS_MAX = 800
COMPTAGE_MAX = 20000    # fiches lues en mode comptage (31 450 closes PCO/PCS au 11/12/2026)
DUREE_MAX_MIN = 7 * 24 * 60
RETENUS = 20            # cas comptes (moyens, duree, editions)
CITES = 3               # cas detailles
TEXTE_MIN = 0.30        # part du texte dans le score : en dessous, pas un cas proche
                        # (0,20 laissait << Permis feu >> pour << feu de voiture >>)

PROJECTION = {"_id": 1, "event": 1, "year": 1, "ts": 1, "close_ts": 1, "category": 1, "text": 1,
              "text_full": 1, "area": 1, "status_code": 1, "niveau_urgence": 1,
              "content_category.sous_classification": 1, "content_category.intervenant1": 1,
              "content_category.intervenant2": 1, "content_category.intervenant3": 1,
              "content_category.intervenant4": 1, "content_category.intervenant5": 1}

# Libelles Prysm heterogenes -> un seul nom
MOYENS = {"patrouille securite": "Patrouille sécurité", "patrouille sécurité": "Patrouille sécurité",
          "fourriere": "Fourrière", "fourrière": "Fourrière", "tangos": "Tango",
          "relation clientele": "Relation clientèle", "pc préfecture": "PC Préfecture",
          "pc prefecture": "PC Préfecture", "dircourse": "Direction de course"}
MOYENS_IGNORES = {"", "autres", "aucun"}

# Moyen dit par l'operateur -> (libelle, mots de l'operateur (plies),
# intervenant1..5 de Prysm, moyens / services de la fiche structuree).
# Valeurs relevees en base le 11/12/2026 : intervenants << Patrouille sécurité >>
# 993 + << Patrouille securite >> 558, CMS 638, << Fourrière >> 173, Tangos 150,
# SERI 102, Police 62, Pompiers 36, Gendarmerie 13, SAMU 1 ; aucun cynophile ni
# ambulance en intervenant (seulement dans la fiche structuree : << brigade
# cynophile >>, << agent cyno >>, services << ambulance >> 142, SAMU 77, SDIS 70).
#   Le motif intervenant porte sur la valeur ENTIERE (encadree ^\s*(?:...)\s*$).
MOYENS_DEMANDES = [
    ("CMS", ("cms", "centre medical", "medecin", "medecins"), r"cms", r"\bcms\b"),
    ("CMP", ("cmp",), r"cmp", r"\bcmp\b"),
    ("Pompiers", ("pompier", "pompiers", "sdis", "sapeur", "sapeurs"), r"pompiers?", r"pompier|\bsdis\b"),
    ("SAMU / SMUR", ("samu", "smur"), r"samu|smur", r"\b(samu|smur)\b"),
    ("Ambulance", ("ambulance", "ambulances", "ambulancier", "ambulanciers"), None, r"ambulanc"),
    ("Secouristes", ("secouriste", "secouristes", "dps", "croix rouge", "croix blanche", "protection civile"),
     r"dps", r"secouriste|\bdps\b|croix.?rouge|croix.?blanche|protection civile"),
    ("Police", ("police", "policier", "policiers", "commissariat", "pn", "police nationale",
                "police municipale"), r"police.*", r"police|\bpn\b|commissariat"),
    ("Gendarmerie", ("gendarmerie", "gendarme", "gendarmes"), r"gendarmerie", r"gendarm"),
    ("Forces de l'ordre", ("forces de l ordre", "fdo"), r"(police|gendarmerie).*",
     r"police|gendarm|forces de l.ordre|\bpn\b|commissariat"),
    ("Cynophile", ("cyno", "cynophile", "cynophiles", "chien", "chiens", "maitre chien", "k9"), None,
     r"cyno|chien"),
    ("Patrouille sécurité", ("patrouille", "patrouilles", "patrouille securite"), r"patrouille.*",
     r"patrouille"),
    ("Fourrière", ("fourriere", "depanneuse", "depanneuses", "enlevement"), r"fourri[eè]re",
     r"fourri[eè]re|d[eé]panneuse"),
    ("Tango", ("tango", "tangos"), r"tangos?", r"\btangos?\b"),
    ("Service technique", ("service technique", "services techniques", "technique", "techniciens", "st"),
     r"service technique", r"service technique|services techniques|^technique$"),
    ("Service électrique", ("electricien", "electriciens", "elec", "service elec", "service electrique",
                            "electricite"), r"service [eé]lec.*", r"[eé]lectri|\belec\b"),
    ("SERI", ("seri",), r"seri", r"\bs\.?e\.?r\.?i\b"),
    ("Logistique", ("logistique",), r"logistique", r"logistique"),
    ("Appui flux", ("appui flux",), r"appui flux", r"appui flux"),
    ("PCA", ("pca",), r"pca", r"\bpca\b"),
    ("Service ACO", ("service aco",), r"service aco", None),
    ("PC Préfecture", ("prefecture", "pc prefecture"), r"pc pr[eé]fecture", r"pr[eé]fecture"),
    ("Direction de course", ("direction de course", "dircourse"), r"dir(ection de )?course", None),
    ("Relation clientèle", ("relation client", "relation clientele"), r"relation client.*", None),
]

_RX_CIVILITE = re.compile(
    r"\b(?:M\.|Mr\.?|Mme|Mlle|Monsieur|Madame|Mademoiselle)\s+"
    r"[A-ZÀ-Ý][\w'-]+(?:\s+[A-ZÀ-Ý][\w'-]+){0,2}")
# << V. Beausmenil >>, << A Boulay >> : initiale + nom
_RX_INITIALE = re.compile(r"\b[A-Z]\.?\s[A-ZÀ-Ý][a-zà-ÿ'-]{2,}\b")
# << Batist 8 ans >> : un prenom devant un age
_RX_PRENOM_AGE = re.compile(r"\b[A-ZÀ-Ý][a-zà-ÿ'-]{2,}(?=\s*,?\s*\d{1,2}\s*ans\b)")
# << accord Tony >>, << aupres de Tony >>, << contacte Julien >> : prenom apres un verbe
# ou une preposition de contact
_RX_APRES = re.compile(r"\b(accord|aupr[eè]s de|avec|par|contact[ée]?|appel[ée]?|pr[ée]venu)(\s)"
                       r"([A-ZÀ-Ý][a-zà-ÿ'-]{2,})\b")
# Mots en majuscule initiale qui ne sont pas des personnes (lieux, services)
_PAS_UN_NOM = {"Police", "Pompiers", "Gendarmerie", "Patrouille", "Porte", "Tribune", "Village", "Paddock",
               "Houx", "Panorama", "Beauséjour", "Maison", "Prysm", "Cockpit", "Tango", "Tangos", "Direction",
               "Service", "Sécurité", "Securite", "Reflex", "Proguard", "Aeneas", "Le", "La", "Les"}


# << Florent DUPONT >>, << MARAND Ulysse >>, << SOUARE ABDOUL Karim >> : prenom
# + NOM en capitales, dans un sens ou dans l'autre
_RX_PRENOM_NOM = re.compile(
    r"\b(?:[A-ZÀ-Ý][a-zà-ÿ'-]{2,}\s+[A-ZÀ-Ý]{3,}(?:\s+[A-ZÀ-Ý]{3,})?"
    r"|[A-ZÀ-Ý]{3,}(?:\s+[A-ZÀ-Ý]{3,})?\s+[A-ZÀ-Ý][a-zà-ÿ'-]{2,})\b")


def _prenom_nom(m):
    mots = m.group(0).split()
    # << Porte NORD >>, << Zone EST >>, << Cam CMS >> : pas une personne
    if any(w in _PAS_UN_NOM or w in _SIGLES for w in mots):
        return m.group(0)
    return "[nom]"


_SIGLES = {"CMS", "CMP", "SERI", "PCA", "PCO", "PCS", "ACO", "BPS", "PDA", "NORD", "SUD", "EST", "OUEST",
           "HOUX", "AA", "RAS", "SAMU", "SMUR", "SDIS", "OPV", "VIP", "PMR", "MCLAREN", "KTM", "BMW", "AENEAS",
           "TERANGA", "PROGUARD", "SKIDATA", "WC", "CIK", "LMC", "GPF", "IAME", "FIA", "DSE", "RD", "PS"}


_RX_SUITE_NOM = re.compile(r"(?<=\[nom\] )([A-ZÀ-Ý][a-zà-ÿ'-]{2,}|[A-ZÀ-Ý]{3,})\b")
_RX_AVANT_FONCTION = re.compile(r"\b([A-ZÀ-Ý][a-zà-ÿ'-]{2,}|[A-ZÀ-Ý]{3,})(\s+(?:[Aa]gent|[Cc]hef|[Rr]esponsable|"
                                r"[Ss]uperviseur|[Oo]p[ée]rateur|[Cc]oordinateur|[Rr][ée]gulateur)\b)")


def masquer(texte):
    import alfred_main_courante as AM
    t = _RX_CIVILITE.sub("[nom]", AM.masquer(texte))
    t = _RX_PRENOM_NOM.sub(_prenom_nom, t)
    t = _RX_INITIALE.sub("[nom]", t)
    # << [nom] Lottier Agent cyno >> : le mot qui suit un nom masque, et un nom
    # devant une fonction (Agent, Chef, Responsable...), sont des noms
    t = _RX_SUITE_NOM.sub(lambda m: m.group(0) if m.group(1) in _PAS_UN_NOM else "[nom]", t)
    t = _RX_AVANT_FONCTION.sub(lambda m: m.group(0) if m.group(1) in _PAS_UN_NOM
                               else "[nom]" + m.group(2), t)
    t = _RX_PRENOM_AGE.sub(lambda m: m.group(0) if m.group(0) in _PAS_UN_NOM else "[prénom]", t)
    return _RX_APRES.sub(lambda m: m.group(0) if m.group(3) in _PAS_UN_NOM
                         else m.group(1) + m.group(2) + "[nom]", t)


# Lignes de chronologie qui ne disent pas comment l'affaire s'est terminee
_RX_TRACE = re.compile(r"^\s*(Description|Fiche modifi|Categorie|Catégorie|Sous-classification|Statut)\b"
                       r"|\s->\s", re.I)


def _court(texte, n):
    t = re.sub(r"\s+", " ", masquer(texte)).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


def _date(dt):
    import pcorg_history as PH
    d = PH.to_aware(dt)
    return d.astimezone(TZ_PARIS).strftime("%d/%m/%Y %H:%M") if d else "?"


def _edition(doc):
    return ("%s %s" % (doc.get("event") or "", doc.get("year") or "")).strip()


def _moyens(doc):
    cc = doc.get("content_category") or {}
    out = []
    for i in range(1, 6):
        v = str(cc.get("intervenant%d" % i) or "").strip()
        if v.lower() in MOYENS_IGNORES:
            continue
        v = MOYENS.get(v.lower(), v)
        if v not in out:
            out.append(v)
    return out


def _duree_txt(mins):
    if mins is None:
        return None
    if mins < 60:
        return "%d min" % mins
    h, m = divmod(mins, 60)
    return "%d h %02d" % (h, m) if h < 48 else "%d j" % (h // 24)


# Mots de la QUESTION, pas de la situation : la VM passe la phrase entiere
# (live 09/10 : << Comment on avait gere les bagarres au camping ? >> ne
# trouvait rien, << bagarre au camping >> 15 cas).
MOTS_QUESTION = set("""est ce qu que quoi on nous vous ils a avait avaient avons ete etait etaient deja eu
eus fait faits faire fallu comment combien quand pourquoi gere geree geres gerees gerer regle reglee
regles reglees regler resolu resolus traite traites traitee traiter passe passes passait arrive
arrivee arrives arrivees arriver arrivait cas similaire similaires semblable semblables precedent
precedents habitude habituellement dhabitude d generalement souvent fois autre autres an annee dernier
derniere dernieres derniers edition editions avant sur les des la le du de au aux un une ca cela
s se etre y en il elle t on avez c l j n m fiche fiches nombre total intervenu intervenus intervenue
intervenues intervention interventions engage engages engagee engagees""".split())


def nettoyer(texte, evenement="", filtres=()):
    """La situation sans les mots de la question, ni l'evenement cite, ni les
    mots deja passes en filtre (annee, categorie, lieu, moyen) : << cas CMS >>
    avec moyen=CMS ne lance pas de recherche texte sur << CMS >>."""
    import pcorg_assist as PA
    ev = set(PA.fold(" ".join([evenement] + [str(f or "") for f in filtres])).split())
    mots = [w for w in re.findall(r"[\wÀ-ÿ'-]+", texte)
            if PA.fold(w).replace("'", " ").split()
            and not all(x in MOTS_QUESTION or x in ev for x in PA.fold(w).replace("'", " ").split())]
    return " ".join(mots).strip()


# Indices d'etat qui ne nomment pas l'incident : << il bouge plus >> ramenait
# des portails qui << bougent avec le vent >>
INDICES = {"bouge", "bougent", "bouger", "plus", "encore", "toujours", "rien", "vraiment", "beaucoup",
           "derriere", "devant", "dessous", "dessus", "face", "proche", "proximite"}
INDICES_FICHES = {"odeur", "odeurs", "probleme", "problemes", "souci", "soucis", "poubelle", "poubelles",
                  "portail", "portails", "portillon", "portillons"}


def coeur(texte, synonymes=False):
    """Les mots de l'INCIDENT, sans lieux, numeros ni mots d'indice : << un
    spectateur fait un malaise en tribune 13 >> cherchait aussi << tribune 13 >>
    et ramenait un vol en tribune 13. Vide : le texte entier."""
    import alfred_reference as R
    import pcorg_assist as PA
    # Les LIEUX seulement : les mots d'indice des fiches reflexes (odeur,
    # poubelle...) decrivent ici l'incident (<< odeur de gaz >> sans << odeur >>
    # tombait sous le seuil)
    lieux = R.LIEUX - INDICES_FICHES
    garde = [w for w in texte.split()
             if not any(t.isdigit() or t in lieux or t in R.VIDES or t in INDICES
                        for t in PA.fold(w).split() or [""])]
    if not synonymes:
        return " ".join(garde) or texte
    # Second essai seulement (moins de 3 cas) : synonymes de terrain des fiches
    # reflexes. << ca bouchonne >> ne trouvait rien (les fiches disent
    # << congestion >>) ; en premier essai, << chien perdu >> ramenait des
    # enfants perdus par << perdu >> -> << enfant perdu recherche >>.
    plies = set(PA.fold(" ".join(garde)).split())
    ajouts = []
    for decl, ajout in R.SYNONYMES:
        if plies & set(decl.split()):
            ajouts += [w for w in ajout.split() if w not in plies and w not in ajouts]
    return " ".join(garde + ajouts) or texte


def _requete(db, texte, ctx, evenement):
    q = {"category": (ctx or {}).get("cat_query") or {"$regex": "^PC[OS]\\."},
         "status_code": STATUT_CLOS}
    ev, yr = (ctx or {}).get("event"), (ctx or {}).get("year")
    if ev and yr:
        try:
            q["$nor"] = [{"event": str(ev), "year": int(yr)}]   # l'edition en cours = la main courante
        except (TypeError, ValueError):
            pass
    if evenement:
        q["event"] = {"$regex": re.escape(evenement[:30]), "$options": "i"}
    return q


# ---------------------------------------------------------------------------
# Filtres en mots d'operateur
# ---------------------------------------------------------------------------

_NOMBRES = {"deux": 2, "trois": 3, "quatre": 4, "cinq": 5}


def annees_demandees(raw, now=None):
    """Annees (entiers croissants) ; None si rien n'est dit ; [] si un mot est
    donne sans annee comprise. << l'an dernier >> = annee civile precedente."""
    import alfred_main_courante as AM
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        raw = str(raw)
    if isinstance(raw, (list, tuple)):
        raw = " ".join(str(x) for x in raw)
    n = AM._norm(raw)
    if not n:
        return None
    cur = (now or datetime.now(TZ_PARIS)).year
    ans = set()
    for a, b in re.findall(r"\b(20\d\d)\s*(?:a|au|jusqu a|-)\s*(20\d\d)\b", n):
        a, b = sorted((int(a), int(b)))
        ans.update(range(a, min(b, a + 20) + 1))
    ans.update(int(x) for x in re.findall(r"\b20\d\d\b", n))
    if re.search(r"\bavant derni", n):
        ans.add(cur - 2)
    elif re.search(r"\b(an|annee) (dernier|derniere|passe|passee)\b|\b(dernier|derniere) (an|annee)\b", n):
        ans.add(cur - 1)
    m = re.search(r"\bil y a (\d+|deux|trois|quatre|cinq) ans?\b", n)
    if m:
        ans.add(cur - int(_NOMBRES.get(m.group(1), m.group(1))))
    if re.search(r"\b(cette annee|annee en cours|cette saison)\b", n):
        ans.add(cur)
    m = re.search(r"\b(\d+|deux|trois|quatre|cinq) (dernieres annees|derniers ans)\b", n)
    if m:
        k = int(_NOMBRES.get(m.group(1), m.group(1)))
        ans.update(range(cur - max(1, min(k, 10)) + 1, cur + 1))
    return sorted(a for a in ans if 2000 <= a <= cur)


_ARTICLES = {"a", "au", "aux", "la", "le", "les", "l", "en", "sur", "du", "de", "des", "d", "vers", "pres",
             "cote", "dans", "devant", "derriere", "niveau", "secteur"}
_ACCENTS = {"a": "[aàâä]", "e": "[eéèêë]", "i": "[iîï]", "o": "[oôö]", "u": "[uùûü]", "c": "[cç]"}
_SYN_LIEU = {"porte": ("porte", "entree"), "entree": ("entree", "porte")}


def lieu_demande(raw):
    """{libelle, digests: [clauses pcorg_digests], area: regex area.desc} ou None.
    << tribune 13 >> : aussi la tribune numerotee de la couche << tribunes >>
    (geo.name << 13 >> ou << T13 >>, lieu_norm alors << 13 >>)."""
    import alfred_main_courante as AM
    toks = AM._norm(raw).split()
    while toks and toks[0] in _ARTICLES:
        toks = toks[1:]
    toks = toks[:6]
    if not toks:
        return None
    num = None
    if len(toks) == 1 and re.fullmatch(r"t\d{1,3}", toks[0]):
        num = toks[0][1:]
    elif len(toks) == 2 and toks[0] in ("tribune", "tribunes") and re.fullmatch(r"t?\d{1,3}", toks[1]):
        num = toks[1].lstrip("t")
    if num is not None:
        toks = ["tribune", num]
    alts = [(_SYN_LIEU.get(t) or (t,)) for t in toks]
    if num is not None:
        alts = [("tribunes?",), ("t?" + num,)]
        plie = r"\btribunes?\s+t?%s\b" % num
    else:
        plie = r"\b" + r"\s+".join("(?:%s)" % "|".join(re.escape(x) for x in a) for a in alts) + r"\b"

    def libre(a):
        if a in (("tribunes?",), ("t?" + str(num),)):
            return a[0]
        return "(?:%s)" % "|".join("".join(_ACCENTS.get(ch, re.escape(ch)) for ch in x) for x in a)
    brut = r"(?<![a-z0-9])" + r"[\s\-_/'.]*".join(libre(a) for a in alts) + r"(?![a-z0-9])"
    rx = {"$regex": brut, "$options": "i"}
    clauses = [{"lieu_norm": {"$regex": plie}}, {"lieu": rx}, {"geo.name": rx}, {"zone.name": rx}]
    if num is not None:
        clauses.append({"geo.layer": "tribunes", "geo.name": {"$in": [num, "T" + num]}})
    return {"libelle": " ".join(toks), "digests": clauses, "area": brut}


def moyens_demandes(raw):
    """(entrees de MOYENS_DEMANDES, ou) ; None si rien n'est dit ; ([], False)
    si un mot est donne mais inconnu. Plusieurs moyens : tous requis, sauf
    << ou >> (l'un ou l'autre)."""
    import alfred_main_courante as AM
    if isinstance(raw, (list, tuple)):
        raw = " et ".join(str(x) for x in raw)
    n = AM._norm(raw)
    if not n:
        return None
    out = []
    for e in MOYENS_DEMANDES:
        if e not in out and any(re.search(r"\b%s\b" % re.escape(m), n) for m in e[1]):
            out.append(e)
    # << police >> et << forces de l'ordre >> : le plus large suffit
    if any(e[0] == "Forces de l'ordre" for e in out):
        out = [e for e in out if e[0] not in ("Police", "Gendarmerie")]
    return out, bool(re.search(r"\bou\b", n))


def _ids_digests(db, clauses, annees, evenement):
    q = {"$or": clauses}
    if annees:
        q["year"] = {"$in": annees}
    if evenement:
        q["event"] = {"$regex": re.escape(evenement[:30]), "$options": "i"}
    return [d["_id"] for d in db["pcorg_digests"].find(q, {"_id": 1})]


def _clause_moyen(db, e, annees, evenement):
    lib, _mots, rx_int, rx_dg = e
    ou = []
    if rx_int:
        r = {"$regex": r"^\s*(?:%s)\s*$" % rx_int, "$options": "i"}
        ou += [{"content_category.intervenant%d" % i: r} for i in range(1, 6)]
    if rx_dg:
        r = {"$regex": rx_dg, "$options": "i"}
        ids = _ids_digests(db, [{"moyens_engages": r}, {"services_exterieurs": r}], annees, evenement)
        if ids:
            ou.append({"_id": {"$in": ids}})
    return {"$or": ou} if ou else {"_id": {"$in": []}}


def _centile(vals, frac):
    s = sorted(vals)
    return s[max(0, math.ceil(frac * len(s)) - 1)]


def _median_min(vals):
    return int(round(statistics.median(vals)))


def _delais(db, ids):
    """Medianes (min) des delais signalement -> engagement / sur place / fin
    des fiches structurees (pcorg_enrich.delays) ; 3 valeurs au moins."""
    vals = {"engagement": [], "sur_place": [], "fin": []}
    if not ids:
        return {k: None for k in vals}, {k: 0 for k in vals}
    for d in db["pcorg_digests"].find({"_id": {"$in": ids}}, {"delais": 1}):
        for k in vals:
            v = (d.get("delais") or {}).get(k)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 720:
                vals[k].append(v)
    return ({k: (_median_min(v) if len(v) >= 3 else None) for k, v in vals.items()},
            {k: len(v) for k, v in vals.items()})


def _liste(vals):
    vals = [str(v) for v in vals]
    return vals[0] if len(vals) == 1 else ", ".join(vals[:-1]) + " et " + vals[-1]


def _par_edition(editions):
    """Toutes les editions, la plus fournie d'abord (puis la plus recente)."""
    return sorted(editions.items(), key=lambda e: (-e[1], -int((re.findall(r"\d{4}$", e[0]) or ["0"])[0]), e[0]))


def _donnees(n, editions, moyens, durees, delais, filtres, mode):
    return {"trouves": n, "mode": mode,
            "par_edition": dict(_par_edition(editions)),
            "moyens": dict(moyens.most_common(8)),
            "duree_mediane_min": _median_min(durees) if len(durees) >= 3 else None,
            "duree_p90_min": _centile(durees, 0.9) if len(durees) >= 10 else None,
            "duree_max_min": max(durees) if len(durees) >= 3 else None,
            "delais_medians_min": {k: (delais or {}).get(k) for k in ("engagement", "sur_place", "fin")},
            "filtres": filtres}


def t_precedents(db, args, ctx=None):
    import pcorg_assist as PA
    args, ctx = args or {}, ctx or {}
    if ctx.get("sans_main_courante"):
        return {"disponible": True, "vue": "refus",
                "resume": "Les cas passés de la main courante ne sont pas consultables sur ce canal."}
    evenement = str(args.get("evenement") or "").strip()

    # --- Filtres (mots de l'operateur) ---
    filtres, conds, portee_f = {}, [], []
    a_raw, c_raw, l_raw, m_raw = (args.get(k) for k in ("annee", "categorie", "lieu", "moyen"))
    annees = annees_demandees(a_raw)
    if annees == []:
        return {"disponible": True, "vue": "inconnu", "trouves": 0,
                "resume": "Année « %s » non comprise : préciser l'année (ex. 2025, 2023 et 2024, "
                          "l'an dernier)." % _court(str(a_raw), 40)}
    if annees:
        filtres["annee"] = annees
        portee_f.append(("année %s" if len(annees) == 1 else "années %s") % _liste(annees))
    import alfred_main_courante as AM
    cat = AM.categorie_demandee(c_raw)
    if cat == "":
        return {"disponible": True, "vue": "inconnu", "trouves": 0,
                "resume": "Catégorie « %s » inconnue. Catégories : secours, sécurité, sûreté, technique, "
                          "flux, information, fourrière." % _court(str(c_raw), 40)}
    if cat:
        filtres["categorie"] = AM.LIBELLES_CAT.get(cat, cat)
        conds.append({"category": {"$regex": "^PC[OS]\\.%s$" % cat}})
        portee_f.append("catégorie %s" % filtres["categorie"])
    lieu = lieu_demande(l_raw) if l_raw else None
    if lieu:
        filtres["lieu"] = lieu["libelle"]
        ids = _ids_digests(db, lieu["digests"], annees, evenement)
        conds.append({"$or": ([{"_id": {"$in": ids}}] if ids else [])
                      + [{"area.desc": {"$regex": lieu["area"], "$options": "i"}}]})
        portee_f.append("lieu « %s »" % lieu["libelle"])
    mo = moyens_demandes(m_raw)
    if mo is not None:
        entrees, ou = mo
        if not entrees:
            return {"disponible": True, "vue": "inconnu", "trouves": 0,
                    "resume": "Moyen « %s » non reconnu. Moyens : CMS, CMP, pompiers, SAMU, ambulance, "
                              "secouristes, police, gendarmerie, forces de l'ordre, cynophile, patrouille, "
                              "fourrière, Tango, service technique, service électrique, SERI, logistique, "
                              "appui flux, PCA, PC Préfecture." % _court(str(m_raw), 40)}
        clauses = [_clause_moyen(db, e, annees, evenement) for e in entrees]
        if ou and len(clauses) > 1:
            conds.append({"$or": [o for c in clauses for o in c["$or"]]})
        else:
            conds += clauses
        filtres["moyen"] = [e[0] for e in entrees]
        portee_f.append("moyen%s %s" % ("s" if len(entrees) > 1 else "",
                                         (" ou " if ou else " et ").join(e[0] for e in entrees)))
    if evenement:
        filtres["evenement"] = evenement
    a_filtre = bool(annees or cat or lieu or mo)

    situation = str(args.get("situation") or "").strip()[:300]
    texte = nettoyer(situation, evenement,
                     [a_raw if annees else "", c_raw if cat else "", l_raw if lieu else "", m_raw if mo else ""])
    comptage = not PA.tokenize(texte)
    if comptage and not a_filtre:
        return {"disponible": True, "vue": "vide",
                "resume": "Préciser la situation à rapprocher des cas passés (ce qui se passe, où), ou un "
                          "filtre : année, catégorie, lieu, moyen engagé."}
    col = db["pcorg"]
    if not comptage and not PA.ensure_text_index(col):
        return {"disponible": False, "source": "precedents",
                "resume": "Recherche des cas passés indisponible (index texte absent). Ne pas l'estimer."}
    q = _requete(db, texte, ctx, evenement)
    if annees:
        q["year"] = {"$in": annees}
    if conds:
        q["$and"] = conds
    portee = ", ".join(["autres éditions" + (" de « %s »" % evenement if evenement else "")]
                       + portee_f + ["fiches closes"])

    if comptage:
        docs = list(col.find(q, PROJECTION).sort([("ts", -1)]).limit(COMPTAGE_MAX))
        if not docs:
            return {"disponible": True, "vue": "aucun", "trouves": 0,
                    "donnees": _donnees(0, Counter(), Counter(), [], {}, filtres, "comptage"),
                    "resume": "Aucune fiche de la main courante (%s). Ne pas en inventer." % portee}
    else:
        proj = dict(PROJECTION)
        proj["score"] = {"$meta": "textScore"}

        def chercher(incident):
            qq = dict(q)
            qq["$text"] = {"$search": " ".join(PA.search_terms(incident))}
            cands = list(col.find(qq, proj).sort([("score", {"$meta": "textScore"})]).limit(CANDIDATS_MAX))
            return PA.rank_precedents({"text": incident}, cands, top=RETENUS, min_text=TEXTE_MIN)

        incident = coeur(texte)
        ranked = chercher(incident)
        if len(ranked) < 3:
            large = coeur(texte, synonymes=True)
            if large != incident:
                autre = chercher(large)
                if len(autre) > len(ranked):
                    ranked = autre
        if not ranked:
            return {"disponible": True, "vue": "aucun", "trouves": 0,
                    "donnees": _donnees(0, Counter(), Counter(), [], {}, filtres, "recherche"),
                    "resume": "Aucun cas passé proche de « %s » (%s). Ne pas en inventer." % (texte, portee)}
        docs = [c for s, c, r in ranked]

    moyens, editions, natures, durees = Counter(), Counter(), Counter(), []
    for d in docs:
        moyens.update(_moyens(d))
        editions[_edition(d)] += 1
        n = ((d.get("content_category") or {}).get("sous_classification") or "").strip()
        if n:
            natures[n] += 1
        m = PA._duration_min(d)
        if m is not None and m <= DUREE_MAX_MIN:
            durees.append(m)
    delais, delais_n = _delais(db, [d["_id"] for d in docs])

    # Les cas cites : leur cloture et leurs dernieres actions (comptage : les
    # plus recents, la requete est triee par date decroissante)
    cites = docs[:CITES]
    complets = {d["_id"]: d for d in col.find({"_id": {"$in": [c["_id"] for c in cites]}},
                                               {"comment_history": 1, "comment": 1, "status_code": 1,
                                                "close_ts": 1, "ts": 1})}
    cas = []
    for d in cites:
        full = dict(d)
        full.update(complets.get(d["_id"], {}))
        info = PA.closing_info(full)
        fin = info.get("closing_comment") or ""
        if not fin:
            utiles = [e.get("text") or "" for e in info.get("last_entries") or []
                      if (e.get("text") or "").strip() and not _RX_TRACE.search(e.get("text") or "")]
            fin = utiles[-1] if utiles else ""
        cas.append({
            "edition": _edition(d), "date": _date(d.get("ts")),
            "nature": ((d.get("content_category") or {}).get("sous_classification") or "").strip() or None,
            "zone": re.sub(r"_MC PC[OS]/?", "", str((d.get("area") or {}).get("desc") or "")).strip("/ ") or None,
            "texte": _court(d.get("text") or d.get("text_full"), 160),
            "moyens": _moyens(d),
            "issue": _court(fin, 220) or None,
            "duree": _duree_txt(PA._duration_min(full)),
        })

    n = len(docs)
    s = "s" if n > 1 else ""
    if comptage:
        l = ["Fiches de la main courante (%s) : %s%d trouvée%s." % (
            portee, "au moins " if n >= COMPTAGE_MAX else "", n, s)]
    else:
        l = ["Cas passés proches de « %s » (%s) : %d retrouvé%s." % (texte, portee, n, s)]
    l.append("Par édition : %s." % ", ".join("%s (%d)" % e for e in _par_edition(editions)))
    if moyens:
        l.append("Moyens engagés sur %s : %s." % ("ces %d cas" % n if n > 1 else "ce cas", ", ".join(
            "%s %d" % m for m in moyens.most_common(6))))
    else:
        l.append("Moyens engagés : non renseignés sur ces fiches.")
    if "moyen" in filtres:
        l.append("Moyen retenu s'il figure dans les intervenants de la fiche ou dans son déroulé.")
    if len(durees) >= 3:
        bits = ["médiane %s" % _duree_txt(_median_min(durees))]
        if len(durees) >= 10:
            bits.append("9 sur 10 en %s ou moins" % _duree_txt(_centile(durees, 0.9)))
        bits.append("la plus longue %s" % _duree_txt(max(durees)))
        l.append("Durée jusqu'à la clôture (%d fiches) : %s." % (len(durees), ", ".join(bits)))
    noms = (("engagement", "engagement"), ("sur_place", "arrivée sur place"), ("fin", "fin"))
    dl = ["%s %s (%d fiches)" % (lib, _duree_txt(delais[k]), delais_n[k]) for k, lib in noms
          if delais[k] is not None]
    if dl:
        l.append("Délais médians depuis le signalement : %s." % ", ".join(dl))
    l.append(("Les %d plus récentes :" if comptage else "Les %d plus proches :") % len(cas))
    for i, c in enumerate(cas, 1):
        bits = [c["edition"], c["date"]] + [x for x in (c["nature"], c["zone"]) if x]
        ligne = "%d. %s : « %s »" % (i, ", ".join(bits), c["texte"])
        if c["moyens"]:
            ligne += " ; moyens : %s" % ", ".join(c["moyens"])
        if c["issue"]:
            ligne += " ; issue : « %s »" % c["issue"]
        if c["duree"]:
            ligne += " (%s)" % c["duree"]
        l.append(ligne)
    if n < 3:
        l.append("Peu de cas comparables : ne pas en tirer de tendance.")
    l.append("Un cas passé n'est pas une consigne : la fiche réflexe du wiki et le PCA priment.")
    return {"disponible": True, "vue": "comptage" if comptage else "cas", "trouves": n,
            "moyens": dict(moyens.most_common(8)), "editions": dict(_par_edition(editions)),
            "natures": dict(natures.most_common(4)), "cas": cas,
            "donnees": _donnees(n, editions, moyens, durees, delais, filtres,
                                "comptage" if comptage else "recherche"),
            "consigne": ("Recopier resume tel quel. N'en tirer aucune consigne et ne rien ajouter : "
                         "la conduite a tenir vient de cockpit_reference."),
            "resume": "\n".join(l)}
