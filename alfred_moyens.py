"""Vue `moyens` de l'outil Alfred cockpit_situation : tablettes Field
(patrouilles, equipes) disponibles ou engagees, redige par Cockpit.

Lecture seule. Les regles de selection reprennent, en lecture, celles de la
file du service (`dispatch_auto.dispatch_board` et `_pub_unit`) et de
`field.py`, sans importer ces modules (routes en production) :

- tablette non revoquee (`revoked`), non expiree (`field._device_expired` :
  epreuve dont la fin de demontage est passee, sauf reactivation apres la
  fin), jamais declarante (`field._device_declarant` : drapeau `declarant`
  du groupe de balises) ;
- categories effectives `field._device_categories` (les siennes, sinon
  celles du groupe ; `*` = toutes) ;
- en ligne = vue il y a moins de 120 s (`_pub_unit`) ; statut absent =
  `patrouille` (disponible) ;
- homonymes (noms uniques par appairage seulement) : la plus recente
  (`dispatch_board`).

AUCUN NOM DE PERSONNE : le nom d'une tablette est saisi librement a
l'appairage. Il n'est repris que s'il ressemble a un nom d'equipe ou de
poste (sigle, numero, mot de poste) ; sinon un identifiant neutre
(`tablette #xxxx`). Numero de fiche liee : seulement si la main courante
est consultable sur le canal (jamais sur WhatsApp) et si la fiche est dans
le perimetre de l'operateur.
"""

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TZ_PARIS = ZoneInfo("Europe/Paris")
EN_LIGNE_S = 120             # dispatch_auto._pub_unit
LISTE_MAX = 12
TOUTES = "*"                 # field.ALL_CATEGORIES

STATUTS = [                  # ordre d'affichage : engages d'abord
    ("intervention", "En intervention"),
    ("sur_place", "Sur place"),
    ("fin_intervention", "Fin d'intervention"),
    ("pause", "En pause"),
    ("patrouille", "Disponibles"),
]
LIBELLE_STATUT = dict(STATUTS)
CLE_DONNEES = {"patrouille": "disponible", "intervention": "intervention", "sur_place": "sur_place",
               "fin_intervention": "fin_intervention", "pause": "pause"}

# Mots d'equipe ou de poste : un nom de tablette fait de ces mots (ou de
# sigles, ou portant un numero) n'est pas un nom de personne.
MOTS_EQUIPE = {
    "pc", "pco", "pcs", "poste", "porte", "portail", "parking", "tribune", "nord", "sud", "est", "ouest",
    "centre", "equipe", "patrouille", "ronde", "secours", "securite", "surete", "technique", "flux",
    "fourriere", "information", "test", "tablette", "android", "iphone", "ipad", "cap", "vl", "vtt",
    "moto", "quad", "pieton", "pietons", "vehicule", "cellule", "appui", "accueil", "controle", "acces",
    "piste", "village", "paddock", "circuit", "musee", "maintenance", "electricite", "electricien",
    "nettoyage", "proprete", "regulation", "brigade", "unite", "binome", "chef", "responsable", "renfort",
    "reserve", "permanent", "permanence", "astreinte", "de", "du", "des", "la", "le", "les", "et",
}


def _norm(s):
    from alfred_main_courante import _norm as n
    return n(s)


def _aware(dt):
    if not isinstance(dt, datetime):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _hm(dt, now):
    dt = _aware(dt)
    if dt is None:
        return None
    p, n = dt.astimezone(TZ_PARIS), now.astimezone(TZ_PARIS)
    return p.strftime("%H:%M") if p.date() == n.date() else p.strftime("%d/%m %H:%M")


