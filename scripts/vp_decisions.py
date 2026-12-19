"""Importe des decisions EN PROPOSITION dans le module videoprotection.

    python scripts/vp_decisions.py <fichier.json> [--apply]

Le fichier (hors depot) porte : exclusions d'appareils, remplacements
(travaux termines ou prevus, lignes 2025 remplacees), sorts des lignes 2025
sans correspondance, rapprochements, unite de compte. Chaque nom d'appareil
doit designer UN appareil hors piste, sinon rien n'est ecrit.

Rejouable : une decision deja presente (proposee, validee ou rejetee) n'est
jamais remplacee ; un rapprochement n'est pose que sur une ligne sans vue et
sans decision. Sans --apply : affiche seulement ce qui serait fait.
"""
import argparse
import json
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from videoprotection import modele as M  # noqa: E402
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
    ops = []          # (description, fonction)
    for e in src.get("exclusions") or []:
        if e.get("regex"):
            rx = re.compile(e["regex"])
            cibles = [a for a in apps.values() if rx.search(a["nom"]) and (not e.get("site") or a["site"] == e["site"])]
        else:
            cibles = [resoudre(apps, e["appareil"])]
        for a in cibles:
            ops.append(("exclusion", {"type": "exclusion", "camera_id": a["id"], "appareil": a["nom"],
                                      "motif": e["motif"], "source": e.get("source", source)}))
    for r in src.get("remplacements") or []:
        if r["travaux"] not in M.TRAVAUX:
            raise Refus("Travaux inconnus : %r" % r["travaux"])
        a = resoudre(apps, r["appareil"])
        lg = sorted(set(r.get("lignes") or []) | vers_app.get(a["id"], set()))
        inconnues = [x for x in lg if x not in lignes]
        if inconnues:
            raise Refus("Lignes 2025 inconnues : %s" % inconnues)
        ops.append(("remplacement", {"type": "remplacement", "camera_id": a["id"], "appareil": a["nom"],
                                     "travaux": r["travaux"], "date": r.get("date"), "lignes": lg,
                                     "source": r.get("source", source), "note": r.get("note", "")}))
    for r in src.get("remplacements_non_rapproches") or []:
        ops.append(("remplacement_libre", {"type": "remplacement_libre", "devis": r["devis"], "note": r.get("note", ""),
                                           "source": r.get("source", source)}))
    for s in src.get("sorts") or []:
        if s["sort"] not in M.SORTS_2025 or s["ligne"] not in lignes:
            raise Refus("Sort invalide : %r" % s)
        ops.append(("sort_2025", {"type": "sort_2025", "ligne": s["ligne"], "sort": s["sort"],
                                  "ref": s.get("ref", ""), "note": s.get("note", ""),
                                  "source": s.get("source", source)}))
    rapps = []
    par_ligne = {r.get("ligne"): r for r in rapp}
    for x in src.get("rapprochements") or []:
        a = resoudre(apps, x.get("appareil"), x.get("appareil_commence"))
        vue = next((v for v in a["cles"] if v["canal"] == x.get("canal", 1)), None)
        r = par_ligne.get(x["ligne"])
        if vue is None or r is None:
            raise Refus("Rapprochement impossible : %r" % x)
        rapps.append((r, vue, x.get("source", src.get("source_rapprochements", source))))
    return ops, rapps


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("fichier")
    a.add_argument("--apply", action="store_true")
    o = a.parse_args()
    with open(o.fichier, encoding="utf-8") as f:
        src = json.load(f)
    d = S.db()
    print("Base :", S.nom_base())
    try:
        ops, rapps = preparer(d, src)
    except Refus as e:
        sys.exit("Refus, rien n'est ecrit : %s" % e)
    quand = S.maintenant()
    n = {"cree": 0, "deja": 0}
    for typ, doc in ops:
        cle = {"type": typ}
        for k in ("camera_id", "ligne", "devis"):
            if k in doc:
                cle[k] = doc[k]
                break
        deja = d["vp_decisions"].find_one(cle)
        print(" - %-12s %-45s %s" % (typ, doc.get("appareil") or doc.get("devis") or "ligne %s" % doc.get("ligne"),
                                    "(deja presente : %s)" % deja["etat"] if deja else doc.get("motif") or doc.get("sort") or doc.get("travaux")))
        if deja:
            n["deja"] += 1
            continue
        n["cree"] += 1
        if o.apply:
            d["vp_decisions"].insert_one(dict(doc, _id=str(uuid.uuid4()), etat="propose", cree_le=quand, cree_par=QUI))
    nr = 0
    for r, vue, source in rapps:
        libre = not r.get("vue_cle") and not r.get("decision")
        print(" - rapprochement ligne %s -> %s%s" % (r["ligne"], vue["nom"], "" if libre else " (ligne deja traitee : ignore)"))
        if libre and o.apply:
            d["vp_rapprochement"].update_one({"_id": r["_id"], "vue_cle": None, "decision": None}, {"$set": {
                "vue_cle": vue["cle"], "statut": "Indication : %s" % source, "source": "decision", "propose_le": quand}})
        nr += libre
    if src.get("unite_compte") in M.UNITES:
        print(" - unite de compte : %s" % src["unite_compte"])
        if o.apply:
            camp = S.campagne_courante(d)
            d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"unite_compte": src["unite_compte"]}})
    print("Decisions : %d nouvelle(s), %d deja presente(s) ; rapprochements : %d" % (n["cree"], n["deja"], nr))
    if not o.apply:
        print("A blanc : rien n'est ecrit (--apply).")
        return
    S.audit(d, QUI, "decisions_import", detail={"fichier": os.path.basename(o.fichier), "crees": n["cree"],
                                                 "rapprochements": nr, "unite": src.get("unite_compte")})
    S.synchroniser(d, QUI)
    print("Enregistre.")


if __name__ == "__main__":
    main()
