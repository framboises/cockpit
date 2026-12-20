"""Documents du dossier (lot 4) : source unique, conservation, dossier complet.

- Source : une campagne VERROUILLEE genere tous ses documents (plans, Cerfa,
  textes, tableaux, dossier complet) depuis sa version deposee (contenu
  fige, SHA-256 verifie), jamais depuis l'etat courant du tri. Une campagne
  en preparation les genere depuis l'etat courant, par le MEME chemin
  (store.contenu_version) : un document PROJET et un document depose ne
  peuvent pas diverger de logique.
- Conservation : le dossier complet, et tout document d'une campagne
  verrouillee, est garde (vp_productions + fichier sous
  uploads/videoprotection/productions, empreinte SHA-256). Campagne
  verrouillee : un document deja produit pour la version deposee est servi
  tel quel (memes octets), jamais regenere. Un document PROJET unitaire
  n'est pas conserve.
- Dossier complet : bordereau relie a l'article R. 252-3 du code de la
  securite interieure (texte en vigueur verifie le 20/12/2026 sur Legifrance,
  version du decret 2023-1102), Cerfa, rapport de presentation, tableau des
  changements depuis l'arrete de reference, plans, fiches des cameras,
  textes, attestations, annexes. Mention PROJET tant que la campagne n'est
  pas verrouillee.
- Confidentialite : aucun texte du dossier ne sort sans controle
  (verifier_confidentialite) : ni adresse IP, ni identifiant technique, ni
  numero de fiche, ni immatriculation, ni element de patrouille (itineraire,
  horaire, effectif), ni secteur sans camera. Un controle en echec arrete la
  generation : rien n'est produit.

Rien n'est invente : une piece absente est marquee manquante au bordereau.
"""
import hashlib
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime

from . import cerfa_13806 as C
from . import faits as F
from . import modele as M
from . import plans as P
from . import rubriques as R
from . import store as S
from . import textes as T

TYPES = {"cerfa": "Cerfa 13806*04", "plan_masse": "Plan de masse", "plan_zones": "Plan des zones couvertes",
         "plan_secteurs": "Plans de detail par secteur", "affiche": "Affiche d'information du public",
         "droit_acces": "Procedure du droit d'acces", "dossier": "Dossier complet"}
STATUTS_PIECE = {"present": "Présent", "incomplet": "Incomplet", "manquant": "Manquant", "sans_objet": "Sans objet"}
STATUTS_EVOL = {"ajoutee": "Ajoutée", "modifiee": "Modifiée", "remplacee": "Remplacée", "inchangee": "Inchangée"}
MOTIFS = {"deplacee": "Déplacée (plus de 20 m)", "position_inconnue": "Position non comparable",
          "type": "Type changé", "fusion": "Plusieurs lignes de l'arrêté regroupées", "regime": "Régime changé"}
CATEGORIES = {"voie_publique": "Voie publique", "exterieure": "Extérieure", "interieure": "Intérieure",
              "a_classer": "À classer (voie publique : inconnu)"}


class Refus(Exception):
    pass


# ================================================================ source
def source_de_contenu(contenu):
    """Contenu d'une version (format 2) -> tout ce qu'il faut pour generer
    les documents, sans base."""
    if (contenu or {}).get("format", 1) < S.FORMAT_VERSION:
        raise Refus("Version figee avant le lot 4 : elle ne suffit pas a regenerer les documents. "
                    "Deverrouiller avec un motif, puis verrouiller de nouveau.")
    camp = contenu["campagne"]
    pos = {p["uuid"]: p for p in contenu.get("positions") or []}
    dossier, champs = [], {}
    for v in contenu.get("vues") or []:
        p = pos.get(v["uuid"]) or {}
        dossier.append({"cle": p.get("cle") or v["uuid"], "camera_id": p.get("camera_id") or v["appareil"],
                        "appareil": v["appareil"], "nom": v["nom"], "canal": v["canal"], "site": v.get("site", ""),
                        "ptz": v.get("ptz"), "lat": p.get("lat"), "lng": p.get("lng"), "cone": p.get("cone"),
                        "angle": bool(p.get("cone")) or bool(v.get("angle"))})
        champs[p.get("cle") or v["uuid"]] = v.get("champs") or {}
    don = camp.get("donnees") or {}
    personnes = [{k: x.get(k, "") for k in ("nom", "prenom", "fonction")} for x in contenu.get("personnes") or []
                 if x.get("type") == "nominative" and x.get("etat") != "retiree"]
    # Liste nominative complete (annexe, Cerfa rubrique 6 : le formulaire n'en porte que quatre)
    habilites = sorted((x for x in contenu.get("personnes") or []
                        if x.get("type") == "nominative" and x.get("etat") != "retiree"), key=lambda x: x.get("ordre", 0))
    nb = contenu.get("nombres") or {}
    return {"campagne": camp, "don": don, "don_cerfa": dict(don, personnes=personnes, cameras=nb.get("nombres")),
            "habilites": habilites,
            "nombres": nb, "dossier": dossier, "champs": champs,
            "secteurs": [dict(s, id=s["id"]) for s in contenu.get("secteurs") or []],
            "textes": contenu.get("textes") or {}, "faits": contenu.get("faits") or {"imports": [], "lignes": []},
            "cameras_evolution": contenu.get("cameras_evolution") or [],
            "lignes_2025": contenu.get("lignes_2025") or {}, "autorisation": contenu.get("autorisation") or {},
            "pieces": contenu.get("pieces") or [], "epreuves": contenu.get("epreuves") or []}


def source(d, camp):
    """-> (source, version deposee ou None). Campagne verrouillee : la
    version deposee, empreinte verifiee ; sinon l'etat courant."""
    if S.verrouillee(camp):
        v = d["vp_versions"].find_one({"_id": (camp.get("verrou") or {}).get("version_id")})
        if not v or M.empreinte(v.get("contenu")) != v.get("sha256"):
            raise Refus("Version deposee introuvable ou alteree")
        return source_de_contenu(v["contenu"]), v
    return source_de_contenu(S.contenu_version(d, camp)), None


