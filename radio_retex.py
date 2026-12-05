"""Section radio du RETEX de fin d'edition (purge ici, bloc et section en Task 8)."""


def purge_retex_radio(db, event, year, now):
    """Marque `dataset.blocs.radio` purge et vide `section_radio` des RETEX de l'epreuve.

    Ne touche que les documents qui portent deja un bloc radio ou une section
    radio (jamais de bloc invente dans un ancien RETEX). Rend le nombre de
    documents modifies.
    """
    years = [year]
    try:
        years.append(str(int(year)))
        years.append(int(year))
    except (TypeError, ValueError):
        pass
    flt = {
        "event": event,
        "year": {"$in": years},
        "$or": [{"dataset.blocs.radio": {"$exists": True}},
                {"section_radio": {"$ne": None, "$exists": True}}],
    }
    res = db["edition_retex"].update_many(flt, {"$set": {
        "dataset.blocs.radio": {"statut": "purge", "purge_le": now},
        "section_radio": None}})
    return res.modified_count
