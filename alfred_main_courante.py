"""Outil Alfred `cockpit_main_courante` : la main courante PC Organisation en
un seul outil (remplace cockpit_main_courante_fiches / _fiche / _compteurs).

Un petit modele local choisit mal entre trois outils voisins et enchaine mal
compteurs puis liste puis detail. Un seul outil, des parametres en langage
d'operateur traduits ICI, et un `resume` pret a recopier :

- sans parametre : POINT DE SITUATION. Fiches en cours (les plus urgentes,
  puis la derniere activite), compteurs du jour et de la derniere heure ;
- `fiche` : detail d'une fiche et sa chronologie ;
- `periode` (cette nuit, depuis 2 h, hier...) : ce qui a ete ouvert dans la
  periode, closes comprises ;
- `categorie`, `urgence`, `texte`, `statut` : filtres ;
- `lieu` : lieu REEL (pcorg_digests : position nommee, lieu cite, secteur), a
  defaut la zone de saisie (area.desc, souvent approximative) ;
- `moyen` : moyens engages (intervenants Prysm + services exterieurs / moyens
  engages du digest), ramenes a des libelles communs (MOYENS_CANON) ;
- `regrouper_par` (categorie, lieu, secteur, heure, urgence, moyen) : repartition
  CALCULEE ici ; `tri`, `limite` ;
- `comparer_avec` (hier, edition precedente alignee sur le jour de course) :
  les deux comptes, l'ecart et le pourcentage sont calcules ici.
Le modele ne calcule rien : `resume` et `donnees` portent tous les chiffres.

Perimetre et droits : ceux du jeton de portee (ctx), appliques par
alfred_tools._pcorg_filter, exactement comme les anciens outils. Lecture seule.

Donnees personnelles : telephones, e-mails et immatriculations sont masques
dans tout texte rendu (le chat ne sert pas de reperoire, et les plaques
relevent de la LAPI, exclue du chat).
"""

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ_PARIS = ZoneInfo("Europe/Paris")
STATUT_CLOS = 10
LISTE_MAX = 12
LISTE_DATA_MAX = 25
ANCIENNE_JOURS = 30
RESUME_MAX = 3800
LECTURE_MAX = 20000      # fiches lues pour compter (SAISON N + N-1 : ~9 000)
REPARTITION_MAX = 15     # postes de repartition ecrits dans resume

# Mot de l'operateur -> libelle de categorie (PCO.<x> et PCS.<x>)
CATEGORIES = [
    (("secours", "medical", "medicale", "blesse", "malaise", "sap"), "Secours"),
    (("securite", "secu", "incendie"), "Securite"),
    (("surete", "vigile", "vigiles", "filtrage"), "Surete"),
    (("technique", "tech", "electricite", "electrique", "panne"), "Technique"),
    (("flux", "circulation", "trafic", "parking", "parkings", "stationnement"), "Flux"),
    (("information", "info", "infos", "renseignement"), "Information"),
    (("fourriere", "enlevement", "enlevements"), "Fourriere"),
    (("maincourante", "main courante"), "MainCourante"),
]
LIBELLES_CAT = {"Securite": "Sécurité", "Surete": "Sûreté", "Fourriere": "Fourrière",
                "MainCourante": "Main courante"}
URGENCES = {"EU": "détresse vitale", "UA": "urgence absolue",
            "UR": "urgence relative", "IMP": "impliqué"}
RANG_URGENCE = {"EU": 0, "UA": 1, "UR": 2, "IMP": 3}


def _norm(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", s.lower())).strip()


def _utc(dt):
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _naif(dt):
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _hm(dt, now):
    u = _utc(dt)
    if u is None:
        return None
    p, n = u.astimezone(TZ_PARIS), now.astimezone(TZ_PARIS)
    return p.strftime("%H:%M") if p.date() == n.date() else p.strftime("%d/%m %H:%M")


# ---------------------------------------------------------------------------
# Masquage
# ---------------------------------------------------------------------------

_RX_TEL = re.compile(r"(?<!\d)(?:\+33\s?|0033\s?|0)[1-9](?:[\s.\-]?\d{2}){4}(?!\d)")
_RX_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_RX_PLAQUE = re.compile(r"\b[A-HJ-NP-TV-Z]{2}[\s-]?\d{3}[\s-]?[A-HJ-NP-TV-Z]{2}\b")


def masquer(texte):
    t = _RX_MAIL.sub("[e-mail]", str(texte or ""))
    t = _RX_TEL.sub("[tél.]", t)
    return _RX_PLAQUE.sub("[immat.]", t)


def _court(texte, n):
    t = re.sub(r"\s+", " ", masquer(texte)).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# Parametres en langage operateur
# ---------------------------------------------------------------------------

def categorie_demandee(raw):
    """Libelle (Secours, Surete...) ou None ; '' si un mot est donne mais inconnu."""
    if not raw:
        return None
    n = _norm(raw)
    for mots, lib in CATEGORIES:
        if any(re.search(r"\b%s\b" % re.escape(m), n) for m in mots):
            return lib
    return ""


def urgences_demandees(raw):
    if not raw:
        return None
    n = _norm(raw)
    codes = [c for c in ("EU", "UA", "UR", "IMP") if re.search(r"\b%s\b" % c.lower(), n)]
    if "vital" in n:
        codes.append("EU")
    if "absolu" in n:
        codes.append("UA")
    if "relativ" in n:
        codes.append("UR")
    if "implique" in n:
        codes.append("IMP")
    if not codes and re.search(r"\burgen", n):
        codes = ["EU", "UA"]
    return sorted(set(codes), key=lambda c: RANG_URGENCE[c]) or None


def periode_demandee(raw, now):
    """(debut, fin, libelle) en UTC conscient, ou None."""
    if not raw:
        return None
    n = _norm(raw)
    p = now.astimezone(TZ_PARIS)
    minuit = p.replace(hour=0, minute=0, second=0, microsecond=0)
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:dernieres?\s*)?(h|heure|heures|min|minute|minutes)\b", n)
    if m and ("depuis" in n or "dernier" in n or "derniere" in n or n.startswith(m.group(0))):
        v = float(m.group(1).replace(",", "."))
        d = timedelta(minutes=v) if m.group(2).startswith("min") else timedelta(hours=v)
        return now - d, now, "depuis %s" % m.group(0)
    if re.search(r"\b(derniere heure|une heure|1 heure)\b", n):
        return now - timedelta(hours=1), now, "dernière heure"
    if "nuit" in n:
        hier_soir = (minuit - timedelta(days=1)).replace(hour=20)
        fin = minuit.replace(hour=8)
        if p.hour < 8:
            fin = p
        return hier_soir, fin, "cette nuit (20:00-08:00)"
    if "avant hier" in n:
        return minuit - timedelta(days=2), minuit - timedelta(days=1), "avant-hier"
    if "hier" in n:
        return minuit - timedelta(days=1), minuit, "hier"
    if "matin" in n:
        return minuit.replace(hour=6), min(p, minuit.replace(hour=12)), "ce matin"
    if "apres midi" in n or "aprem" in n:
        return minuit.replace(hour=12), min(p, minuit.replace(hour=18)), "cet après-midi"
    if "soir" in n:
        return minuit.replace(hour=18), p, "ce soir"
    if "aujourd" in n or "journee" in n or "jour" == n:
        return minuit, p, "aujourd'hui"
    if "semaine" in n:
        return now - timedelta(days=7), now, "7 derniers jours"
    return None


