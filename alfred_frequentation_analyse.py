"""Outil Alfred `cockpit_frequentation_analyse` : analyses chiffrees de la
frequentation (pics, presents a une heure, entrees, entrees par porte, musee,
visites libres), comparaisons entre editions ou entre evenements, agregats,
classements.

AUCUN CALCUL DE MESURE NOUVEAU : les chiffres viennent des memes fonctions que
le RETEX et les ecrans -- `scan_frequentation.load_editions(..., LIVE_FIRST)`
(archive du controle d'acces live d'abord, import en repli), `portes_etat.charger`
(passages valides par porte, comme le bilan de /doors), `musee_jours` /
`musee_site_jours` (agregats du collecteur du musee). Ce module ne fait que
lire, choisir et passer la main a `frequentation_analyse` (pur), qui aligne,
compare, ecrit les reserves et le `resume`.

Lecture seule. Cache module 10 min (dict + TTL, aucun thread).
"""

import logging
import threading
import time as _time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import alfred_evenements as AE
import frequentation_analyse as FA

logger = logging.getLogger(__name__)

TZ_PARIS = ZoneInfo("Europe/Paris")
EDITIONS_MAX = 8
COMPARAISON_DEFAUT = 3
CACHE_TTL_S = 600

_cache = {}
_cache_lock = threading.Lock()


def _cache_get(cle):
    with _cache_lock:
        hit = _cache.get(cle)
        if hit and _time.monotonic() - hit[0] < CACHE_TTL_S:
            return hit[1]
    return None


def _cache_put(cle, val):
    with _cache_lock:
        _cache[cle] = (_time.monotonic(), val)
        if len(_cache) > 300:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
    return val


def vider_cache():
    with _cache_lock:
        _cache.clear()


# ---------------------------------------------------------------------------
# Lectures
# ---------------------------------------------------------------------------

def editions_evenement(db, event, annee_ref):
    """Editions normalisees (FA.edition_normalisee) de la plus recente a la
    plus ancienne. Cache 10 min : une edition close ne bouge plus."""
    cle = ("enceinte", id(db), event, int(annee_ref))
    hit = _cache_get(cle)
    if hit is not None:
        return hit
    import scan_frequentation as sf
    import live_frequentation as lf
    eds = sf.load_editions(db, event, int(annee_ref), back=EDITIONS_MAX - 1,
                           source_priority=sf.LIVE_FIRST)
    # EXCLUDED_EDITIONS est cle sur le nom de historique_controle (alias).
    noms = set(sf.event_aliases(db, event))
    out = []
    for e in eds:
        if any((n, int(e["year"])) in sf.EXCLUDED_EDITIONS for n in noms):
            continue
        try:
            pubs = lf._public_days(db, event, e["year"])
        except Exception:
            pubs = None
        out.append(FA.edition_normalisee(e, evenement=event, jours_publics=pubs))
    if not any(e["annee"] == int(annee_ref) for e in out):
        try:
            import alfred_frequentation as AF
            live = AF.edition_en_base(db, event, annee_ref)
        except Exception:
            logger.warning("frequentation_analyse : direct illisible pour %s %s", event,
                           annee_ref, exc_info=True)
            live = None
        if live:
            out.append(FA.edition_compacte(live, evenement=event))
    out.sort(key=lambda e: -e["annee"])
    return _cache_put(cle, out)


def evenements_annee(db, annee):
    """Noms Cockpit des evenements ayant une frequentation mesuree en `annee`
    (archive live ou import)."""
    cle = ("evenements", id(db), int(annee))
    hit = _cache_get(cle)
    if hit is not None:
        return hit
    noms = set()
    try:
        import live_scan_units as lsu
        noms |= {ev for ev, y in lsu.list_live_editions(db) if int(y) == int(annee)}
    except Exception:
        logger.warning("frequentation_analyse : editions live illisibles", exc_info=True)
    try:
        courts = {d.get("short"): d.get("nom") for d in db["evenement"].find(
            {}, {"_id": 0, "nom": 1, "short": 1}) if d.get("short")}
        for d in db["historique_controle"].find(
                {"type": "frequentation", "year": {"$in": [int(annee), str(annee)]}}, {"event": 1}):
            ev = d.get("event")
            if ev:
                noms.add(courts.get(ev, ev))
    except Exception:
        logger.warning("frequentation_analyse : historique_controle illisible", exc_info=True)
    return _cache_put(cle, sorted(noms))


