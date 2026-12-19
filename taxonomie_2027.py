"""Taxonomie 2027 des fiches PC Organisation / PC Securite.

Reference : docs/taxonomie-pcorg-2027.md. En vigueur a l'arret de Vision /
Prysm et de la synchro SQL (01/02/2027).

Module pur (ni Flask ni Mongo) :
  - LISTES : categories et sous-classifications cibles (une seule profondeur) ;
  - classify(fiche) : nouvelle categorie + sous-classification d'une fiche
    existante, d'apres son ancien libelle quand il suffit, sinon d'apres son
    texte (regles par mots-cles, deterministes).

Utilise par scripts/migrate_taxonomie_2027.py.
"""
import re
import unicodedata

import pcorg_labels as PL

AUTRE = "Autre"

LISTES = {
    "PCO.Secours": [
        "Malaise", "Blessure / chute", "Autre secours à personne",
        "Incendie / départ de feu", "Accident de circulation",
        "Fuite / inondation", "Levée de doute",
    ],
    "PCO.Securite": [
        "Vol", "Dégradation", "Intrusion", "Fraude accréditation / billet",
        "Drone non autorisé", "Autre acte de malveillance", "Agression",
        "Altercation / rixe", "Port d'arme / objet dangereux",
        "Incivilité / comportement", "Ivresse / stupéfiants", "Nuisances sonores",
        "Non-respect de la réglementation", "Colis ou objet suspect",
        "Enfant / personne perdue", AUTRE,
    ],
    "PCO.Flux": [
        "Congestion piétons", "Congestion véhicules", "Évacuation de foule",
        "Ouverture de porte supplémentaire", "Parking complet / sorties saturées",
        "Régulation manuelle", "Renfort filtrage / contrôle d'accès",
        "Déviation / balisage", "Passage piéton à sécuriser", "Stationnement gênant",
        "Obstacle / gêne sur voirie", "Voie de secours encombrée",
    ],
    "PCO.Technique": [
        "Électricité", "Sanitaire", "Fluides / eau", "Propreté / déchets",
        "Logistique", "Barriérage / clôture / portail", "Signalétique",
        "Informatique & télécoms", "Contrôle d'accès", "Bungalow / structure",
        "Serrurerie", "Mécanique / dépannage", "Voirie / terrain", AUTRE,
    ],
    "PCO.Information": [
        "Ouverture / fermeture", "Prise de poste / relève", "Accès / autorisation",
        "Billetterie / accréditation", "Parking / capacité",
        "Point de situation / consigne", "Objet trouvé / perdu",
        "Renseignement / riverain", AUTRE,
    ],
    "PCS.Secours": [
        "Secours à personne", "Incendie / alarme feu", "Accueil des secours", AUTRE,
    ],
    "PCS.Surete": [
        "Ronde", "Accès", "Alarme intrusion / levée de doute",
        "Prestataire / entreprise extérieure", "Fermeture, clés et cadenas",
        "Acte de malveillance", "Incivilité / comportement", AUTRE,
    ],
    "PCS.Technique": [
        "Électricité / éclairage", "Eau / sanitaire", "Bâtiment / serrurerie",
        "Informatique & télécoms", AUTRE,
    ],
    "PCS.Information": [
        "Prise / fin de service", "Éclairage", "Point de situation / consigne", AUTRE,
    ],
}
# Fourriere : formulaire dedie, pas de sous-classification
CATEGORIES = list(LISTES) + ["PCO.Fourriere"]

# ---------------------------------------------------------------------------
# Anciens libelles -> nouveaux (cle PL.key). None = a deduire du texte.
# Une valeur (categorie, libelle) change aussi la categorie.
# ---------------------------------------------------------------------------
_TEXTE = None

