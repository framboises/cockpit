"""Copie de travail du module videoprotection (docs/claude/videoprotection.md).

    python scripts/vp_copie_test.py [--base titan_vp_test] [--rafraichir]

Copie en LECTURE SEULE depuis la base de production (`titan`) les deux
sources dont le module a besoin, vers une base de test dediee :
  - cockpit_cameras : fiches des appareils, SANS identifiants (profil,
    utilisateur, tout champ de mot de passe ou de secret) ;
  - cameras         : couche GPS des cameras (positions).
Aucune camera n'est contactee. Jamais de mongorestore --drop.

Garde-fous :
  - la base cible ne peut pas etre `titan` ni `titan_dev` ;
  - une base cible deja existante est refusee, sauf --rafraichir, qui ne
    remplace QUE ces deux copies et ne touche jamais aux collections vp_*.
"""
import argparse
import os
import re
import sys

from pymongo import MongoClient

SOURCE = "titan"
INTERDITES = {"titan", "titan_dev", "admin", "local", "config"}
COPIES = ("cockpit_cameras", "cameras")
# Champs retires de chaque fiche : identifiants et tout ce qui y ressemble
SECRET_RE = re.compile(r"pass|secret|cred|token|user|login|key", re.I)


def nettoyer(doc):
    """Fiche camera sans identifiants (recursif sur les sous-documents)."""
    if isinstance(doc, dict):
        return {k: nettoyer(v) for k, v in doc.items() if k == "_id" or not SECRET_RE.search(k)}
    if isinstance(doc, list):
        return [nettoyer(v) for v in doc]
    return doc


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--base", default="titan_vp_test")
    a.add_argument("--rafraichir", action="store_true")
    o = a.parse_args()
    if o.base in INTERDITES or not re.fullmatch(r"titan_vp_[a-z0-9_]+", o.base):
        sys.exit("Base cible refusee : %s (attendu titan_vp_...)" % o.base)
    client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
    if o.base in client.list_database_names() and not o.rafraichir:
        sys.exit("La base %s existe deja : rien n'est copie (--rafraichir pour remplacer les seules copies)." % o.base)
    src, dst = client[SOURCE], client[o.base]
    for nom in COPIES:
        docs = [nettoyer(d) for d in src[nom].find({})]
        restants = sorted({k for d in docs for k in d if SECRET_RE.search(k)})
        if restants:
            sys.exit("Champs sensibles restants dans %s : %s" % (nom, restants))
        dst[nom].delete_many({})
        if docs:
            dst[nom].insert_many(docs)
        print("%-16s %4d documents copies" % (nom, len(docs)))
    if dst["cockpit_cameras"].count_documents({"credential_profile_id": {"$exists": True}}):
        sys.exit("Verification : identifiants encore presents")
    print("Base %s prete (identifiants retires)." % o.base)


if __name__ == "__main__":
    main()