def portes_edition(db, event, ed, offsets=None):
    """({cle porte: ...}, source) des entrees par porte d'une edition, ou (None, None).
    Archive live (portes_etat.charger, une journee seulement si un seul jour est
    demande) sinon import 15 min (historique_controle{complet})."""
    import portes_etat
    l0 = l1 = None
    course = FA._date(ed.get("course"))
    if offsets and len(offsets) == 1 and course:
        d = course + timedelta(days=offsets[0])
        l0 = datetime(d.year, d.month, d.day)
        l1 = l0 + timedelta(days=1)
    cle = ("portes", id(db), event, ed["annee"], l0)
    hit = _cache_get(cle)
    if hit is not None:
        return hit
    try:
        raw = portes_etat.charger(db, event, ed["annee"], l0, l1)
    except Exception:
        logger.warning("frequentation_analyse : portes illisibles %s %s", event, ed["annee"],
                       exc_info=True)
        raw = None
    if raw:
        return _cache_put(cle, (FA.portes_depuis_charger(raw, ed.get("course")), "live_controle"))
    import scan_frequentation as sf
    noms = sf.event_aliases(db, event)
    doc = db["historique_controle"].find_one(
        {"type": "complet", "event": {"$in": noms}, "year": {"$in": [ed["annee"], str(ed["annee"])]}},
        {"complet.kind": 1, "complet.ignored": 1, "complet.porte": 1, "complet.name": 1,
         "complet.data_15min": 1})
    if doc:
        return _cache_put(cle, (FA.portes_depuis_complet(doc.get("complet"), ed.get("course")),
                                "scan_import"))
    return _cache_put(cle, (None, None))


def _paris_hhmm(ts):
    if not isinstance(ts, datetime):
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(TZ_PARIS).strftime("%H:%M")


# ---------------------------------------------------------------------------
# Parametres
# ---------------------------------------------------------------------------

def _now(now):
    now = now or datetime.now(TZ_PARIS)
    if now.tzinfo is None:
        now = now.replace(tzinfo=TZ_PARIS)
    return now.astimezone(TZ_PARIS)


def _est_toutes(raw):
    s = AE.norm(raw)
    return s in ("toutes", "tous", "tout", "toutes les epreuves", "tous les evenements",
                 "toutes les editions", "tous evenements", "toutes epreuves")


def _incompris(args, nom, valeur):
    return "Paramètre %s « %s » non compris, valeur par défaut utilisée." % (nom, args.get(nom)) \
        if args.get(nom) not in (None, "") and valeur is None else None


def lire_parametres(args, now):
    notes = []
    heure = FA.lire_heure(args.get("heure"), now)
    if heure == "invalide":
        notes.append("Heure « %s » non comprise (attendu HH:MM ou maintenant)." % args.get("heure"))
        heure = None
    metrique = FA.lire_metrique(args.get("metrique"), heure)
    n = _incompris(args, "metrique", metrique)
    if n:
        notes.append(n)
        metrique = "presents" if heure else "pic"
    granularite = FA.lire_granularite(args.get("granularite"))
    n = _incompris(args, "granularite", granularite)
    if n:
        notes.append(n)
    perimetre = FA.lire_perimetre(args.get("perimetre"))
    n = _incompris(args, "perimetre", perimetre)
    if n:
        notes.append(n)
        perimetre = "enceinte"
    agregat = FA.lire_agregat(args.get("agregat"))
    n = _incompris(args, "agregat", agregat)
    if n:
        notes.append(n)
        agregat = "aucun"
    return {"heure": heure, "metrique": metrique, "granularite": granularite,
            "perimetre": perimetre, "agregat": agregat,
            "top": FA.lire_top(args.get("top")),
            "ordre": FA.lire_ordre(args.get("ordre")) if args.get("ordre") else None,
            "regrouper_par": FA.lire_regroupement(args.get("regrouper_par")),
            "notes": notes}


def _annees(args, cible):
    import alfred_frequentation as AF
    autres = AF.annees_demandees(args.get("comparer_avec"), cible)
    n_ed = AF.nombre_editions(args.get("comparer_avec"))
    if args.get("comparer_avec") and not autres and not n_ed:
        n_ed = COMPARAISON_DEFAUT
    return autres, n_ed


def _offsets(args, ref_ed, now):
    """(liste d'offsets ou None, message d'erreur ou None)."""
    jours = ref_ed["jours"] if ref_ed else []
    today = now.date()
    if args.get("jour"):
        o = FA.lire_offset(args.get("jour"), jours, today)
        if o == "hors":
            return None, "Le jour « %s » ne fait pas partie de cette édition." % args.get("jour")
        if o == "invalide":
            return None, "Jour « %s » non compris (samedi, J-1, jour de course, AAAA-MM-JJ)." \
                % args.get("jour")
        return [o], None
    if args.get("du") or args.get("au"):
        offs = [j["offset"] for j in jours if j["offset"] is not None]
        lo = FA.lire_offset(args.get("du"), jours, today) if args.get("du") else min(offs or [0])
        hi = FA.lire_offset(args.get("au"), jours, today) if args.get("au") else max(offs or [0])
        if not isinstance(lo, int) or not isinstance(hi, int):
            return None, "Période du « %s » au « %s » non comprise ou hors de l'édition." % (
                args.get("du") or "", args.get("au") or "")
        if lo > hi:
            lo, hi = hi, lo
        return list(range(lo, hi + 1)), None
    return None, None


# ---------------------------------------------------------------------------
# Textes communs
# ---------------------------------------------------------------------------

def _desc_metrique(metrique, heure=None, granularite=None):
    if metrique == "pic":
        return "pic de présents" + (" heure par heure (courbe au quart d'heure)"
                                    if granularite == "heure" else "")
    if metrique == "presents":
        return "présents à %s" % heure if heure else "présents à chaque heure pile"
    if metrique == "entrees":
        return "entrées de l'enceinte (passages valides, hors véhicules)"
    return "entrées par porte (passages valides de personnes)"