def duree(minutes):
    """12 -> '12 min', 130 -> '2 h 10', 3000 -> '2 j'."""
    if minutes is None:
        return None
    m = max(0, int(minutes))
    if m < 1:
        return "moins d'1 min"
    if m < 60:
        return "%d min" % m
    if m < 48 * 60:
        h, r = divmod(m, 60)
        return "%d h%s" % (h, " %02d" % r if r else "")
    return "%d j" % (m // 1440)


# ---------------------------------------------------------------------------
# Identifiant sans nom de personne
# ---------------------------------------------------------------------------

def _mot_neutre(w):
    lettres = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", w)
    if not lettres:
        return True                      # numero seul
    if _norm(lettres) in MOTS_EQUIPE:
        return True                      # mot de poste (NORD, porte, cap)
    # Sigle court (PS, PCO, VL, P3) : 3 lettres au plus, en capitales. Plus
    # long, un mot en capitales peut etre un prenom (JEAN, JULIEN2)
    return len(lettres) <= 3 and (lettres.isupper() or any(c.isdigit() for c in w))


def identifiant(d):
    """Nom de la tablette s'il ressemble a un nom d'equipe ou de poste, sinon
    `tablette #xxxx` (fin de l'identifiant Mongo). Prudence : un prenom saisi
    comme nom de tablette ne sort jamais."""
    import alfred_main_courante as AM
    nom = " ".join(str(d.get("name") or "").split())[:40]
    if nom:
        # Chaque mot doit etre neutre (sigle, numero, mot de poste) : << cap 1 >>
        # passe, << Julien 2 >> non
        if all(_mot_neutre(w) for w in nom.split()):
            nom = AM.masquer(nom)
            if "[" not in nom:           # ni e-mail, ni telephone, ni plaque
                return nom
    return "tablette #%s" % str(d.get("_id") or "?")[-4:]


# ---------------------------------------------------------------------------
# Selection (lecture de field.py / dispatch_auto.py, voir l'en-tete)
# ---------------------------------------------------------------------------

def _categories_propres(raw):
    """field.clean_categories, en lecture : liste propre, `*` exclusive ;
    une valeur non reconnue invalide la liste (comme field.py)."""
    out = []
    for it in raw or []:
        c = str(it or "").strip()
        if not c:
            continue
        if c == TOUTES:
            return [TOUTES]
        if not re.match(r"^PC[OS]\.\w+$", c):
            return []
        if c not in out:
            out.append(c)
    return out


def _groupes(db):
    cfg = db["anoloc_config"].find_one({"_id": "global"}, {"beacon_groups": 1}) or {}
    return {g.get("id"): g for g in cfg.get("beacon_groups") or [] if isinstance(g, dict) and g.get("id")}


def categories(d, groupes):
    """field._device_categories : les siennes, sinon celles du groupe."""
    if isinstance(d.get("categories"), list):
        c = _categories_propres(d["categories"])
        if c:
            return c
    if d.get("category"):
        return [d["category"]]
    g = groupes.get(d.get("beacon_group_id")) or {}
    if isinstance(g.get("pco_categories"), list):
        c = _categories_propres(g["pco_categories"])
        if c:
            return c
    return [g["pco_category"]] if g.get("pco_category") else []


def _fin_demontage(db, event, year, cache):
    """field._event_end_datetime : fin du demontage (UTC) ou None."""
    k = (str(event), str(year))
    if k in cache:
        return cache[k]
    doc = db["parametrages"].find_one({"event": event, "year": str(year)}) or \
        db["parametrages"].find_one({"event": event, "year": year}) or {}
    fin = str((((doc.get("data") or {}).get("globalHoraires") or {}).get("demontage") or {}).get("end") or "").strip()
    out = None
    if fin:
        try:
            dt = datetime.fromisoformat(fin if "T" in fin else fin[:10] + "T23:59:59")
            out = (dt if dt.tzinfo else dt.replace(tzinfo=TZ_PARIS)).astimezone(timezone.utc)
        except ValueError:
            out = None
    cache[k] = out
    return out


def expiree(db, d, now, cache):
    """field._device_expired : epreuve terminee (jour de Paris apres la fin du
    demontage), sauf tablette reactivee apres la fin. Jamais pour SAISON."""
    import event_courant
    ev = d.get("event")
    if not ev or event_courant.is_saison(ev):
        return False
    fin = _fin_demontage(db, ev, d.get("year"), cache)
    if fin is None or now.astimezone(TZ_PARIS).date() <= fin.astimezone(TZ_PARIS).date():
        return False
    rest = _aware(d.get("restoredAt"))
    return not (rest is not None and rest >= fin)


def _couvre(cat, q):
    """La categorie `cat` passe-t-elle le filtre Mongo `q` (ctx.cat_query) ?"""
    if isinstance(q, str):
        return cat == q
    if isinstance(q, dict):
        if "$in" in q:
            return cat in (q.get("$in") or [])
        if "$regex" in q:
            return bool(re.search(q["$regex"], cat or ""))
        if "$eq" in q:
            return cat == q["$eq"]
    return False


def dans_perimetre(cats, ctx):
    """Perimetre de l'operateur : une tablette est vue si l'une de ses
    categories est dans ctx.cat_query (une tablette << toutes categories >>
    l'est toujours). Sans cat_query (WhatsApp) ou vue admin : toutes."""
    ctx = ctx or {}
    q = ctx.get("cat_query")
    if not q or ctx.get("mc_tout") or ctx.get("admin"):
        return True
    if TOUTES in cats:
        return True
    return any(_couvre(c, q) for c in cats)


def _proposition(d, now):
    """dispatch_auto._proposal_pending (sans la grace de 4 s)."""
    for cle, ref in (("pending_proposal", "fiche_id"), ("patrol_proposal", "run_id")):
        pp = d.get(cle) or {}
        exp = _aware(pp.get("expires_at"))
        if pp.get(ref) and exp is not None and exp > now:
            return cle
    return None


def tablettes(db, ctx, now):
    """Tablettes engageables du perimetre (documents bruts + categories)."""
    groupes = _groupes(db)
    cache = {}
    vues = {}
    for d in db["field_devices"].find({"revoked": {"$ne": True}}):
        if expiree(db, d, now, cache):
            continue
        if (groupes.get(d.get("beacon_group_id")) or {}).get("declarant"):
            continue                     # declarant : jamais une unite
        cats = categories(d, groupes)
        if not dans_perimetre(cats, ctx):
            continue
        d = dict(d, _cats=cats)
        cle = d.get("name") or str(d.get("_id"))
        prec = vues.get(cle)
        t0 = datetime.min.replace(tzinfo=timezone.utc)
        if prec is None or (_aware(d.get("last_seen")) or t0) > (_aware(prec.get("last_seen")) or t0):
            vues[cle] = d
    return list(vues.values())


# ---------------------------------------------------------------------------
# Vue
# ---------------------------------------------------------------------------

def _libelle_cat(c):
    if c == TOUTES:
        return "toutes catégories"
    from alfred_main_courante import LIBELLES_CAT
    lib = c.split(".", 1)[1] if "." in c else c
    return LIBELLES_CAT.get(lib, lib)


def vue_moyens(db, ctx, now=None):
    import alfred_main_courante as AM
    ctx = ctx or {}
    now = now or datetime.now(timezone.utc)
    heure = now.astimezone(TZ_PARIS).strftime("%H:%M")
    devs = tablettes(db, ctx, now)
    if not devs:
        return {"disponible": True, "vue": "moyens",
                "donnees": {"heure": heure, "total": 0, "en_ligne": 0, "hors_ligne": 0, "par_statut": {},
                            "moyens": []},
                "resume": "Moyens Field (%s) : aucune tablette d'équipe active%s." % (
                    heure, " dans votre périmètre" if ctx.get("cat_query") and not ctx.get("mc_tout") else "")}

    # Fiches liees (n° seulement, main courante autorisee, perimetre respecte)
    numeros = {}
    if not ctx.get("sans_main_courante"):
        ids = [d.get("active_fiche_id") for d in devs if d.get("active_fiche_id")]
        if ids:
            cat_q = ctx.get("cat_query") or {"$regex": "^PC[OS]\\."}
            for f in db["pcorg"].find({"_id": {"$in": ids}}, {"sql_id": 1, "category": 1}):
                if _couvre(str(f.get("category") or ""), cat_q):
                    numeros[f["_id"]] = f.get("sql_id")
    # Patrouilles programmees en cours
    rondes = {}
    run_ids = [d.get("active_patrol_run") for d in devs if d.get("active_patrol_run")]
    if run_ids:
        for r in db["patrol_runs"].find({"_id": {"$in": run_ids}}):
            if r.get("state") in ("running", "paused"):
                steps = r.get("steps") or []
                rondes[r["_id"]] = {
                    "nom": AM._court((r.get("scenario") or {}).get("name") or "patrouille", 60),
                    "etat": "en pause" if r.get("state") == "paused" else "en cours",
                    "points_faits": sum(1 for s in steps if (s or {}).get("state") != "pending"),
                    "points": len(steps)}

    moyens = []
    for d in devs:
        statut = d.get("status") or "patrouille"
        if statut not in LIBELLE_STATUT:
            statut = "patrouille"
        vu = _aware(d.get("last_seen"))
        depuis = _aware(d.get("status_since"))
        m = {"id": identifiant(d), "statut": CLE_DONNEES[statut], "_statut": statut,
             "categories": [_libelle_cat(c) for c in d["_cats"]],
             "en_ligne": vu is not None and (now - vu).total_seconds() < EN_LIGNE_S,
             "vue_a": _hm(vu, now),
             "depuis_min": int((now - depuis).total_seconds() // 60) if depuis else None,
             "depuis_heure": _hm(depuis, now)}
        fid = d.get("active_fiche_id")
        if fid and fid in numeros:
            m["fiche"] = numeros[fid]
        ronde = rondes.get(d.get("active_patrol_run"))
        if ronde:
            m["patrouille"] = ronde
        prop = _proposition(d, now)
        if prop:
            m["proposition"] = "fiche" if prop == "pending_proposal" else "patrouille"
        if d.get("test_mode"):
            m["test"] = True
        moyens.append(m)

    ordre = {k: i for i, (k, _) in enumerate(STATUTS)}
    moyens.sort(key=lambda m: (not m["en_ligne"], ordre[m["_statut"]], -(m["depuis_min"] or 0), m["id"]))
    en_ligne = [m for m in moyens if m["en_ligne"]]
    hors = [m for m in moyens if not m["en_ligne"]]

    def detail(m, statut=True):
        s = m["id"]
        bits = []
        if m["categories"]:
            bits.append("/".join(m["categories"]))
        if m.get("depuis_min") is not None and statut:
            bits.append("depuis %s" % duree(m["depuis_min"]))
        if "fiche" in m:
            bits.append("fiche n°%s" % m["fiche"] if m["fiche"] else "fiche sans n°")
        if m.get("patrouille"):
            p = m["patrouille"]
            bits.append("patrouille « %s » %s, %d/%d points" % (p["nom"], p["etat"], p["points_faits"], p["points"]))
        if m.get("proposition"):
            bits.append("proposition de %s en attente" % m["proposition"])
        if m.get("test"):
            bits.append("mode test")
        return s + (" (%s)" % ", ".join(bits) if bits else "")

    par_statut = {}
    for m in en_ligne:
        par_statut[m["statut"]] = par_statut.get(m["statut"], 0) + 1
    tete = "Moyens Field (%s) : %d tablette%s d'équipe, %d en ligne" % (
        heure, len(moyens), "s" if len(moyens) > 1 else "", len(en_ligne))
    if par_statut:
        tete += " (" + ", ".join("%s %d" % (lib.lower(), par_statut[CLE_DONNEES[k]])
                                 for k, lib in STATUTS if CLE_DONNEES[k] in par_statut) + ")"
    tete += ", %d hors ligne." % len(hors) if hors else "."
    l = [tete]
    n = 0
    for k, lib in STATUTS:
        grp = [m for m in en_ligne if m["_statut"] == k]
        if not grp:
            continue
        reste = max(0, LISTE_MAX - n)
        lignes = [detail(m) for m in grp[:reste]]
        n += len(lignes)
        s = "%s : %d" % (lib, len(grp))
        if lignes:
            s += " : " + " ; ".join(lignes)
        if len(grp) > len(lignes):
            s += " ; et %d autre(s)" % (len(grp) - len(lignes))
        l.append(s + ".")
    if hors:
        reste = max(0, LISTE_MAX - n)
        lignes = []
        for m in hors[:reste]:
            st = "" if m["_statut"] == "patrouille" else ", dernier statut %s" % LIBELLE_STATUT[m["_statut"]].lower()
            lignes.append("%s (vue %s%s)" % (m["id"], "à " + m["vue_a"] if m["vue_a"] else "jamais", st))
        s = "Hors ligne (plus de 2 min sans contact) : %d" % len(hors)
        if lignes:
            s += " : " + " ; ".join(lignes)
        if len(hors) > len(lignes):
            s += " ; et %d autre(s)" % (len(hors) - len(lignes))
        l.append(s + ".")
    if ctx.get("sans_main_courante"):
        l.append("Fiches liées : non consultables sur ce canal.")

    for m in moyens:
        m.pop("_statut", None)
    donnees = {"heure": heure, "total": len(moyens), "en_ligne": len(en_ligne), "hors_ligne": len(hors),
               "par_statut": par_statut, "moyens": moyens[:30]}
    return {"disponible": True, "vue": "moyens", "donnees": donnees, "resume": "\n".join(l)}
