#!/usr/bin/env python3
"""Remplissage automatique du Cerfa 13806*04 (demande d'autorisation de vidéoprotection).

  python cerfa_13806.py telecharger                       récupère le Cerfa officiel vierge
  python cerfa_13806.py remplir donnees.json sortie.pdf   contrôle les données puis remplit
  python cerfa_13806.py calibrage sortie.pdf              affiche tous les emplacements

Principe : le formulaire officiel n'est jamais redessiné. Le texte est posé par-dessus.
Les positions ont été relevées sur un exemplaire imprimé de la version *04, puis recalées
automatiquement sur le PDF officiel à partir de ses propres libellés (ANCRES).
La signature et le cachet restent manuels : le programme ne les remplit jamais.

Dépendances : pypdf, reportlab, pdfplumber.
"""
import argparse, datetime, io, json, re, sys, unicodedata, urllib.request
from pathlib import Path

import pdfplumber
from pypdf import PdfReader, PdfWriter
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

VERSION = "13806*04"
ICI = Path(__file__).resolve().parent
OFFICIEL = ICI / "cerfa_13806-04_officiel.pdf"
FICHE = "https://www.formulaires.service-public.gouv.fr/gf/showFormulaireSignaletiqueConsulter.do?numCerfa=13806"
SOURCES = [
    "https://www.formulaires.service-public.gouv.fr/gf/cerfa_13806.do",
    "https://www.aisne.gouv.fr/index.php/contenu/telechargement/17529/121042/file/"
    "Cerfa%2013806-04-Demande%20vid%C3%A9oprotection.pdf",
]
POLICE, TAILLE, TAILLE_MIN = "Helvetica", 9.0, 6.5
ENCRE = (0.05, 0.10, 0.45)

# ---------------------------------------------------------------- géométrie
# Points PDF, origine en haut à gauche, y = ligne de base.
# Champ texte : (page, x, y, largeur[, taille]). Case : (page, x centre, y centre).
TEXTE = {
    "departement": (1, 350, 202.5, 26, 11),
    "dossier_modification": (1, 283, 259, 53), "dossier_renouvellement": (1, 283, 282, 53),
    "declarant.nom": (1, 130, 327, 415), "declarant.prenom": (1, 94, 336.5, 262),
    "declarant.fonction": (1, 401, 336.5, 150), "declarant.raison_sociale": (1, 390, 346, 156),
    "declarant.sigle": (1, 284, 355.3, 262), "declarant.activite": (1, 79, 364.5, 467),
    "declarant.voie": (1, 80, 394, 465), "declarant.code_postal": (1, 106, 402, 80),
    "declarant.commune": (1, 236, 402, 310), "declarant.telephone": (1, 90, 411.8, 97),
    "declarant.mail": (1, 216, 411.8, 308),
    "contact_forces.nom": (1, 367, 421, 179), "contact_forces.telephone": (1, 91, 430.2, 300),
    "horaires": (1, 274, 501.5, 270), "risques": (1, 44, 532, 500),
    "finalite_autre": (1, 112, 691, 80),
    "site.voie": (2, 81, 93, 315), "site.code_postal": (2, 404, 93, 52),
    "site.commune": (2, 467, 93, 88),
    "nb_interieures": (2, 196, 110, 28, 11), "nb_exterieures": (2, 460, 110, 28, 11),
    "nb_voie_publique": (2, 327, 143, 45, 11), "superficie": (2, 160, 165.5, 32),
    "conservation": (2, 253, 351.5, 32, 12),
    "installateur.nom": (2, 180, 437.5, 230), "installateur.numero": (2, 501, 437.5, 48),
    "exploitation.voie": (2, 43, 641.5, 385), "exploitation.code_postal": (2, 430, 641.5, 36),
    "exploitation.commune": (2, 470, 641.5, 84), "exploitation.service": (2, 345, 654.5, 197),
    "exploitation.personne": (2, 370, 666, 174),
    "nb_affiches": (3, 328, 78, 175), "lieu_affiches": (3, 222, 87.3, 320),
    "droit_acces.nom": (3, 67, 146.5, 148), "droit_acces.prenom": (3, 249, 146.5, 80),
    "droit_acces.fonction": (3, 444, 146.5, 104), "droit_acces.service": (3, 129, 167.5, 198),
    "droit_acces.telephone": (3, 384, 167.5, 160), "droit_acces.voie": (3, 44, 201.5, 392),
    "droit_acces.code_postal": (3, 440, 201.5, 36), "droit_acces.commune": (3, 478, 201.5, 78),
    "fonction_signataire": (3, 184, 213, 355), "date": (3, 402, 246, 132),
}
# Textes pouvant courir sur deux lignes : clé -> deuxième ligne.
SUITE = {
    "declarant.activite": (1, 45, 374.3, 500),
    "acces_poste": (2, 43, 731.3, 496),
    "sauvegarde": (2, 43, 767, 496), "destruction": (2, 43, 792, 496),
}
TEXTE["sauvegarde"] = (2, 302, 755, 240)
TEXTE["destruction"] = (2, 220, 780, 322)
TEXTE["acces_poste"] = (2, 489, 718.5, 52)