def _desc_granularite(granularite, offsets, eds):
    if granularite == "edition":
        return "sur l'édition entière"
    if granularite == "heure":
        o = offsets[0] if offsets else 0
        js = FA._jour_semaine(eds, o) if eds else None
        return "%s%s" % ((js + ", ") if js else "", FA.libelle_offset(o))
    if offsets and len(offsets) == 1:
        js = FA._jour_semaine(eds, offsets[0]) if eds else None
        return "le %s%s" % ((js + ", ") if js else "", FA.libelle_offset(offsets[0]))
    return "par jour"


def _desc_colonnes(cols):
    if len(cols) == 1:
        c = cols[0]
        return "%s (source : %s)" % (c["label"], FA.SOURCES.get(c.get("source"), c.get("source")))
    return "%s comparé à %s (alignés sur le jour de course)" % (
        cols[0]["label"], ", ".join(c["label"] for c in cols[1:]))


def _editions_sortie(cols, lignes, avec_evenement=False):
    out = []
    for c in cols:
        flags = set()
        for l in lignes:
            cell = l["cells"].get(c["label"])
            if cell:
                flags |= cell["flags"]
        if c.get("majoration"):
            flags.add("compteur_non_remis_a_zero")
        row = {"annee": c.get("annee"), "source": c.get("source"),
               "pas_mesure": c.get("pas"), "course": c.get("course"),
               "reserves": sorted(flags)}
        if c["label"] != str(c.get("annee")):
            row["label"] = c["label"]
        if avec_evenement and c.get("evenement"):
            row["evenement"] = c["evenement"]
        out.append(row)
    return out


def _resultat(vue, entete, lignes_txt, fin, metrique, granularite, unite, cols, lignes,
              ag, res, resolu, notes=None, avec_evenement=False):
    fin = list(fin)
    if notes:
        fin = list(notes) + fin
    resume = FA.assembler_resume(entete, lignes_txt, fin)
    sortie = FA.lignes_sortie(lignes, cols)
    out = {"disponible": True, "vue": vue, "resume": resume,
           "donnees": {"metrique": metrique, "granularite": granularite, "unite": unite,
                       "editions": _editions_sortie(cols, lignes, avec_evenement),
                       "lignes": sortie[:FA.LIGNES_MAX],
                       "agregat": {"valeur": ag["valeur"], "n": ag["n"]} if ag else None,
                       "reserves": [c for c, _t in res]},
           "resolu": resolu}
    if len(sortie) > FA.LIGNES_MAX:
        out["donnees"]["lignes_tronquees"] = True
    return FA.borner_resultat(out)


def _premiere(lignes, texte, cols, ag, unite, motif=None, edition=None, numeroter=False,
              prefixe_max="Plus haut : ", vide="Aucune valeur mesurée pour cette demande.",
              sujet=None):
    """PREMIERE ligne du resume = la reponse directe (le modele doit pouvoir
    repondre en la lisant seule), avec la reserve qui compte en quelques mots.
    Ordre : agregat demande > top / ordre (rang 1) > pic de l'edition > ligne
    unique > ligne la plus forte. `sujet` (evenement, mesure) en tete."""
    r = _reponse_brute(lignes, texte, cols, ag, unite, motif, edition, numeroter,
                       prefixe_max, vide)
    return "%s : %s" % (sujet, r) if sujet else r


def _reponse_brute(lignes, texte, cols, ag, unite, motif, edition, numeroter, prefixe_max, vide):
    if ag and ag.get("valeur") is not None:
        return FA.reponse(FA.texte_agregat(ag, cols, unite), lignes, cols, motif)
    if numeroter and lignes:
        return FA.reponse(texte(lignes[0]), lignes[:1], cols, motif)
    if edition:
        return FA.reponse(edition[0], edition[1], cols, motif)
    if len(lignes) == 1:
        return FA.reponse(texte(lignes[0]), lignes, cols, motif)
    best = FA.meilleure(lignes)
    if best:
        return FA.reponse(prefixe_max + FA.sans_tiret(texte(best)), [best], cols, motif)
    return vide


def _detail(lignes, texte, ag=None):
    """Lignes de detail ; une ligne unique deja donnee en reponse n'est pas
    repetee."""
    if len(lignes) == 1 and not (ag and ag.get("valeur") is not None):
        return []
    return [texte(l) for l in lignes]


def _fin_reserves(res):
    if not res:
        return []
    return ["Réserves :"] + ["- " + t for _c, t in res]


# ---------------------------------------------------------------------------
# Enceinte : un evenement
# ---------------------------------------------------------------------------

