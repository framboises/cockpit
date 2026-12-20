"""Renseigne des champs de la campagne en cours du module videoprotection.

    python scripts/vp_campagne.py --set chemin=valeur [--set ...] --etat ETAT [--note TEXTE] [--apply]

  chemin : champ des donnees du Cerfa, ex. installateur.siret
  valeur : JSON si possible (null, true, 12), sinon texte
  ETAT   : a_confirmer | confirme | a_fournir
  --note : provenance enregistree pour chaque champ
Sans --apply : affiche seulement le changement prevu. Chaque ecriture est
tracee dans vp_audit. Base : voir videoprotection/store.nom_base.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from videoprotection import store as S  # noqa: E402

ETATS = {"a_confirmer", "confirme", "a_fournir"}


def valeur(brut):
    try:
        return json.loads(brut)
    except ValueError:
        return brut


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--set", action="append", required=True, dest="champs")
    a.add_argument("--etat", required=True, choices=sorted(ETATS))
    a.add_argument("--note", default="")
    a.add_argument("--apply", action="store_true")
    o = a.parse_args()
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        sys.exit("Aucune campagne")
    print("Base :", S.nom_base(), "| campagne :", camp.get("nom"))
    # etats et provenance : cles PLATES ("installateur.certifie"), jamais de sous-objet
    etats = {k: v for k, v in (camp.get("etats") or {}).items() if isinstance(v, str)}
    prov = {k: v for k, v in (camp.get("provenance") or {}).items() if isinstance(v, str)}
    sets = {}
    for c in o.champs:
        chemin, _, brut = c.partition("=")
        if not chemin or chemin.startswith(("_", "cameras")) or not all(p.isidentifier() for p in chemin.split(".")):
            sys.exit("Chemin refuse : %s" % chemin)
        v = valeur(brut)
        cur = camp.get("donnees") or {}
        for p in chemin.split("."):
            cur = cur.get(p) if isinstance(cur, dict) else None
        print(" - %s : %r -> %r (%s, avant : %s)" % (chemin, cur, v, o.etat, etats.get(chemin)))
        sets["donnees." + chemin] = v
        etats[chemin] = o.etat
        if o.note:
            prov[chemin] = o.note
    sets["etats"] = etats
    sets["provenance"] = prov
    if not o.apply:
        print("A blanc : rien n'est ecrit (--apply).")
        return
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": sets})
    S.audit(d, "Script vp_campagne", "campagne_champs", cible=camp["_id"],
            detail={"champs": {k: v for k, v in sets.items() if k.startswith("donnees.")}, "etat": o.etat})
    print("Enregistre.")


if __name__ == "__main__":
    main()