_MAP = {
    "PCO.Securite": {
        "acte de malveillance": _TEXTE,
        "agression": "Agression",
        "altercation": "Altercation / rixe",
        "altercation rixe": "Altercation / rixe",
        "colis ou objet suspect": "Colis ou objet suspect",
        "degradation": "Dégradation",
        "drone non autorise": "Drone non autorisé",
        "enfant perdu": "Enfant / personne perdue",
        "fraude accreditation billet": "Fraude accréditation / billet",
        "intrusion": "Intrusion",
        "intrusion (zone reglementee)": "Intrusion",
        "ivresse manifeste": "Ivresse / stupéfiants",
        "stupefiants": "Ivresse / stupéfiants",
        "non respect reglementation arrete coll. terr.": "Non-respect de la réglementation",
        "non respect reglementation arrete prefectoral": "Non-respect de la réglementation",
        "non respect reglementation circuit": "Non-respect de la réglementation",
        "non respect reglement arrete coll. terr.": "Non-respect de la réglementation",
        "non respect reglement arrete pref.": "Non-respect de la réglementation",
        "non respect reglement circuit": "Non-respect de la réglementation",
        "nuisances sonores": "Nuisances sonores",
        "nuisances sonores (tapage)": "Nuisances sonores",
        "port arme ou objet dangereux": "Port d'arme / objet dangereux",
        "vol": "Vol",
        # Decision du 13/12/2026 : vers Flux, historique compris
        "gene circul": ("PCO.Flux", "Obstacle / gêne sur voirie"),
        "gene a la circulation": ("PCO.Flux", "Obstacle / gêne sur voirie"),
        "stationnement": ("PCO.Flux", "Stationnement gênant"),
        "stationnement genant": ("PCO.Flux", "Stationnement gênant"),
        "renfort filtrage": ("PCO.Flux", "Renfort filtrage / contrôle d'accès"),
    },
    "PCO.Flux": {
        "accident materiel leger": "Obstacle / gêne sur voirie",
        "balisage barrierage a poser": "Déviation / balisage",
        "congestion pietons": "Congestion piétons",
        "congestion vehicules": "Congestion véhicules",
        "deviation a mettre en place": "Déviation / balisage",
        "evacuation de foule": "Évacuation de foule",
        "obstacle sur voirie": "Obstacle / gêne sur voirie",
        "parking complet sorties saturees": "Parking complet / sorties saturées",
        "passage pieton a securiser": "Passage piéton à sécuriser",
        "porte fermee ouverture supplementaire": "Ouverture de porte supplémentaire",
        "regulation manuelle demandee": "Régulation manuelle",
        "renfort controle acces": "Renfort filtrage / contrôle d'accès",
        "voie secours encombree": "Voie de secours encombrée",
    },
    "PCO.Secours": {
        "secours a victime": _TEXTE,
        "malaise": "Malaise",
        "accident de circulation": "Accident de circulation",
        "depart de feux": "Incendie / départ de feu",
        "incendie": "Incendie / départ de feu",
        "fuite de gaz ou hydrocarbures": "Fuite / inondation",
        "inondation": "Fuite / inondation",
        "levee de doute": "Levée de doute",
    },
    "PCO.Technique": {
        "autres": _TEXTE,
        "barrierage": "Barriérage / clôture / portail",
        "cloture": "Barriérage / clôture / portail",
        "portail portillon": "Barriérage / clôture / portail",
        "bungalow": "Bungalow / structure",
        "controle acces": "Contrôle d'accès",
        "electricite": "Électricité",
        "fluide": "Fluides / eau",
        "informatique": "Informatique & télécoms",
        "radio communication": "Informatique & télécoms",
        "scanner a main": "Informatique & télécoms",
        "telephonie": "Informatique & télécoms",
        "logistique": "Logistique",
        "mecanique": "Mécanique / dépannage",
        "sanitaire": "Sanitaire",
        "serrurerie": "Serrurerie",
        "signaletique": "Signalétique",
    },
}

# ---------------------------------------------------------------------------
# Texte
# ---------------------------------------------------------------------------