def _colonnes(db, event, eds, cible, args, cmp_event=None, cmp_eds=None):
    """(colonnes choisies, annees manquantes). Colonne = edition normalisee."""
    ed = next((e for e in eds if e["annee"] == cible), None)
    autres, n_ed = _annees(args, cible)
    choix = [ed] if ed else []
    manquantes = [] if ed else [cible]
    for y in autres:
        e = next((x for x in eds if x["annee"] == y), None)
        if e and e not in choix:
            choix.append(e)
        elif not e:
            manquantes.append(y)
    if n_ed:
        for e in eds:
            if len(choix) >= n_ed:
                break
            if e not in choix and e["annee"] < cible:
                choix.append(e)
    if not choix:
        return [], manquantes
    ref = choix[0]
    reste = sorted(choix[1:], key=lambda e: -e["annee"])
    cols = [ref] + reste
    if cmp_event:
        cols = [dict(c, label="%s %d" % (event, c["annee"])) for c in cols]
        e2 = next((x for x in cmp_eds or [] if x["annee"] == cible), None) or \
            next((x for x in cmp_eds or [] if x["annee"] < cible), None)
        if e2:
            cols.append(dict(e2, label="%s %d" % (cmp_event, e2["annee"])))
        else:
            manquantes.append("%s %d" % (cmp_event, cible))
    return cols, manquantes


def _analyse_evenement(db, event, eds, cible, p, args, now, note=None, cmp=None):
    metrique, heure = p["metrique"], p["heure"]
    notes = list(p["notes"])
    if note:
        notes.insert(0, note)
    cmp_event, cmp_eds = cmp or (None, None)
    cols, manquantes = _colonnes(db, event, eds, cible, args, cmp_event, cmp_eds)
    resolu = {"evenement": event, "annee": cible, "perimetre": "enceinte", "metrique": metrique}
    if not cols:
        dispo = ", ".join(str(e["annee"]) for e in eds) or "aucune"
        return {"disponible": True, "vue": "analyse", "trouve": False, "resolu": resolu,
                "resume": "Pas de données de fréquentation pour %s %s. Éditions disponibles : %s."
                          % (event, cible, dispo)}
    if cols[0]["annee"] != cible:
        notes.insert(0, "Pas de données pour %s %d : référence %s." % (event, cible, cols[0]["label"]))
    if manquantes:
        notes.append("Pas de données pour %s." % ", ".join(str(y) for y in manquantes))
    offsets, err = _offsets(args, cols[0], now)
    if err:
        return {"disponible": True, "vue": "analyse", "trouve": False, "resolu": resolu,
                "resume": err + " Jours de %s : %s." % (cols[0]["label"], ", ".join(
                    "%s %s" % (FA.court_offset(j["offset"]), j["date"]) for j in cols[0]["jours"]))}
    granularite = p["granularite"]
    if granularite == "semaine":
        notes.append("La semaine ne s'applique qu'au musée et aux visites libres : vue par jour.")
        granularite = "jour"
    # presents sans heure ni granularite horaire = pic du jour
    if metrique == "presents" and not heure and granularite != "heure":
        metrique = "pic"
    if metrique == "entrees" and granularite == "heure":
        p2 = dict(p, metrique="entrees_porte", regrouper_par="edition")
        notes.append("Entrées heure par heure = somme des portes de l'enceinte (passages valides).")
        return _analyse_portes(db, event, cols, cible, p2, args, now, notes, offsets, granularite)
    if metrique == "entrees_porte":
        return _analyse_portes(db, event, cols, cible, p, args, now, notes, offsets,
                               granularite or ("edition" if not offsets else "jour"))
    if not granularite:
        granularite = "jour"
    if granularite == "edition" and metrique == "presents":
        granularite = "jour"
    lignes = FA.table_enceinte(cols, metrique, granularite, offsets, heure)
    comparable, motif = True, None
    if len(cols) > 1 and metrique == "entrees":
        srcs = {c["source"] for c in cols}
        portes = {c["portes"] for c in cols if c.get("portes")}
        if len(srcs) > 1 or len(portes) > 1:
            comparable = False
            motif = ("entrees_non_comparables",
                     "Les entrées ne se comparent pas d'une édition à l'autre (sources ou nombre de "
                     "portes mesurées différents : %s) : aucun écart calculé." % ", ".join(
                         "%s %s porte(s)" % (c["label"], c.get("portes") or "?") for c in cols))
    if len(cols) > 1 and (metrique == "presents" or granularite == "heure"):
        if len({c["pas"] == "horaire" for c in cols}) > 1:
            comparable = False
            motif = ("heure_pas_different",
                     "Comparaison à heure fixe entre une série horaire et une mesure fine : "
                     "décalage possible d'une heure, aucun écart calculé.")
    toutes = list(lignes)
    # << Les jours les plus calmes >> : les jours de montage / essais (non publics)
    # gagneraient toujours ; par defaut, seuls les jours publics sont classes
    publics_seuls = None
    if p["ordre"] == "croissant" and granularite == "jour" and not offsets:
        ref = cols[0]["label"]
        np_ = [l for l in lignes if "jour_non_public" in ((l["cells"].get(ref) or {}).get("flags") or ())]
        if np_ and len(np_) < len(lignes):
            lignes = [l for l in lignes if l not in np_]
            publics_seuls = len(np_)
    lignes, ag = FA.finaliser(cols, lignes, comparable, p["top"], p["ordre"], p["agregat"])
    res = FA.reserves(cols, lignes, metrique, granularite, comparable, motif, toutes)
    if publics_seuls:
        res.append(("jours_publics_seuls",
                    "Classement des jours les plus calmes sur les jours publics seulement : %d jour(s) "
                    "de montage ou d'essais écartés (demander un jour précis pour les voir)."
                    % publics_seuls))
    unite = FA.UNITES[metrique]
    entete = "%s, %s, %s : %s, heures de Paris." % (
        event, _desc_metrique(metrique, heure, granularite),
        _desc_granularite(granularite, offsets, cols), _desc_colonnes(cols))
    txt = []
    edition = None
    if metrique == "pic" and granularite == "jour" and not offsets:
        le = FA.table_enceinte(cols, "pic", "edition")
        le, _ag = FA.finaliser(cols, le, comparable)
        res_e = FA.reserves(cols, le, "pic", "edition")
        codes = {c for c, _t in res}
        res += [r for r in res_e if r[0] not in codes]
        parts = [FA.texte_cellule(c["label"], le[0]["cells"].get(c["label"]), len(cols) > 1, True)
                 for c in cols]
        edition = ("Pic de l'édition : %s%s" % (" | ".join(parts),
                                                FA.texte_ecarts(le[0], cols[0]["label"])), le)
        txt.append("Par jour :")
    numeroter = bool(p["top"] or p["ordre"])
    for l in lignes:
        if numeroter:
            l["_numero"] = True
    texte = lambda l: FA.texte_ligne(l, cols, sans_jour=granularite == "heure")  # noqa: E731
    txt += _detail(lignes, texte, ag) if not edition else [texte(l) for l in lignes]
    a = FA.texte_agregat(ag, cols, unite)
    fin = ([a] if a and ag.get("valeur") is None else []) + _fin_reserves(res)
    sujet = event if metrique == "pic" and not cmp_event else "%s, %s" % (
        event, {"pic": "pic de présents", "presents": "présents à %s" % heure if heure
                else "présents", "entrees": "entrées"}[metrique])
    entete = _premiere(lignes, texte, cols, ag, unite, None if comparable else motif, edition,
                       numeroter, "Plus haut : ", sujet=sujet) + "\n" + entete
    resolu.update(annees=[c["label"] for c in cols], granularite=granularite,
                  jours=offsets, heure=heure, agregat=p["agregat"], top=p["top"],
                  ordre=p["ordre"], metrique=metrique)
    if cmp_event:
        resolu["comparer_evenement"] = cmp_event
    return _resultat("analyse", entete, txt, fin, metrique, granularite, unite, cols, lignes,
                     ag, res, resolu, notes, avec_evenement=bool(cmp_event))


