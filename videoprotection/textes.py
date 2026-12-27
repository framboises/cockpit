"""Affiche d'information du public et procedure du droit d'acces (lot 3).

Les textes restent des PROJETS A RELIRE : chaque modele porte une empreinte
(SHA-256 du modele) ; une relecture enregistree (vp_textes) ne vaut que pour
cette empreinte. Tant qu'un texte n'est pas relu, ou si un champ manque, le
PDF porte la mention PROJET.

Fondements verifies le 20/12/2026 sur Legifrance (base LEGI, versions en
vigueur) :
- CSI R. 253-6 I : information par affiches ou panonceaux avec un
  pictogramme representant une camera ; au minimum l'identite du
  responsable, les finalites et les droits des personnes ; les autres
  informations (RGPD, section 2 du chapitre III : articles 13 et 14) par
  tout autre moyen.
- CSI R. 253-6 II 1 et IV : droits d'acces, de rectification, de limitation
  (et d'effacement le cas echeant) aupres du responsable (RGPD art. 15, 16,
  18, 17) ; visionnage des enregistrements ; motifs de refus.
- CSI R. 253-6 V : pas de droit d'opposition.
- CSI L. 252-5 : destruction dans le delai fixe par l'autorisation, un mois
  au plus.
- CSI L. 253-5 : saisine de la commission departementale de videoprotection.
Rien n'est invente : une donnee absente de la campagne apparait
"[a completer : ...]".
"""
from datetime import datetime

from . import modele as M
from . import rubriques as R

FONDEMENTS = {
    "affiche": "Code de la sécurité intérieure, art. R. 253-6 (I) ; RGPD, art. 13",
    "droit_acces": "Code de la sécurité intérieure, art. L. 252-5, L. 253-5 et R. 253-6 ; RGPD, art. 15 à 18",
}


def _v(don, chemin, quoi):
    x = R.lire(don, chemin)
    return (str(x).strip(), True) if not R.vide(x) else ("[à compléter : %s]" % quoi, False)


def _finalites(don):
    cles = R.lire(don, "finalites") or []
    libs = [R.FINALITES[k]["libelle"] for k in cles if k in R.FINALITES]
    if R.lire(don, "finalite_autre"):
        libs.append(str(R.lire(don, "finalite_autre")))
    return libs


def contenu_affiche(don):
    """-> (blocs [(titre, texte)], manques [libelles])"""
    manques = []

    def v(chemin, quoi):
        t, ok = _v(don, chemin, quoi)
        if not ok:
            manques.append(quoi)
        return t
    resp = v("declarant.raison_sociale", "raison sociale du responsable")
    sigle = R.lire(don, "declarant.sigle")
    fins = _finalites(don)
    if not fins:
        manques.append("finalites")
    jours = R.lire(don, "conservation_jours")
    if jours in (None, ""):
        manques.append("durée de conservation")
    contact = " - ".join(x for x in (
        v("droit_acces.service", "service du droit d'accès"),
        " ".join(t for t in (R.lire(don, "droit_acces.voie"), R.lire(don, "droit_acces.code_postal"),
                             R.lire(don, "droit_acces.commune")) if t) or v("droit_acces.voie", "adresse du droit d'accès"),
        v("droit_acces.mail", "courriel du droit d'accès")) if x)
    tel = R.lire(don, "droit_acces.telephone")
    blocs = [
        ("Responsable du système", resp + (" (%s)" % sigle if sigle else "")),
        ("Finalités", " ; ".join(fins) if fins else "[à compléter : finalités]"),
        ("Conservation des images", ("%s jours au plus, puis destruction automatique" % jours) if jours not in (None, "")
         else "[à compléter : durée de conservation]"),
        ("Vos droits", "Accès aux images vous concernant (visionnage ou copie), rectification, effacement et "
                       "limitation : adressez-vous au service suivant : " + contact + ((" - tel. %s" % tel) if tel else "") + "."),
        ("Réclamation", "Vous pouvez introduire une réclamation auprès de la CNIL (www.cnil.fr). Toute difficulté "
                        "de fonctionnement du système peut être portée devant la commission départementale de "
                        "vidéoprotection."),
    ]
    numero = R.lire(don, "numero_dossier")
    if numero:
        blocs.append(("Autorisation", "Système autorisé par arrêté préfectoral n° %s" % numero))
    # Page web facultative (decision du 20/12/2026) : l'affiche n'y renvoie que
    # si elle est saisie ; sinon les informations completes (RGPD art. 13)
    # sont donnees par le service du droit d'acces, sans "a completer".
    page_web = R.lire(don, "affichage.page_web")
    blocs.append(("Informations complètes", page_web if page_web else
                  "Sur simple demande auprès du service suivant : " + v("droit_acces.service", "service du droit d'accès") + "."))
    # Atelier de l'affichette : titre et texte de chaque bloc modifiables (vide = texte du modele)
    perso = (perso_affiche(don).get("blocs") or {})
    blocs = [((perso.get(t) or {}).get("titre") or t, (perso.get(t) or {}).get("texte") or x) for t, x in blocs]
    return blocs, manques


