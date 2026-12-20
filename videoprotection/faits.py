"""Faits constates (lot 3, point 4) : import d'un tableau AGREGE seulement.

Colonnes admises, et seulement elles : mois (AAAA-MM), secteur, type de fait,
nombre. Aucun nom, aucun texte libre : toute autre colonne refuse le
fichier ; un libelle de secteur ou de type trop long, contenant un courriel,
un numero (5 chiffres ou plus) ou plus de 8 mots refuse la ligne. pcorg
n'est jamais lu ni copie par le module.

Un import est "a valider" : une personne relit les libelles distincts avant
qu'il compte. Facultatif (decision du 20/12/2026) : un dossier sans faits
constates recoit un avertissement, jamais un blocage.
"""
import csv
import io
import re
from datetime import date, datetime

from . import modele as M

COLONNES = {"mois": "mois", "secteur": "secteur", "type": "type", "type de fait": "type", "type_fait": "type",
            "nombre": "nombre"}
LIB_MAX = 60
# Garde-fous de lecture (un XLSX de 2 Mo peut se decompresser en centaines de Mo)
LIGNES_MAX = 5000
COLONNES_MAX = 10          # au-dela de 4 le fichier est de toute facon refuse
DECOMPRESSE_MAX = 20 * 1024 * 1024
INTERDIT_RE = re.compile(r"@|\d{5,}|https?://")


class Refus(ValueError):
    pass


def _norm(s):
    return re.sub(r"\s+", " ", M.sans_accent(str(s or "")).strip())


def lire_tableau(nom, contenu):
    """Fichier CSV (; ou ,) ou XLSX -> lignes brutes (listes de cellules)."""
    n = nom.lower()
    if n.endswith(".xlsx"):
        import zipfile
        from openpyxl import load_workbook
        try:
            membres = zipfile.ZipFile(io.BytesIO(contenu)).infolist()
        except zipfile.BadZipFile:
            raise Refus("Fichier XLSX illisible")
        if sum(m.file_size for m in membres) > DECOMPRESSE_MAX:
            raise Refus("Fichier XLSX trop volumineux une fois decompresse")
        wb = load_workbook(io.BytesIO(contenu), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        out = []
        for r in ws.iter_rows(max_col=COLONNES_MAX, values_only=True):
            out.append(list(r))
            if len(out) > LIGNES_MAX:
                raise Refus("Trop de lignes (%d au plus) : le tableau doit etre agrege" % LIGNES_MAX)
        wb.close()
        return out
    if n.endswith(".csv"):
        for enc in ("utf-8-sig", "cp1252"):
            try:
                texte = contenu.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise Refus("Encodage du fichier illisible")
        sep = ";" if texte.split("\n", 1)[0].count(";") >= texte.split("\n", 1)[0].count(",") else ","
        out = []
        for r in csv.reader(io.StringIO(texte), delimiter=sep):
            out.append(r[:COLONNES_MAX])
            if len(out) > LIGNES_MAX:
                raise Refus("Trop de lignes (%d au plus) : le tableau doit etre agrege" % LIGNES_MAX)
        return out
    raise Refus("Format refuse : CSV ou XLSX")


def _mois(x):
    if isinstance(x, (datetime, date)):
        return "%04d-%02d" % (x.year, x.month)
    s = str(x or "").strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})(?:-\d{1,2})?", s) or re.fullmatch(r"(\d{1,2})/(\d{4})", s)
    if not m:
        return None
    a, b = m.groups()
    an, mo = (int(a), int(b)) if len(a) == 4 else (int(b), int(a))
    return "%04d-%02d" % (an, mo) if 1 <= mo <= 12 and 2000 <= an <= 2100 else None


def _libelle(x):
    s = re.sub(r"\s+", " ", str(x or "").strip())
    if not s or len(s) > LIB_MAX or INTERDIT_RE.search(s) or len(s.split()) > 8:
        return None
    return s


def analyser(lignes):
    """-> {"lignes": [{mois, secteur, type, nombre}], "refus": [(n ligne, motif)],
    "secteurs": [...], "types": [...], "periode": (min, max), "total": n}"""
    lignes = [r for r in lignes if any(c not in (None, "") for c in r)]
    if not lignes:
        raise Refus("Fichier vide")
    entete = [_norm(c) for c in lignes[0]]
    while entete and entete[-1] == "":
        entete.pop()
    inconnues = [c for c in entete if c not in COLONNES]
    if inconnues:
        raise Refus("Colonne(s) non admise(s) : %s. Seules mois, secteur, type de fait, nombre sont acceptees "
                    "(aucun nom, aucun texte libre)." % ", ".join(inconnues))
    pos = {COLONNES[c]: i for i, c in enumerate(entete)}
    if set(pos) != {"mois", "secteur", "type", "nombre"} or len(entete) != 4:
        raise Refus("Il faut exactement les 4 colonnes : mois, secteur, type de fait, nombre")
    out, refus, vus = [], [], set()
    for n, r in enumerate(lignes[1:], start=2):
        r = list(r) + [None] * 4
        mois, sect, typ = _mois(r[pos["mois"]]), _libelle(r[pos["secteur"]]), _libelle(r[pos["type"]])
        try:
            nb = int(float(str(r[pos["nombre"]]).replace(",", ".")))
            if nb < 0 or nb != float(str(r[pos["nombre"]]).replace(",", ".")):
                raise ValueError
        except (TypeError, ValueError):
            nb = None
        if mois is None:
            refus.append((n, "mois invalide (AAAA-MM attendu)"))
        elif sect is None:
            refus.append((n, "secteur refuse (vide, trop long, courriel ou numero)"))
        elif typ is None:
            refus.append((n, "type de fait refuse (vide, trop long, courriel ou numero)"))
        elif nb is None:
            refus.append((n, "nombre entier positif attendu"))
        elif (mois, sect, typ) in vus:
            refus.append((n, "ligne en double (meme mois, secteur et type)"))
        else:
            vus.add((mois, sect, typ))
            out.append({"mois": mois, "secteur": sect, "type": typ, "nombre": nb})
    if not out:
        raise Refus("Aucune ligne valable")
    mois = sorted(x["mois"] for x in out)
    return {"lignes": out, "refus": refus, "secteurs": sorted({x["secteur"] for x in out}),
            "types": sorted({x["type"] for x in out}), "periode": (mois[0], mois[-1]),
            "total": sum(x["nombre"] for x in out)}