# ---------------------------------------------------------------------------
# Entrees par porte
# ---------------------------------------------------------------------------

def _analyse_portes(db, event, cols_ed, cible, p, args, now, notes, offsets, granularite):
    regroupement = p.get("regrouper_par") or "porte"
    if granularite == "semaine":
        granularite = "jour"
    if granularite == "heure" and not offsets:
        offsets = [0]
        notes.append("Heure par heure : jour de course par défaut.")
    cols = []
    for e in cols_ed:
        data, source = portes_edition(db, event, e, offsets)
        if data is None:
            notes.append("%s : pas d'entrées par porte (seulement des passages tous sens confondus)."
                         % e["label"])
            continue
        cols.append(dict(e, portes=data, source=source,
                         pas="5min" if source == "live_controle" else "15min"))
    resolu = {"evenement": event, "annee": cible, "perimetre": "enceinte",
              "metrique": "entrees_porte", "granularite": granularite, "jours": offsets,
              "regrouper_par": regroupement}
    if not cols:
        return {"disponible": True, "vue": "portes", "trouve": False, "resolu": resolu,
                "resume": "\n".join(notes + ["Aucune entrée par porte pour %s %s." % (event, cible)])}
    lignes = FA.table_portes(cols, granularite, offsets, regroupement)
    top = p["top"] or (FA.TOP_PORTES_DEFAUT if regroupement == "porte" else None)
    motif = ("entrees_porte_non_comparables",
             "Les entrées par porte ne se comparent pas d'une édition à l'autre (portes, appareils "
             "et affectations changent) : aucun écart calculé.")
    lignes, ag = FA.finaliser(cols, lignes, len(cols) == 1, top, p["ordre"], p["agregat"],
                              tri_par_rang=regroupement == "porte")
    res = FA.reserves(cols, lignes, "entrees_porte", granularite, len(cols) == 1, motif)
    if regroupement == "porte" and len({c["source"] for c in cols}) >= 1:
        res.append(("portes_passages_valides",
                    "Entrées = passages valides de personnes (véhicules et refus exclus) ; "
                    "une porte n'a pas de sens fixe, ses sorties ne sont pas comptées ici."))
    desc = _desc_granularite(granularite, offsets, cols_ed)
    entete = "%s, %s, %s%s : %s, heures de Paris." % (
        event, "entrées par porte" if regroupement == "porte" else "entrées (somme des portes)",
        desc, (", la première" if top == 1 else ", les %d premières" % top) if top else "",
        _desc_colonnes(cols))
    sans_jour = granularite == "heure" or bool(offsets and len(offsets) == 1)
    for l in lignes:
        if regroupement == "porte":
            l["_numero"] = True
    texte = lambda l: FA.texte_ligne(l, cols, sans_jour=sans_jour)  # noqa: E731
    txt = _detail(lignes, texte, ag)
    a = FA.texte_agregat(ag, cols, "entrées")
    fin = ([a] if a and ag.get("valeur") is None else []) + _fin_reserves(res)
    entete = _premiere(lignes, texte, cols, ag, "entrées", motif if len(cols) > 1 else None,
                       None, regroupement == "porte", "Plus forte : ",
                       sujet="%s, %s" % (event, "entrées par porte" if regroupement == "porte"
                                         else "entrées")) + "\n" + entete
    resolu.update(annees=[c["label"] for c in cols], top=top)
    return _resultat("portes", entete, txt, fin, "entrees_porte", granularite, "entrées", cols,
                     lignes, ag, res, resolu, notes)


