"""Les 17 rubriques de saisie de la campagne (cahier des charges, 4.4).

Chaque champ designe un chemin de `vp_campagnes.donnees` (le format de
donnees_initiales.json, lu tel quel par le remplisseur du Cerfa : aucune
donnee n'est saisie deux fois). Types : t texte, l texte long, e entier,
d date (AAAA-MM-JJ), b oui / non / inconnu, c choix, f finalites.
`cerfa` : rubrique du Cerfa 13806*04 ; `ref` : fondement de la piece du
dossier (tableau du cahier des charges, section 6). Les textes de loi
eux-memes ne sont pas recopies ici.

Etat d'un champ (vp_campagnes.etats, cles plates) : a_confirmer (repris),
confirme, a_fournir, calcule.
"""
import re
from datetime import date

from . import cerfa_13806 as C

NATURES = {"nouveau": "Nouvelle autorisation", "modification": "Modification", "renouvellement": "Renouvellement"}
ETATS_CHAMP = {"a_confirmer": "Repris, a confirmer", "confirme": "Confirme", "a_fournir": "A fournir",
               "calcule": "Calcule par le module"}


def _c(chemin, libelle, typ="t", **k):
    return dict(k, chemin=chemin, libelle=libelle, type=typ)


RUBRIQUES = [
    {"id": "nature", "titre": "Nature de la demande", "cerfa": "1", "ref": "", "champs": [
        _c("nature", "Type de demande", "c", options=NATURES),
        _c("numero_dossier", "Numero de dossier (arrete de base)", aide="Obligatoire pour une modification ou un renouvellement"),
        _c("departement", "Departement"),
        _c("rapport_presentation.objet", "Motif de la demande", "l"),
        _c("rapport_presentation.changements", "Resume des changements", "l"),
    ]},
    {"id": "declarant", "titre": "Declarant et responsable", "cerfa": "2", "ref": "", "champs": [
        _c("declarant.nom", "Nom"), _c("declarant.prenom", "Prénom"), _c("declarant.fonction", "Fonction"),
        _c("declarant.raison_sociale", "Raison sociale exacte"), _c("declarant.sigle", "Sigle"),
        _c("declarant.activite", "Activite"), _c("declarant.siret", "SIRET"),
        _c("declarant.voie", "Adresse"), _c("declarant.code_postal", "Code postal"), _c("declarant.commune", "Commune"),
        _c("declarant.telephone", "Téléphone"), _c("declarant.mail", "Courriel"),
        _c("contact_forces.nom", "Contact des forces de l'ordre"), _c("contact_forces.telephone", "Telephone du contact"),
        _c("fonction_signataire", "Fonction habilitant a signer"),
        _c("personne_privee", "Personne morale de droit prive", "b"),
    ]},
    {"id": "site", "titre": "Site et risques", "cerfa": "2 et 3", "ref": "R. 252-3 1°", "champs": [
        _c("horaires", "Horaires d'ouverture"),
        _c("site.voie", "Adresse du site"), _c("site.code_postal", "Code postal"), _c("site.commune", "Commune"),
        _c("rapport_presentation.activite", "Activité et fréquentation", "l"),
        _c("risques", "Risques (texte du Cerfa)", "l"),
        _c("rapport_presentation.risques", "Risques (rapport de presentation)", "l",
           aide="Obligatoire : description des risques auxquels le systeme repond"),
        _c("rapport_presentation.faits_constates", "Faits constates par annee", "l",
           aide="Facultatif. Chiffres agreges et anonymes : importez un tableau (mois, secteur, type de fait, nombre) "
                "plus bas"),
    ]},
    {"id": "finalites", "titre": "Finalites", "cerfa": "3", "ref": "R. 252-3 1°", "champs": [
        _c("finalites", "Finalites cochees", "f"),
        _c("finalite_autre", "Autre finalite (precision)"),
        _c("rapport_presentation.finalite", "Finalite (rapport de presentation)", "l"),
    ]},
    {"id": "localisation", "titre": "Localisation et nombre de cameras", "cerfa": "4", "ref": "R. 252-3 2° et 3°", "champs": [
        _c("superficie", "Superficie (rubrique 4-1)"),
    ], "note": "Rubrique 4-1 : nombres CALCULES depuis les cameras validees (jamais saisis). La rubrique 4-2 "
               "(perimetre videoprotege dessine sur carte) arrive avec les plans (lot 3)."},
    {"id": "technique", "titre": "Caractéristiques techniques", "cerfa": "5", "ref": "R. 252-3 5°", "champs": [
        _c("technique.description", "Description du système", "l"), _c("technique.vms", "Logiciel de gestion (VMS)"),
        _c("technique.stockage", "Serveurs et stockage", "l"), _c("technique.chiffrement", "Chiffrement"),
        _c("technique.synchronisation_horaire", "Synchronisation horaire"), _c("technique.liaison_4g", "Liaison 4G", "l"),
        _c("retransmission.active", "Retransmission des images", "b"),
        _c("retransmission.temps_reel", "En temps réel", "b"), _c("retransmission.differe", "En différé", "b"),
        _c("retransmission.destinataires", "Destinataires", "l"),
        _c("rapport_presentation.usage", "Usage des images", "l"),
    ]},
    {"id": "conservation", "titre": "Conservation", "cerfa": "5", "ref": "R. 252-3 8°", "champs": [
        _c("conservation_jours", "Durée de conservation (jours, 0 à 30)", "e", min=0, max=30),
        _c("conservation_justification", "Justification de la duree", "l", requis=True),
    ]},
    {"id": "installateur", "titre": "Installateur et maintenance", "cerfa": "5", "ref": "R. 252-3 9° et 11°", "champs": [
        _c("installateur.nom", "Société"), _c("installateur.contact", "Contact"), _c("installateur.adresse", "Adresse"),
        _c("installateur.siren", "SIREN"), _c("installateur.siret", "SIRET"), _c("installateur.telephone", "Téléphone"),
        _c("installateur.certifie", "Installateur certifié", "b"),
        _c("installateur.numero", "Numéro de certification", aide="\"Certifie\" sans numero est une erreur"),
        _c("installateur.date_certification", "Date de certification", "d"),
        _c("installateur.attestation", "Attestation de conformité remise", "b"),
        _c("maintenance.societe", "Mainteneur"), _c("maintenance.contact", "Contact du mainteneur"),
        _c("maintenance.contrat", "Contrat de maintenance / sous-traitance"),
    ]},
    {"id": "personnes", "titre": "Personnes habilitees", "cerfa": "6", "ref": "Cerfa rubrique 6, R. 253-3", "champs": [
        _c("delegataire", "Une personne releve d'une societe delegataire", "b"),
    ], "liste": "personnes"},
    {"id": "exploitation", "titre": "Lieu d'exploitation", "cerfa": "7", "ref": "R. 252-3 6°", "champs": [
        _c("exploitation.service", "Service (PC video)"), _c("exploitation.personne", "Personne responsable"),
        _c("exploitation.voie", "Adresse"), _c("exploitation.code_postal", "Code postal"),
        _c("exploitation.commune", "Commune"), _c("exploitation.acces", "Acces au PC video", "l"),
        _c("exploitation.postes_deportes", "Postes deportes", "l"),
    ]},
    {"id": "securite", "titre": "Securite", "cerfa": "8", "ref": "R. 252-3 6°", "champs": [
        _c("securite.acces_poste", "Contrôle d'accès au poste", "l"),
        _c("securite.sauvegarde", "Protection des enregistrements", "l"),
        _c("securite.destruction", "Destruction automatique", "l"),
        _c("securite.comptes_nominatifs", "Comptes nominatifs", "l"), _c("securite.mfa", "Authentification forte (MFA)", "l"),
        _c("securite.incidents", "Gestion des incidents", "l"),
    ]},
    {"id": "affichage", "titre": "Information du public", "cerfa": "9", "ref": "R. 252-3 7°, R. 253-6", "champs": [
        _c("affichage.nombre", "Nombre d'affiches", "e", min=0), _c("affichage.lieux", "Emplacements", "l"),
        _c("affichage.modele", "Modele d'affiche"), _c("affichage.page_web", "Page web d'information"),
    ]},
    {"id": "droit_acces", "titre": "Droit d'acces", "cerfa": "10", "ref": "R. 252-3 10°", "champs": [
        _c("droit_acces.service", "Service"), _c("droit_acces.nom", "Nom"), _c("droit_acces.prenom", "Prénom"),
        _c("droit_acces.fonction", "Fonction"), _c("droit_acces.telephone", "Téléphone"),
        _c("droit_acces.mail", "Courriel"), _c("droit_acces.voie", "Adresse"),
        _c("droit_acces.code_postal", "Code postal"), _c("droit_acces.commune", "Commune"),
        _c("droit_acces.procedure", "Procédure", "l"), _c("droit_acces.delai", "Délai de réponse"),
    ], "note": "Une seule valeur alimente l'affiche, le Cerfa et l'AIPD."},
    {"id": "aipd", "titre": "AIPD", "cerfa": "", "ref": "RGPD art. 35", "champs": [
        _c("aipd.date", "Date", "d"), _c("aipd.version", "Version"), _c("aipd.avis_dpo", "Avis du DPO", "l"),
    ]},
    {"id": "cse", "titre": "CSE et salaries", "cerfa": "", "ref": "", "champs": [
        _c("cse.date_information", "Information du CSE", "d"), _c("cse.date_consultation", "Consultation du CSE", "d"),
        _c("cse.date_information_salaries", "Information individuelle des salaries", "d"),
    ]},
    {"id": "epreuves", "titre": "Epreuves et masques", "cerfa": "", "ref": "Piece 18", "champs": [], "liste": "epreuves"},
    {"id": "pieces", "titre": "Pieces jointes", "cerfa": "", "ref": "", "champs": [], "liste": "documents"},
]
PAR_ID = {r["id"]: r for r in RUBRIQUES}
CHAMPS = {c["chemin"]: dict(c, rubrique=r["id"]) for r in RUBRIQUES for c in r["champs"]}
# "Rubrique N" des controles du Cerfa -> rubrique de saisie
CERFA_VERS = {"1": "nature", "2": "declarant", "3": "finalites", "4": "localisation", "4-1": "localisation",
              "4-2": "localisation", "5": "installateur", "6": "personnes", "8": "securite", "9": "affichage",
              "10": "droit_acces"}

