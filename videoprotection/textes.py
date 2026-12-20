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
    return blocs, manques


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


def empreinte_modele(cle):
    """Empreinte du modele (texte fixe avec des champs vides) : une relecture
    ne vaut que pour cette version du texte."""
    blocs, _ = MODELES[cle][1]({})
    return M.empreinte({"cle": cle, "blocs": blocs, "fondements": FONDEMENTS[cle]})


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


def rendre(cle, don, sortie, relu=False):
    """PDF A4 portrait. -> {"projet": bool, "manques": [...]}"""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    titre, fn = MODELES[cle]
    blocs, manques = fn(don)
    projet = bool(manques) or not relu
    W, H = A4
    c = canvas.Canvas(sortie, pagesize=A4)
    c.setTitle(titre)
    c.setAuthor("Cockpit, module videoprotection")
    if cle == "affiche":
        c.setFillColorRGB(0.075, 0.12, 0.25)
        c.rect(0, H - 230, W, 230, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.circle(W / 2, H - 105, 72, stroke=0, fill=1)
        _pictogramme(c, W / 2 - 52, H - 160, 120)
        c.setFont("Helvetica-Bold", 26)
        c.setFillColorRGB(1, 1, 1)
        c.drawCentredString(W / 2, H - 212, "SITE SOUS VIDÉOPROTECTION")
        y = H - 262
    else:
        c.setFillColorRGB(0.075, 0.12, 0.25)
        c.rect(0, H - 70, W, 70, stroke=0, fill=1)
        c.setFillColorRGB(1, 1, 1)
        c.setFont("Helvetica-Bold", 17)
        c.drawString(40, H - 44, titre)
        y = H - 100
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph
    st_t = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=12 if cle == "affiche" else 11, leading=15,
                          textColor=(0.075, 0.12, 0.25))
    st = ParagraphStyle("p", fontName="Helvetica", fontSize=11 if cle == "affiche" else 10, leading=14)
    for t, texte in blocs:
        for txt, sty in ((t, st_t), (texte, st)):
            html = txt.replace("&", "&amp;").replace("<", "&lt;").replace("\n", "<br/>")
            html = _rouge(html)
            p = Paragraph(html, sty)
            _, h = p.wrap(W - 80, y)
            if y - h < 70:
                c.showPage()
                y = H - 50
            p.drawOn(c, 40, y - h)
            y -= h + (3 if sty is st_t else 10)
    c.setFont("Helvetica", 7)
    c.setFillColorRGB(0.35, 0.35, 0.35)
    c.drawString(40, 34, FONDEMENTS[cle])
    c.drawString(40, 24, "Généré par Cockpit le %s%s" % (datetime.now().strftime("%d/%m/%Y"),
                                                         " - PROJET : texte à relire" if projet else ""))
    if projet:
        c.saveState()
        c.setFillColorRGB(0.85, 0.1, 0.1)
        c.setFillAlpha(0.13)
        c.setFont("Helvetica-Bold", 110)
        c.translate(W / 2, H / 2)
        c.rotate(40)
        c.drawCentredString(0, -40, "PROJET")
        c.restoreState()
    c.save()
    return {"projet": projet, "manques": manques}


def _rouge(html):
    import re
    return re.sub(r"\[à compléter : ([^\]]+)\]", r'<font color="#c0392b">[à compléter : \1]</font>', html)