# ---------------------------------------------------------------------------
# Tous les evenements d'une annee
# ---------------------------------------------------------------------------

def _analyse_toutes(db, args, p, now):
    import alfred_frequentation as AF
    notes = list(p["notes"])
    metrique, heure = p["metrique"], p["heure"]
    if metrique == "entrees_porte":
        return {"disponible": True, "vue": "classement", "trouve": False,
                "resume": "Les entrées par porte se demandent événement par événement."}
    if metrique == "presents" and not heure:
        metrique = "pic"
    dem = AF.annees_demandees(args.get("annee"), now.year)
    annee = dem[0] if dem else now.year
    evs = evenements_annee(db, annee)
    if not evs and not dem:
        annee -= 1
        evs = evenements_annee(db, annee)
    autres, n_ed = _annees(args, annee)
    annees = [annee] + [y for y in autres if y != annee]
    if n_ed:
        annees += [annee - i for i in range(1, n_ed) if annee - i not in annees]
    cols = [{"label": str(y), "annee": y} for y in annees]
    lignes = []
    mixtes = []
    granularite = p["granularite"] or ("jour" if (args.get("jour") or heure) else "edition")
    if granularite in ("heure", "semaine"):
        notes.append("Tous les événements : comparaison sur l'édition ou un jour seulement.")
        granularite = "jour" if args.get("jour") else "edition"
    for ev in evs:
        try:
            eds = editions_evenement(db, ev, annee)
        except Exception:
            logger.warning("frequentation_analyse : %s illisible", ev, exc_info=True)
            continue
        par_annee = {e["annee"]: e for e in eds}
        ref = par_annee.get(annee)
        if not ref:
            continue
        off = None
        if granularite == "jour":
            off = FA.lire_offset(args.get("jour") or "jour de course", ref["jours"], now.date())
            if not isinstance(off, int):
                continue
        cells = {}
        pas = set()
        for c in cols:
            e = par_annee.get(c["annee"])
            cells[c["label"]] = (FA.cellule(e, metrique, off, heure) if e
                                 else {"v": None, "motif": "hors_edition", "flags": set()})
            if e and cells[c["label"]].get("v") is not None:
                pas.add(e["pas"] == "horaire")
        if len(pas) > 1:
            mixtes.append(ev)
            if metrique == "presents":
                for x in cells.values():
                    x["flags"].add("heure_pas_different")
        if any(x.get("v") is not None for x in cells.values()):
            lignes.append({"cle": {"evenement": ev, "offset": off}, "cells": cells})
    comparable = not (metrique == "entrees" and len(cols) > 1)
    motif = ("entrees_non_comparables", "Les entrées ne se comparent pas d'une édition à l'autre "
                                        "(sources et portes changent) : aucun écart calculé.")
    toutes = list(lignes)
    lignes, ag = FA.finaliser(cols, lignes, comparable, p["top"], p["ordre"] or "decroissant",
                              p["agregat"], tri_par_rang=True)
    res = FA.reserves(cols, lignes, metrique, granularite, comparable, motif, toutes)
    if mixtes:
        res.append(("pas_mesure_different",
                    "Pas de mesure différent entre années (%s : série horaire contre mesure fine) : "
                    "heures à ±1 h près, pic horaire 1 à 3 %% plus bas%s." % (
                        ", ".join(mixtes),
                        " ; présents à heure fixe : aucun écart calculé" if metrique == "presents"
                        else "")))
    res.append(("evenements_heterogenes",
                "Événements de formats différents (durée, portes, jauge) : un classement, pas une "
                "comparaison de foule à périmètre égal."))
    unite = FA.UNITES[metrique]
    meme_jour = len({l["cle"].get("offset") for l in lignes}) == 1
    if granularite == "edition":
        quand = "sur l'édition entière"
    elif lignes and meme_jour:
        quand = "au %s" % FA.libelle_offset(lignes[0]["cle"]["offset"])
    else:
        quand = "le jour « %s » de chaque événement" % (args.get("jour") or "jour de course")
    entete = "Classement des événements %d, %s %s%s, heures de Paris :" % (
        annee, _desc_metrique(metrique, heure), quand,
        (" (comparé à %s)" % ", ".join(c["label"] for c in cols[1:])) if len(cols) > 1 else "")
    for l in lignes:
        l["_numero"] = True
    texte = lambda l: FA.texte_ligne(  # noqa: E731
        l, cols, avec_date=granularite == "edition", sans_jour=granularite == "jour" and meme_jour)
    txt = _detail(lignes, texte, ag)
    a = FA.texte_agregat(ag, cols, unite)
    fin = ([a] if a and ag.get("valeur") is None else []) + _fin_reserves(res)
    entete = _premiere(lignes, texte, cols, ag, unite, None if comparable else motif, None, True,
                       vide="Aucun événement mesuré en %d." % annee,
                       sujet="Événements %d, %s" % (annee, _desc_metrique(metrique, heure))
                       ) + "\n" + entete
    resolu = {"evenement": "toutes", "annee": annee, "annees": annees, "perimetre": "enceinte",
              "metrique": metrique, "granularite": granularite, "heure": heure,
              "top": p["top"], "ordre": p["ordre"] or "decroissant", "agregat": p["agregat"]}
    return _resultat("classement", entete, txt, fin, metrique, granularite, unite, cols, lignes,
                     ag, res, resolu, notes)