# Libelles du Cerfa 13806*04, rubrique 3 b (texte officiel)
LIBELLES_FINALITES = {
    "batiments_publics": "Protection des bâtiments et installations publics et de leurs abords",
    "terrorisme": "Prévention d'actes de terrorisme",
    "defense_nationale": "Sauvegarde des installations utiles à la défense nationale",
    "risques_naturels": "Prévention des risques naturels ou technologiques",
    "flux_transport": "Régulation des flux de transport",
    "secours_incendie": "Secours aux personnes et défense contre l'incendie",
    "infractions_circulation": "Constatation des infractions aux règles de la circulation",
    "parcs_attraction": "Sécurité des installations accueillant du public dans les parcs d'attraction",
    "lieux_exposes_voie_publique": "Prévention des atteintes à la sécurité des personnes et des biens dans des lieux "
                                   "particulièrement exposés à des risques d'agression et de vol ou de trafic de stupéfiant",
    "fraudes_douanieres": "Prévention des fraudes douanières (article 414 du code des douanes)",
    "assurance_vehicules": "Obligation d'être couvert par une assurance pour faire circuler un véhicule terrestre à moteur",
    "abandon_dechets": "Prévention et constatation des infractions relatives à l'abandon d'ordures, de déchets, de "
                       "matériaux ou d'autres objets",
    "lieux_ouverts_public": "Prévention des atteintes à la sécurité des personnes et des biens dans des lieux et "
                            "établissements ouverts au public particulièrement exposés à des risques d'agression ou de vol",
    "abords_immediats_terrorisme": "Protection des abords immédiats des bâtiments et des installations de lieux et "
                                   "établissements relevant d'une personne morale de droit privé exposés à des actes de "
                                   "terrorisme",
    "abords_commercants": "Protection des abords immédiats des bâtiments et des installations des commerçants dans des "
                          "lieux exposés à des risques d'agression et de vol",
    "autre": "Autre",
}
FINALITES = {k: {"libelle": LIBELLES_FINALITES.get(k, k.replace("_", " ").capitalize()), "personne_privee": v[2]}
             for k, v in C.FINALITES.items()}
