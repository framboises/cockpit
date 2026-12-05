"""Etape 4 : rattachement des echanges radio aux fiches de main courante, avec comptage.

Une fiche est rapprochee des messages dans la fenetre [-45 min ; +10 min]
autour de sa saisie, par mots en commun ponderes (un mot frequent pese peu).
Ancres retenues : score >= 1.0, 3 au plus, hors MED SPEC ; chaque ancre
amene la conversation de son canal de -90 s a +120 s ; 15 echanges au plus
par fiche.
"""
import collections
import re
from datetime import datetime, timedelta

from .commun import channel_excluded, dt_message, log, norm, tx_id

FENETRE_AVANT_MIN, FENETRE_APRES_MIN = 45, 10
SCORE_CANDIDAT, SCORE_ANCRE = 0.6, 1.0
ANCRES_MAX, LIENS_MAX = 3, 15
CONTEXTE_AVANT_S, CONTEXTE_APRES_S = 90, 120
STOP = set(("pour avec dans plus sans mais donc vous nous elle elles sont tout tous fait faire bien merci alors "
            "voila cette etre avoir niveau demande quand comme parce aussi depuis encore apres avant peut entre "
            "leur leurs place mise").split())


def mots(texte):
    return {w for w in re.findall(r"[a-z0-9]{3,}", norm(texte))
            if (w not in STOP and not w.isdigit()) or re.fullmatch(r"[a-z]\d+[a-z]?|\d+[a-z]", w)}


def charger_fiches(db, epreuve, annee, dates, prefixe_categorie="PCO"):
    q = {"event": epreuve, "year": int(annee), "date_local": {"$in": sorted(dates)}}
    if prefixe_categorie:
        q["category"] = {"$regex": "^" + re.escape(prefixe_categorie)}
    proj = {"date_local": 1, "time_local": 1, "category": 1, "text_full": 1, "content_category": 1}
    return list(db["pcorg"].find(q, proj).sort("ts", 1))


def croiser(messages, fiches):
    radio = [m for m in messages if m.get("texte_corrige")]
    for m in radio:
        m["_dt"], m["_mots"] = dt_message(m), mots(m["texte_corrige"])
    df = collections.Counter(w for m in radio for w in m["_mots"])
    res = []
    for f in fiches:
        fdt = datetime.strptime(f["date_local"] + " " + (f.get("time_local") or "00:00:00")[:8], "%Y-%m-%d %H:%M:%S")
        cc = f.get("content_category") or {}
        fm = mots((f.get("text_full") or "") + " " + str(cc.get("appelant") or ""))
        cands = []
        for m in radio:
            ecart = (m["_dt"] - fdt).total_seconds() / 60
            if -FENETRE_AVANT_MIN <= ecart <= FENETRE_APRES_MIN:
                commun = fm & m["_mots"]
                score = sum(1 / (1 + df[w] / 50) for w in commun)
                if score >= SCORE_CANDIDAT:
                    cands.append((score, ecart, m, sorted(commun)))
        cands.sort(key=lambda c: -c[0])
        res.append({
            "fiche_id": f["_id"], "date": f["date_local"], "heure": (f.get("time_local") or "")[:8],
            "categorie": f.get("category"), "sous_classification": cc.get("sous_classification"),
            "texte": f.get("text_full") or "", "nb_radio": len(cands),
            "premier_appel_min": round(min(c[1] for c in cands[:5]), 1) if cands else None,
            "radio": [{"score": round(s, 2), "ecart_min": round(e, 1), "canal": m["canal"], "heure": m["heure"],
                       "date": m["date"], "fichier": m["fichier"], "statut": m.get("statut"),
                       "texte": m["texte_corrige"], "mots": c} for s, e, m, c in cands[:8]],
        })
    return res


def choisir_liens(croisement, messages, annee):
    """liens {fiche_id: [{tx_id, score, ecart_min}]} et echanges utilises {tx_id: message}."""
    par_canal = collections.defaultdict(list)
    par_fichier = {}
    for m in messages:
        if m.get("statut") == "ok" and m.get("texte_corrige") and not channel_excluded(m["canal"]):
            par_canal[m["canal"]].append(m)
            par_fichier[m["fichier"]] = m
    for v in par_canal.values():
        v.sort(key=dt_message)
    liens, utilises = {}, {}
    for x in croisement:
        ancres = [a for a in x["radio"] if a["score"] >= SCORE_ANCRE and not channel_excluded(a["canal"])
                  and a["fichier"] in par_fichier][:ANCRES_MAX]
        if not ancres:
            continue
        fdt = datetime.strptime(x["date"] + " " + x["heure"], "%Y-%m-%d %H:%M:%S")
        choix = {}
        for a in ancres:
            am = par_fichier[a["fichier"]]
            adt = dt_message(am)
            for m in par_canal[am["canal"]]:
                mdt = dt_message(m)
                if adt - timedelta(seconds=CONTEXTE_AVANT_S) <= mdt <= adt + timedelta(seconds=CONTEXTE_APRES_S):
                    k = tx_id(m["fichier"], annee)
                    est_ancre = m["fichier"] == a["fichier"]
                    if k not in choix or est_ancre:
                        choix[k] = {"tx_id": k, "score": a["score"] if est_ancre else None,
                                    "ecart_min": round((mdt - fdt).total_seconds() / 60, 1)}
                    utilises[k] = m
        lst = sorted(choix.values(), key=lambda l: l["ecart_min"])[:LIENS_MAX]
        if lst:
            liens[x["fiche_id"]] = lst
    gardes = {l["tx_id"] for v in liens.values() for l in v}
    utilises = {k: m for k, m in utilises.items() if k in gardes}
    return liens, utilises


def comptage(croisement, liens, utilises):
    avec = [x for x in croisement if x["nb_radio"]]
    delais = sorted(-x["premier_appel_min"] for x in avec
                    if x["premier_appel_min"] is not None and x["premier_appel_min"] < 0)
    c = {
        "fiches_total": len(croisement),
        "fiches_avec_echange_proche": len(avec),
        "fiches_rattachees": len(liens),
        "fiches_sans_radio": len(croisement) - len(liens),
        "echanges_rattaches": len(utilises),
        "liens": sum(len(v) for v in liens.values()),
        "delai_appel_fiche_median_min": round(delais[len(delais) // 2], 1) if delais else None,
        "delai_appel_fiche_p75_min": round(delais[int(len(delais) * .75)], 1) if delais else None,
        "echanges_par_canal": dict(collections.Counter(m["canal"] for m in utilises.values()).most_common()),
        "fiches_rattachees_par_categorie": dict(collections.Counter(
            x["categorie"] for x in croisement if x["fiche_id"] in liens).most_common()),
    }
    log(f"Rattachement : {c['fiches_rattachees']}/{c['fiches_total']} fiches rattachees, "
        f"{c['echanges_rattaches']} echanges, delai appel -> fiche median {c['delai_appel_fiche_median_min']} min")
    return c