def statut_demande(raw):
    n = _norm(raw)
    if not n:
        return None
    if re.search(r"\b(clos|close|closes|fermee|fermees|terminee|terminees|cloturee|cloturees)\b", n):
        return "closes"
    if re.search(r"\b(toute|toutes|tous)\b", n):
        return "toutes"
    return "en_cours"


def numero_fiche(raw):
    s = str(raw or "").strip()
    m = re.search(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b|\b[0-9a-fA-F]{24}\b", s)
    if m:
        return m.group(0)
    m = re.search(r"\d+", s)
    return m.group(0) if m and len(s) < 40 else None


_NOMBRES = {"un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7,
            "huit": 8, "neuf": 9, "dix": 10, "quinze": 15, "vingt": 20}


def limite_demandee(raw):
    """1 a LISTE_DATA_MAX, ou None (defaut)."""
    if raw is None or raw == "":
        return None
    m = re.search(r"\d+", str(raw))
    if m:
        v = int(m.group(0))
    else:
        mots = [_NOMBRES[w] for w in _norm(raw).split() if w in _NOMBRES]
        if not mots:
            return None
        v = mots[0]
    return max(1, min(LISTE_DATA_MAX, v))


def tri_demande(raw):
    """recentes | anciennes | urgence ; None si absent, '' si incompris."""
    n = _norm(raw)
    if not n:
        return None
    if re.search(r"urgen|grav|priorit", n):
        return "urgence"
    if re.search(r"ancien|premier|chrono|vieux|debut", n):
        return "anciennes"
    if re.search(r"recent|dernier|nouvel|plus tard", n):
        return "recentes"
    return ""


# Mots de lieu donnes comme regroupement (<< par tribune >>) : regrouper par
# lieu ET ne garder que ce type de lieu
_MOTS_LIEU = ("tribune", "porte", "parking", "camping", "passerelle", "village", "paddock", "giratoire",
              "virage", "sanitaire", "wc", "parc", "aire", "hospitalite", "boutique")


def regroupement_demande(raw):
    """(cle, mot de lieu a filtrer) ; cle None si absent, '' si incompris."""
    n = _norm(raw)
    if not n:
        return None, None
    if re.search(r"\b(categories?|cat|types?|natures?)\b", n):
        return "categorie", None
    if re.search(r"\b(heures?|horaires?|tranches?|h)\b", n):
        return "heure", None
    if re.search(r"\b(urgences?|gravites?|niveaux?)\b", n):
        return "urgence", None
    if re.search(r"\b(moyens?|services?|intervenants?|equipes?|engages?)\b", n):
        return "moyen", None
    if re.search(r"\b(secteurs?|zones?)\b", n):
        return "secteur", None
    if re.search(r"\b(lieux?|endroits?|emplacements?|localisations?|sites?)\b", n):
        return "lieu", None
    for m in _MOTS_LIEU:
        if re.search(r"\b%ss?\b" % m, n):
            return "lieu", m
    return "", None


def comparaison_demandee(raw):
    """'hier' | 'edition' ; None si absent, '' si incompris."""
    n = _norm(raw)
    if not n:
        return None
    if "semaine" in n or "mois" in n:
        return ""
    if re.search(r"\bhier\b|\bveille\b", n):
        return "hier"
    if re.search(r"\b(editions?|annees?|an|ans|n ?1)\b|precedent|dernier|derniere|passee?", n):
        return "edition"
    return ""


# ---------------------------------------------------------------------------
# Moyens engages
# ---------------------------------------------------------------------------

# Libelle commun <- expression sur le texte normalise (intervenants Prysm,
# services exterieurs et moyens engages du digest, mot de l'operateur).
# Une valeur du digest qui ne correspond a rien est ignoree : le champ
# moyens_engages du modele contient aussi des noms de personnes et des lieux.
MOYENS_CANON = [
    ("CMS", r"\bcms\b|centre medical|medecin|infirmi"),
    ("CMP", r"\bcmp\b"),
    ("Poste de secours", r"\bps\b|postes? de secours|secouriste|\bdps\b|croix blanche|croix rouge|"
                         r"protection civile"),
    ("Pompiers", r"pompier|\bsdis\b|sapeur"),
    ("SSI / SSIAP", r"\bssi\b|\bssiap\d*\b|securite incendie"),
    ("SAMU / SMUR", r"\bsamu\b|\bsmur\b|\bhems\b|helico"),
    ("Ambulance", r"ambulanc"),
    ("Police", r"police|policier|\bpn\b|\bpm\b|commissariat"),
    ("Gendarmerie", r"gendarm"),
    ("Cynophile", r"cyno|maitres? chiens?|\bchiens?\b"),
    ("Patrouille sécurité", r"patrouille"),
    ("Fourrière", r"fourriere|depann|enlevement"),
    ("Tango", r"\btangos?\b"),
    ("SERI", r"\bseri[se]?\b|\bs e r i\b"),
    ("S3M", r"\bs3m\b"),
    ("Service électrique", r"\belec\b|electri"),
    ("Service technique", r"technique|\bst\b"),
    ("Service ACO", r"service aco"),
    ("Logistique", r"logistique"),
    ("Appui Flux", r"appui flux"),
    ("PCA", r"\bpca\b"),
    ("PC Préfecture", r"prefecture"),
    ("Direction de course", r"direction de course|dircourse"),
    ("Relation clientèle", r"relation client"),
]
_RX_MOYENS = [(lib, re.compile(rx)) for lib, rx in MOYENS_CANON]
# Mots qui designent plusieurs moyens
GROUPES_MOYENS = [(re.compile(r"forces? de l ordre|\bfdo\b"), ("Police", "Gendarmerie")),
                  (re.compile(r"secours exterieurs?"), ("Pompiers", "SAMU / SMUR", "Ambulance"))]


def _moyens_de(valeur):
    n = _norm(valeur)
    return {lib for lib, rx in _RX_MOYENS if rx.search(n)} if n else set()


def moyens_demandes(raw):
    """Libelles communs demandes ; None si absent, '' si inconnu."""
    n = _norm(raw)
    if not n:
        return None
    out = set()
    for rx, libs in GROUPES_MOYENS:
        if rx.search(n):
            out |= set(libs)
    out |= _moyens_de(n)
    return sorted(out) or ""


def moyens_fiche(doc, dig):
    """Libelles communs des moyens d'une fiche (intervenants Prysm + digest)."""
    try:
        import alfred_precedents as AP
        alias, ignores = AP.MOYENS, AP.MOYENS_IGNORES
    except Exception:
        alias, ignores = {}, {"", "autres", "aucun"}
    out = set()
    cc = doc.get("content_category") or {}
    for i in range(1, 6):
        v = str(cc.get("intervenant%d" % i) or "").strip()
        if v.lower() in ignores:
            continue
        # Liste fermee de Prysm : un libelle sans equivalent est garde tel quel
        out |= _moyens_de(v) or {alias.get(v.lower(), v)}
    for k in ("services_exterieurs", "moyens_engages"):
        vals = (dig or {}).get(k) or []
        for v in ([vals] if isinstance(vals, str) else vals):
            out |= _moyens_de(v)
    return out


# ---------------------------------------------------------------------------
# Lieu reel (pcorg_digests), a defaut zone de saisie
# ---------------------------------------------------------------------------

_VIDES_LIEU = {"la", "le", "les", "de", "du", "des", "d", "l", "a", "au", "aux", "en", "sur", "vers",
               "cote", "pres", "dans", "par", "pour", "chaque"}


def _mots_lieu(s):
    n = re.sub(r"\bt ?(\d+)\b", r"tribune \1", _norm(s))      # T13 = tribune 13
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in n.split() if w not in _VIDES_LIEU]