SEUIL_CASE = 3
AUTRES_TYPES = "Autres types"
AUTRES_SECTEURS = "Autres secteurs"
TOUS_TYPES = "Types regroupés"


def regrouper(lignes, seuil=SEUIL_CASE):
    """Tableau d'annexe sans case inferieure au seuil :
    1. dans un (mois, secteur), les types sous le seuil sont regroupes en
       "Autres types" ;
    2. un reste encore sous le seuil passe, dans le mois, en "Autres
       secteurs" ;
    3. un reste mensuel encore sous le seuil est affiche "< 3".
    Le total de chaque mois est conserve (sauf l'affichage "< 3").
    -> [{mois, secteur, type, nombre (int ou None), nombre_lib}]"""
    par = {}
    for x in lignes:
        if x.get("nombre"):
            par.setdefault(x["mois"], {}).setdefault(x["secteur"], {})
            par[x["mois"]][x["secteur"]][x["type"]] = par[x["mois"]][x["secteur"]].get(x["type"], 0) + x["nombre"]
    out = []

    def ajout(mois, sect, typ, n):
        out.append({"mois": mois, "secteur": sect, "type": typ, "nombre": n if n >= seuil else None,
                    "nombre_lib": str(n) if n >= seuil else "< %d" % seuil})
    for mois in sorted(par):
        reste = 0
        for sect in sorted(par[mois], key=M.naturel):
            petits = 0
            for typ, n in sorted(par[mois][sect].items()):
                if n >= seuil:
                    ajout(mois, sect, typ, n)
                else:
                    petits += n
            if petits >= seuil:
                ajout(mois, sect, AUTRES_TYPES, petits)
            else:
                reste += petits
        if reste:
            ajout(mois, AUTRES_SECTEURS, TOUS_TYPES, reste)
    return out


ORDRE_TYPES = ["vol", "agression", "degradation", "rixe", "intrusion"]
REGROUPE = "regr."


def _rang_type(t):
    n = M.sans_accent(str(t)).lower()
    for i, k in enumerate(ORDRE_TYPES):
        if n.startswith(k):
            return i
    return len(ORDRE_TYPES)


def croiser(lignes, axe, seuil=SEUIL_CASE):
    """Tableau croise type x axe ("annee" ou "secteur") sur toute la periode.
    Aucune case inferieure au seuil : dans chaque colonne, les types sous le
    seuil sont regroupes en "Autres types" ; un regroupement encore sous le
    seuil s'affiche "< 3". Types dans l'ordre vols, agressions,
    degradations, rixes, puis intrusions.
    -> {"colonnes": [...], "lignes": [{"type", "cases": [lib, ...], "total": lib}], "total": n}"""
    cle = (lambda x: x["mois"][:4]) if axe == "annee" else (lambda x: x["secteur"])
    par = {}
    for x in lignes:
        if x.get("nombre"):
            par.setdefault(cle(x), {}).setdefault(x["type"], 0)
            par[cle(x)][x["type"]] += x["nombre"]
    cols = sorted(par, key=lambda c: (M.sans_accent(c).lower().startswith("lieu non"), M.naturel(c)))
    types = sorted({t for c in par.values() for t in c}, key=lambda t: (_rang_type(t), t))
    grille, autres = {}, {}
    for c in cols:
        for t, n in par[c].items():
            if n >= seuil:
                grille[(t, c)] = n
            else:
                autres[c] = autres.get(c, 0) + n
    lib = lambda n: "-" if not n else (str(n) if n >= seuil else "< %d" % seuil)
    # Case d'un type present mais sous le seuil : "regr." (compte dans "Autres types")
    case = lambda t, c: lib(grille[(t, c)]) if (t, c) in grille else (REGROUPE if par[c].get(t) else "-")
    out = []
    for t in types:
        if any((t, c) in grille for c in cols):
            tot = sum(grille.get((t, c), 0) for c in cols)
            out.append({"type": t, "cases": [case(t, c) for c in cols], "total": lib(tot)})
    if any(autres.values()):
        out.append({"type": AUTRES_TYPES, "cases": [lib(autres.get(c, 0)) for c in cols],
                    "total": lib(sum(autres.values()))})
    totaux = [sum(par[c].values()) for c in cols]
    out.append({"type": "Total", "cases": [lib(n) for n in totaux], "total": lib(sum(totaux))})
    return {"colonnes": cols, "lignes": out, "total": sum(totaux)}


def synthese(lignes):
    """Totaux par annee et type (pour le rapport de presentation)."""
    par = {}
    for x in lignes:
        an = x["mois"][:4]
        par.setdefault(an, {}).setdefault(x["type"], 0)
        par[an][x["type"]] += x["nombre"]
    return [{"annee": an, "types": [{"type": t, "nombre": n} for t, n in sorted(v.items(), key=lambda kv: -kv[1])],
             "total": sum(v.values())} for an, v in sorted(par.items())]
