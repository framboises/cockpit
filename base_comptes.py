"""Base MongoDB des comptes du portail TITAN Home, en lecture seule.

`users`, `applications`, `home_jetons_revoques` et `home_afficheurs` appartiennent au portail. MONGO_DB_COMPTES nomme
la base qui les porte ; absente, elles sont dans la base commune (homev2, docs/exploitation/13_base_portail.md).
Une variable de production est ignoree par une base de developpement ou de test : elles gardent leurs propres comptes.
"""
import os


def _famille(nom):
    for prefixe in ("titan_test", "titan_dev"):
        if nom.startswith(prefixe):
            return prefixe
    return "production"


def base_comptes(db):
    """Base des comptes qui correspond a la base commune `db` (la meme si rien n'est configure)."""
    nom = (os.getenv("MONGO_DB_COMPTES") or "").strip()
    if not nom or nom == db.name or _famille(nom) != _famille(db.name):
        return db
    return db.client[nom]