ENTETE_AFFICHE = {"l1": "SITE SOUS", "l2": "VIDÉOPROTECTION", "lieu": "Circuit des 24 Heures du Mans"}


def perso_affiche(don):
    """Textes de l'atelier de l'affichette (donnees.affiche_perso) :
    {"blocs": {titre du modele: {"titre", "texte"}}, "entete": {"l1", "l2", "lieu"}}."""
    p = (don or {}).get("affiche_perso") or {}
    return p if isinstance(p, dict) else {}


def atelier_affiche(don):
    """Pour l'atelier : chaque bloc avec son texte du modele et le texte retenu."""
    perso = perso_affiche(don)
    base = dict(don or {})
    base.pop("affiche_perso", None)
    defaut, manques = contenu_affiche(base)
    pb = perso.get("blocs") or {}
    ent = dict(ENTETE_AFFICHE, **{k: v for k, v in (perso.get("entete") or {}).items() if v})
    return {"blocs": [{"cle": t, "titre_modele": t, "texte_modele": x,
                       "titre": (pb.get(t) or {}).get("titre") or "", "texte": (pb.get(t) or {}).get("texte") or ""}
                      for t, x in defaut],
            "entete": ent, "entete_modele": ENTETE_AFFICHE, "manques": manques}


def contenu_droit_acces(don):
    manques = []

    def v(chemin, quoi):
        t, ok = _v(don, chemin, quoi)
        if not ok:
            manques.append(quoi)
        return t
    resp = v("declarant.raison_sociale", "raison sociale du responsable")
    jours = R.lire(don, "conservation_jours")
    service = v("droit_acces.service", "service du droit d'accès")
    qui = " ".join(t for t in (R.lire(don, "droit_acces.prenom"), R.lire(don, "droit_acces.nom")) if t)
    fonction = R.lire(don, "droit_acces.fonction")
    adresse = " ".join(t for t in (R.lire(don, "droit_acces.voie"), R.lire(don, "droit_acces.code_postal"),
                                   R.lire(don, "droit_acces.commune")) if t)
    if not adresse:
        manques.append("adresse du droit d'accès")
    mail = v("droit_acces.mail", "courriel du droit d'accès")
    tel = R.lire(don, "droit_acces.telephone")
    delai = v("droit_acces.delai", "délai de réponse")
    procedure = R.lire(don, "droit_acces.procedure")
    if not procedure:
        manques.append("procédure interne")
    blocs = [
        ("Responsable du système", resp),
        ("À qui s'adresser", "%s%s%s. %s%s%s" % (
            service, (", " + qui) if qui else "", (" (%s)" % fonction) if fonction else "",
            ("Adresse : %s. " % adresse) if adresse else "[à compléter : adresse du droit d'accès]. ",
            "Courriel : %s" % mail, (". Téléphone : %s" % tel) if tel else "")),
        ("Ce que vous pouvez demander", "Le visionnage des enregistrements qui vous concernent ou leur copie ; "
                                        "la rectification, la limitation et, le cas échéant, l'effacement des données "
                                        "vous concernant."),
        ("Agir vite", ("Les enregistrements sont détruits au bout de %s jours au plus : une demande postérieure ne peut "
                       "plus aboutir." % jours) if jours not in (None, "") else "[à compléter : durée de conservation]"),
        ("Votre demande", "Indiquez le lieu, la date et l'heure approximative, avec tout élément permettant de vous "
                          "reconnaître sur les images. Un justificatif d'identité n'est demandé qu'en cas de doute "
                          "raisonnable sur votre identité."),
        ("Procédure", procedure if procedure else "[à compléter : procédure interne]"),
        ("Délai de réponse", delai.rstrip(".") + "."),
        ("Limites", "Un refus peut être opposé pour un motif tenant à la sûreté de l'État, à la défense, à la sécurité "
                    "publique, au déroulement de procédures engagées devant les juridictions ou d'opérations "
                    "préliminaires à de telles procédures, ou au droit des tiers. Le droit d'opposition ne "
                    "s'applique pas à ce traitement."),
        ("Recours", "Réclamation auprès de la CNIL (www.cnil.fr). Toute difficulté tenant au fonctionnement du "
                    "système peut être portée devant la commission départementale de vidéoprotection."),
    ]
    return blocs, manques