for i, y in enumerate((518.5, 528.2, 538, 548)):
    TEXTE[f"personne{i}.nom"] = (2, 68, y, 133)
    TEXTE[f"personne{i}.prenom"] = (2, 236, y, 81)
    TEXTE[f"personne{i}.fonction"] = (2, 359, y, 181)
for i in range(8):
    y = 244 + i * 9.75
    for cle, x, l in (("numero", 117, 49), ("extension", 173, 66), ("type", 244, 78),
                      ("voie", 327, 116), ("code_postal", 448, 37), ("commune", 491, 60)):
        TEXTE[f"perimetre{i}.{cle}"] = (2, x, y, l, 7.5)

CASES = {
    "nature.nouveau": (1, 48.6, 232), "nature.modification": (1, 48.2, 254.8),
    "nature.renouvellement": (1, 48, 278.5),
    "perimetre_voie_publique": (2, 469, 202.8),
    "retransmission.oui": (2, 284.5, 372.3), "retransmission.non": (2, 320.8, 372.3),
    "retransmission.temps_reel": (2, 278.5, 391.5), "retransmission.differe": (2, 278.9, 399.8),
    "certifie.oui": (2, 348.3, 413.9), "certifie.non": (2, 415.5, 413.9),
    "attestation.oui": (2, 147.2, 453.8), "attestation.non": (2, 189.5, 453.8),
    "delegataire.oui": (2, 335, 557.7), "delegataire.non": (2, 359.5, 557.7),
}
# Finalités. Le troisième élément dit si une personne de droit privé peut la demander.
FINALITES = {
    "batiments_publics": (45.6, 549.8, False), "terrorisme": (287, 549.8, False),
    "defense_nationale": (45.4, 559.5, False), "risques_naturels": (287, 559.8, False),
    "flux_transport": (45.4, 569, False), "secours_incendie": (287.5, 569, False),
    "infractions_circulation": (45.3, 578.8, False), "parcs_attraction": (287.6, 578.8, False),
    "lieux_exposes_voie_publique": (45.2, 588.3, False), "fraudes_douanieres": (44.8, 606.3, False),
    "assurance_vehicules": (45, 624.4, False), "abandon_dechets": (44.8, 633.6, False),
    "lieux_ouverts_public": (45, 643.3, True), "abords_immediats_terrorisme": (44.6, 661.8, True),
    "abords_commercants": (44.6, 680, False), "autre": (44.6, 689.8, False),
}
for _c, (_x, _y, _p) in FINALITES.items():
    CASES["finalite." + _c] = (1, _x, _y)

