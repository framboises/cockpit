"""Liste nominative des acces au module videoprotection (vp_roles).

    python scripts/vp_roles.py                         (affiche la liste et les dernieres consultations)
    python scripts/vp_roles.py --fichier roles.json [--apply]
    python scripts/vp_roles.py --retirer courriel [--apply]

roles.json (hors depot) : {"source": "...", "acces": [{"email": "...",
"roles": ["lecture", "saisie", "dpo", "signataire"], "motif": "..."}]}

Refus par defaut : seule une personne de la liste ouvre la page, les plans
et les pieces ; etre admin de Cockpit ne suffit pas. Rejouable : une ligne
deja identique n'est pas reecrite. Chaque changement est trace dans
vp_audit. Sans --apply : affiche seulement le changement prevu.
Base : voir videoprotection/store.nom_base (titan si TITAN_ENV=prod).
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from videoprotection import store as S  # noqa: E402

QUI = "Liste des acces (script)"
COURRIEL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--fichier")
    a.add_argument("--retirer")
    a.add_argument("--apply", action="store_true")
    o = a.parse_args()
    d = S.db()
    print("Base :", S.nom_base())
    if o.fichier:
        with open(o.fichier, encoding="utf-8") as f:
            src = json.load(f)
        for x in src.get("acces") or []:
            email = str(x.get("email") or "").strip().lower()
            roles = sorted(set(x.get("roles") or []))
            if not COURRIEL.match(email) or not roles or set(roles) - set(S.ROLES):
                sys.exit("Refus, rien n'est ecrit : ligne invalide %r" % x)
        for x in src["acces"]:
            email, roles = x["email"].strip().lower(), sorted(set(x["roles"]))
            cur = d["vp_roles"].find_one({"email": email}) or {}
            if sorted(cur.get("roles") or []) == roles:
                print(" - %s : %s (deja en place)" % (email, ", ".join(roles)))
                continue
            print(" - %s : %s -> %s" % (email, ", ".join(cur.get("roles") or []) or "aucun", ", ".join(roles)))
            if o.apply:
                d["vp_roles"].update_one({"email": email}, {"$set": {
                    "email": email, "roles": roles, "motif": x.get("motif") or src.get("source") or "",
                    "modifie_le": S.maintenant(), "modifie_par": QUI}}, upsert=True)
                S.audit(d, QUI, "role_modifie", cible=email, avant=cur.get("roles"), apres=roles,
                        detail={"fichier": os.path.basename(o.fichier)})
    elif o.retirer:
        email = o.retirer.strip().lower()
        cur = d["vp_roles"].find_one({"email": email})
        print(" - retrait de %s (%s)" % (email, "present" if cur else "absent de la liste"))
        if o.apply and cur:
            d["vp_roles"].delete_one({"email": email})
            S.audit(d, QUI, "role_retire", cible=email, avant=cur.get("roles"))
    else:
        for x in d["vp_roles"].find({}, sort=[("email", 1)]):
            print(" - %-40s %s" % (x["email"], ", ".join(x.get("roles") or [])))
        print("Dernieres consultations et refus :")
        for x in d["vp_audit"].find({"action": {"$in": ["consultation", "acces_refuse"]}}, sort=[("at", -1)], limit=20):
            print("   %s %-13s %-30s %s" % (x.get("at"), x["action"], (x.get("detail") or {}).get("email", ""),
                                         x.get("cible")))
        return
    if not o.apply:
        print("A blanc : rien n'est ecrit (--apply).")


if __name__ == "__main__":
    main()