def norm(s):
    """Minuscules, sans accents, ponctuation -> espace."""
    s = unicodedata.normalize("NFD", str(s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " " + s.strip() + " "


def _rx(p):
    return re.compile(p)


# Expressions qui contiennent "secours" / "feu" / "incendie" sans en etre
_NOT_SECOURS = _rx(
    r"permis de feu|is+u?es? de secours|sorties? de secours|tunnel (de )?secours|maison brulee"
    r"|(batiment|\bbt|local|portail|poste|bungalow|vestiaire) (des |du )?(pompiers?|secouristes?|sdis)"
    r"|(formation|maintenance|passage|remise a niveau|remplacement|accompagnement|recharge)\w* .{0,40}(incendie|extincteur|\bfeu\b)"
    r"|coupe feu|derangement .{0,20}feu|debut (du )?feu|zone de tir"
    r"|(pas de|sans|aucun|aucune) (blesses?|victimes?|blessures?)"
    r"|voies? (de |des )?secours|acces secours|portes? de secours|prevention incendie"
    r"|ronde (de )?(securite |surete )?incendie|exercice|poste de secours avance"
    r"|feux? (tricolore|de signalisation|d artifice|verts?|rouges?|orange)|cabine? (de )?secours"
    r"|permis (de )?feu|(visite|verif\w*|essai|test|exercice|controle|ronde)\w* .{0,30}(incendie|\bssi\b|feu\b)"
    r"|\bssi\b|\bdai\b|dispositif incendie")
_INCENDIE = _rx(r"incendie|depart de feu|feux? de|\bfeu\b|fumee|alarme feu|\bssi\b|extincteur utilise")
_MALAISE = _rx(
    r"malaise|inconscient|ne se sent(ant)? pas|se sent mal|vertige|perte de connaissance"
    r"|convuls|epilep|diabet|insuline|hypo(glycemie|thermie)?\b|hypothermie|douleur|oppression|evanoui"
    r"|nausee|\bvomi(ssements?|t|ts|r|ssait|ssant)\b|insolation|coup de chaleur|deshydrat|detresse respiratoire|asthm|desorient"
    r"|crise (d angoisse|de panique|cardiaque)")
# Secours a victime deja acquis : l'ivresse y est un malaise (definition)
_MALAISE_VICTIME = _rx(r"ivresse|ebriet|ethyli|alcool|\bivre")
_BLESSURE = _rx(
    r"chute|tombe|bless|plaie|entorse|cheville|genou|saign|trauma|arcade"
    r"|fracture (du|de la|des|ouverte|au|a la)|fracture? (bras|jambe|poignet|cheville|nez|cote)"
    r"|brule|brulure|piqure|morsure|coupe au|coupee? (a la|au)|ecras|heurte|percute par"
    r"|ouvert (au|a la)|coupure (a la |au |de la )?(main|doigt|bras|jambe|pied|tete|front|visage)")
_ACCUEIL_SECOURS = _rx(
    r"(accueil|guid|arrivee|ouverture|acces|entree|passage)\w* .{0,30}"
    r"(samu|smur|pompiers?|sdis|ambulance|secours|secouriste)"
    r"|(samu|smur|pompiers?|sdis|ambulance)\w* .{0,25}(arriv|accueil|entree|guid)")
_SECOURS_PERSONNE = _rx(
    r"secours a (victime|personne)|assistance a victime|\bcms\b|samu|smur|secouriste"
    r"|victime|ambulance|demande medicale|soins|medecin|infirm|\bpse\b|evacuation sanitaire")
# Fiche classee hors Secours : la mention du CMS, d'une ambulance ou des
# secouristes ne suffit pas (ouverture du CMS, passage d'ambulance...)
_SECOURS_PERSONNE_STRICT = _rx(
    r"secours a (victime|personne)|assistance a victime|\bvictimes?\b|demande medicale|demande (de )?soins"
    r"|prise en charge (medicale|par le cms|par les secours)|evacuation sanitaire")
_PERSONNE = _rx(r"bless|personnes?|homme|femme|enfant|agent|spectateur|pilote|motard|commissaire|visiteur|individu|vsav|\bchute (de|d)")
_ACCIDENT_VL = _rx(r"accident (de (la )?circulation|vl|vehicule|moto|voiture)|collision|percut")
_FUITE_GAZ = _rx(r"(fuite|odeur) (de )?(gaz|hydrocarbure|carburant|essence|gasoil|fioul)|inondation")

# Technique : il faut un mot de panne ET un metier, ou une formule sans ambiguite
_PAS_PANNE = _rx(r"mise (en|hors) service|coupure (de l |d )?alarme|desarm|armement")
_PANNE = _rx(
    r"panne|fuite|coupure|inond|disjonct|court circuit|hors service|\bhs\b|ne fonctionne"
    r"|fonctionne (pas|plus|mal)|dysfonction|defectu|endommag|casse|bloque|bouche|deborde"
    r"|plus de (courant|lumiere|eau|reseau|son)|pas de (courant|lumiere|son|reseau)|probleme|\bpb\b|ne marche"
    r"|\bdefauts?\b")
_T_ELEC = _rx(r"electri|\belec\b|courant|eclairage|lumiere|disjonct|coffret|groupe electrogene|ampoule|\bprises?\b|\bedf\b|cable")
_T_EAU = _rx(r"\beau\b|fuite|\bwc\b|toilette|sanitaire|inond|canalis|robinet|evier|chasse d eau|urinoir|douche")
_T_BAT = _rx(r"porte|rideau|serrure|portail|portillon|vitre|chauffage|\bclim(atisation)?\b|volet|ascenseur|toit|fenetre|verrou|cle cassee"
             r"|\bssi\b|\bdai\b|detection incendie|desenfumage")
_T_INFO = _rx(r"reseau|informatique|wifi|internet|telephon|\bradio|camera|video|ecran|scanner|badgeuse|imprimante|ordinateur|\bpc\b|\bson\b|sono")
_T_PROPRE = _rx(r"poubelle|dechet|benne|ordure|propret")
_T_VOIRIE = _rx(r"embourb|enlis|nid de poule|\btrou\b|branche|arbre|gravillon|boue")
_T_LOGISTIQUE = _rx(
    r"(demande|besoin|livr|apport|commande)\w* .{0,30}(eau|chasuble|tonn?elle|materiel|barrieres?"
    r"|extincteur|talkie|gilet|cartons?|palette|table|chaise|groupe|gasoil|carburant)|livraison")

_VOL = _rx(r"\bvols?\b|\bvole(e|s)?\b|derob|cambriol|pickpocket")
_DEGRAD = _rx(r"degrad|vandal|fractur|\btags?\b|graffiti|effraction|forc(e|ee) (la|une|le)|casse (de|d une|volontaire)|vitre brisee")
_ALARME = _rx(
    r"alarme|transmetteur|detection|declench|desarm|armement|\bgrp\b|groupe intrusion|radar|levee de doute")
_INTRUSION = _rx(r"intrusion|envahi|squat|non autorise|sans (billet|accreditation|autorisation)|escalad|franchi")
_FRAUDE = _rx(r"fraude|faux billet|double usage|accreditation pretee|billet (falsifie|duplique)|revente")
_DRONE = _rx(r"\bdrones?\b")
_AGRESSION = _rx(r"agress|frapp|violence|coups? de (poing|pied|couteau)|menace")
_RIXE = _rx(r"rixe|bagarre|altercation|dispute|bousculade")
_ARME = _rx(r"\barmes?\b|couteau|cutter|objet dangereux")
_COLIS = _rx(r"colis (suspect|abandonne|piege)|sac (suspect|abandonne)|objet suspect|bagage abandonne|valise abandonnee")
_AUTRE_MALV = _rx(r"jets? (de|d)|lancer? (de|d) (objets?|projectiles?|bouteilles?)|sabotage|feu volontaire|incendie volontaire")
_PERDU = _rx(r"enfants? (perdue?s?|egares?|seuls?|retrouves?)|personnes? (perdue?s?|egaree?s?|disparue?s?|vulnerable)"
             r"|disparition|\bdisparue?\b|parents? recherch")
_IVRESSE = _rx(r"\bivres?\b|alcoolis|\bebri|stupef|drogu|cannabis")
_BRUIT = _rx(r"tapage|bruit|musique|sono trop|nuisance sonore")
_INCIVIL = _rx(
    r"incivil|insult|comportement|virulent|exhib|masturb|urin(e|ant) (sur|contre)|fum(eur|ant|e) "
    r"|non port|refus d obtemperer|agressif|crach")
_REGLEMENT = _rx(r"non respect|reglement|arrete|interdit")

_RONDE = _rx(r"\bronde|\bverif|\bvisite|patrouille de surete")
_PRISE_SERVICE = _rx(
    r"prise (de |et fin de |\+ fin de )?(service|poste)|fin de (service|poste|mission)|\breleve\b|debut de mission"
    r"|mise en place (des |de l |d un |de )?(agents?|ads|ssiap)|en poste\b|absen(ce|t)")
_ECLAIRAGE = _rx(r"eclairage|allumage|extinction")
# Prestataire : la prestation elle-meme. Une simple ouverture pour une
# entreprise est un Acces (motif choisi par les operateurs : "Acces Bt.")
_PRESTA = _rx(
    r"nettoyage|netoyage|prestation|prestaion|preestation|menage|livraison|travaux|carburant|transporteur"
    r"|permis (de )?feu|chantier|tonte|elagage|depannage")
_PRESTA_FAIBLE = _rx(r"\bste\b|societe|entreprise|technicien|intervention (de la |d une )?(ste|societe)")
_FERMETURE = _rx(r"fermeture|cadenas|\bcles?\b|iloq|mise en surete|verrouill|boite (a |aux )?cles"
                 r"|mise (en|hors) service")
_ACCES = _rx(r"acces|ouverture|traka|badge|\bouvrir|laisser passer|passage|autorisation")
_POINT = _rx(r"point (de )?situation|consigne|message radio|annonce|activation|rappel|briefing|information generale"
             r"|dispositif|(fin|debut|depart) de (la )?course|delest")

_OBJET_TROUVE = _rx(r"trouv|perdu|oubli|portefeuille|porte monnaie|telephone (perdu|trouve)|papiers d identite|cles? (perdue|trouvee)")
_BILLET = _rx(r"billet|accredit|bracelet|badge|\bpass\b|e ticket|\bscan")
_CAPACITE = _rx(r"complet|capacite|\bplein\b|places? (dispo|restantes)|remplissage")
_OUV_FERM = _rx(r"ouverture|fermeture|\bouvert|\bferme|\bouvre")
_ACCES_PCO = _rx(r"acces|autoris|passage|laisser passer|entree (d un |du |de )?(vehicule|camion|vl|car)|convoi|derogation")
_RIVERAIN = _rx(r"riverain|renseignement|demande d information|question|appel d un|plainte")
_REGULATION = _rx(r"regulation|reguler|carrefour")
_CONGESTION = _rx(
    r"congestion|bouchons?\b|embouteill|file d attente (importante|longue)|foule dense"
    r"|(passerelle|entree|porte|route|voie) saturee|bloque la circulation")
_STATIONNEMENT = _rx(r"stationnement|mal gare|gare (sur|devant|en)|garee? (sur|devant|en)")
_VOIE_SECOURS = _rx(r"voies? (de |des )?secours (encombree|bloquee|obstruee)|acces pompiers (bloque|encombre)")
_RENFORT = _rx(
    r"renfort (de |du |d |en )?(filtrage|controle|flux|agents? (de |du )?(filtrage|controle))"
    r"|appui flux|renfort .{0,20}(porte|entree)")
_EVAC = _rx(r"evacuation (du |de la )?(public|foule|tribune|zone)")
_DEVIATION = _rx(r"deviation|balisage|jalonnement")
_FOURRIERE_HINT = _rx(r"fourriere|enlevement")


def _first(t, rules):
    for label, rx in rules:
        if rx.search(t):
            return label
    return None


# ---------------------------------------------------------------------------
# Detecteurs par theme. Chacun rend la sous-classification (PCO ou PCS) ou None.
# ---------------------------------------------------------------------------

def _secours(t, pcs=False, strict=False):
    """strict : fiche classee hors Secours (Information, autre categorie) ;
    il faut une victime, un symptome, un feu ou une fuite, pas la seule
    mention du CMS, d'une ambulance ou des secouristes."""
    t2 = _NOT_SECOURS.sub(" ", t)
    personne_rx = _SECOURS_PERSONNE_STRICT if strict else _SECOURS_PERSONNE
    if pcs:
        if _ACCUEIL_SECOURS.search(t2):
            return "Accueil des secours"
        if _INCENDIE.search(t2):
            return "Incendie / alarme feu"
        # PC Securite : "ouverture du CMS" pour une entreprise, "cadenas
        # fracture" ne sont pas des secours ; il faut une personne
        if (_MALAISE.search(t2) or _SECOURS_PERSONNE_STRICT.search(t2)
                or (_BLESSURE.search(t2) and _PERSONNE.search(t2))):
            return "Secours à personne"
        return None
    # Passage d'une ambulance, du SAMU vers le CMS... sans victime decrite :
    # c'est un acces (Information), pas un secours
    if _ACCUEIL_SECOURS.search(t2) and not (_MALAISE.search(t2) or _BLESSURE.search(t2)):
        return None
    if _FUITE_GAZ.search(t2):
        return "Fuite / inondation"
    if _INCENDIE.search(t2):
        return "Incendie / départ de feu"
    personne = bool(personne_rx.search(t2))
    if _ACCIDENT_VL.search(t2) and (personne or _BLESSURE.search(t2)):
        return "Accident de circulation"
    if _MALAISE.search(t2):
        return "Malaise"
    if _BLESSURE.search(t2) and (personne or re.search(r"\bchute (d un|d une|de|du)\b|bless|plaie|saign|fracture|entorse|brul", t2)):
        return "Blessure / chute"
    if personne:
        return "Autre secours à personne"
    return None


def _person_sub(t):
    """Secours a victime : Malaise / Blessure / Autre (le secours est acquis)."""
    t2 = _NOT_SECOURS.sub(" ", t)
    if _MALAISE.search(t2) or _MALAISE_VICTIME.search(t2):
        return "Malaise"
    if _BLESSURE.search(t2):
        return "Blessure / chute"
    return "Autre secours à personne"


def _technique(t, pcs=False, strict=True):
    """strict : un mot de panne est exige (fiche classee ailleurs que Technique)."""
    t2 = _PAS_PANNE.sub(" ", t)
    panne = bool(_PANNE.search(t2))
    if pcs:
        if not panne:
            return None
        return _first(t2, [("Électricité / éclairage", _T_ELEC), ("Eau / sanitaire", _T_EAU),
                           ("Bâtiment / serrurerie", _T_BAT), ("Informatique & télécoms", _T_INFO)])
    sub = _first(t2, [("Propreté / déchets", _T_PROPRE), ("Voirie / terrain", _T_VOIRIE)])
    if sub:
        return sub
    if _T_LOGISTIQUE.search(t2):
        return "Logistique"
    if strict and not panne:
        return None
    sub = _first(t2, [("Électricité", _T_ELEC), ("Sanitaire", re.compile(r"\bwc\b|toilette|sanitaire|urinoir|douche")),
                      ("Fluides / eau", _T_EAU), ("Informatique & télécoms", _T_INFO),
                      ("Barriérage / clôture / portail", re.compile(r"barri|clotur|grillage|portail|portillon")),
                      ("Serrurerie", re.compile(r"serrure|verrou|cle cassee|porte bloquee")),
                      ("Signalétique", re.compile(r"signal|panneau|directionnel"))])
    if sub:
        return sub
    return None if strict else AUTRE


def _malveillance(t):
    """Sous-classification Securite PCO d'un acte de malveillance, ou None.
    Un contexte d'alarme (armement, groupe intrusion, radar) n'est pas un acte."""
    if _DRONE.search(t):   # avant Vol : "vol de drone" est un survol
        return "Drone non autorisé"
    if _VOL.search(t):
        return "Vol"
    if _DEGRAD.search(t):
        return "Dégradation"
    if _FRAUDE.search(t):
        return "Fraude accréditation / billet"
    if _INTRUSION.search(t) and not _ALARME.search(t):
        return "Intrusion"
    if _AUTRE_MALV.search(t):
        return "Autre acte de malveillance"
    return None


def _personnes(t):
    return _first(t, [("Agression", _AGRESSION), ("Altercation / rixe", _RIXE),
                      ("Port d'arme / objet dangereux", _ARME), ("Colis ou objet suspect", _COLIS),
                      ("Enfant / personne perdue", _PERDU)])


def _incivilite(t):
    return _first(t, [("Ivresse / stupéfiants", _IVRESSE), ("Nuisances sonores", _BRUIT),
                      ("Incivilité / comportement", _INCIVIL)])


def _flux(t):
    if _VOIE_SECOURS.search(t):
        return "Voie de secours encombrée"
    if _EVAC.search(t):
        return "Évacuation de foule"
    if _CONGESTION.search(t):
        return ("Congestion véhicules" if re.search(r"vehic|voiture|\bvl\b|route|circulation|camion|moto|bus|navette", t)
                else "Congestion piétons")
    if _STATIONNEMENT.search(t) and not _FOURRIERE_HINT.search(t):
        return "Stationnement gênant"
    if _RENFORT.search(t):
        return "Renfort filtrage / contrôle d'accès"
    if _REGULATION.search(t):
        return "Régulation manuelle"
    if _DEVIATION.search(t):
        return "Déviation / balisage"
    return None


def _incident_pco(t):
    """Theme d'un texte quelconque cote PC Organisation : (categorie, sous) ou None.
    Ordre : le plus grave d'abord (Secours > Securite > Flux > Technique)."""
    if _PERDU.search(t):
        return "PCO.Securite", "Enfant / personne perdue"
    s = _secours(t, strict=True)
    if s:
        return "PCO.Secours", s
    s = _personnes(t) or _malveillance(t)
    if s:
        return "PCO.Securite", s
    s = _incivilite(t)
    if s:
        return "PCO.Securite", s
    s = _flux(t)
    if s:
        return "PCO.Flux", s
    s = _technique(t, strict=True)
    if s:
        return "PCO.Technique", s
    return None


def _information_pco(t, cc):
    if cc.get("patrol_scenario") or cc.get("patrol_run"):
        return "Prise de poste / relève"
    return _first(t, [
        ("Objet trouvé / perdu", _OBJET_TROUVE),
        ("Prise de poste / relève", _PRISE_SERVICE),
        ("Point de situation / consigne", _POINT),
        ("Billetterie / accréditation", _BILLET),
        ("Parking / capacité", _CAPACITE),
        ("Ouverture / fermeture", _OUV_FERM),
        ("Accès / autorisation", _ACCES_PCO),
        ("Renseignement / riverain", _RIVERAIN),
    ]) or AUTRE


def _pcs_routine(t):
    """Activite courante du PC Securite (hors incident) : (categorie, sous, regle) ou None."""
    for cat, sub, rx, regle in (
            ("PCS.Surete", "Ronde", _RONDE, "ronde"),
            ("PCS.Surete", "Alarme intrusion / levée de doute", _ALARME, "alarme"),
            ("PCS.Information", "Prise / fin de service", _PRISE_SERVICE, "service"),
            ("PCS.Information", "Éclairage", _ECLAIRAGE, "eclairage"),
            ("PCS.Surete", "Prestataire / entreprise extérieure", _PRESTA, "prestataire"),
            ("PCS.Surete", "Fermeture, clés et cadenas", _FERMETURE, "fermeture"),
            ("PCS.Surete", "Accès", _ACCES, "acces"),
            ("PCS.Surete", "Prestataire / entreprise extérieure", _PRESTA_FAIBLE, "prestataire"),
            ("PCS.Information", "Point de situation / consigne", _POINT, "point")):
        if rx.search(t):
            return cat, sub, regle
    return None


def _pcs(t, motif, cc, old_cat):
    """Fiche PCS (Surete ou Information) -> (categorie, sous, regle).

    Un incident (secours, panne, malveillance) l'emporte, ou qu'il soit ecrit.
    Pour l'activite courante, le motif choisi par l'operateur prime sur le
    texte ("Acces Bt." pour la Ste X reste un Acces)."""
    s = _secours(t, pcs=True)
    if s:
        return "PCS.Secours", s, "texte:secours"
    if not _ALARME.search(t) and (_malveillance(t) or _AGRESSION.search(t) or _RIXE.search(t)):
        return "PCS.Surete", "Acte de malveillance", "texte:malveillance"
    s = _technique(t, pcs=True)
    if s:
        return "PCS.Technique", s, "texte:technique"
    classif = PL.key(cc.get("classification") or "")
    if classif.startswith("alerte par") or classif == "risque intrusion":
        return "PCS.Surete", "Alarme intrusion / levée de doute", "classification"
    if _incivilite(t):
        return "PCS.Surete", "Incivilité / comportement", "texte:incivilite"
    if motif.strip():
        hit = _pcs_routine(motif)
        if hit:
            return hit[0], hit[1], "motif:" + hit[2]
    hit = _pcs_routine(t)
    if hit:
        return hit[0], hit[1], "texte:" + hit[2]
    if old_cat == "PCS.Information":
        return "PCS.Information", AUTRE, "defaut"
    return "PCS.Surete", AUTRE, "defaut"


# ---------------------------------------------------------------------------
# Point d'entree
# ---------------------------------------------------------------------------

def fiche_text(doc):
    cc = doc.get("content_category") if isinstance(doc.get("content_category"), dict) else {}
    parts = [doc.get("text"), cc.get("texte"), cc.get("motif_intervention")]
    return norm(" ".join(str(p) for p in parts if p))


def old_sous(doc):
    cc = doc.get("content_category") if isinstance(doc.get("content_category"), dict) else {}
    v = cc.get(PL.SC_FIELD)
    if isinstance(v, list):
        v = v[0] if v else None
    return v if isinstance(v, str) and v.strip() else None


def classify(doc):
    """Nouvelle classification d'une fiche.

    Rend {category, sous_classification, methode, regle} :
      methode = libelle (ancien libelle suffisant), texte (deduit du texte),
                defaut (rien trouve : Autre de la categorie), inchange.
    sous_classification vaut None pour la Fourriere.
    """
    cat = doc.get("category") or ""
    cc = doc.get("content_category") if isinstance(doc.get("content_category"), dict) else {}
    sc = old_sous(doc)
    t = fiche_text(doc)

    def out(c, s, methode, regle=""):
        return {"category": c, "sous_classification": s, "methode": methode, "regle": regle}

    if cat == "PCO.Fourriere":
        return out(cat, None, "inchange")

    if cat.startswith("PCS."):
        c, s, regle = _pcs(t, norm(cc.get("motif_intervention") or ""), cc, cat)
        return out(c, s, "defaut" if regle == "defaut" else "texte", regle)

    if cat in ("PCO.Information", "PCO.MainCourante"):
        hit = _incident_pco(t)
        if hit:
            return out(hit[0], hit[1], "texte", "texte:incident")
        sub = _information_pco(t, cc)
        return out("PCO.Information", sub, "defaut" if sub == AUTRE else "texte", "texte:information")

    mapping = _MAP.get(cat)
    if mapping is None:
        return out(cat, sc, "inchange", "categorie inconnue")
    target = mapping.get(PL.key(sc)) if sc else _TEXTE
    if sc and PL.key(sc) not in mapping:
        # libelle inconnu de la table : deja au nouveau format ?
        if sc in LISTES.get(cat, []):
            return out(cat, sc, "inchange", "deja migre")
        target = _TEXTE
    if isinstance(target, tuple):
        return out(target[0], target[1], "libelle", "table")
    if isinstance(target, str):
        return out(cat, target, "libelle", "table")

    # Libelle fourre-tout ou absent : le texte decide
    if cat == "PCO.Secours":
        if sc is None:
            s = _secours(t)
            if s:
                return out(cat, s, "texte", "texte:secours")
        s = _person_sub(t)
        if s != "Autre secours à personne":
            return out(cat, s, "texte", "texte:victime")
        # Le titre ne dit rien ("Secours a victime") : la chronologie decrit
        # souvent la victime ("malaise", "chute"...)
        s = _person_sub(norm(doc.get("comment") or ""))
        return out(cat, s, "defaut" if s == "Autre secours à personne" else "texte", "chronologie:victime")
    if cat == "PCO.Securite":
        s = _personnes(t) or _malveillance(t) or _incivilite(t)
        if s:
            return out(cat, s, "texte", "texte:securite")
        hit = _incident_pco(t)
        if hit and hit[0] != "PCO.Securite":
            return out(hit[0], hit[1], "texte", "texte:incident")
        return out(cat, "Autre acte de malveillance", "defaut", "ancien fourre-tout")
    if cat == "PCO.Technique":
        hit = _incident_pco(t)
        if hit and hit[0] in ("PCO.Secours", "PCO.Flux"):
            return out(hit[0], hit[1], "texte", "texte:incident")
        s = _technique(t, strict=False)
        return out(cat, s, "defaut" if s == AUTRE else "texte", "texte:technique")
    if cat == "PCO.Flux":
        s = _flux(t)
        return out(cat, s or "Obstacle / gêne sur voirie", "texte" if s else "defaut", "texte:flux")
    return out(cat, sc, "inchange")