# Libellés du formulaire servant au recalage : (page, texte, x gauche, ligne de base).
ANCRES = [
    (1, "Veuillez indiquer dans la case", 45.4, 171.0), (1, "Demande d'autorisation d'un nouveau", 55.8, 235.0),
    (1, "Dénomination de la collectivité", 45.0, 346.6), (1, "Eventuellement nom usuel", 45.0, 355.6),
    (1, "Horaires d'ouverture", 43.9, 500.8), (1, "Régulation des flux", 54.0, 571.2),
    (1, "Secours aux personnes", 295.2, 571.2), (1, "Sécurité des installations accueillant", 295.2, 580.9),
    (1, "Prévention et constatation des infractions", 53.3, 635.3), (1, "exposés à des actes de terrorisme", 41.0, 672.4),
    (2, "vidéoprotégé, dans ce cas", 48.6, 65.0), (2, "Nombre de caméras intérieures", 51.1, 110.3),
    (2, "Nombre de caméras extérieures", 318.6, 110.8), (2, "Pour les systèmes de moins", 47.9, 157.0),
    (2, "Délimitation du périmètre", 47.9, 215.0), (2, "Retransmission en temps différé", 44.3, 400.6),
    (2, "Numéro de certification", 405.0, 437.6), (2, "Une de ces personnes", 44.3, 559.0),
    (2, "Adresse du lieu de traitement", 42.1, 615.4), (2, "Modalités de destructions", 43.2, 780.0),
    (3, "Veuillez indiquer ci-après le nombre", 46.1, 77.0), (3, "Fonction de cette personne", 343.1, 147.6),
    (3, "ou service responsable", 43.9, 167.4), (3, "Numéro de voie", 44.6, 189.0),
    (3, "SIGNATURE ET CACHET", 40.3, 245.9),
]


# ---------------------------------------------------------------- recalage
def _norme(s):
    s = unicodedata.normalize("NFKD", s.lower().replace("\u2019", "'"))
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)))


def _positions(page):
    """Caractères utiles de la page : texte normalisé continu + position de chacun."""
    car = []
    for mot in page.extract_words(x_tolerance=1.5, y_tolerance=2, return_chars=True):
        for c in mot["chars"]:
            for n in _norme(c["text"]):
                car.append((n, c["x0"], page.height - (c["matrix"][5] if c.get("upright", True) else c["y0"])))
    return "".join(c[0] for c in car), car


def _affine(paires):
    """Moindres carrés (x, y) -> (x', y') sans dépendance à numpy."""
    def resoudre(cible):
        m = [[0.0] * 4 for _ in range(3)]
        for (x, y), but in paires:
            v = (x, y, 1.0)
            for i in range(3):
                for j in range(3):
                    m[i][j] += v[i] * v[j]
                m[i][3] += v[i] * but[cible]
        for i in range(3):
            p = max(range(i, 3), key=lambda k: abs(m[k][i])); m[i], m[p] = m[p], m[i]
            if abs(m[i][i]) < 1e-9:
                raise ValueError("ancres alignées")
            for k in range(3):
                if k != i:
                    f = m[k][i] / m[i][i]
                    m[k] = [a - f * b for a, b in zip(m[k], m[i])]
        return [m[i][3] / m[i][i] for i in range(3)]
    ax, ay = resoudre(0), resoudre(1)
    return lambda x, y: (ax[0] * x + ax[1] * y + ax[2], ay[0] * x + ay[1] * y + ay[2])