# ---------------------------------------------------------------------------
# Musee et visites libres
# ---------------------------------------------------------------------------

def _analyse_musee(db, args, p, now):
    perimetre = p["perimetre"]
    notes = list(p["notes"])
    metrique = p["metrique"]
    if metrique in ("entrees_porte", "entrees") or not args.get("metrique"):
        # Sans metrique dite : les visiteurs (entrees), chiffre suivi du musee
        metrique = "entrees"
    if metrique == "presents":
        if perimetre == "musee":
            notes.append("Musée : compteur d'entrée seule, pas de présents ; visiteurs donnés.")
            metrique = "entrees"
        else:
            notes.append("Visites libres : présents au maximum de la journée donnés (pas à heure fixe).")
            metrique = "pic"
    granularite = p["granularite"] or "jour"
    today = now.date()
    col = "musee_jours" if perimetre == "musee" else "musee_site_jours"
    d_jour = FA.lire_date(args.get("jour"), today) if args.get("jour") else None
    if args.get("jour") and not d_jour:
        return {"disponible": True, "vue": perimetre, "trouve": False,
                "resume": "Jour « %s » non compris (aujourd'hui, hier, samedi, AAAA-MM-JJ, 03/10)."
                          % args.get("jour")}
    du = FA.lire_date(args.get("du"), today) if args.get("du") else None
    au = FA.lire_date(args.get("au"), today) if args.get("au") else None
    if granularite == "heure":
        dates = [d_jour or au or today]
    elif d_jour and not (du or au):
        dates = [d_jour]
    else:
        au = au or today
        if not du:
            if granularite == "semaine":
                du = FA.lundi(au) - timedelta(days=21)
            elif granularite == "edition":
                premier = db[col].find_one({}, {"_id": 1}, sort=[("_id", 1)])
                du = FA._date((premier or {}).get("_id")) or au - timedelta(days=29)
            else:
                du = au - timedelta(days=6)
        if du > au:
            du, au = au, du
        if (au - du).days > 399:          # borne AVANT de construire la liste
            du = au - timedelta(days=399)
        dates = [du + timedelta(days=i) for i in range((au - du).days + 1)]
    ref_annee = dates[-1].year
    autres, n_ed = _annees(args, ref_annee)
    annees = [ref_annee] + [y for y in autres if y != ref_annee]
    if n_ed:
        annees += [ref_annee - i for i in range(1, n_ed) if ref_annee - i not in annees]
    cols = [{"label": str(y), "annee": y, "delta": y - ref_annee, "source": perimetre}
            for y in annees]
    voulues = {FA.decaler_annee(d, c["delta"]).isoformat() for d in dates for c in cols}
    docs = {}
    for d in db[col].find({"_id": {"$in": sorted(voulues)}}):
        docs[str(d.get("_id"))] = d
        d.setdefault("date", str(d.get("_id")))
    for d in docs.values():
        if d.get("date") == today.isoformat():
            d["_releve"] = _paris_hhmm(d.get("dernier_releve"))
    lignes = FA.table_musee(cols, perimetre, metrique, granularite, dates, docs, today)
    for l in lignes:
        for c in l["cells"].values():
            if c and c.get("date") == today.isoformat():
                c["releve"] = (docs.get(today.isoformat()) or {}).get("_releve")
    toutes = list(lignes)
    lignes, ag = FA.finaliser(cols, lignes, True, p["top"], p["ordre"], p["agregat"])
    res = FA.reserves(cols, lignes, metrique, granularite, toutes=toutes)
    premier = db[col].find_one({}, {"_id": 1}, sort=[("_id", 1)])
    if premier and any(c["delta"] < 0 for c in cols):
        res.append(("historique_court", "Données %s depuis le %s seulement : rien avant." % (
            "du musée" if perimetre == "musee" else "des visites libres",
            FA.jour_fr(FA._date(premier["_id"])))))
    if perimetre == "visites_libres":
        res.append(("visites_libres_perimetre",
                    "Visites libres : comptées seulement les jours publics hors épreuve, sur les "
                    "tripodes choisis (le personnel qui y passe est compté aussi)."))
    nom = "Musée des 24 Heures" if perimetre == "musee" else "Site, visites libres"
    if perimetre == "musee":
        desc = "visiteurs" if metrique == "entrees" else "heure la plus chargée (visiteurs entrés dans l'heure)"
        unite = "visiteurs"
    else:
        desc = "entrées" if metrique == "entrees" else "présents au maximum"
        unite = "entrées" if metrique == "entrees" else "personnes présentes"
    if granularite == "heure":
        quand = "heure par heure le %s" % FA.jour_fr(dates[0])
        desc = "entrées" if perimetre == "visites_libres" else "visiteurs"
    elif len(dates) == 1:
        quand = "le %s" % FA.jour_fr(dates[0])
    else:
        quand = "%s, du %s au %s" % ({"jour": "par jour", "semaine": "par semaine",
                                       "edition": "sur la période"}.get(granularite, ""),
                                      FA.jour_fr(dates[0], False), FA.jour_fr(dates[-1]))
    entete = "%s, %s %s%s, heures de Paris :" % (
        nom, desc, quand, (" (comparé à %s)" % ", ".join(c["label"] for c in cols[1:]))
        if len(cols) > 1 else "")
    numeroter = bool(p["top"] or p["ordre"])
    for l in lignes:
        if numeroter:
            l["_numero"] = True
    texte = lambda l: FA.texte_ligne(  # noqa: E731
        l, cols, musee=True, avec_date=granularite in ("semaine", "edition") and metrique == "pic")
    txt = _detail(lignes, texte, ag)
    a = FA.texte_agregat(ag, cols, unite)
    fin = ([a] if a and ag.get("valeur") is None else []) + _fin_reserves(res)
    plus = {"semaine": "Semaine la plus forte : ", "heure": "Heure la plus chargée : ",
            "jour": "Jour le plus fort : "}.get(granularite, "Plus haut : ")
    entete = _premiere(lignes, texte, cols, ag, unite, None, None, numeroter, plus,
                       sujet="%s, %s" % (nom, desc)) + "\n" + entete
    resolu = {"perimetre": perimetre, "metrique": metrique, "granularite": granularite,
              "du": dates[0].isoformat(), "au": dates[-1].isoformat(), "annees": annees,
              "agregat": p["agregat"], "top": p["top"], "ordre": p["ordre"]}
    return _resultat(perimetre, entete, txt, fin, metrique, granularite, unite, cols, lignes,
                     ag, res, resolu, notes)


