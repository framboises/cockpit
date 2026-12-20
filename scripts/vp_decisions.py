"""Importe des decisions EN PROPOSITION dans le module videoprotection.

    python scripts/vp_decisions.py <fichier.json> [--apply]

Le fichier (hors depot) porte : exclusions d'appareils, remplacements
(travaux termines ou prevus, lignes 2025 remplacees), sorts des lignes 2025
sans correspondance, rapprochements, unite de compte, et pour les reponses
qui corrigent une proposition precedente :
  retraits            propositions remplacees (passees "rejetee", gardees)
  retraits_par_motif  [{"type", "motif_commence", "site"?, "motif"}] : toutes
                       les propositions de ce type et de ce motif (d'un site)
  rapprochements      {"ligne", "vue" (nom exact) | "appareil[_commence]",
                       "canal"} ou {"ligne", "liberer": true} (ligne a decider)
  exclusions_unitaires {"motif_commence"} : exclusions a confirmer une par une
  campagne            [{"chemin", "valeur", "provenance", "etat"?}] : champ repris
                       (etat : a_confirmer par defaut, confirme, a_fournir)
                       "a confirmer" (jamais un champ deja confirme)
  exploitants         [{"appareil", "motif"}] : exploitant a confirmer (entite
                       proposee "a confirmer", bloquante jusqu'a validation)
  emplacements        [{"appareil", "valeur" (interieure|exterieure), "motif"}] :
                       emplacement PROPOSE (a confirmer, jamais valide ici ;
                       le Cerfa ne compte que les valeurs validees)
  declaration_precedente {"date", "interieures", "exterieures", "voie_publique",
                       "total", "provenance"} : chiffres de la declaration
                       precedente, affiches a cote de ceux du module (jamais
                       repris dans le Cerfa)
  reparer_doublons_2025 : true -> lignes 2025 a ID en double
Chaque nom d'appareil doit designer UN appareil hors piste, sinon rien n'est
ecrit.

Rejouable : une decision identique deja presente (proposee, validee ou
rejetee) n'est jamais recreee ; un rapprochement decide par une personne
n'est jamais modifie. Sans --apply : affiche seulement ce qui serait fait.
"""
import argparse
import json
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from videoprotection import imports as I  # noqa: E402
from videoprotection import modele as M  # noqa: E402
from videoprotection import rubriques as R  # noqa: E402
from videoprotection import store as S  # noqa: E402

QUI = "Import des decisions (script)"


class Refus(Exception):
    pass


def resoudre(apps, nom=None, commence=None):
    if nom is not None:
        tr = [a for a in apps.values() if a["nom"] == nom]
    else:
        tr = [a for a in apps.values() if a["nom"].startswith(commence)]
    if len(tr) != 1:
        raise Refus("Appareil %r : %d correspondance(s)" % (nom or commence + "*", len(tr)))
    return tr[0]


def cle_identite(doc):
    """Ce qui fait qu'une proposition est LA MEME (idempotence)."""
    t = doc["type"]
    if t == "exclusion":
        return {"type": t, "camera_id": doc["camera_id"], "motif": doc["motif"]}
    if t == "remplacement":
        return {"type": t, "camera_id": doc["camera_id"], "travaux": doc["travaux"], "lignes": doc["lignes"]}
    if t == "remplacement_libre":
        return {"type": t, "devis": doc["devis"]}
    if t == "exploitant":
        return {"type": t, "camera_id": doc["camera_id"], "motif": doc["motif"]}
    if t == "emplacement":
        return {"type": t, "camera_id": doc["camera_id"], "valeur": doc["valeur"]}
    return {"type": t, "ligne": doc["ligne"], "sort": doc["sort"]}