COLLECTIF_RE = re.compile(r"\b(agents?|equipes?|personnels?|interimaires?|societes?|services?|tous|groupes?|ensemble|"
                          r"collectif|salaries)\b")


def lire(d, chemin):
    for k in chemin.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return d


def vide(v):
    return v is None or v == "" or v == []


def etat_de(etats, chemin, valeur):
    e = (etats or {}).get(chemin)
    if e in ETATS_CHAMP:
        return e
    return "a_fournir" if vide(valeur) else "a_confirmer"


class Invalide(ValueError):
    pass


def convertir(chemin, brut):
    """Valeur saisie -> valeur stockee (ou Invalide)."""
    c = CHAMPS.get(chemin)
    if not c:
        raise Invalide("Champ inconnu")
    t = c["type"]
    if t == "b":
        if brut in (True, "true", "oui"):
            return True
        if brut in (False, "false", "non"):
            return False
        if brut in (None, "", "inconnu"):
            return None
        raise Invalide("Oui, non ou inconnu")
    if t == "e":
        if brut in (None, ""):
            return None
        try:
            n = int(str(brut).strip())
        except ValueError:
            raise Invalide("Nombre entier attendu")
        if ("min" in c and n < c["min"]) or ("max" in c and n > c["max"]):
            raise Invalide("Entre %s et %s" % (c.get("min", "-"), c.get("max", "-")))
        return n
    if t == "d":
        s = str(brut or "").strip()
        if not s:
            return ""
        try:
            date.fromisoformat(s)
        except ValueError:
            raise Invalide("Date AAAA-MM-JJ attendue")
        return s
    if t == "c":
        if brut in (None, ""):
            return ""
        if brut not in c["options"]:
            raise Invalide("Choix inconnu")
        return brut
    if t == "f":
        vals = brut if isinstance(brut, list) else []
        if any(v not in FINALITES for v in vals):
            raise Invalide("Finalite inconnue")
        return [v for v in FINALITES if v in vals]
    s = str(brut if brut is not None else "").strip()
    if len(s) > (6000 if t == "l" else 400):
        raise Invalide("Texte trop long")
    return s