MODELES = {"affiche": ("Affiche d'information du public", contenu_affiche),
           "droit_acces": ("Procédure d'exercice du droit d'accès", contenu_droit_acces)}


def empreinte_modele(cle, don=None):
    """Empreinte du modele (texte fixe avec des champs vides) : une relecture
    ne vaut que pour cette version du texte. Affichette modifiee dans
    l'atelier : ses textes entrent dans l'empreinte (a relire de nouveau)."""
    blocs, _ = MODELES[cle][1]({})
    base = {"cle": cle, "blocs": blocs, "fondements": FONDEMENTS[cle]}
    perso = perso_affiche(don) if cle == "affiche" else {}
    if perso.get("blocs") or any((perso.get("entete") or {}).values()):
        base["perso"] = perso
    return M.empreinte(base)


def _pictogramme(c, x, y, s):
    """Pictogramme representant une camera (R. 253-6 I)."""
    c.saveState()
    c.setFillColorRGB(0.075, 0.12, 0.25)
    c.setStrokeColorRGB(0.075, 0.12, 0.25)
    c.roundRect(x, y + s * 0.30, s * 0.62, s * 0.34, s * 0.05, stroke=0, fill=1)        # boitier
    p = c.beginPath()                                                                     # objectif
    p.moveTo(x + s * 0.62, y + s * 0.40)
    p.lineTo(x + s * 0.86, y + s * 0.30)
    p.lineTo(x + s * 0.86, y + s * 0.64)
    p.lineTo(x + s * 0.62, y + s * 0.54)
    p.close()
    c.drawPath(p, stroke=0, fill=1)
    c.rect(x + s * 0.22, y + s * 0.10, s * 0.08, s * 0.22, stroke=0, fill=1)              # pied
    c.rect(x + s * 0.06, y + s * 0.04, s * 0.40, s * 0.07, stroke=0, fill=1)
    c.restoreState()