def _area_courte(doc):
    a = doc.get("area")
    a = str((a.get("desc") if isinstance(a, dict) else a) or "").strip()
    if not a or a in ("_MC PCS", "_MC PCO"):           # zones generiques
        return None
    return re.sub(r"^\d+\s*-\s*", "", a.split("/")[-1]).strip() or None


def lieu_fiche(doc, dig):
    """(libelle, textes cherchables, par_zone_de_saisie).

    Lieu reel du digest : position nommee (geo.name, sauf numero seul), lieu
    cite, secteur (zone.name). Sans aucun : zone de SAISIE (area.desc), que
    l'operateur choisit a la saisie et qui n'est pas le lieu (pcorg_digest)."""
    dig = dig or {}
    geo = str((dig.get("geo") or {}).get("name") or "").strip()
    lieu = str(dig.get("lieu") or "").strip()
    if _norm(lieu) in ("", "non precise", "non precisee"):
        lieu = ""
    zone = str((dig.get("zone") or {}).get("name") or "").strip()
    if _norm(zone) in ("secteur", "zone", "secteurs"):
        zone = ""
    textes = [t for t in (geo, lieu, zone) if t]
    if textes:
        lib = (geo if geo and not geo.isdigit() else "") or lieu or zone or geo
        return lib, textes, False
    a = _area_courte(doc)
    return a, [a] if a else [], True


def secteur_fiche(doc, dig):
    z = str(((dig or {}).get("zone") or {}).get("name") or "").strip()
    if z and _norm(z) not in ("secteur", "zone", "secteurs"):
        return z, False
    return _area_courte(doc), True


def lieu_correspond(mots_q, textes):
    for t in textes:
        mots = _mots_lieu(t)
        if all(any(m == q or (not q.isdigit() and m.startswith(q)) for m in mots) for q in mots_q):
            return True
    return False


PROJ_DIGEST = {"geo.name": 1, "lieu": 1, "zone.name": 1, "moyens_engages": 1, "services_exterieurs": 1}


def _digests(db, ids):
    out = {}
    ids = list(ids)
    for i in range(0, len(ids), 1000):
        for d in db["pcorg_digests"].find({"_id": {"$in": ids[i:i + 1000]}}, PROJ_DIGEST):
            out[str(d.get("_id"))] = d
    return out


# ---------------------------------------------------------------------------
# Perimetre
# ---------------------------------------------------------------------------

def perimetre(db, args, ctx, now):
    """(paires, resolu, candidats). Evenement cite > selection operateur >
    evenements actifs (comme les anciens outils)."""
    import alfred_tools as AT
    cite = str(args.get("evenement") or "").strip()
    if not cite:
        if (ctx or {}).get("mc_tout"):
            # Admin (jeton signe) : tout le PC, epreuves actives + SAISON
            import event_courant
            return event_courant.active_pairs(db, include_previous_saison=True), {"vue_admin": True}, []
        return AT._event_pairs(db, ctx), {}, []
    import alfred_evenements
    nom, cands = alfred_evenements.resoudre_nom(db, cite)
    if not nom:
        return None, {"evenement_cite": cite}, cands
    annees = sorted({int(p["year"]) for p in db["parametrages"].find({"event": nom}, {"year": 1})
                     if str(p.get("year") or "").isdigit()})
    m = re.search(r"\b(20\d\d)\b", str(args.get("annee") or "") + " " + cite)
    if m:
        yr = int(m.group(1))
    else:
        passees = [y for y in annees if y <= now.year]
        yr = (passees or annees or [now.year])[-1]
    paires = [(nom, yr)]
    if _norm(nom) == "saison":
        paires.append((nom, yr - 1))
    resolu = {"evenement": nom, "annee": yr}
    # Edition terminee (<< les urgences pendant les 24h camions >>) : ses fiches
    # sont closes, chercher seulement les en cours rendrait toujours 0.
    try:
        import event_courant
        actives = {(e, int(y)) for e, y in event_courant.active_pairs(db, include_previous_saison=True)}
        if (nom, yr) not in actives:
            resolu["edition_terminee"] = True
    except Exception:
        pass
    return paires, resolu, []