def recaler(pdf, strict=True):
    """Renvoie {page logique: (index page réelle, transformation, écart maximal, nb ancres)}."""
    res = {}
    with pdfplumber.open(pdf) as doc:
        pages = [_positions(p) for p in doc.pages]
        for num in (1, 2, 3):
            meilleur = None
            for idx, (texte, car) in enumerate(pages):
                paires = []
                for p, lib, x, y in ANCRES:
                    cle = _norme(lib)
                    if p == num and texte.count(cle) >= 1:
                        # un libellé répété : on garde l'occurrence la plus proche
                        occ = [car[m.start()] for m in re.finditer(cle, texte)]
                        o = min(occ, key=lambda c: abs(c[1] - x) + abs(c[2] - y))
                        paires.append(((x, y), (o[1], o[2])))
                if len(paires) >= 4 and (meilleur is None or len(paires) > len(meilleur[1])):
                    meilleur = (idx, paires)
            if meilleur is None:
                if strict:
                    raise SystemExit(f"Page {num} du Cerfa non reconnue : PDF scanné, ou nouvelle version du formulaire. "
                                     "Ne pas remplir sans nouveau calibrage.")
                res[num] = (num - 1, lambda x, y: (x, y), None, 0); continue
            idx, paires = meilleur
            f = _affine(paires)
            ecart = lambda q: max(abs(f(*q[0])[0] - q[1][0]), abs(f(*q[0])[1] - q[1][1]))
            while len(paires) > 4 and ecart(max(paires, key=ecart)) > 2.5:   # écarte les ancres aberrantes
                paires.remove(max(paires, key=ecart)); f = _affine(paires)
            e = max(map(ecart, paires))
            if e > 4 and strict:
                raise SystemExit(f"Page {num} : recalage imprécis ({e:.1f} pt). Vérifier la version du Cerfa.")
            res[num] = (idx, f, e, len(paires))
    return res


# ---------------------------------------------------------------- contrôles
def lire(d, chemin, defaut=""):
    for k in chemin.split("."):
        d = d.get(k) if isinstance(d, dict) else None
    return defaut if d is None else d


def controler(d):
    """Renvoie (erreurs bloquantes, avertissements)."""
    err, avert = [], []
    nature = lire(d, "nature")
    if nature not in ("nouveau", "modification", "renouvellement"):
        err.append("Rubrique 1 : nature de la demande absente.")
    elif nature != "nouveau" and not lire(d, "numero_dossier"):
        err.append("Rubrique 1 : numéro de dossier obligatoire pour une modification ou un renouvellement.")
    for c in ("nom", "prenom", "fonction", "raison_sociale", "activite", "voie", "code_postal", "commune", "telephone", "mail"):
        if not lire(d, f"declarant.{c}"):
            err.append(f"Rubrique 2 : déclarant, « {c} » absent.")
    if not lire(d, "contact_forces.nom") or not lire(d, "contact_forces.telephone"):
        err.append("Rubrique 2 : contact des forces de l'ordre incomplet.")
    fin = lire(d, "finalites", [])
    if not fin:
        err.append("Rubrique 3 : aucune finalité cochée.")
    for f in fin:
        if f not in FINALITES:
            err.append(f"Rubrique 3 : finalité inconnue « {f} ».")
        elif lire(d, "personne_privee", True) and not FINALITES[f][2]:
            err.append(f"Rubrique 3 : « {f} » n'est pas ouverte à l'ACO, personne morale de droit privé.")
    if not lire(d, "risques"):
        avert.append("Rubrique 3 : faits ou risques non décrits.")
    per = lire(d, "perimetre", [])
    nbs = [lire(d, "cameras." + c, None) for c in ("interieures", "exterieures", "voie_publique")]
    if per and any(n is not None for n in nbs):
        err.append("Rubrique 4 : remplir 4-1 ou 4-2, jamais les deux.")
    elif per and len(per) > 8:
        err.append("Rubrique 4-2 : huit adresses au maximum.")
    elif not per:
        if any(not isinstance(n, int) or n < 0 for n in nbs):
            err.append("Rubrique 4-1 : nombre de caméras absent pour au moins une catégorie.")
        elif lire(d, "cameras.total", None) != sum(nbs):
            err.append(f"Rubrique 4-1 : la somme des catégories ({sum(nbs)}) diffère du total de l'état récapitulatif.")
        if (nbs[2] or 0) > 0 and "abords_immediats_terrorisme" not in fin:
            avert.append("Caméras sur la voie publique sans la finalité « abords immédiats » : fondement à justifier.")
    cons = lire(d, "conservation_jours", None)
    if not isinstance(cons, int) or not 0 <= cons <= 30:
        err.append("Rubrique 5 : conservation attendue entre 0 et 30 jours.")
    if lire(d, "retransmission.active", None) not in (True, False):
        err.append("Rubrique 5 : retransmission non renseignée.")
    elif lire(d, "retransmission.active") and not (lire(d, "retransmission.temps_reel") or lire(d, "retransmission.differe")):
        err.append("Rubrique 5 : préciser temps réel ou différé.")
    cert = lire(d, "installateur.certifie", None)
    if cert not in (True, False):
        err.append("Rubrique 5 : indiquer si l'installateur est certifié.")
    elif cert and (not lire(d, "installateur.nom") or not re.search(r"[1-9A-Za-z]", str(lire(d, "installateur.numero")))):
        err.append("Rubrique 5 : installateur certifié sans nom ou sans numéro de certification.")
    elif not cert:
        avert.append("Rubrique 5 : joindre le Cerfa 51336 (questionnaire de conformité).")
    if lire(d, "installateur.attestation", None) not in (True, False):
        err.append("Rubrique 5 : indiquer si l'attestation de conformité a été remise.")
    pers = lire(d, "personnes", [])
    if not pers:
        err.append("Rubrique 6 : aucune personne habilitée.")
    for p in pers:
        if not (p.get("nom") and p.get("prenom") and p.get("fonction")):
            err.append(f"Rubrique 6 : habilitation non nominative ({p.get('nom') or p.get('fonction') or 'ligne vide'}).")
    if lire(d, "delegataire", None) not in (True, False):
        err.append("Rubrique 6 : préciser si une personne relève d'une société délégataire.")
    for c, l in (("acces_poste", "contrôle d'accès au poste"), ("sauvegarde", "protection des enregistrements"), ("destruction", "destruction")):
        if not lire(d, "securite." + c):
            err.append(f"Rubrique 8 : {l} non décrit.")
    if not lire(d, "affichage.nombre") or not lire(d, "affichage.lieux"):
        err.append("Rubrique 9 : nombre ou emplacement des affiches absent.")
    if not (lire(d, "droit_acces.nom") or lire(d, "droit_acces.service")) or not lire(d, "droit_acces.telephone"):
        err.append("Rubrique 10 : service ou personne du droit d'accès incomplet.")
    if not lire(d, "fonction_signataire"):
        err.append("Rubrique 10 : fonction habilitant à signer absente.")
    return err, avert