def avancement(donnees, etats):
    """{rubrique: {total, faits}} ; fait = confirme ou calcule."""
    out = {}
    for r in RUBRIQUES:
        tot = faits = 0
        for c in r["champs"]:
            tot += 1
            faits += etat_de(etats, c["chemin"], lire(donnees, c["chemin"])) in ("confirme", "calcule")
        out[r["id"]] = {"total": tot, "faits": faits}
    return out


# ---------------------------------------------------------------- personnes et epreuves
CHAMPS_PERSONNE = ("nom", "prenom", "fonction", "employeur", "direct", "enregistrements", "export",
                   "date_habilitation", "date_formation", "carte_professionnelle", "carte_echeance", "note")


def verifier_personne(p):
    """Une habilitation est nominative : nom, prenom, fonction, employeur ;
    une ligne collective (agents, interimaires...) est refusee."""
    err = []
    for k in ("nom", "prenom", "fonction", "employeur"):
        if not str(p.get(k) or "").strip():
            err.append("%s obligatoire" % k)
    from .modele import sans_accent
    if COLLECTIF_RE.search(sans_accent("%s %s" % (p.get("nom") or "", p.get("prenom") or ""))):
        err.append("Ligne collective refusee : une ligne par personne")
    for k in ("date_habilitation", "date_formation", "carte_echeance"):
        if p.get(k):
            try:
                date.fromisoformat(p[k])
            except ValueError:
                err.append("%s : date AAAA-MM-JJ attendue" % k)
    return err


CHAMPS_EPREUVE = ("nom", "debut", "fin", "debut_demasquage", "fin_demasquage", "note")
JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def verifier_epreuve(e, annee_min=None):
    """-> (bloquants, avertissements)"""
    err, av = [], []
    if not str(e.get("nom") or "").strip():
        err.append("Nom obligatoire")
    dts = {}
    for k in ("debut", "fin", "debut_demasquage", "fin_demasquage"):
        if e.get(k):
            try:
                dts[k] = date.fromisoformat(e[k])
            except ValueError:
                err.append("%s : date AAAA-MM-JJ attendue" % k)
    if "debut" not in dts or "fin" not in dts:
        err.append("Dates de l'epreuve absentes")
    elif dts["fin"] < dts["debut"]:
        err.append("Fin avant le debut")
    elif annee_min and dts["debut"].year < annee_min:
        err.append("Epreuve hors periode (annee %s, attendue a partir de %s)" % (dts["debut"].year, annee_min))
    if ("debut_demasquage" in dts) != ("fin_demasquage" in dts):
        err.append("Periode de demasquage incomplete")
    elif "debut_demasquage" in dts:
        if dts["fin_demasquage"] < dts["debut_demasquage"]:
            err.append("Demasquage : fin avant le debut")
        if "debut" in dts and "fin" in dts and (dts["debut_demasquage"] < dts["debut"] or dts["fin_demasquage"] > dts["fin"]):
            av.append("Demasquage en dehors des dates de l'epreuve")
    return err, av