def _synthese(docs, now):
    """Trois lignes pretes a recopier pour << resume >> : le modele resumait
    mal une longue liste (heures melangees entre fiches, clotures inventees)."""
    if not docs:
        return "Aucune fiche."
    closes = sum(1 for d in docs if d.get("status_code") == STATUT_CLOS)
    l1 = "%d fiche(s) : %s ; %d close(s), %d en cours." % (
        len(docs), _txt_rep(_repartition(docs, _cat)), closes, len(docs) - closes)
    urg = sorted((d for d in docs if d.get("niveau_urgence") in ("EU", "UA", "UR")), key=_tri_urgence)
    if urg:
        l2 = "Urgences : " + " ; ".join(
            "%s %s %s (%s)" % ("n°%s" % d["sql_id"] if d.get("sql_id") else "fiche sans n°", _hm(d.get("ts"), now) or "",
                                  _court(d.get("text_full") or d.get("text"), 70),
                                  URGENCES[d["niveau_urgence"]]) for d in urg[:3])
        if len(urg) > 3:
            l2 += " ; et %d autre(s)" % (len(urg) - 3)
        l2 += "."
    else:
        l2 = "Aucune détresse vitale ni urgence absolue ou relative."
    groupes = {}
    vides = {"de", "du", "des", "la", "le", "les", "et", "a", "au", "aux", "d", "l", "en", "pour", "sur", "bt"}
    for d in docs:
        mots = [w[:-1] if len(w) > 3 and w.endswith("s") else w
                for w in _norm(d.get("text_full") or d.get("text")).split() if w not in vides]
        cle = " ".join(mots[:2]) or "sans texte"
        g = groupes.setdefault(cle, {"n": 0, "label": " ".join(str(d.get("text") or "").split()[:3])})
        g["n"] += 1
    top = [g for g in sorted(groupes.values(), key=lambda g: -g["n"]) if g["n"] > 1][:4]
    if top:
        l3 = "Principalement : " + ", ".join(
            "%s (%d)" % ((g["label"][:1].upper() + g["label"][1:]) or "Sans texte", g["n"]) for g in top) + "."
    else:
        l3 = "Fiches de natures variées, sans série."
    return "\n".join([l1, l2, l3])


def _filtre(db, ctx, paires):
    import event_courant
    cat_q = (ctx or {}).get("cat_query") or {"$regex": "^PC[OS]\\."}
    return {"$and": [event_courant.pairs_filter(paires), {"category": cat_q}]}


# ---------------------------------------------------------------------------
# Rendu
# ---------------------------------------------------------------------------

def _cat(doc):
    c = str(doc.get("category") or "")
    lib = c.split(".", 1)[1] if "." in c else c
    return LIBELLES_CAT.get(lib, lib)


def _activite(doc):
    ts = [_utc(h.get("ts")) for h in doc.get("comment_history") or [] if isinstance(h, dict)]
    ts = [t for t in ts + [_utc(doc.get("ts"))] if t]
    return max(ts) if ts else None


_RX_STATUT = re.compile(r"^\s*Statut\s*:[^\n]*(?:\n|$)", re.I)


def _texte_action(h):
    """Texte libre d'une action, sans la ligne de statut Prysm."""
    return _RX_STATUT.sub("", str(h.get("text") or "")).strip()


def _derniere_action(doc):
    for h in reversed([h for h in doc.get("comment_history") or [] if isinstance(h, dict)]):
        if _texte_action(h):
            return h
    return None


def fiche_courte(doc, now):
    cc = doc.get("content_category") or {}
    der = _derniere_action(doc)
    nature = cc.get("sous_classification") or cc.get("classification")
    if nature and _norm(nature) in ("intervention " + _norm(_cat(doc)), _norm(_cat(doc))):
        nature = None
    texte = _court(doc.get("text_full") or doc.get("text"), 220)
    out = {
        "id": str(doc.get("_id")),
        "numero": doc.get("sql_id"),
        "ouverte": _hm(doc.get("ts"), now),
        "categorie": _cat(doc),
        "urgence": URGENCES.get(doc.get("niveau_urgence")),
        "nature": nature,
        "zone": (doc.get("area") or {}).get("desc"),
        "statut": "close" if doc.get("status_code") == STATUT_CLOS else "en cours",
        "texte": texte,
        "evenement": "%s %s" % (doc.get("event"), doc.get("year")),
    }
    if doc.get("status_code") == STATUT_CLOS:
        out["close"] = _hm(doc.get("close_ts"), now)
    if der:
        ta = _court(_texte_action(der), 160)
        if _norm(ta)[:40] != _norm(texte)[:40]:
            out["derniere_action"] = {"heure": _hm(der.get("ts"), now), "texte": ta}
    return {k: v for k, v in out.items() if v not in (None, "")}


def fiche_detail(doc, now):
    out = fiche_courte(doc, now)
    out.pop("derniere_action", None)
    out["texte"] = _court(doc.get("text_full") or doc.get("text"), 1500)
    out["ouverte_par"] = re.sub(r"\s*\[[^\]]*\]\s*$", "", str(doc.get("operator") or "")) or None
    hist = [h for h in doc.get("comment_history") or []
            if isinstance(h, dict) and (h.get("text") or "").strip()]
    out["nb_actions"] = len(hist)
    out["chronologie"] = [{"heure": _hm(h.get("ts"), now),
                           "par": re.sub(r"\s*\[[^\]]*\]\s*$", "", str(h.get("operator") or "")) or None,
                           "texte": _court(h.get("text"), 400)} for h in hist[-15:]]
    if len(hist) > 15:
        out["actions_anterieures_non_affichees"] = len(hist) - 15
    return {k: v for k, v in out.items() if v not in (None, "")}


def _ligne(f):
    tete = ["n°%s" % f["numero"] if f.get("numero") else "fiche Cockpit sans n°", f.get("ouverte")]
    if f.get("statut") == "close":
        tete.append("close %s" % f.get("close", ""))
    tete += [f.get("categorie"), f.get("urgence"), f.get("zone")]
    s = "- " + ", ".join(x for x in tete if x) + " : " + (f.get("nature") + ". " if f.get("nature") else "") + f.get("texte", "")
    if f.get("derniere_action"):
        a = f["derniere_action"]
        s += " (dernière action %s : %s)" % (a.get("heure") or "?", a.get("texte"))
    return s


def _tri_urgence(doc):
    act = _activite(doc)
    return (RANG_URGENCE.get(doc.get("niveau_urgence"), 9), -(act.timestamp() if act else 0))


