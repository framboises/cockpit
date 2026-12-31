"""Les deux chiffres de la SAISON sur le tableau de bord de la montre :
visiteurs en visite libre sur le site, entrees du musee.

Aucun calcul ici : tout vient de `musee.build_state`, la source du bloc Musee
de l'accueil. SAISON existe une fois par annee civile et `event_courant` rend
l'annee en cours : rien a reconfigurer au 1er janvier.
"""

import event_courant
import musee


def bloc(db, direct, event, now_utc):
    """Le bloc `sa` du payload, ou None hors SAISON.

    `direct` : un comptage d'epreuve est en cours. Il garde l'ecran, sauf s'il
    est lui-meme range sous SAISON. Un evenement epingle mais clos ne compte
    pas : la montre resterait sur le pic d'une epreuve passee toute l'annee.
    """
    if direct and not event_courant.is_saison(event):
        return None
    courant, annee = event_courant.current_event(db, now_utc)
    if not event_courant.is_saison(courant):
        return None
    etat = musee.build_state(db, now_utc)
    if not etat.get("configure") or not etat.get("enabled"):
        return None
    site = etat.get("site") or {}
    visible = bool(site.get("visible"))
    ages = [a for a in (etat.get("age_releve_s"),
                        site.get("age_releve_s") if visible else None) if a is not None]
    return {
        "n": "SAISON %02d" % (int(annee) % 100),
        # Entrees du musee aujourd'hui. None sans donnee, jamais 0 invente.
        "v": etat.get("visiteurs"),
        "vp": 1 if etat.get("releve_perime") else 0,
        # Visites libres : absentes de l'ecran les jours ou il n'y en a pas.
        "s": 1 if visible else 0,
        "p": site.get("presents") if visible else None,
        "e": site.get("entrees") if visible else None,
        "pp": 1 if visible and site.get("releve_perime") else 0,
        # Comptage commence en cours de journee : l'heure de depart se dit.
        "d": etat.get("partiel_depuis") or (site.get("partiel_depuis") if visible else None),
        "t": int(now_utc.timestamp()) - max(ages) if ages else None,
    }
