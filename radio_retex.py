"""Section radio du RETEX de fin d'edition (purge ici, bloc et section en Task 8)."""


def retex_a_purger(event, year):
    """Filtre des edition_retex de l'epreuve dont la radio reste a purger.

    Annee en int ou str ; seuls les documents qui portent un bloc radio non
    deja purge, ou une section radio non nulle (jamais de bloc invente).
    """
    years = [year]
    try:
        years = [int(year), str(int(year))]
    except (TypeError, ValueError):
        pass
    return {
        "event": event,
        "year": {"$in": years},
        "$or": [
            {"dataset.blocs.radio": {"$exists": True},
             "dataset.blocs.radio.statut": {"$ne": "purge"}},
            {"section_radio": {"$ne": None, "$exists": True}},
        ],
    }


def purge_retex_radio(db, event, year, now):
    """Marque `dataset.blocs.radio` purge et vide `section_radio` des RETEX de l'epreuve.

    Les documents deja purges sont ignores (purge_le conserve). Rend le nombre
    de documents modifies.
    """
    res = db["edition_retex"].update_many(retex_a_purger(event, year), {"$set": {
        "dataset.blocs.radio": {"statut": "purge", "purge_le": now},
        "section_radio": None}})
    return res.modified_count