def _repartition(docs, cle):
    out = {}
    for d in docs:
        k = cle(d)
        if k:
            out[k] = out.get(k, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _txt_rep(rep):
    return ", ".join("%s %d" % kv for kv in rep.items())


def _borne(resume):
    return resume if len(resume) <= RESUME_MAX else resume[: RESUME_MAX - 40].rsplit("\n", 1)[0] + "\n[liste coupée]"


# ---------------------------------------------------------------------------
# Repartition et comparaison (calculees ici, jamais par le modele)
# ---------------------------------------------------------------------------

LIBELLES_GROUPE = {"categorie": "catégorie", "lieu": "lieu", "secteur": "secteur", "heure": "tranche horaire",
                   "urgence": "niveau d'urgence", "moyen": "moyen engagé"}


def repartition_par(docs, cle, digs, per=None):
    """{"par", "postes": [(libelle, n)], "sans": n, "zone_saisie": n, "multi": bool}.

    heure : tranches d'une heure de Paris, dans l'ordre chronologique (date
    ajoutee si les fiches couvrent plus de 24 h). Autres : du plus grand au
    plus petit. moyen : une fiche peut compter pour plusieurs moyens."""
    out = {"par": cle, "postes": [], "sans": 0, "zone_saisie": 0, "multi": cle == "moyen"}
    comptes, libelles, ordre = {}, {}, {}

    def ajoute(k, lib, rang=0):
        comptes[k] = comptes.get(k, 0) + 1
        libelles.setdefault(k, lib)
        ordre[k] = min(ordre.get(k, rang), rang)

    ts_all = [_utc(d.get("ts")) for d in docs if _utc(d.get("ts"))]
    avec_date = False
    if cle == "heure" and ts_all:
        etendue = (per[1] - per[0]) if per else (max(ts_all) - min(ts_all))
        avec_date = etendue > timedelta(hours=24)
    for d in docs:
        dig = digs.get(str(d.get("_id")))
        if cle == "categorie":
            k = _cat(d)
            if k:
                ajoute(k, k)
            else:
                out["sans"] += 1
        elif cle == "urgence":
            k = URGENCES.get(d.get("niveau_urgence")) or "sans niveau d'urgence"
            ajoute(k, k)
        elif cle == "heure":
            u = _utc(d.get("ts"))
            if not u:
                out["sans"] += 1
                continue
            p = u.astimezone(TZ_PARIS)
            lib = "%02dh-%02dh" % (p.hour, (p.hour + 1) % 24)
            if avec_date:
                lib = p.strftime("%d/%m ") + lib
            k = p.strftime("%Y%m%d%H") if avec_date else lib
            ajoute(k, lib, u.timestamp())
        elif cle in ("lieu", "secteur"):
            if cle == "lieu":
                lib, _t, saisie = lieu_fiche(d, dig)
            else:
                lib, saisie = secteur_fiche(d, dig)
            if not lib:
                out["sans"] += 1
                continue
            out["zone_saisie"] += 1 if saisie else 0
            lib = masquer(lib)
            ajoute(" ".join(_mots_lieu(lib)) or lib, lib[:1].upper() + lib[1:])
        elif cle == "moyen":
            ms = moyens_fiche(d, dig)
            if not ms:
                out["sans"] += 1
            for m in ms:
                ajoute(m, m)
    if cle == "heure":
        cles = sorted(comptes, key=lambda k: ordre[k])
    else:
        cles = sorted(comptes, key=lambda k: (-comptes[k], libelles[k].lower()))
    out["postes"] = [(libelles[k], comptes[k]) for k in cles]
    return out


def texte_repartition(rep):
    postes = rep["postes"]
    lib = LIBELLES_GROUPE.get(rep["par"], rep["par"])
    if not postes:
        return "Par %s : aucune fiche classable." % lib
    vus = postes[:REPARTITION_MAX]
    s = "Par %s : %s" % (lib, ", ".join("%s %d" % kv for kv in vus))
    if len(postes) > REPARTITION_MAX:
        s += ", et %d autre(s) poste(s) totalisant %d fiche(s)" % (
            len(postes) - REPARTITION_MAX, sum(n for _l, n in postes[REPARTITION_MAX:]))
    s += "."
    if rep["par"] == "heure" and len(postes) > 1:
        top = max(postes, key=lambda kv: kv[1])
        egales = [l for l, n in postes if n == top[1]]
        s += " Tranche la plus chargée : %s (%d fiche(s))%s." % (
            top[0], top[1], ", à égalité avec " + ", ".join(egales[1:]) if len(egales) > 1 else "")
    sans = {"lieu": "sans lieu connu", "secteur": "sans secteur connu", "moyen": "sans moyen renseigné",
            "heure": "sans heure", "categorie": "sans catégorie"}.get(rep["par"])
    if rep["sans"] and sans:
        s += " %d fiche(s) %s." % (rep["sans"], sans)
    if rep["zone_saisie"]:
        s += (" Dont %d fiche(s) située(s) par leur seule zone de saisie (choisie à la saisie, "
              "approximative)." % rep["zone_saisie"])
    if rep["multi"]:
        s += " Une fiche peut compter pour plusieurs moyens."
    return s


def _fenetre_txt(deb, fin):
    a, b = deb.astimezone(TZ_PARIS), fin.astimezone(TZ_PARIS)
    if a.date() == b.date():
        return "le %s de %s à %s" % (a.strftime("%d/%m/%Y"), a.strftime("%H:%M"), b.strftime("%H:%M"))
    return "du %s au %s" % (a.strftime("%d/%m/%Y %H:%M"), b.strftime("%d/%m/%Y %H:%M"))


def _garde_compte(db, et, deb, fin, garde):
    q = {"$and": list(et) + ([{"ts": {"$gte": _naif(deb), "$lt": _naif(fin)}}] if deb else [])}
    if garde is None:
        return db["pcorg"].count_documents(q)
    docs = list(db["pcorg"].find(q, {"_id": 1, "area": 1, "content_category": 1}).limit(LECTURE_MAX))
    digs = _digests(db, [d["_id"] for d in docs])
    return sum(1 for d in docs if garde(d, digs.get(str(d.get("_id")))))


def _resultat_comparaison(mode, lib_a, n_a, lib_b, n_b, note=None):
    ecart = n_a - n_b
    pct = round(100.0 * ecart / n_b) if n_b else None
    if ecart > 0:
        sens = "%d de plus" % ecart
    elif ecart < 0:
        sens = "%d de moins" % -ecart
    else:
        sens = "autant"
    txt = "Comparaison (fiches ouvertes dans chaque période, mêmes filtres, closes comprises) : %s : %d ; " \
          "%s : %d. Soit %s" % (lib_a, n_a, lib_b, n_b, sens)
    if pct is not None and ecart:
        txt += " (%+d %%)" % pct
    elif ecart:
        txt += " (pourcentage non calculable : aucune fiche dans la période comparée)"
    txt += "."
    if note:
        txt += " " + note
    return {"mode": mode, "periode_a": lib_a, "n_a": n_a, "periode_b": lib_b, "n_b": n_b,
            "ecart": ecart, "ecart_pct": pct, "texte": txt}


def _impossible(mode, raison):
    return {"mode": mode, "impossible": raison, "texte": "Comparaison impossible : %s" % raison}


def _jour_course_txt(k):
    return "jour de la course" if k == 0 else "J%+d de la course" % k


def comparer(db, mode, ctx, paires, resolu, crit, per, now, garde):
    """Compte la periode demandee (ou aujourd'hui) et la periode de reference.

    hier : meme tranche horaire la veille (periode de plus de 24 h : la
    periode precedente de meme duree). edition : meme epreuve, annee
    precedente, meme ecart au jour de course (live_frequentation.race_moment :
    date de course, sinon midi du premier jour public) et memes heures ; edition
    terminee sans periode : les deux editions entieres."""
    import event_courant as EC
    cat_q = {"category": (ctx or {}).get("cat_query") or {"$regex": "^PC[OS]\\."}}
    if per:
        deb, fin, lib = per
    else:
        deb = now.astimezone(TZ_PARIS).replace(hour=0, minute=0, second=0, microsecond=0)
        fin, lib = now, "aujourd'hui"
    if mode == "hier":
        et = [EC.pairs_filter(paires), cat_q] + crit
        decal = timedelta(days=1) if fin - deb <= timedelta(days=1) else (fin - deb)
        lib_b = "la veille, même tranche horaire" if decal == timedelta(days=1) else \
            "période précédente de même durée"
        n_a = _garde_compte(db, et, deb, fin, garde)
        n_b = _garde_compte(db, et, deb - decal, fin - decal, garde)
        return _resultat_comparaison("hier", "%s (%s)" % (lib, _fenetre_txt(deb, fin)), n_a,
                                     "%s (%s)" % (lib_b, _fenetre_txt(deb - decal, fin - decal)), n_b)
    epreuves = [(e, y) for e, y in paires if _norm(e) != "saison"]
    if not epreuves:
        return _impossible("edition", "la SAISON n'a pas d'édition ni de jour de course pour aligner les "
                                      "dates ; comparer avec hier, ou citer une épreuve.")
    nom, yr = epreuves[0][0], int(epreuves[0][1])
    et_a = [EC.pairs_filter([(nom, yr)]), cat_q] + crit
    et_b = [EC.pairs_filter([(nom, yr - 1)]), cat_q] + crit
    if not db["pcorg"].count_documents(EC.pairs_filter([(nom, yr - 1)])):
        return _impossible("edition", "aucune fiche pour %s %d dans la main courante." % (nom, yr - 1))
    if not per and resolu.get("edition_terminee"):
        n_a = _garde_compte(db, et_a, None, None, garde)
        n_b = _garde_compte(db, et_b, None, None, garde)
        return _resultat_comparaison("edition", "toute l'édition %s %d" % (nom, yr), n_a,
                                     "toute l'édition %s %d" % (nom, yr - 1), n_b)
    try:
        import live_frequentation as LF
        ra, oa = LF.race_moment(db, nom, yr)
        rb, ob = LF.race_moment(db, nom, yr - 1)
    except Exception:
        ra = rb = oa = ob = None
    manque = [str(y) for y, r in ((yr, ra), (yr - 1, rb)) if r is None]
    if manque:
        return _impossible("edition", "pas de date de course ni de jour public pour %s %s : alignement "
                                      "sur le jour de course impossible." % (nom, " et ".join(manque)))
    pa = deb.astimezone(TZ_PARIS)
    k = (pa.date() - ra.astimezone(TZ_PARIS).date()).days
    jb = rb.astimezone(TZ_PARIS).date() + timedelta(days=k)
    deb_b = datetime(jb.year, jb.month, jb.day, pa.hour, pa.minute, tzinfo=TZ_PARIS).astimezone(timezone.utc)
    fin_b = deb_b + (fin - deb)
    n_a = _garde_compte(db, et_a, deb, fin, garde)
    n_b = _garde_compte(db, et_b, deb_b, fin_b, garde)
    note = None
    if "premier_jour_public" in (oa, ob):
        note = ("Repère d'alignement : midi du premier jour public (pas de date de course saisie pour %s)."
                % " et ".join(str(y) for y, o in ((yr, oa), (yr - 1, ob)) if o == "premier_jour_public"))
    return _resultat_comparaison(
        "edition", "%s %d, %s (%s)" % (nom, yr, _jour_course_txt(k), _fenetre_txt(deb, fin)), n_a,
        "%s %d, %s (%s)" % (nom, yr - 1, _jour_course_txt(k), _fenetre_txt(deb_b, fin_b)), n_b, note)


# ---------------------------------------------------------------------------
# Outil
# ---------------------------------------------------------------------------

def t_main_courante(db, args, ctx, now=None):
    args = args or {}
    ctx = ctx or {}
    now = now or datetime.now(timezone.utc)
    import alfred_tools as AT

    # 1. Detail d'une fiche
    num = numero_fiche(args.get("fiche"))
    if args.get("fiche") and not num:
        return {"disponible": True, "vue": "fiche", "trouvee": False,
                "resume": "Numéro de fiche illisible : demander le numéro affiché sur la fiche."}
    if num:
        ors = [{"_id": num}]
        try:
            from bson.objectid import ObjectId
            ors.append({"_id": ObjectId(num)})
        except Exception:
            pass
        if num.isdigit():
            ors += [{"sql_id": int(num)}, {"sql_id": num}]
        doc = db["pcorg"].find_one({"$or": ors}, {"comment": 0, "comment_sql": 0})
        if not doc or not AT._cat_autorisee(ctx, doc.get("category")):
            return {"disponible": True, "vue": "fiche", "trouvee": False,
                    "resolu": {"fiche": num},
                    "resume": "Fiche n°%s introuvable dans le périmètre de l'opérateur." % num}
        f = fiche_detail(doc, now)
        lignes = [_ligne(dict(f, texte=f["texte"]))]
        if f.get("ouverte_par"):
            lignes.append("Ouverte par : %s" % f["ouverte_par"])
        lignes.append("Chronologie (%d action(s)%s) :" % (
            f["nb_actions"], ", 15 dernières" if f.get("actions_anterieures_non_affichees") else ""))
        lignes += ["  %s %s : %s" % (a.get("heure") or "?", "(" + a["par"] + ")" if a.get("par") else "",
                                     a.get("texte")) for a in f["chronologie"]] or ["  aucune action"]
        return {"disponible": True, "vue": "fiche", "trouvee": True, "resolu": {"fiche": num},
                "fiche": f, "resume": _borne("\n".join(lignes))}

    # 2. Perimetre
    paires, resolu, cands = perimetre(db, args, ctx, now)
    if paires is None:
        return {"disponible": True, "vue": "evenement_ambigu", "candidats": cands, "resolu": resolu,
                "resume": ("Événement « %s » non reconnu." % resolu.get("evenement_cite")) +
                          (" Candidats : " + ", ".join(cands) + ". Demander lequel." if cands else "")}
    flt = _filtre(db, ctx, paires)
    libelle_per = " + ".join("%s %s" % p for p in paires)
    resolu["perimetre"] = libelle_per

    # 3. Filtres. Le modele range parfois un mot dans le mauvais champ
    # (urgence: "secours") : on le recupere plutot que de l'ignorer en silence.
    incompris = []
    args = dict(args)
    if args.get("urgence") and not urgences_demandees(args["urgence"]):
        if categorie_demandee(args["urgence"]) and not args.get("categorie"):
            args["categorie"] = args.pop("urgence")
        else:
            incompris.append("urgence « %s »" % str(args.pop("urgence"))[:40])
    if args.get("moyen") and moyens_demandes(args["moyen"]) == "":
        if categorie_demandee(args["moyen"]) and not args.get("categorie"):
            args["categorie"] = args.pop("moyen")          # moyen: "secours"
        else:
            return {"disponible": True, "vue": "liste", "fiches": [], "resolu": resolu,
                    "resume": "Moyen « %s » inconnu. Moyens connus : %s." % (
                        str(args.get("moyen"))[:40], ", ".join(lib for lib, _r in MOYENS_CANON))}
    cat = categorie_demandee(args.get("categorie"))
    if cat == "":
        return {"disponible": True, "vue": "liste", "fiches": [], "resolu": resolu,
                "resume": "Catégorie « %s » inconnue. Catégories : secours, sécurité, sûreté, "
                          "technique, flux, information, fourrière." % args.get("categorie")}
    if cat:
        flt["$and"].append({"category": {"$regex": "^PC[OS]\\.%s$" % cat}})
        resolu["categorie"] = LIBELLES_CAT.get(cat, cat)
    urg = urgences_demandees(args.get("urgence"))
    if urg:
        flt["$and"].append({"niveau_urgence": {"$in": urg}})
        resolu["urgence"] = urg
    texte = str(args.get("texte") or "").strip()[:80]
    if texte:
        rx = {"$regex": re.escape(texte), "$options": "i"}
        flt["$and"].append({"$or": [{"text": rx}, {"text_full": rx}, {"area.desc": rx},
                                    {"comment": rx}, {"content_category.sous_classification": rx}]})
        resolu["texte"] = texte
    crit = list(flt["$and"][2:])        # categorie, urgence, texte (reutilises par la comparaison)

    # Lieu reel, moyens, regroupement, tri, limite, comparaison
    grp, mot_lieu = regroupement_demande(args.get("regrouper_par"))
    if grp == "":
        incompris.append("regroupement « %s »" % str(args.get("regrouper_par"))[:40])
        grp = None
    if grp:
        resolu["regrouper_par"] = grp
    lieu_txt = str(args.get("lieu") or "").strip()[:60] or (mot_lieu or "")
    mots_lieu = _mots_lieu(lieu_txt) if lieu_txt else []
    if mots_lieu:
        resolu["lieu"] = lieu_txt
    moy = moyens_demandes(args.get("moyen"))
    if moy:
        resolu["moyen"] = moy
    # << par tribune >> : le libelle qui sert au regroupement doit etre une
    # tribune (une porte du secteur Tribunes Centres ne compte pas)
    sur_libelle = bool(mot_lieu) and not str(args.get("lieu") or "").strip()
    garde = None
    if mots_lieu or moy:
        def garde(d, dig):
            if mots_lieu:
                lib, textes, _s = lieu_fiche(d, dig)
                if not lieu_correspond(mots_lieu, [lib] if sur_libelle and lib else textes):
                    return False
            return not moy or bool(moyens_fiche(d, dig) & set(moy))
    tri = tri_demande(args.get("tri"))
    if tri == "":
        incompris.append("tri « %s »" % str(args.get("tri"))[:40])
        tri = None
    if tri:
        resolu["tri"] = tri
    lim = limite_demandee(args.get("limite"))
    if lim:
        resolu["limite"] = lim
    elif args.get("limite") not in (None, ""):
        incompris.append("limite « %s »" % str(args.get("limite"))[:20])
    cmp_mode = comparaison_demandee(args.get("comparer_avec"))
    if cmp_mode == "":
        incompris.append("comparaison « %s »" % str(args.get("comparer_avec"))[:40])
        cmp_mode = None
    if cmp_mode:
        resolu["comparer_avec"] = cmp_mode

    per = periode_demandee(args.get("periode"), now)
    if args.get("periode") and not per:
        resolu["periode_non_comprise"] = str(args["periode"])[:60]
        incompris.append("période « %s »" % resolu["periode_non_comprise"])
    if cmp_mode and not per and not (cmp_mode == "edition" and resolu.get("edition_terminee")):
        # << C'est plus ou moins qu'hier ? >> : aujourd'hui jusqu'a maintenant
        minuit = now.astimezone(TZ_PARIS).replace(hour=0, minute=0, second=0, microsecond=0)
        per = (minuit, now, "aujourd'hui")
    statut = statut_demande(args.get("statut")) or (
        "toutes" if per or resolu.get("edition_terminee") else "en_cours")
    if per:
        flt["$and"].append({"ts": {"$gte": _naif(per[0]), "$lt": _naif(per[1])}})
        resolu["periode"] = per[2]
    if incompris:
        resolu["non_compris"] = incompris
    if statut == "en_cours":
        flt["$and"].append({"status_code": {"$ne": STATUT_CLOS}})
    elif statut == "closes":
        flt["$and"].append({"status_code": STATUT_CLOS})
    resolu["statut"] = statut
    filtre_actif = bool(cat or urg or texte or per or statut != "en_cours" or mots_lieu or moy or grp
                        or tri or lim or cmp_mode)
    vue = "liste" if filtre_actif else "point"
    resolu["vue"] = vue

    if vue == "point":
        docs = list(db["pcorg"].find(flt, {"comment": 0, "comment_sql": 0}).limit(2000))
    else:
        # Lecture legere pour compter (SAISON N + N-1 depasse 2 000 fiches) :
        # texte des actions relu ensuite pour les seules fiches affichees
        docs = list(db["pcorg"].find(flt, {"comment": 0, "comment_sql": 0, "comment_history.text": 0,
                                           "comment_history.operator": 0}).limit(LECTURE_MAX))
    lus = len(docs)
    heure = now.astimezone(TZ_PARIS).strftime("%d/%m %H:%M")

    # 4. Point de situation (sans filtre)
    if vue == "point":
        limite = now - timedelta(days=ANCIENNE_JOURS)
        recentes = [d for d in docs if (_activite(d) or now) >= limite]
        anciennes = len(docs) - len(recentes)
        recentes.sort(key=_tri_urgence)
        minuit = now.astimezone(TZ_PARIS).replace(hour=0, minute=0, second=0, microsecond=0)
        base = _filtre(db, ctx, paires)
        jour_ouv = db["pcorg"].count_documents({"$and": base["$and"] + [{"ts": {"$gte": _naif(minuit)}}]})
        jour_clo = db["pcorg"].count_documents({"$and": base["$and"] + [
            {"status_code": STATUT_CLOS}, {"close_ts": {"$gte": _naif(minuit)}}]})
        h1 = now - timedelta(hours=1)
        h_ouv = db["pcorg"].count_documents({"$and": base["$and"] + [{"ts": {"$gte": _naif(h1)}}]})
        h_clo = db["pcorg"].count_documents({"$and": base["$and"] + [
            {"status_code": STATUT_CLOS}, {"close_ts": {"$gte": _naif(h1)}}]})
        par_cat = _repartition(docs, _cat)
        par_urg = _repartition(docs, lambda d: URGENCES.get(d.get("niveau_urgence")))
        fiches = [fiche_courte(d, now) for d in recentes[:LISTE_DATA_MAX]]
        l = ["Main courante %s, %s." % (libelle_per, heure)]
        if incompris:
            l.append("Non compris, ignoré : %s." % ", ".join(incompris))
        if not docs:
            l.append("Aucune fiche en cours.")
        else:
            s = "%d fiche(s) en cours (%s)" % (len(docs), _txt_rep(par_cat))
            vitales = sum(1 for d in docs if d.get("niveau_urgence") in ("EU", "UA"))
            if par_urg:
                s += ", dont " + _txt_rep(par_urg)
                if not vitales:
                    s += " ; aucune détresse vitale ni urgence absolue"
            else:
                s += ", aucune avec un niveau d'urgence"
            l.append(s + ".")
        l.append("Aujourd'hui : %d ouverte(s), %d close(s). Dernière heure : %d ouverte(s), %d close(s)."
                 % (jour_ouv, jour_clo, h_ouv, h_clo))
        if recentes:
            l.append("Fiches en cours, les plus urgentes puis la dernière activité :")
            l += [_ligne(f) for f in fiches[:LISTE_MAX]]
            if len(recentes) > LISTE_MAX:
                l.append("... et %d autre(s) en cours non détaillée(s) (filtrer par catégorie ou urgence)."
                         % (len(recentes) - LISTE_MAX))
        if anciennes:
            l.append("%d fiche(s) restée(s) ouverte(s) sans activité depuis plus de %d jours, non "
                     "détaillées (probablement à clore)." % (anciennes, ANCIENNE_JOURS))
        return {"disponible": True, "vue": "point", "resolu": resolu,
                "donnees": {"total": len(docs), "en_cours": len(docs), "closes": 0,
                            "ouvertes_aujourdhui": jour_ouv, "closes_aujourdhui": jour_clo,
                            "repartition": {"par": "categorie", "comptes": par_cat},
                            "filtres": {"perimetre": libelle_per, "statut": "en_cours"}},
                "compteurs": {"en_cours": len(docs), "par_categorie": par_cat, "par_urgence": par_urg,
                              "ouvertes_aujourdhui": jour_ouv, "closes_aujourdhui": jour_clo,
                              "ouvertes_derniere_heure": h_ouv, "closes_derniere_heure": h_clo,
                              "anciennes_sans_activite": anciennes},
                "fiches": fiches, "resume": _borne("\n".join(l)),
                "synthese": _synthese(recentes, now)}

    # 5. Liste filtree
    digs = {}
    if garde or grp in ("lieu", "secteur", "moyen"):
        digs = _digests(db, [d["_id"] for d in docs])
    if garde:
        docs = [d for d in docs if garde(d, digs.get(str(d.get("_id"))))]
    tri_eff = tri or ("anciennes" if per else "urgence")
    if tri_eff == "anciennes":
        docs.sort(key=lambda d: _utc(d.get("ts")) or now)
    elif tri_eff == "recentes":
        docs.sort(key=lambda d: _utc(d.get("ts")) or now, reverse=True)
    else:
        docs.sort(key=_tri_urgence)
    # Question de comptage (regroupement, comparaison) : liste courte
    n_liste = lim or (5 if (grp or cmp_mode) else LISTE_MAX)
    montrees = docs[:lim or LISTE_DATA_MAX]
    complets = {}
    if montrees:
        complets = {str(d.get("_id")): d for d in db["pcorg"].find(
            {"_id": {"$in": [d["_id"] for d in montrees]}}, {"comment": 0, "comment_sql": 0})}
    fiches = [fiche_courte(complets.get(str(d.get("_id")), d), now) for d in montrees]
    rep = repartition_par(docs, grp, digs, per) if grp else None
    cmp_res = comparer(db, cmp_mode, ctx, paires, resolu, crit, per, now, garde) if cmp_mode else None

    criteres = [resolu.get("categorie"), ", ".join(URGENCES[c] for c in urg) if urg else None,
                "« %s »" % texte if texte else None,
                "lieu « %s »" % lieu_txt if mots_lieu else None,
                "moyen engagé %s" % " ou ".join(moy) if moy else None,
                resolu.get("periode"),
                {"en_cours": "en cours", "closes": "closes", "toutes": "ouvertes ou closes"}[statut]]
    total_txt = ("au moins %d (lecture plafonnée)" % len(docs)) if lus >= LECTURE_MAX else str(len(docs))
    l = ["Main courante %s, %s. Fiches %s : %s." % (
        libelle_per, heure, ", ".join(c for c in criteres if c), total_txt)]
    if incompris:
        l.append("Non compris, ignoré : %s." % ", ".join(incompris))
    if cmp_res:
        l.append(cmp_res["texte"])
    if not docs and mots_lieu:
        l.append("Aucune fiche située à « %s » (lieu réel évalué par Cockpit, à défaut zone de saisie)."
                 % lieu_txt)
    if docs:
        if rep:
            l.append(texte_repartition(rep))
        if grp != "categorie":
            l.append("Par catégorie : %s." % _txt_rep(_repartition(docs, _cat)))
        entete = {"anciennes": "Dans l'ordre chronologique :", "recentes": "Les plus récentes d'abord :",
                  "urgence": "Les plus urgentes d'abord :"}[tri_eff]
        if per or tri:
            l.append(entete)
        l += [_ligne(f) for f in fiches[:n_liste]]
        if len(docs) > n_liste:
            l.append("... et %d autre(s) non détaillée(s)." % (len(docs) - n_liste))

    closes = sum(1 for d in docs if d.get("status_code") == STATUT_CLOS)
    filtres = {k: resolu[k] for k in ("perimetre", "evenement", "annee", "categorie", "urgence", "texte",
                                      "lieu", "moyen", "periode", "statut", "regrouper_par", "tri",
                                      "limite", "comparer_avec") if resolu.get(k)}
    donnees = {"total": len(docs), "en_cours": len(docs) - closes, "closes": closes, "filtres": filtres}
    if lus >= LECTURE_MAX:
        donnees["total_plafonne"] = True
    if rep:
        donnees["repartition"] = {"par": grp, "comptes": dict(rep["postes"])}
        if rep["sans"]:
            donnees["repartition"]["sans_valeur"] = rep["sans"]
        if rep["zone_saisie"]:
            donnees["repartition"]["par_zone_de_saisie"] = rep["zone_saisie"]
    if cmp_res:
        donnees["comparaison"] = {k: v for k, v in cmp_res.items() if k != "texte"}
    return {"disponible": True, "vue": "liste", "resolu": resolu, "total": len(docs),
            "donnees": donnees, "fiches": fiches, "resume": _borne("\n".join(l)),
            "synthese": _synthese(docs, now)}