# ---------------------------------------------------------------- écriture
def _valeurs(d):
    """Traduit les données métier en champs texte et cases du formulaire."""
    t, c = {}, set()
    t["departement"] = lire(d, "departement", "72")
    nat = lire(d, "nature")
    if nat: c.add("nature." + nat)
    if nat in ("modification", "renouvellement"): t["dossier_" + nat] = lire(d, "numero_dossier")
    for bloc in ("declarant", "contact_forces", "exploitation", "droit_acces"):
        for k, v in (lire(d, bloc, {}) or {}).items(): t[f"{bloc}.{k}"] = v
    for k in ("horaires", "risques", "finalite_autre", "fonction_signataire", "date"): t[k] = lire(d, k)
    for f in lire(d, "finalites", []): c.add("finalite." + f)
    per = lire(d, "perimetre", [])
    if per:
        for i, a in enumerate(per[:8]):
            for k, v in a.items(): t[f"perimetre{i}.{k}"] = v
        if lire(d, "perimetre_voie_publique", False): c.add("perimetre_voie_publique")
    else:
        for k, v in (lire(d, "site", {}) or {}).items(): t["site." + k] = v
        for a, b in (("interieures", "nb_interieures"), ("exterieures", "nb_exterieures"), ("voie_publique", "nb_voie_publique")):
            t[b] = lire(d, "cameras." + a)
        t["superficie"] = lire(d, "superficie")
    t["conservation"] = lire(d, "conservation_jours")
    ouinon = lambda nom, v: c.add(f"{nom}.{'oui' if v else 'non'}") if v in (True, False) else None
    ouinon("retransmission", lire(d, "retransmission.active", None))
    if lire(d, "retransmission.temps_reel", False): c.add("retransmission.temps_reel")
    if lire(d, "retransmission.differe", False): c.add("retransmission.differe")
    ouinon("certifie", lire(d, "installateur.certifie", None))
    ouinon("attestation", lire(d, "installateur.attestation", None))
    t["installateur.nom"], t["installateur.numero"] = lire(d, "installateur.nom"), lire(d, "installateur.numero")
    for i, p in enumerate(lire(d, "personnes", [])[:4]):
        for k in ("nom", "prenom", "fonction"): t[f"personne{i}.{k}"] = p.get(k, "")
    ouinon("delegataire", lire(d, "delegataire", None))
    for k in ("acces_poste", "sauvegarde", "destruction"): t[k] = lire(d, "securite." + k)
    t["nb_affiches"], t["lieu_affiches"] = lire(d, "affichage.nombre"), lire(d, "affichage.lieux")
    return {k: str(v) for k, v in t.items() if v not in ("", None) and k in TEXTE}, c


