"""Charte des pieces du dossier (20/12/2026) : celle du dossier des cameras
(cameras_dossier.py) - Barlow + Exo 2 BoldItalic, bleu marine #131E41,
accent #0971CE, logo ACO blanc sur carre marine, bandeau oblique en bas a
droite. Le Cerfa reste le formulaire officiel, sans charte.
"""
import cameras_dossier as CD
from cameras_dossier import BLUE, GREY_BG, GREY_ROW, LINE, MUTED, NAVY, WHITE, _logo  # noqa: F401  (re-export)

REG, MED, BOLD, ITAL, TITRE = "Barlow-Regular", "Barlow-Medium", "Barlow-Bold", "Barlow-Italic", "Exo2-BoldItalic"
ROUGE = (0.85, 0.1, 0.1)


def compact():
    """Images en binaire, sans l'encodage ASCII85 de ReportLab (+25 % de poids,
    inutile pour un fichier telecharge)."""
    from reportlab import rl_config
    rl_config.useA85 = 0


def jpeg(img, qualite, max_px=None):
    """Image PIL -> ImageReader JPEG (un fond de plan en RGB brut pese 5 a 10 fois plus)."""
    import io

    from PIL import Image
    from reportlab.lib.utils import ImageReader
    img = img.convert("RGB")
    if max_px and (img.width > max_px[0] or img.height > max_px[1]):
        img.thumbnail(max_px, Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=qualite, optimize=True)
    buf.seek(0)
    return ImageReader(buf)


def polices():
    """Polices de la charte, famille Barlow pour les <b> / <i> des paragraphes."""
    from reportlab.lib.fonts import addMapping
    compact()
    CD._register_fonts()
    addMapping("Barlow", 0, 0, REG)
    addMapping("Barlow", 1, 0, BOLD)
    addMapping("Barlow", 0, 1, ITAL)
    addMapping("Barlow", 1, 1, BOLD)
    addMapping(REG, 1, 0, BOLD)
    addMapping(REG, 0, 1, ITAL)


def bandeau(c, W):
    """Bandeau oblique du bas de page (gris puis bleu marine)."""
    for h, col in ((22, GREY_BG), (12, NAVY)):
        p = c.beginPath()
        p.moveTo(W * 0.54, 0)
        p.lineTo(W, 0)
        p.lineTo(W, h)
        p.close()
        c.setFillColorRGB(*col)
        c.drawPath(p, stroke=0, fill=1)


def filigrane(c, W, H, taille=110, angle=40):
    c.saveState()
    c.setFillColorRGB(*ROUGE)
    c.setFillAlpha(0.10)
    c.setFont(BOLD, taille)
    c.translate(W / 2, H / 2)
    c.rotate(angle)
    c.drawCentredString(0, -40, "PROJET")
    c.restoreState()


def entete(c, W, H, titre, sous_titre=""):
    """En-tete d'une page de texte : logo, titre en capitales, filet bleu marine."""
    c.drawImage(_logo(), 36, H - 66, 34, 34, mask="auto")
    c.setStrokeColorRGB(*NAVY)
    c.setLineWidth(0.8)
    c.line(78, H - 49, 96, H - 49)
    c.setFillColorRGB(*NAVY)
    c.setFont(BOLD, 10.5)
    t = titre.upper()
    c.drawString(102, H - 53, t)
    x = 102 + c.stringWidth(t, BOLD, 10.5) + 12
    if sous_titre:
        c.setFillColorRGB(*MUTED)
        c.setFont(REG, 6.5)
        c.drawString(x, H - 53, sous_titre.upper())
        x += c.stringWidth(sous_titre.upper(), REG, 6.5) + 10
    if x < W - 40:
        c.line(x, H - 49, W - 36, H - 49)


def pied(c, W, texte):
    c.setFillColorRGB(*MUTED)
    c.setFont(REG, 6.5)
    c.drawString(36, 26, texte)
    bandeau(c, W)