def preparer(d, src):
    vues = [v for v in S.lire_vues(d) if not v["piste"]]
    apps = {}
    for v in vues:
        a = apps.setdefault(v["camera_id"], {"id": v["camera_id"], "nom": v["appareil"], "site": v["site"], "cles": []})
        a["cles"].append(v)
    lignes = {ln["id"] for ln in S.lignes_2025(d)}
    rapp = list(d["vp_rapprochement"].find({}))
    vers_app = {}
    app_de = {v["cle"]: v["camera_id"] for v in vues}
    for r in rapp:
        if r.get("ligne") is not None and r.get("vue_cle") in app_de and r.get("decision") != "rejete":
            vers_app.setdefault(app_de[r["vue_cle"]], set()).add(r["ligne"])
    source = src.get("source", "")
    ops = []
    for e in src.get("exclusions") or []:
        if e.get("regex"):
            rx = re.compile(e["regex"])
            cibles = [a for a in apps.values() if rx.search(a["nom"]) and (not e.get("site") or a["site"] == e["site"])]
        else:
            cibles = [resoudre(apps, e["appareil"])]
        for a in cibles:
            ops.append({"type": "exclusion", "camera_id": a["id"], "appareil": a["nom"],
                        "motif": e["motif"], "source": e.get("source", source)})
    for r in src.get("remplacements") or []:
        if r["travaux"] not in M.TRAVAUX:
            raise Refus("Travaux inconnus : %r" % r["travaux"])
        a = resoudre(apps, r.get("appareil"), r.get("appareil_commence"))
        lg = sorted(set(r.get("lignes") or []) | vers_app.get(a["id"], set()))
        inconnues = [x for x in lg if x not in lignes]
        if inconnues:
            raise Refus("Lignes 2025 inconnues : %s" % inconnues)
        ops.append({"type": "remplacement", "camera_id": a["id"], "appareil": a["nom"], "travaux": r["travaux"],
                    "date": r.get("date"), "lignes": lg, "source": r.get("source", source), "note": r.get("note", "")})
    for e in src.get("exploitants") or []:
        a = resoudre(apps, e.get("appareil"), e.get("appareil_commence"))
        ops.append({"type": "exploitant", "camera_id": a["id"], "appareil": a["nom"], "motif": e["motif"],
                    "source": e.get("source", source)})
    for e in src.get("emplacements") or []:
        if e.get("valeur") not in M.EMPLACEMENTS:
            raise Refus("Emplacement inconnu : %r" % e)
        a = resoudre(apps, e.get("appareil"), e.get("appareil_commence"))
        ops.append({"type": "emplacement", "camera_id": a["id"], "appareil": a["nom"], "valeur": e["valeur"],
                    "motif": e.get("motif", ""), "source": e.get("source", source)})
    for r in src.get("remplacements_non_rapproches") or []:
        ops.append({"type": "remplacement_libre", "devis": r["devis"], "note": r.get("note", ""),
                    "source": r.get("source", source)})
    for s in src.get("sorts") or []:
        if s["sort"] not in M.SORTS_2025 or s["ligne"] not in lignes:
            raise Refus("Sort invalide : %r" % s)
        ops.append({"type": "sort_2025", "ligne": s["ligne"], "sort": s["sort"], "ref": s.get("ref", ""),
                    "note": s.get("note", ""), "source": s.get("source", source)})
    retraits = []
    for x in src.get("retraits") or []:
        q = {"type": x["type"], "etat": "propose"}
        if x.get("appareil"):
            q["camera_id"] = resoudre(apps, x["appareil"])["id"]
        for k in ("ligne", "devis", "sort"):
            if k in x:
                q[k] = x[k]
        trouves = list(d["vp_decisions"].find(q))
        if len(trouves) > 1:
            raise Refus("Retrait ambigu : %r (%d propositions)" % (x, len(trouves)))
        retraits.append((x, trouves[0] if trouves else None))
    # Retraits en nombre : propositions d'un type dont le motif commence par...,
    # limitees aux appareils d'un site (ex. anciennes cameras du musee remises
    # dans le perimetre musee le 20/12/2026)
    for x in src.get("retraits_par_motif") or []:
        site_ids = {a["id"] for a in apps.values() if not x.get("site") or a["site"] == x["site"]}
        q = {"type": x["type"], "etat": "propose", "motif": {"$regex": "^" + re.escape(x["motif_commence"])}}
        for doc in d["vp_decisions"].find(q):
            if doc.get("camera_id") in site_ids:
                retraits.append((x, doc))
    rapps = []
    par_ligne = {r.get("ligne"): r for r in rapp}
    for x in src.get("rapprochements") or []:
        r = par_ligne.get(x["ligne"])
        if r is None:
            raise Refus("Ligne 2025 sans rapprochement : %r" % x)
        if x.get("liberer"):
            rapps.append((r, None, x.get("source", source), x.get("note", "")))
            continue
        if x.get("vue"):
            tr = [v for v in vues if v["nom"] == x["vue"]]
            if len(tr) != 1:
                raise Refus("Vue %r : %d correspondance(s)" % (x["vue"], len(tr)))
            vue = tr[0]
        else:
            a = resoudre(apps, x.get("appareil"), x.get("appareil_commence"))
            vue = next((v for v in a["cles"] if v["canal"] == x.get("canal", 1)), None)
        if vue is None:
            raise Refus("Rapprochement impossible : %r" % x)
        rapps.append((r, vue, x.get("source", src.get("source_rapprochements", source)), x.get("note", "")))
    champs = []
    for c in src.get("campagne") or []:
        if c["chemin"] not in R.CHAMPS:
            raise Refus("Champ de campagne inconnu : %r" % c["chemin"])
        etat = c.get("etat", "a_confirmer")
        if etat not in ("a_confirmer", "confirme", "a_fournir"):
            raise Refus("Etat inconnu pour %s : %r" % (c["chemin"], etat))
        champs.append((c["chemin"], R.convertir(c["chemin"], c["valeur"]), c.get("provenance", source), etat))
    return ops, retraits, rapps, champs


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("fichier")
    a.add_argument("--apply", action="store_true")
    o = a.parse_args()
    with open(o.fichier, encoding="utf-8") as f:
        src = json.load(f)
    d = S.db()
    print("Base :", S.nom_base())
    camp = S.campagne_courante(d)
    if S.verrouillee(camp):
        sys.exit("Refus : la campagne courante est verrouillee")
    if src.get("reparer_doublons_2025"):
        for t in I.reparer_doublons_2025(d, QUI, appliquer=o.apply):
            print(" - doublon 2025 :", t)
    try:
        ops, retraits, rapps, champs = preparer(d, src)
    except Refus as e:
        sys.exit("Refus, rien n'est ecrit : %s" % e)
    quand = S.maintenant()
    n = {"cree": 0, "deja": 0, "retrait": 0}
    for x, doc in retraits:
        print(" - retrait %-18s %s" % (x["type"], ("%s (%s)" % (doc.get("appareil") or doc.get("devis") or doc.get("ligne"),
                                                                  x.get("motif", ""))) if doc else "deja retire ou absent"))
        if doc:
            n["retrait"] += 1
            if o.apply:
                d["vp_decisions"].update_one({"_id": doc["_id"], "etat": "propose"}, {"$set": {
                    "etat": "rejete", "valide_par": QUI, "valide_le": quand, "rejet_motif": x.get("motif", "")}})
    for doc in ops:
        deja = d["vp_decisions"].find_one(cle_identite(doc))
        print(" - %-18s %-45s %s" % (doc["type"], doc.get("appareil") or doc.get("devis") or "ligne %s" % doc.get("ligne"),
                                     "(deja presente : %s)" % deja["etat"] if deja else
                                     doc.get("motif") or doc.get("sort") or "%s %s" % (doc.get("travaux"), doc.get("lignes"))))
        if deja:
            n["deja"] += 1
            continue
        n["cree"] += 1
        if o.apply:
            d["vp_decisions"].insert_one(dict(doc, _id=str(uuid.uuid4()), etat="propose", cree_le=quand, cree_par=QUI))
    u = src.get("exclusions_unitaires") or {}
    if u.get("motif_commence"):
        q = {"type": "exclusion", "motif": {"$regex": "^" + re.escape(u["motif_commence"])}, "unitaire": {"$ne": True}}
        nb = d["vp_decisions"].count_documents(q)
        print(" - exclusions a confirmer une par une : %d" % nb)
        if o.apply:
            d["vp_decisions"].update_many(q, {"$set": {"unitaire": True}})
    nr = 0
    for r, vue, source, note in rapps:
        cible = vue["nom"] if vue else "a decider (aucune vue)"
        if (vue and r.get("vue_cle") == vue["cle"]) or (not vue and r.get("vue_cle") is None
                                                       and str(r.get("statut", "")).startswith("A decider")):
            print(" - rapprochement ligne %s -> %s (deja en place)" % (r["ligne"], cible))
            continue
        libre = r.get("decision") is None
        print(" - rapprochement ligne %s -> %s%s" % (r["ligne"], cible, "" if libre else " (decide par une personne : ignore)"))
        if libre and o.apply:
            d["vp_rapprochement"].update_one({"_id": r["_id"], "decision": None}, {"$set": {
                "vue_cle": vue["cle"] if vue else None,
                "statut": ("Indication : %s" % source) if vue else ("A decider : %s" % source),
                "source": "decision", "propose_le": quand, "note": note,
                "vue_cle_avant": r.get("vue_cle")}})
        nr += libre
    for chemin, valeur, prov, voulu in champs:
        cur = R.lire(camp.get("donnees") or {}, chemin)
        etat = (camp.get("etats") or {}).get(chemin)
        bloque = etat == "confirme" and not R.vide(cur)
        print(" - campagne %s = %r%s" % (chemin, valeur, " (deja confirme : ignore)" if bloque else " (%s)" % voulu))
        if o.apply and not bloque:
            etats = {k: v for k, v in (camp.get("etats") or {}).items() if isinstance(v, str)}
            provs = {k: v for k, v in (camp.get("provenance") or {}).items() if isinstance(v, str)}
            etats[chemin], provs[chemin] = voulu, prov
            d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"donnees." + chemin: valeur, "etats": etats,
                                                                       "provenance": provs}})
            camp = S.campagne_courante(d)
            S.audit(d, QUI, "campagne_champ", cible=camp["_id"], avant=cur, apres=valeur,
                    detail={"chemin": chemin, "etat": "a_confirmer"})
    dp = src.get("declaration_precedente")
    if dp:
        cles = ("interieures", "exterieures", "voie_publique")
        if not all(isinstance(dp.get(k), int) and dp[k] >= 0 for k in cles) or dp.get("total") != sum(dp[k] for k in cles):
            sys.exit("Refus, declaration precedente incoherente : %r" % dp)
        aut = S.autorisation_courante(d) or {}
        print(" - declaration precedente du %s : %s" % (dp.get("date"), ", ".join("%s %s" % (k, dp[k]) for k in cles + ("total",))))
        if o.apply and aut and aut.get("declaration_precedente") != dp:
            d["vp_autorisations"].update_one({"_id": aut["_id"]}, {"$set": {"declaration_precedente": dp}})
            S.audit(d, QUI, "declaration_precedente", cible=aut["_id"], avant=aut.get("declaration_precedente"), apres=dp)
    if src.get("unite_compte") in M.UNITES:
        print(" - unite de compte : %s" % src["unite_compte"])
        if o.apply:
            d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"unite_compte": src["unite_compte"]}})
    print("Decisions : %d nouvelle(s), %d deja presente(s), %d retrait(s) ; rapprochements : %d" % (
        n["cree"], n["deja"], n["retrait"], nr))
    if not o.apply:
        print("A blanc : rien n'est ecrit (--apply).")
        return
    S.audit(d, QUI, "decisions_import", detail={"fichier": os.path.basename(o.fichier), "crees": n["cree"],
                                                 "retraits": n["retrait"], "rapprochements": nr,
                                                 "unite": src.get("unite_compte")})
    S.synchroniser(d, QUI)
    print("Enregistre.")


if __name__ == "__main__":
    main()