def _tient(txt, larg, taille):
    """Plus grande taille qui tient dans la largeur, ou None."""
    while taille >= TAILLE_MIN:
        if stringWidth(txt, POLICE, taille) <= larg: return taille
        taille -= 0.25
    return None


def _couper(txt, l1, l2, taille):
    mots, a = txt.split(), []
    while mots and stringWidth(" ".join(a + [mots[0]]), POLICE, taille) <= l1: a.append(mots.pop(0))
    b = " ".join(mots)
    return (" ".join(a), b) if stringWidth(b, POLICE, taille) <= l2 else None


def _poser(gabarit, ecrits, coches, sortie, filigrane=None, cadres=False):
    recal = recaler(gabarit, strict=not filigrane)
    lecteur, ecrivain = PdfReader(str(gabarit)), PdfWriter()
    for num in range(len(lecteur.pages)):
        page = lecteur.pages[num]
        L, H = float(page.mediabox.width), float(page.mediabox.height)
        if "/Annots" in page:                                   # champs éventuels : ils masqueraient le texte posé
            from pypdf.generic import ArrayObject, NameObject
            page[NameObject("/Annots")] = ArrayObject(x for x in page["/Annots"] if x.get_object().get("/Subtype") != "/Widget")
        tampon = io.BytesIO(); cv = canvas.Canvas(tampon, pagesize=(L, H)); cv.setFillColorRGB(*ENCRE); cv.setStrokeColorRGB(*ENCRE)
        for logique, (idx, f, _, _) in recal.items():
            if idx != num: continue
            for p, x, y, txt, taille in ecrits:
                if p == logique:
                    X, Y = f(x, y); cv.setFont(POLICE, taille); cv.drawString(X, H - Y + 0.8, txt)
            for cle in coches:
                p, x, y = CASES[cle]
                if p == logique:
                    X, Y = f(x, y); Y = H - Y; cv.setLineWidth(1.3)
                    cv.line(X - 3, Y - 3, X + 3, Y + 3); cv.line(X - 3, Y + 3, X + 3, Y - 3)
            if cadres:
                cv.setLineWidth(0.3)
                for cle, g in {**TEXTE, **{k + "*": v for k, v in SUITE.items()}}.items():
                    if g[0] == logique:
                        X, Y = f(g[1], g[2]); cv.rect(X, H - Y - 1.5, g[3], 8)
        if filigrane:
            cv.saveState(); cv.setFillColorRGB(.8, .1, .1); cv.setFillAlpha(.16); cv.translate(L / 2, H / 2); cv.rotate(50)
            cv.setFont("Helvetica-Bold", 46); cv.drawCentredString(0, 0, filigrane); cv.restoreState()
        cv.showPage(); cv.save(); tampon.seek(0)
        page.merge_page(PdfReader(tampon).pages[0]); ecrivain.add_page(page)
    with open(sortie, "wb") as s: ecrivain.write(s)
    return recal