# ---------------------------------------------------------------------------
# Outil
# ---------------------------------------------------------------------------

def t_frequentation_analyse(db, args, ctx, now=None):
    args = args or {}
    now = _now(now)
    p = lire_parametres(args, now)
    if p["metrique"] == "billets":
        return {"disponible": False, "vue": "indisponible",
                "resume": "Les ventes de billets ne sont pas encore disponibles dans cet outil : "
                          "le dire, ne rien estimer."}
    if p["perimetre"] in ("musee", "visites_libres"):
        return _analyse_musee(db, args, p, now)
    if _est_toutes(args.get("evenement")):
        return _analyse_toutes(db, args, p, now)

    import alfred_frequentation as AF
    event, annee_ctx, note, cands = AF.resoudre_evenement(db, args, ctx, now)
    if not event:
        if cands:
            return {"disponible": True, "trouve": False, "candidats": cands,
                    "resume": "Plusieurs événements correspondent à « %s » : %s. Demander lequel."
                              % (args.get("evenement"), ", ".join(cands))}
        return {"disponible": False, "trouve": False,
                "resume": "Événement « %s » inconnu de Cockpit." % (args.get("evenement") or "")}
    ref = annee_ctx or now.year
    eds = editions_evenement(db, event, max(ref, now.year))
    if not eds:
        return {"disponible": True, "trouve": False, "resolu": {"evenement": event},
                "resume": "Aucune donnée de fréquentation pour %s (ni archive du contrôle d'accès, "
                          "ni import des scans) : le dire, ne rien estimer." % event}
    dispo = [e["annee"] for e in eds]
    demandees = AF.annees_demandees(args.get("annee"), ref)
    if demandees:
        cible = demandees[0]
        if demandees[1:] and not args.get("comparer_avec"):
            args = dict(args, comparer_avec=" ".join(str(y) for y in demandees[1:]))
    elif annee_ctx and annee_ctx in dispo:
        cible = annee_ctx
    else:
        cible = dispo[0]
    cmp = None
    if args.get("comparer_evenement"):
        ev2, c2 = AE.resoudre_nom(db, args.get("comparer_evenement"))
        if not ev2:
            return {"disponible": True, "trouve": False, "candidats": c2 or [],
                    "resume": ("Plusieurs événements correspondent à « %s » : %s. Demander lequel."
                               % (args.get("comparer_evenement"), ", ".join(c2)))
                    if c2 else "Événement « %s » inconnu de Cockpit." % args.get("comparer_evenement")}
        if ev2 != event:
            cmp = (ev2, editions_evenement(db, ev2, max(cible, now.year)))
    return _analyse_evenement(db, event, eds, cible, p, args, now, note, cmp)