def _affiche(c, W, H, blocs, projet, entete=None):
    """Affiche A4 PAYSAGE, lisible de loin en exterieur : panneau bleu marine
    a gauche (pictogramme camera, SITE SOUS VIDEOPROTECTION en tres gros),
    informations a droite en cartes numerotees, texte ajuste a la place."""
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    from . import charte as CH
    gauche = W * 0.40
    # Panneau gauche
    c.setFillColorRGB(*CH.NAVY)
    c.rect(0, 0, gauche, H, stroke=0, fill=1)
    c.setFillColorRGB(*CH.BLUE)
    c.rect(gauche - 6, 0, 6, H, stroke=0, fill=1)     # filet bleu de la charte
    c.drawImage(CH._logo(), 28, H - 74, 46, 46, mask="auto")
    r = gauche * 0.30
    cx, cy = gauche / 2, H * 0.58
    c.setFillColorRGB(1, 1, 1)
    c.circle(cx, cy, r, stroke=0, fill=1)
    c.setStrokeColorRGB(*CH.BLUE)
    c.setLineWidth(6)
    c.circle(cx, cy, r + 7, stroke=1, fill=0)
    _pictogramme(c, cx - r * 0.72, cy - r * 0.62, r * 1.6)
    c.setFillColorRGB(1, 1, 1)
    y = cy - r - 52
    ent = dict(ENTETE_AFFICHE, **{k: v for k, v in (entete or {}).items() if v})
    for ligne, taille in ((ent["l1"].upper(), 34), (ent["l2"].upper(), 34)):
        tw = max(1, c.stringWidth(ligne, CH.BOLD, taille))
        t = min(taille, taille * (gauche - 50) / tw)
        c.setFont(CH.BOLD, t)
        c.drawCentredString(cx, y, ligne)
        y -= t + 4
    c.setFont(CH.TITRE, 12)
    c.setFillColorRGB(0.75, 0.85, 1)
    c.drawCentredString(cx, y - 8, ent["lieu"])
    # Colonne de droite : informations, taille ajustee pour tenir sur la page
    x0, w = gauche + 34, W - gauche - 34 - 30
    haut, bas = H - 34, 48
    for taille in (13, 12, 11, 10, 9.5, 9, 8.5, 8):
        st_t = ParagraphStyle("t", fontName=CH.TITRE, fontSize=taille + 1.5, leading=taille + 4, textColor=CH.BLUE)
        st = ParagraphStyle("p", fontName=CH.REG, fontSize=taille, leading=taille * 1.28, textColor=CH.NAVY)
        rendus = []
        total = 0
        for t, texte in blocs:
            pt = Paragraph(_rouge(_html(t.upper())), st_t)
            pp = Paragraph(_rouge(_html(texte)), st)
            ht = pt.wrap(w - 30, H)[1]
            hp = pp.wrap(w - 30, H)[1]
            rendus.append((pt, ht, pp, hp))
            total += ht + hp + 2 + taille * 0.9
        if total <= haut - bas:
            break
    y = haut - max(0, (haut - bas - total) / 3)
    for i, (pt, ht, pp, hp) in enumerate(rendus, 1):
        c.setFillColorRGB(*CH.NAVY)
        c.circle(x0 + 9, y - ht / 2 - 1, 9, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.setFont(CH.BOLD, 9)
        c.drawCentredString(x0 + 9, y - ht / 2 - 4, str(i))
        pt.drawOn(c, x0 + 30, y - ht)
        pp.drawOn(c, x0 + 30, y - ht - 2 - hp)
        y -= ht + hp + 2
        if i < len(rendus):
            c.setStrokeColorRGB(*CH.LINE)
            c.setLineWidth(0.6)
            c.line(x0 + 30, y - taille * 0.45, x0 + w, y - taille * 0.45)
        y -= taille * 0.9
    c.setFont(CH.REG, 6.5)
    c.setFillColorRGB(*CH.MUTED)
    c.drawString(x0, 22, FONDEMENTS["affiche"] + (" · PROJET : texte à relire" if projet else ""))
    CH.bandeau(c, W)
    if projet:
        CH.filigrane(c, W, H)


def _html(t):
    return t.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br/>")


def rendre(cle, don, sortie, relu=False):
    """PDF A4 (affiche en paysage). -> {"projet": bool, "manques": [...]}"""
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.pdfgen import canvas
    from . import charte as CH
    CH.polices()
    titre, fn = MODELES[cle]
    blocs, manques = fn(don)
    projet = bool(manques) or not relu
    if cle == "affiche":
        W, H = landscape(A4)
        c = canvas.Canvas(sortie, pagesize=(W, H))
        c.setTitle(titre)
        c.setAuthor("Cockpit, module videoprotection")
        _affiche(c, W, H, blocs, projet, perso_affiche(don).get("entete"))
        c.save()
        return {"projet": projet, "manques": manques}
    W, H = A4
    c = canvas.Canvas(sortie, pagesize=A4)
    c.setTitle(titre)
    c.setAuthor("Cockpit, module videoprotection")
    CH.entete(c, W, H, titre)
    y = H - 90
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    st_t = ParagraphStyle("t", fontName=CH.TITRE, fontSize=11.5, leading=15, textColor=CH.BLUE)
    st = ParagraphStyle("p", fontName=CH.REG, fontSize=10, leading=14, textColor=CH.NAVY)
    for t, texte in blocs:
        for txt, sty in ((t, st_t), (texte, st)):
            html = txt.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br/>")
            html = _rouge(html)
            p = Paragraph(html, sty)
            _, h = p.wrap(W - 80, y)
            if y - h < 70:
                if projet:
                    CH.filigrane(c, W, H)
                CH.bandeau(c, W)
                c.showPage()
                CH.entete(c, W, H, titre)
                y = H - 90
            p.drawOn(c, 40, y - h)
            y -= h + (3 if sty is st_t else 10)
    c.setFont(CH.REG, 7)
    c.setFillColorRGB(*CH.MUTED)
    c.drawString(40, 40, FONDEMENTS[cle])
    c.drawString(40, 30, "Généré par Cockpit le %s%s" % (datetime.now().strftime("%d/%m/%Y"),
                                                         " - PROJET : texte à relire" if projet else ""))
    CH.bandeau(c, W)
    if projet:
        CH.filigrane(c, W, H)
    c.save()
    return {"projet": projet, "manques": manques}


def _rouge(html):
    import re
    return re.sub(r"\[à compléter : ([^\]]+)\]", r'<font color="#c0392b">[à compléter : \1]</font>', html)