def remplir(d, sortie, gabarit=OFFICIEL, brouillon=False, filigrane="BROUILLON"):
    """Remplit le Cerfa. Renvoie (erreurs, avertissements, textes à reporter en annexe)."""
    err, avert = controler(d)
    if err and not brouillon:
        return err, avert, []
    champs, coches = _valeurs(d)
    ecrits, annexe = [], []
    for cle, txt in champs.items():
        p, x, y, l, *t = TEXTE[cle]; t = t[0] if t else TAILLE
        if cle == "departement" or cle == "conservation":      # une position par chiffre
            for i, ch in enumerate(txt.rjust(2)): ecrits.append((p, x + i * (12.6 if cle == "departement" else 16.5), y, ch, t))
            continue
        if cle == "acces_poste":                               # la première ligne est trop courte
            p, x, y, l = SUITE[cle]
        taille = _tient(txt, l, t)
        if taille: ecrits.append((p, x, y, txt, taille)); continue
        coupe = None
        if cle in SUITE and cle != "acces_poste":
            p2, x2, y2, l2 = SUITE[cle]
            for tt in (9, 8.5, 8, 7.5, 7, 6.5):
                coupe = _couper(txt, l, l2, tt)
                if coupe: break
        if coupe:
            ecrits += [(p, x, y, coupe[0], tt), (p2, x2, y2, coupe[1], tt)]
        else:
            renvoi = "Voir annexe" if l > 60 else "Annexe"
            ecrits.append((p, x, y, renvoi, min(t, 8))); annexe.append((cle, txt))
    pers = lire(d, "personnes", [])
    if len(pers) > 4:
        annexe.append(("personnes", f"{len(pers)} personnes habilitées : joindre la liste nominative complète."))
    _poser(gabarit, ecrits, coches, sortie, filigrane if (brouillon or err) else None)
    return err, avert, annexe


def telecharger(cible=OFFICIEL):
    for url in SOURCES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Cockpit ACO)"})
            octets = urllib.request.urlopen(req, timeout=40).read()
            if not octets.startswith(b"%PDF"): raise ValueError("la réponse n'est pas un PDF")
            texte = "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(octets)).pages).replace(" ", "")
            if VERSION not in texte: raise ValueError(f"version {VERSION} non trouvée dans le document")
            cible.write_bytes(octets)
            for n, (i, _, e, k) in recaler(cible).items(): print(f"  page {n} reconnue : {k} libellés, écart {e:.1f} pt")
            print(f"Cerfa enregistré : {cible}\nSource : {url}"); return cible
        except (Exception, SystemExit) as ex:
            cible.unlink(missing_ok=True); print(f"Échec {url} : {ex}", file=sys.stderr)
    raise SystemExit(f"Téléchargement impossible. Récupérer le PDF sur {FICHE}\net le déposer ici : {cible}")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    s = a.add_subparsers(dest="cmd", required=True)
    s.add_parser("telecharger")
    r = s.add_parser("remplir"); r.add_argument("donnees"); r.add_argument("sortie")
    r.add_argument("--brouillon", action="store_true", help="génère malgré les manques, avec filigrane")
    r.add_argument("--gabarit", default=str(OFFICIEL))
    k = s.add_parser("calibrage"); k.add_argument("sortie"); k.add_argument("--gabarit", default=str(OFFICIEL))
    o = a.parse_args()
    if o.cmd == "telecharger": return telecharger()
    if not Path(o.gabarit).exists(): raise SystemExit("Cerfa officiel absent : lancer d'abord « telecharger ».")
    if o.cmd == "calibrage":
        for n, (i, _, e, k) in _poser(o.gabarit, [], set(CASES), o.sortie, "CALIBRAGE", cadres=True).items():
            print(f"page {n} : {k} libellés reconnus, écart {'inconnu' if e is None else f'{e:.1f} pt'}")
        return
    err, avert, ann = remplir(json.loads(Path(o.donnees).read_text("utf-8")), o.sortie, o.gabarit, o.brouillon)
    for e in err: print("BLOQUANT  ", e)
    for e in avert: print("À VÉRIFIER", e)
    for c, t in ann: print("ANNEXE    ", c, ":", t)
    if err and not o.brouillon: raise SystemExit(f"{len(err)} point(s) bloquant(s) : Cerfa non généré.")
    print("Généré :", o.sortie)


if __name__ == "__main__":
    main()