# ================================================================ confidentialite
INTERDITS = [
    ("adresse IP", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
    ("adresse MAC", re.compile(r"\b[0-9A-Fa-f]{2}(?:[:-][0-9A-Fa-f]{2}){5}\b")),
    ("identifiant technique (UUID)", re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")),
    ("identifiant technique (base)", re.compile(r"\b[0-9a-f]{24}\b")),
    ("flux video", re.compile(r"(?i)\brtsp://|\bonvif\b|\bmot de passe\b|\bpassword\b")),
    ("numero de fiche", re.compile(r"(?i)\bfiches?\s*(?:n[°o]\.?|num[ée]ro)?\s*:?\s*\d{3,}")),
    ("immatriculation", re.compile(r"\b[A-HJ-NP-TV-Z]{2}[- ]?\d{3}[- ]?[A-HJ-NP-TV-Z]{2}\b")),
    ("element de patrouille", re.compile(r"(?i)\b(patrouilles?|itin[ée]raires?|rondes?|effectifs?)\b")),
    ("secteur sans camera", re.compile(r"(?i)\b(hors couverture|sans cam[ée]ra|non couverts?)\b")),
    ("code technique", M.CODE_TECHNIQUE),
]


def verifier_confidentialite(texte):
    """-> [(motif, extrait)] ; vide = rien a signaler."""
    out = []
    for motif, rx in INTERDITS:
        for m in rx.finditer(texte or ""):
            out.append((motif, texte[max(0, m.start() - 25):m.end() + 25].replace("\n", " ")))
    return out


def texte_pdf(chemin, pages=None):
    import fitz
    with fitz.open(chemin) as doc:
        return "\n".join(doc[i].get_text() for i in range(len(doc)) if pages is None or i in pages)


def _propre(s):
    """Nom affiche : jamais d'adresse IP (un nom d'appareil peut en porter une)."""
    return INTERDITS[0][1].sub("[...]", str(s or "")).strip()


# ================================================================ cameras et liste a traiter
def cameras(src):
    """Cameras des plans, noms epures (un nom d'appareil peut porter une
    adresse IP : elle ne sort dans aucune piece)."""
    cams = P.cameras_du_plan(src["dossier"], src["champs"])
    for c in cams:
        c["nom"] = _propre(c["nom"])
        for v in c["vues"]:
            v["nom"] = _propre(v["nom"])
    return cams


def a_traiter(src):
    """Liste a traiter avant un plan de zones complet : vues sans angle (voie
    publique d'abord), cameras sans position, et ecart entre les vues du
    perimetre circuit (campagne) et celles des plans (en service)."""
    cams = cameras(src)
    gard, ecartes = P.filtrer_eloignes(cams)
    ecartes_ids = {c["id"] for c in ecartes}
    # Vues non classees d'abord : leur rapport a la voie publique est inconnu
    ordre = {"a_classer": 0, "voie_publique": 1, "exterieure": 2, "interieure": 3}
    sans_angle = []
    for c in cams:
        for v in c["vues"]:
            if not v.get("cone"):
                sans_angle.append({"camera": "%s %s" % (c["numero"], _propre(c["nom"])), "vue": _propre(v["nom"]),
                                   "categorie": v["categorie"], "categorie_lib": CATEGORIES[v["categorie"]],
                                   "ptz": v["ptz"], "site": c.get("site") or "",
                                   "lien": {"url": "/cameras?q=" + _propre(c["nom"])}})
    sans_angle.sort(key=lambda x: (ordre.get(x["categorie"], 9), M.naturel(x["camera"])))
    sans_pos = [{"camera": "%s %s" % (c["numero"], _propre(c["nom"])), "site": c.get("site") or "",
                 "motif": "position eloignee du site" if c["id"] in ecartes_ids else "aucune position",
                 "categorie": c["categorie"], "lien": {"url": "/cameras?q=" + _propre(c["nom"])}}
                for c in cams if c.get("lat") is None or c["id"] in ecartes_ids]
    sans_pos.sort(key=lambda x: (ordre.get(x["categorie"], 9), M.naturel(x["camera"])))
    circuit = [v for v in src["dossier"] if M.perimetre_de(src["champs"].get(v["cle"])) == "circuit"]
    plan = {(c["id"], v["nom"]) for c in cams for v in c["vues"]}
    ecart = []
    for v in circuit:
        if (v["camera_id"], v["nom"]) in plan:
            continue
        es = (src["champs"].get(v["cle"]) or {}).get("en_service") or {}
        ecart.append({"vue": _propre(v["nom"]), "appareil": _propre(v["appareil"]),
                      "motif": "hors service (%s) : comptee dans la campagne, absente des plans" % (
                          "valide" if es.get("etat") == "valide" else "propose"),
                      "lien": {"onglet": "tri", "q": _propre(v["nom"])}})
    return {"sans_angle": sans_angle, "sans_position": sans_pos, "ecart": ecart,
            "vues_campagne": len(circuit), "vues_plans": sum(len(c["vues"]) for c in cams),
            "zones_completes": not sans_angle and not sans_pos}


# ================================================================ bordereau (R. 252-3)
def _txt(don, *chemins):
    return [R.lire(don, c) for c in chemins if not R.vide(R.lire(don, c))]


def bordereau(src, cams=None, docs=None):
    """Chaque piece de l'article R. 252-3 : statut et ou elle se trouve.
    AIPD facultative, non jointe (decision du 20/12/2026) : les pieces 1°,
    5° a 10° sont donc toutes a produire."""
    don = src["don"]
    cams = cams if cams is not None else cameras(src)
    docs = docs or {}
    trait = a_traiter(src)
    vp = any(c["categorie"] == "voie_publique" for c in cams)
    nb = len(cams)
    risques = str(R.lire(don, "rapport_presentation.risques") or "")
    l = []

    def ligne(ref, piece, statut, ou, note=""):
        l.append({"ref": ref, "piece": piece, "statut": statut, "statut_lib": STATUTS_PIECE[statut], "ou": ou,
                  "note": note})
    ligne("Cerfa", "Formulaire 13806*04 de demande d'autorisation", "present" if src["nombres"].get("complet") else "incomplet",
          "Partie 1", "" if src["nombres"].get("complet") else "Nombres de caméras incomplets (valeurs à valider)")
    if R.vide(risques):
        st, note = "manquant", "Description des risques absente"
    elif "COMPLÉTER" in risques.upper() or "COMPLETER" in risques.upper():
        st, note = "incomplet", "Description des risques à compléter"
    else:
        st, note = "present", ""
    ligne("R. 252-3 1°", "Rapport de présentation : finalités, techniques, nature de l'activité, risques d'agression "
          "ou de vol", st, "Partie 2", note)
    ligne("R. 252-3 2°", "Plan de masse des lieux (opérations portant sur la voie publique)",
          ("present" if cams else "manquant") if vp else "sans_objet", "Partie 3",
          "" if vp else "Aucune caméra classée voie publique")
    if nb >= 8 or vp:
        st = "present" if trait["zones_completes"] else "incomplet"
        note = "" if st == "present" else "%d vue(s) sans angle, %d caméra(s) sans position" % (
            len(trait["sans_angle"]), len(trait["sans_position"]))
        if not src["secteurs"]:
            st, note = "incomplet", "Secteurs non définis : plans de secteur absents"
    else:
        st, note = "sans_objet", "Moins de 8 caméras, hors voie publique"
    ligne("R. 252-3 3°", "Plan de détail : nombre, implantation des caméras et zones couvertes", st, "Partie 3", note)
    abords = "abords_immediats_terrorisme" in (R.lire(don, "finalites") or [])
    ligne("R. 252-3 4°", "Zone limitée aux abords immédiats, attestation de déconnexion de l'installateur et courrier "
          "au maire (dernier alinéa de l'article L. 251-2)", "manquant" if abords else "sans_objet",
          "Partie 7" if abords else "-", "" if abords else "Sans objet : vise les commerçants (abords immédiats "
                                                             "de leurs établissements)")
    ligne("R. 252-3 5°", "Description de la transmission, de l'enregistrement et du traitement des images",
          "present" if _txt(don, "technique.description", "technique.stockage") else "manquant", "Partie 2, section 6")
    ligne("R. 252-3 6°", "Mesures de sécurité pour la sauvegarde et la protection des images",
          "present" if _txt(don, "securite.acces_poste", "securite.sauvegarde", "securite.destruction") else "manquant",
          "Partie 2, section 7")
    _, m_aff = T.contenu_affiche(don)
    ligne("R. 252-3 7°", "Modalités de l'information du public (affiche)",
          "present" if not m_aff and _txt(don, "affichage.lieux") else ("incomplet" if not m_aff else "manquant"),
          "Partie 2, section 8 et partie 6", ", ".join(m_aff) or ("" if _txt(don, "affichage.lieux") else
                                                               "Emplacements des affiches à préciser"))
    j = R.lire(don, "conservation_jours")
    ligne("R. 252-3 8°", "Délai de conservation des images et justification",
          "present" if j not in (None, "") and _txt(don, "conservation_justification") else "manquant",
          "Partie 2, section 9")
    ligne("R. 252-3 9°", "Désignation du responsable de la maintenance",
          "present" if _txt(don, "maintenance.societe") else "manquant", "Partie 2, section 10",
          "" if _txt(don, "maintenance.societe") else "Sans objet seulement si la maintenance est assurée par le "
                                                       "responsable du système : à indiquer")
    _, m_da = T.contenu_droit_acces(don)
    ligne("R. 252-3 10°", "Modalités du droit d'accès des personnes intéressées",
          "present" if not m_da else "incomplet", "Partie 2, section 11 et partie 6", ", ".join(m_da))
    cert = R.lire(don, "installateur.certifie")
    att = any(p.get("rubrique") == "installateur" and p.get("etat") != "retiree" for p in src["pieces"])
    ligne("R. 252-3 11°", "Conformité aux normes techniques (la certification de l'installateur en tient lieu)",
          "present" if cert is True and _txt(don, "installateur.numero") and att else
          ("incomplet" if cert is True else "manquant"), "Partie 7",
          "" if (cert is True and att) else ("Attestation de l'installateur à joindre" if cert is True
                                             else "Certification de l'installateur non établie"))
    ligne("R. 252-3 12°", "Engagement de conformité destiné à la CNIL (article R. 253-7), le cas échéant", "sans_objet",
          "-", "Sans objet : vise les autorités publiques")
    ligne("AIPD", "Analyse d'impact relative à la protection des données", "sans_objet", "-",
          "Facultative, non jointe : les pièces 1° et 5° à 10° sont produites")
    ligne("Annexe", "Tableau des changements depuis l'arrêté de référence et fiches des caméras", "present",
          "Parties 4 et 5")
    return l


# ================================================================ changements depuis l'arrete
def changements(src, cams=None):
    """Cameras ajoutees, modifiees, remplacees (avec leurs lignes de
    l'arrete), lignes de l'arrete sans suite, et totaux par statut."""
    cams = cams if cams is not None else cameras(src)
    par_id = {c["id"]: c for c in cams}
    ev = {c["camera_id"]: c for c in src["cameras_evolution"]}
    lignes = []
    for cid, e in ev.items():
        if e["statut"] == "inchangee":
            continue
        c = par_id.get(cid)
        if c is None:
            continue           # hors service ou hors circuit : pas sur les plans
        lignes.append({"numero": c["numero"], "nom": _propre(c["nom"]), "statut": e["statut"],
                       "statut_lib": STATUTS_EVOL.get(e["statut"], e["statut"]),
                       "motifs": ", ".join(MOTIFS.get(m, m) for m in e["motifs"]),
                       "lignes": ", ".join("%s (%s)" % (x["numero"], _propre(x["nom_2025"])) for x in e["lignes"]),
                       "categorie": CATEGORIES[c["categorie"]]})
    ordre = {"ajoutee": 0, "remplacee": 1, "modifiee": 2}
    lignes.sort(key=lambda x: (ordre.get(x["statut"], 9), M.naturel(x["numero"])))
    tot = {}
    for e in ev.values():
        if e["camera_id"] in par_id:
            tot[e["statut"]] = tot.get(e["statut"], 0) + 1
    return {"cameras": lignes, "totaux": tot, "lignes_2025": src["lignes_2025"]}


def fiches_a_produire(src, cams=None):
    """Cameras ajoutees, modifiees ou remplacees, et toute camera dont une vue
    voit la voie publique (regime voie publique ou champ voie publique)."""
    cams = cams if cams is not None else cameras(src)
    ev = {c["camera_id"]: c for c in src["cameras_evolution"]}
    out = []
    for c in cams:
        e = ev.get(c["id"]) or {}
        voit = c["categorie"] == "voie_publique" or any(v.get("vpc") in ("oui", "masquee") for v in c["vues"])
        if e.get("statut") in ("ajoutee", "modifiee", "remplacee") or voit:
            out.append((c, e, voit))
    return out


# ================================================================ rendu PDF (reportlab)
BLEU = (0.075, 0.12, 0.25)


def _styles():
    """Charte du dossier des cameras (videoprotection/charte.py)."""
    from reportlab.lib.styles import ParagraphStyle
    from . import charte as CH
    CH.polices()
    return {
        "h1": ParagraphStyle("h1", fontName=CH.BOLD, fontSize=18, leading=22, textColor=CH.NAVY, spaceAfter=8),
        "h2": ParagraphStyle("h2", fontName=CH.TITRE, fontSize=12, leading=15, textColor=CH.BLUE, spaceBefore=9,
                             spaceAfter=4),
        "p": ParagraphStyle("p", fontName=CH.REG, fontSize=9.5, leading=13.5, spaceAfter=5, textColor=CH.NAVY),
        "c": ParagraphStyle("c", fontName=CH.REG, fontSize=8, leading=10, textColor=CH.NAVY),
        "cb": ParagraphStyle("cb", fontName=CH.BOLD, fontSize=8, leading=10, textColor=CH.NAVY),
        "cbw": ParagraphStyle("cbw", fontName=CH.BOLD, fontSize=8, leading=10, textColor=CH.WHITE),
        "note": ParagraphStyle("note", fontName=CH.ITAL, fontSize=8, leading=10.5, textColor=CH.MUTED),
    }


_CTX = threading.local()


def _h(s):
    vus = getattr(_CTX, "sigles", None)
    if vus is not None:
        # Piece du dossier : codes techniques retires, sigles developpes
        s = M.developper(M.public(s), vus)
    s = str(s if s is not None else "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
    return re.sub(r"\[(?:à|À) (?:compléter|COMPLÉTER)[^\]]*\]", lambda m: '<font color="#c0392b">%s</font>' % m.group(0), s)


def _date_fr(s):
    """'2026-03-14' -> '14/03/2026' ; vide -> '-'."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    return "%s/%s/%s" % (m.group(3), m.group(2), m.group(1)) if m else (str(s) if s else "-")


def _doc(sortie, titre, projet, entete):
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate
    W, H = A4
    _CTX.sigles = set()          # premiere mention des sigles : par document

    from . import charte as CH
    CH.polices()

    def page(c, doc):
        c.saveState()
        CH.entete(c, W, H, titre, entete)
        CH.pied(c, W, "%s - %s" % (entete, titre))
        if projet:
            CH.filigrane(c, W, H)
        c.restoreState()
    doc = SimpleDocTemplate(sortie, pagesize=A4, leftMargin=40, rightMargin=40, topMargin=80, bottomMargin=50,
                            title=titre, author="Cockpit, module videoprotection")
    return doc, page


def _table(rows, largeurs, st, entete=True):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle
    from . import charte as CH
    data = [[Paragraph(_h(x), st["cbw"] if (entete and i == 0) else st["c"]) for x in r] for i, r in enumerate(rows)]
    t = Table(data, colWidths=largeurs, repeatRows=1 if entete else 0)
    # Charte : en-tete bleu marine, lignes alternees, filets fins
    style = [("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.Color(*CH.LINE)), ("VALIGN", (0, 0), (-1, -1), "TOP"),
             ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
             ("ROWBACKGROUNDS", (0, 1 if entete else 0), (-1, -1), [colors.Color(*CH.GREY_ROW), colors.white])]
    if entete:
        style.append(("BACKGROUND", (0, 0), (-1, 0), colors.Color(*CH.NAVY)))
    t.setStyle(TableStyle(style))
    return t


# Memes numeros que le bordereau ("Partie n")
PARTIES = [("", "Bordereau des pièces"), ("1", "Cerfa 13806*04"), ("2", "Rapport de présentation"),
           ("3", "Plans : masse, zones couvertes, détail par secteur"), ("4", "Changements depuis l'arrêté de référence"),
           ("5", "Fiches des caméras et planches des vues"), ("6", "Affiche et procédure du droit d'accès"),
           ("7", "Attestations"), ("8", "Annexes")]


def rendre_couverture(src, sortie, projet):
    """Couverture du dossier complet, charte du dossier des cameras."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfgen import canvas
    from . import charte as CH
    CH.polices()
    W, H = A4
    c = canvas.Canvas(sortie, pagesize=A4)
    c.setTitle("Dossier de vidéoprotection")
    c.setAuthor("Cockpit, module videoprotection")
    p = c.beginPath()
    p.moveTo(0, 0)
    p.lineTo(0, H)
    p.lineTo(W * 0.62, H)
    p.lineTo(W * 0.18, 0)
    p.close()
    c.setFillColorRGB(*CH.GREY_BG)
    c.drawPath(p, stroke=0, fill=1)
    c.drawImage(CH._logo(), 56, H - 230, 150, 150, mask="auto")
    y = H - 320
    c.setFillColorRGB(*CH.NAVY)
    for ln in simpleSplit("DEMANDE D'AUTORISATION D'UN SYSTÈME DE VIDÉOPROTECTION", CH.BOLD, 26, W - 112):
        c.setFont(CH.BOLD, 26)
        c.drawString(56, y, ln)
        y -= 30
    y -= 4
    c.setFillColorRGB(*CH.BLUE)
    c.setFont(CH.TITRE, 14)
    c.drawString(56, y, "%s – Circuit des 24 Heures" % (src["campagne"].get("nom") or "Dossier"))
    y -= 24
    aut = src["autorisation"]
    c.setFillColorRGB(*CH.NAVY)
    c.setFont(CH.REG, 10)
    c.drawString(56, y, "Arrêté de référence : %s" % (aut.get("numero") or "à compléter"))
    y -= 14
    c.drawString(56, y, "Code de la sécurité intérieure, articles L. 251-1 et suivants, R. 252-3")
    y -= 40
    c.setFont(CH.BOLD, 11)
    c.drawString(56, y, "SOMMAIRE")
    y -= 24
    for num, t in PARTIES:
        c.setFillColorRGB(*CH.NAVY)
        c.circle(62, y + 3.5, 6.5, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.setFont(CH.BOLD, 7)
        c.drawCentredString(62, y + 1.2, num or "-")
        c.setStrokeColorRGB(0x1F / 255, 0x9E / 255, 0x89 / 255)
        c.setLineWidth(0.8)
        c.line(70, y + 3.5, 92, y + 3.5)
        c.setFillColorRGB(*CH.NAVY)
        c.setFont(CH.REG, 10)
        c.drawString(100, y, t)
        y -= 21
    c.setFillColorRGB(*CH.MUTED)
    c.setFont(CH.REG, 7)
    c.drawString(56, 40, "Produit par Cockpit, module vidéoprotection, le %s%s" % (
        datetime.now().strftime("%d/%m/%Y"), " - PROJET : dossier non déposé, à relire" if projet else ""))
    CH.bandeau(c, W)
    if projet:
        CH.filigrane(c, W, H)
    c.save()


def rendre_bordereau(src, lignes, sortie, projet, entete):
    from reportlab.platypus import Paragraph, Spacer
    st = _styles()
    doc, page = _doc(sortie, "Bordereau des pièces", projet, entete)
    camp, aut = src["campagne"], src["autorisation"]
    els = [Paragraph("Demande d'autorisation d'un système de vidéoprotection", st["h1"]),
           Paragraph(_h("%s. Arrêté de référence : %s. Code de la sécurité intérieure, article R. 252-3." % (
               camp.get("nom") or "", aut.get("numero") or "[à compléter : numéro de l'arrêté]")), st["p"])]
    if projet:
        els.append(Paragraph("PROJET : dossier non verrouillé, à relire. Il ne doit pas être déposé en l'état.", st["note"]))
    els += [Spacer(1, 6), Paragraph("Bordereau des pièces", st["h2"]),
            _table([["Référence", "Pièce", "Statut", "Emplacement", "Observation"]] +
                   [[x["ref"], x["piece"], x["statut_lib"], x["ou"], x["note"]] for x in lignes],
                   [60, 190, 55, 70, 140], st),
            Spacer(1, 8),
            Paragraph("Parties du dossier : 1 Cerfa ; 2 Rapport de présentation ; 3 Plans ; 4 Changements depuis "
                      "l'arrêté de référence ; 5 Fiches des caméras et planches des vues ; 6 Affiche et droit d'accès ; 7 Attestations ; "
                      "8 Annexes.", st["p"])]
    doc.build(els, onFirstPage=page, onLaterPages=page)


SECTIONS_RAPPORT = [
    ("1. Objet de la demande", ["rapport_presentation.objet"]),
    ("2. Le site, son activité et sa fréquentation", ["rapport_presentation.activite", "horaires"]),
    ("3. Risques d'agression ou de vol", ["rapport_presentation.risques"]),
    ("4. Faits constatés", ["rapport_presentation.faits_constates"]),
    ("5. Finalités", ["rapport_presentation.finalite"]),
    ("6. Transmission, enregistrement et traitement des images (R. 252-3 5°)",
     ["technique.description", "technique.vms", "technique.stockage", "technique.chiffrement",
      "technique.synchronisation_horaire", "technique.liaison_4g", "rapport_presentation.usage"]),
    ("7. Sécurité des images (R. 252-3 6°)", ["securite.acces_poste", "securite.sauvegarde", "securite.destruction",
                                               "securite.comptes_nominatifs", "securite.mfa", "securite.incidents"]),
    ("8. Information du public (R. 252-3 7°)", ["affichage.nombre", "affichage.lieux", "affichage.modele",
                                                 "affichage.page_web"]),
    ("9. Conservation des images (R. 252-3 8°)", ["conservation_jours", "conservation_justification"]),
    ("10. Maintenance (R. 252-3 9°)", ["maintenance.societe", "maintenance.contrat"]),
    ("11. Droit d'accès (R. 252-3 10°)", ["droit_acces.service", "droit_acces.delai", "droit_acces.procedure"]),
    ("12. Conformité aux normes techniques (R. 252-3 11°)", ["installateur.nom", "installateur.certifie",
                                                              "installateur.numero", "installateur.date_certification"]),
]


def _valeur_lisible(chemin, v):
    if isinstance(v, bool):
        return "Oui" if v else "Non"
    if chemin == "conservation_jours" and v not in (None, ""):
        return "%s jours" % v
    return str(v)


def variables(texte, chg):
    """Remplace les nombres calcules par le module dans un texte saisi :
    {N_AJOUTEES} = cameras ajoutees depuis l'arrete de reference. Le texte
    d'une campagne verrouillee est rendu depuis la version figee : le nombre
    ne bouge plus apres le verrou."""
    tot = (chg or {}).get("totaux") or {}
    return str(texte).replace("{N_AJOUTEES}", str(tot.get("ajoutee", 0)))


def rendre_rapport(src, chg, sortie, projet, entete):
    from reportlab.platypus import PageBreak, Paragraph, Spacer
    st = _styles()
    don = src["don"]
    doc, page = _doc(sortie, "Rapport de présentation", projet, entete)
    els = [Paragraph("Rapport de présentation", st["h1"]),
           Paragraph("Code de la sécurité intérieure, article R. 252-3 1°. L'analyse d'impact (facultative) n'est pas "
                     "jointe : chaque élément est exposé ci-dessous.", st["note"])]
    for titre, chemins in SECTIONS_RAPPORT:
        els.append(Paragraph(_h(titre), st["h2"]))
        vals = [(c, R.lire(don, c)) for c in chemins]
        vals = [(c, v) for c, v in vals if not R.vide(v)]
        if titre.startswith("4.") and not vals:
            syn = F.synthese(src["faits"].get("lignes") or [])
            if syn:
                els.append(Paragraph(_h("Faits constatés agrégés, par année : " + " ; ".join(
                    "%s : %d" % (a["annee"], a["total"]) for a in syn) + ". Détail en annexe (partie 8)."), st["p"]))
            else:
                els.append(Paragraph("Facultatif : non renseigné.", st["note"]))
            continue
        if titre.startswith("2.") and not vals:
            els.append(Paragraph(_h("[à compléter : activité et fréquentation]"), st["p"]))
            continue
        if not vals:
            els.append(Paragraph(_h("[à compléter : %s]" % titre.split(". ", 1)[1].split(" (")[0].lower()), st["p"]))
            continue
        for c, v in vals:
            lib = R.CHAMPS[c]["libelle"] if c in R.CHAMPS else c
            if len(chemins) > 1:
                els.append(Paragraph(_h(lib), st["cb"]))
            els.append(Paragraph(_h(variables(_valeur_lisible(c, v), chg)), st["p"]))
        if titre.startswith("5."):
            fins = T._finalites(don)
            if fins:
                els.append(Paragraph(_h("Finalités cochées au Cerfa : " + " ; ".join(fins)), st["p"]))
    # Partie 4 : changements
    els += [PageBreak(), Paragraph("Changements depuis l'arrêté de référence", st["h1"])]
    aut = src["autorisation"]
    tot = chg["totaux"]
    els.append(Paragraph(_h("Arrêté de référence : %s. Caméras du périmètre en service sur les plans : %d ajoutée(s), "
                            "%d remplacée(s), %d modifiée(s), %d inchangée(s). Une caméra n'est « remplacée » que si "
                            "une ligne de l'arrêté lui est rattachée." % (
                                aut.get("numero") or "[à compléter]", tot.get("ajoutee", 0), tot.get("remplacee", 0),
                                tot.get("modifiee", 0), tot.get("inchangee", 0))), st["p"]))
    if chg["cameras"]:
        els.append(_table([["N°", "Caméra", "Changement", "Motifs", "Ligne(s) de l'arrêté", "Catégorie"]] +
                          [[x["numero"], x["nom"], x["statut_lib"], x["motifs"], x["lignes"] or "-", x["categorie"]]
                           for x in chg["cameras"]], [28, 126, 62, 86, 118, 95], st))
    ss = (chg["lignes_2025"] or {}).get("sans_suite") or []
    if ss:
        lib = {"retiree": "Retirée", "a_reposer": "4G reposée aux épreuves", "a_decider": "À décider"}
        els += [Spacer(1, 8), Paragraph("Lignes de l'arrêté sans équivalent dans le système actuel", st["h2"]),
                _table([["Ligne", "Nom à l'arrêté", "Sort"]] +
                       [[x["numero"], _propre(x["nom_2025"]), lib.get(x["statut"], x["statut"])] for x in ss],
                       [50, 300, 165], st)]
    doc.build(els, onFirstPage=page, onLaterPages=page)


def rendre_fiches(src, fiches, sect_de, sortie, projet, entete):
    from reportlab.platypus import KeepTogether, Paragraph, Spacer
    st = _styles()
    doc, page = _doc(sortie, "Fiches des caméras", projet, entete)
    els = [Paragraph("Fiches des caméras", st["h1"]),
           Paragraph(_h("Caméras ajoutées, modifiées ou remplacées depuis l'arrêté de référence, et toute caméra dont une "
                        "vue porte sur la voie publique. Positions et angles : voir les plans (partie 3). Type : caméra "
                        "fixe ou PTZ. Les codes de zones (P1A à P9C, T34, C9, HOU...) sont des désignations internes des "
                        "zones."), st["note"])]
    for c, e, voit in fiches:
        nom = _propre(c["nom"])
        titre = nom if nom.startswith(c["numero"]) else "%s - %s" % (c["numero"], nom)
        bloc = [Paragraph(_h(titre), st["h2"]),
                Paragraph(_h("Site : %s. Secteur : %s. Changement : %s%s. Catégorie : %s%s." % (
                    c.get("site") or "-", sect_de.get(c["id"], "non rattachée"),
                    STATUTS_EVOL.get(e.get("statut"), "-"),
                    (" (%s)" % ", ".join(MOTIFS.get(m, m) for m in e.get("motifs") or [])) if e.get("motifs") else "",
                    CATEGORIES[c["categorie"]], "" if c["valide"] else " (à valider)")), st["p"])]
        if e.get("lignes"):
            bloc.append(Paragraph(_h("Ligne(s) de l'arrêté : " + ", ".join(
                "%s (%s)" % (x["numero"], _propre(x["nom_2025"])) for x in e["lignes"])), st["p"]))
        bloc.append(_table([["Vue", "Type", "Catégorie", "Voie publique dans le champ", "Masques", "Angle"]] +
                           [[_propre(v["nom"]), "PTZ" if v["ptz"] else "Fixe", CATEGORIES[v["categorie"]],
                             M.VOIE_CHAMP.get(v.get("vpc"), "-"), M.MASQUES.get(v.get("masques"), "-"),
                             "Dessiné" if v.get("cone") else "À dessiner"] for v in c["vues"]],
                           [150, 32, 95, 80, 103, 55], st))
        bloc.append(Spacer(1, 6))
        els.append(KeepTogether(bloc))
    if not fiches:
        els.append(Paragraph("Aucune caméra concernée.", st["p"]))
    doc.build(els, onFirstPage=page, onLaterPages=page)


def _court(col):
    """En-tete de colonne : "Secteur 9" -> "S9", "Lieu non precise" -> "NP"."""
    m = re.match(r"Secteur (\d+)", col)
    return ("S" + m.group(1)) if m else ("NP" if M.sans_accent(col).lower().startswith("lieu non") else col)


def rendre_annexes(src, sortie, projet, entete):
    from reportlab.platypus import Paragraph, Spacer
    st = _styles()
    doc, page = _doc(sortie, "Annexes", projet, entete)
    els = [Paragraph("Annexes", st["h1"])]
    # Liste nominative des personnes habilitees (le Cerfa n'en porte que quatre)
    hab = src.get("habilites") or []
    els.append(Paragraph("Personnes habilitées à accéder aux images (Cerfa, rubrique 6)", st["h2"]))
    if hab:
        def droits(p):
            return ", ".join(x for x, k in (("direct", "direct"), ("relecture", "enregistrements"), ("export", "export"))
                             if p.get(k)) or "-"
        els += [Paragraph(_h("Liste nominative complète : %d personne%s." % (len(hab), "s" if len(hab) > 1 else "")),
                          st["note"]),
                _table([["N°", "Nom", "Prénom", "Fonction", "Employeur", "Accès aux images", "Habilitation", "Formation"]] +
                       [[str(i), p.get("nom", ""), p.get("prenom", ""), p.get("fonction", ""), p.get("employeur", ""),
                         droits(p), _date_fr(p.get("date_habilitation")), _date_fr(p.get("date_formation"))]
                        for i, p in enumerate(hab, 1)],
                       [22, 70, 62, 95, 75, 62, 52, 52], st), Spacer(1, 10)]
    else:
        els.append(Paragraph("[à compléter : aucune personne habilitée saisie]", st["note"]))
    lignes = src["faits"].get("lignes") or []
    if lignes:
        imps = src["faits"].get("imports") or []
        per = [i.get("periode") for i in imps if i.get("periode")]
        periode = (" Période : %s." % " ; ".join("%s à %s" % tuple(p) for p in per if len(p) == 2)) if per else ""
        els.append(Paragraph(_h("Chiffres agrégés et anonymes, sur toute la période ; chaque fait n'est compté "
                                "qu'une fois." + periode), st["note"]))
        for titre, axe, larg in (("Faits constatés par type et par année", "annee", 60),
                                 ("Faits constatés par type et par secteur", "secteur", None)):
            x = F.croiser(lignes, axe)
            n = len(x["colonnes"])
            lc = larg or max(28, int(395 / max(1, n)))
            entete = ["Type de fait"] + [c if axe == "annee" else _court(c) for c in x["colonnes"]] + ["Total"]
            els += [Paragraph(_h(titre), st["h2"]),
                    _table([entete] + [[r["type"]] + r["cases"] + [r["total"]] for r in x["lignes"]],
                           [90] + [lc] * n + [40], st)]
            if axe == "secteur":
                # Libelle court de l'import ("Secteur 9") -> nom du secteur du plan
                noms = {s["nom"].split(" - ")[0]: s["nom"] for s in src["secteurs"]}
                els.append(Paragraph(_h("Colonnes : " + " ; ".join("%s = %s" % (_court(c), noms.get(c, c)) for c in x["colonnes"]) + "."),
                                     st["note"]))
    else:
        els.append(Paragraph("Faits constatés : facultatif, aucun tableau agrégé validé.", st["note"]))
    ep = [e for e in src["epreuves"] if e.get("etat") != "retiree"]
    if ep:
        els += [Spacer(1, 8), Paragraph("Épreuves et périodes de démasquage", st["h2"]),
                _table([["Épreuve", "Du", "Au", "Démasquage"]] +
                       [[e.get("nom", ""), e.get("debut", ""), e.get("fin", ""),
                         ("%s au %s" % (e["debut_demasquage"], e["fin_demasquage"])) if e.get("debut_demasquage") else "-"]
                        for e in ep], [200, 80, 80, 150], st)]
    doc.build(els, onFirstPage=page, onLaterPages=page)


# ================================================================ documents unitaires
def _entete(src):
    return {"titre": src["campagne"].get("nom", ""), "site": "Circuit des 24 Heures",
            "numero": R.lire(src["don"], "numero_dossier")}


def generer(type_doc, src, rep_fonds, sortie, projet):
    """Un document unitaire depuis la source. -> info (dict)."""
    if type_doc == "cerfa":
        err, avert, annexe = C.remplir(src["don_cerfa"], sortie, brouillon=projet, filigrane="PROJET")
        if err and not projet:
            # Campagne verrouillee incomplete (verrou motive) : le Cerfa est
            # produit, marque INCOMPLET, jamais vide
            err, avert, annexe = C.remplir(src["don_cerfa"], sortie, brouillon=True, filigrane="INCOMPLET")
            return {"erreurs": len(err), "projet": True, "incomplet": True}
        return {"erreurs": len(err), "projet": projet}
    if type_doc.startswith("plan_"):
        tp = type_doc[5:]
        if tp != "masse" and not src["secteurs"]:
            raise Refus("Aucun secteur : proposez puis validez les secteurs")
        cams = cameras(src)
        incomplet = tp == "zones" and not a_traiter(src)["zones_completes"]
        info = P.rendre(tp, cams, src["secteurs"], rep_fonds, _entete(src), sortie, projet=projet or incomplet)
        info.update(projet=projet or incomplet, zones_incompletes=incomplet)
        return info
    if type_doc in T.MODELES:
        relu = bool((src["textes"].get(type_doc) or {}).get("relu"))
        info = T.rendre(type_doc, src["don"], sortie, relu=relu)
        info["projet"] = info["projet"] or projet
        return info
    raise Refus("Document inconnu")


# ================================================================ conservation des productions
def rep_productions(root, camp_id):
    return os.path.join(root, "uploads", "videoprotection", "productions", str(camp_id))


def enregistrer(d, root, camp, version, type_doc, nom, contenu, qui, projet, info=None):
    pid = str(uuid.uuid4())
    rep = rep_productions(root, camp["_id"])
    os.makedirs(rep, exist_ok=True)
    with open(os.path.join(rep, pid + ".pdf"), "wb") as s:
        s.write(contenu)
    doc = {"_id": pid, "campagne_id": camp["_id"], "version_id": (version or {}).get("_id"),
           "version_numero": (version or {}).get("numero"), "type": type_doc, "nom": nom, "projet": projet,
           "sha256": hashlib.sha256(contenu).hexdigest(), "taille": len(contenu), "cree_le": S.maintenant(),
           "cree_par": qui, "info": info or {}}
    d["vp_productions"].insert_one(doc)
    S.audit(d, qui, "production", cible=pid, detail={"type": type_doc, "sha256": doc["sha256"], "projet": projet,
                                                      "version": doc["version_numero"]})
    return doc


def lire_production(root, doc):
    with open(os.path.join(rep_productions(root, doc["campagne_id"]), doc["_id"] + ".pdf"), "rb") as s:
        contenu = s.read()
    if hashlib.sha256(contenu).hexdigest() != doc["sha256"]:
        raise Refus("Document conserve altere : empreinte differente")
    return contenu


def nom_document(type_doc, src, projet):
    base = {"cerfa": "Cerfa_13806-04", "plan_masse": "Plan_masse", "plan_zones": "Plan_zones",
            "plan_secteurs": "Plan_secteurs", "affiche": "affiche", "droit_acces": "droit_acces",
            "dossier": "Dossier_videoprotection"}[type_doc]
    num = re.sub(r"[^\w-]+", "_", str(R.lire(src["don"], "numero_dossier") or "campagne"))
    return "%s_%s%s.pdf" % (base, num, "_PROJET" if projet else "")


def document(d, root, camp, type_doc, qui):
    """Document unitaire. Campagne verrouillee : celui deja produit pour la
    version deposee (memes octets), sinon produit depuis la version et
    conserve. -> (nom, contenu, info)"""
    src, version = source(d, camp)
    projet = version is None
    if version is not None:
        deja = d["vp_productions"].find_one({"version_id": version["_id"], "type": type_doc}, sort=[("cree_le", 1)])
        if deja:
            return deja["nom"], lire_production(root, deja), dict(deja.get("info") or {}, conserve=True)
    fd, sortie = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        info = generer(type_doc, src, os.path.join(root, "uploads", "videoprotection", "fonds"), sortie, projet)
        _controle_pdf(sortie, type_doc)
        with open(sortie, "rb") as s:
            contenu = s.read()
    finally:
        os.remove(sortie)
    nom = nom_document(type_doc, src, info.get("projet", projet))
    if version is None:
        # Document PROJET unitaire : non conserve (il change a chaque saisie) ;
        # le dossier complet, lui, est toujours conserve
        return nom, contenu, dict(info, sha256=hashlib.sha256(contenu).hexdigest())
    doc = enregistrer(d, root, camp, version, type_doc, nom, contenu, qui, info.get("projet", projet),
                      {k: v for k, v in info.items() if isinstance(v, (int, float, bool, str))})
    return nom, contenu, dict(info, production_id=doc["_id"], sha256=doc["sha256"])


def _controle_pdf(chemin, type_doc, pages=None):
    """Refuse un PDF portant un element interdit. Le Cerfa porte les
    coordonnees legitimes du declarant (telephone, SIRET) : seuls les motifs
    techniques y sont cherches."""
    texte = texte_pdf(chemin, pages)
    trouve = verifier_confidentialite(texte)
    if type_doc == "cerfa":
        trouve = [t for t in trouve if t[0] in ("adresse IP", "adresse MAC", "identifiant technique (UUID)",
                                                "identifiant technique (base)", "flux video", "code technique")]
    if trouve:
        raise Refus("Element confidentiel dans le document (%s) : generation arretee. %s" % (
            trouve[0][0], "; ".join(sorted({t[0] for t in trouve}))))


# ================================================================ dossier complet
ETAPES = ["Source et controles", "Bordereau", "Cerfa", "Rapport de presentation", "Plan de masse",
          "Plan des zones", "Plans de secteur", "Fiches des cameras", "Planches des vues", "Affiche et droit d'acces",
          "Attestations", "Annexes", "Assemblage et controle"]


def _pistes(d):
    """Cles des vues de piste : jamais de capture dans une piece du dossier."""
    return {f.get("cle") for f in d["vp_cameras"].find({"piste": True})}


def assembler(d, root, camp, qui, progression=lambda i, msg: None):
    """Dossier complet en un PDF. -> production (dict)"""
    import fitz
    progression(0, ETAPES[0])
    src, version = source(d, camp)
    projet = version is None
    if version is not None:
        deja = d["vp_productions"].find_one({"version_id": version["_id"], "type": "dossier"}, sort=[("cree_le", 1)])
        if deja:
            progression(len(ETAPES), "Dossier deja produit pour la version deposee")
            return deja
    rep_fonds = os.path.join(root, "uploads", "videoprotection", "fonds")
    cams = cameras(src)
    sect_de = {}
    par, _ = P.repartir(P.filtrer_eloignes(cams)[0], src["secteurs"])
    for s in src["secteurs"]:
        for c in par.get(s["id"], []):
            sect_de[c["id"]] = s["nom"]
    ent = "%s%s" % (src["campagne"].get("nom") or "Dossier", " - PROJET" if projet else "")
    tmp = tempfile.mkdtemp(prefix="vp_dossier_")
    morceaux = []     # (chemin, type pour le controle)

    def f(nom):
        return os.path.join(tmp, nom + ".pdf")
    try:
        progression(1, ETAPES[1])
        rendre_couverture(src, f("00_couverture"), projet)
        morceaux.append((f("00_couverture"), "texte"))
        rendre_bordereau(src, bordereau(src, cams), f("01_bordereau"), projet, ent)
        morceaux.append((f("01_bordereau"), "texte"))
        progression(2, ETAPES[2])
        generer("cerfa", src, rep_fonds, f("02_cerfa"), projet)
        morceaux.append((f("02_cerfa"), "cerfa"))
        progression(3, ETAPES[3])
        rendre_rapport(src, changements(src, cams), f("03_rapport"), projet, ent)
        morceaux.append((f("03_rapport"), "texte"))
        for i, tp in ((4, "plan_masse"), (5, "plan_zones"), (6, "plan_secteurs")):
            progression(i, ETAPES[i])
            if tp != "plan_masse" and not src["secteurs"]:
                continue
            generer(tp, src, rep_fonds, f("0%d_%s" % (i, tp)), projet)
            morceaux.append((f("0%d_%s" % (i, tp)), "texte"))
        progression(7, ETAPES[7])
        rendre_fiches(src, fiches_a_produire(src, cams), sect_de, f("07_fiches"), projet, ent)
        morceaux.append((f("07_fiches"), "texte"))
        progression(8, ETAPES[8])
        from . import planches as PL
        its = PL.items(cams, sect_de, os.path.join(root, "uploads", "camera_snapshots"), _pistes(d))
        PL.rendre(its, f("07b_planches"), "Planches des vues des caméras",
                  "%s – %s" % (src["campagne"].get("nom") or "Dossier", "Circuit des 24 Heures"), projet)
        morceaux.append((f("07b_planches"), "texte"))
        progression(9, ETAPES[9])
        for cle in ("affiche", "droit_acces"):
            generer(cle, src, rep_fonds, f("08_" + cle), projet)
            morceaux.append((f("08_" + cle), "texte"))
        progression(10, ETAPES[10])
        for p in src["pieces"]:
            if p.get("rubrique") != "installateur" or p.get("etat") == "retiree":
                continue
            ext = os.path.splitext(p.get("nom_original") or "")[1].lower()
            chemin = os.path.join(root, "uploads", "videoprotection", str(camp["_id"]), p["_id"] + ext)
            if not os.path.exists(chemin):
                continue
            with open(chemin, "rb") as s:
                brut = s.read()
            if hashlib.sha256(brut).hexdigest() != p.get("sha256"):
                raise Refus("Attestation alteree : empreinte differente (%s)" % p.get("nom_original"))
            cible = f("09_%s" % p["_id"][:8])
            if ext == ".pdf":
                with open(cible, "wb") as s:
                    s.write(brut)
            else:
                with fitz.open() as img_doc:
                    pg = img_doc.new_page()
                    pg.insert_image(pg.rect, stream=brut, keep_proportion=True)
                    img_doc.save(cible)
            morceaux.append((cible, "piece"))
        progression(11, ETAPES[11])
        rendre_annexes(src, f("10_annexes"), projet, ent)
        morceaux.append((f("10_annexes"), "texte"))
        progression(12, ETAPES[12])
        # Controle de confidentialite de chaque partie produite par le module
        for chemin, typ in morceaux:
            if typ in ("texte", "cerfa"):
                _controle_pdf(chemin, typ)
        final = f("dossier")
        with fitz.open() as out:
            for chemin, _ in morceaux:
                with fitz.open(chemin) as part:
                    out.insert_pdf(part)
            n = len(out)
            for i, pg in enumerate(out):
                # Planches (paysage) : bandeau bleu marine en bas a droite, numero en blanc
                paysage = pg.rect.width > pg.rect.height
                pg.insert_text((pg.rect.width - 150, pg.rect.height - (4 if paysage else 12)),
                               "%sPage %d / %d" % ("PROJET - " if projet else "", i + 1, n), fontsize=7,
                               color=(1, 1, 1) if paysage else (0.8, 0.1, 0.1) if projet else (0.3, 0.3, 0.3))
            out.set_metadata({"title": "Dossier de videoprotection - %s" % (src["campagne"].get("nom") or ""),
                              "author": "Cockpit, module videoprotection", "creationDate": "", "modDate": ""})
            # garbage=4 : un flux identique (logo, fond de plan repris d'un plan a l'autre) n'est garde qu'une fois
            out.save(final, garbage=4, deflate=True)
        with open(final, "rb") as s:
            contenu = s.read()
        nom = nom_document("dossier", src, projet)
        return enregistrer(d, root, camp, version, "dossier", nom, contenu, qui, projet,
                           {"pages": n, "parties": len(morceaux), "genere_le": datetime.now().isoformat(timespec="seconds")})
    finally:
        for x in os.listdir(tmp):
            try:
                os.remove(os.path.join(tmp, x))
            except OSError:
                pass
        try:
            os.rmdir(tmp)
        except OSError:
            pass
