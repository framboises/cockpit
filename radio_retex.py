"""Section radio du RETEX de fin d'edition : purge, bloc `radio` envoye a Claude, filtre."""

import re
import unicodedata
from collections import Counter

# Meme liste que radio_lot.ANALYSIS_FILES (verifie par les tests), recopiee pour ne pas
# charger Flask (pcorg_radio) dans edition_retex.
ANALYSIS_FILES = ("analyses.json", "formation.json", "anticipation.json",
                  "memoire.json", "medspec_agregats.json", "retex_radio.json")


def retex_a_purger(event, year):
    """Filtre des edition_retex de l'epreuve dont la radio reste a purger.

    Annee en int ou str ; seuls les documents qui portent un bloc radio non
    deja purge, ou une section radio non nulle (jamais de bloc invente).
    """
    years = [year]
    try:
        years = [int(year), str(int(year))]
    except (TypeError, ValueError):
        pass
    return {
        "event": event,
        "year": {"$in": years},
        "$or": [
            {"dataset.blocs.radio": {"$exists": True},
             "dataset.blocs.radio.statut": {"$ne": "purge"}},
            {"section_radio": {"$ne": None, "$exists": True}},
        ],
    }


def purge_retex_radio(db, event, year, now):
    """Marque `dataset.blocs.radio` purge et vide `section_radio` des RETEX de l'epreuve.

    Les documents deja purges sont ignores (purge_le conserve). Rend le nombre
    de documents modifies.
    """
    res = db["edition_retex"].update_many(retex_a_purger(event, year), {"$set": {
        "dataset.blocs.radio": {"statut": "purge", "purge_le": now},
        "section_radio": None}})
    return res.modified_count


# ---------------------------------------------------------------------------
# Bloc radio du RETEX : ce qui part vers Claude
# ---------------------------------------------------------------------------
#
# Regle de confidentialite (CONTRAT_LOT.md, version 3) : vers Claude ne partent
# que des chiffres, des libelles de site (canaux, lieux, natures, procedures du
# wiki) et les SEULS champs `X_expurge` des fichiers marques expurges, passes
# par `scrub`. Jamais une transcription, jamais un champ texte d'origine, jamais
# de repli sur `X` quand `X_expurge` manque. Chaque champ est choisi un par un
# (liste blanche) : un champ ajoute par le Mac ne part pas sans modifier ce code.
# `affichage` porte retex_radio.json d'origine pour la section HTML ; il est
# retire par edition_retex.build_prompts.

MAX_TEMPS_FORTS = 10
MAX_SANS_FICHE = 15
MAX_PAR_LIEU = 40
MAX_PICS = 5
MAX_PROCEDURES = 30

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
# Telephone FR : 0[1-9] ou +33 / 0033 (avec "(0)" eventuel), puis 8 chiffres groupes
# librement (blancs, points, tirets, 2 au plus entre deux chiffres).
_TEL_RE = re.compile(
    r"(?<![\d+])(?:(?:\+|00)33[\s.\-]{0,2}(?:\(0\)[\s.\-]{0,2})?[1-9]|0[1-9])"
    r"(?:[\s.\-]{0,2}\d){8}(?!\d)")
# Tout blanc Unicode (tabulation, espace insecable, fine...) sauf le saut de ligne.
_BLANC_RE = re.compile(r"[^\S\n]")
_PLAQUE_RES = (
    re.compile(r"(?<![\w-])[A-Za-z]{2}-\d{3}-[A-Za-z]{2}(?![\w-])"),     # SIV avec tirets
    re.compile(r"(?<![\w-])[A-Z]{2} ?\d{3} ?[A-Z]{2}(?![\w-])"),          # SIV majuscules
    re.compile(r"(?<![\w-])\d{1,4}[ -]?[A-Z]{2,3}[ -]?(?:\d{2}|2[AB])(?![\w-])"),  # FNI
)
_NUM_RE = re.compile(r"\d{5,}")
_HEURE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?$")


def scrub(text):
    """Masque telephones, e-mails, plaques et suites de 5 chiffres ou plus.

    Les noms sont masques en amont par le Mac (champs *_expurge) : scrub ne
    produit jamais [nom]."""
    if text is None:
        return ""
    # NFKC (chiffres pleine chasse, espaces de compatibilite) puis retrait des
    # caracteres invisibles (categorie Cf : U+200B, U+00AD, U+FEFF...) qui
    # couperaient un numero, AVANT les blancs et les masques.
    s = unicodedata.normalize("NFKC", str(text))
    s = "".join(c for c in s if unicodedata.category(c) != "Cf")
    s = _BLANC_RE.sub(" ", s)
    s = _EMAIL_RE.sub("[email]", s)
    s = _TEL_RE.sub("[tel]", s)
    for rx in _PLAQUE_RES:
        s = rx.sub("[plaque]", s)
    return _NUM_RE.sub("[num]", s)


def _heure(v):
    """Horodatage "AAAA-MM-JJ HH:MM[:SS]" tel quel, sinon None (aucun texte libre)."""
    return v if isinstance(v, str) and _HEURE_RE.match(v) else None


def _num(v):
    """Nombre tel quel (bool exclu), sinon None."""
    if isinstance(v, bool):
        return None
    return v if isinstance(v, (int, float)) else None


def _int_dict(d):
    """{libelle: nombre} : seules les valeurs numeriques sont gardees."""
    if not isinstance(d, dict):
        return None
    return {scrub(k): _num(v) for k, v in d.items() if _num(v) is not None}


def _stat(d):
    d = d if isinstance(d, dict) else {}
    return {"n": _num(d.get("n")), "median_s": _num(d.get("median_s")),
            "p90_s": _num(d.get("p90_s"))}


def _str_list(v):
    if isinstance(v, list):
        return [scrub(x) for x in v if isinstance(x, str)]
    return None


def _expurged(src, field):
    """Valeur scrubbee de `field_expurge` (chaine ou liste), ou None : jamais `field`."""
    v = src.get(field + "_expurge") if isinstance(src, dict) else None
    if isinstance(v, str):
        return scrub(v)
    if isinstance(v, list):
        return _str_list(v)
    return None


def _chiffres_analyses(an):
    ch = an.get("charge") or {}
    ops, piste = {}, {}
    for canal, c in (ch.get("canaux") or {}).items():
        if not isinstance(c, dict):
            continue
        (piste if c.get("piste") is True else ops)[scrub(canal)] = {
            "messages": _num(c.get("messages")), "parole_h": _num(c.get("parole_h"))}
    pics = [{"canal": scrub(p.get("canal")), "t": _heure(p.get("t")), "messages": _num(p.get("messages")),
             "occupation": _num(p.get("occupation"))}
            for p in (ch.get("pics_operationnels") or [])
            if isinstance(p, dict) and p.get("piste") is not True][:MAX_PICS]
    charge = {"pas_min": _num(ch.get("pas_min")), "operationnels": ops, "piste": piste,
              "pics_operationnels": pics,
              "lecture": "canaux piste (SEC EVENTS) : charge normale de procedures piste, "
                         "jamais une saturation"}

    sf = an.get("sans_fiche")
    sans_fiche = None
    if isinstance(sf, dict):
        liste = [e for e in sf.get("liste") or [] if isinstance(e, dict)]
        sans_fiche = {
            "episodes_incident": _num(sf.get("episodes_incident")),
            "couverts": _num(sf.get("couverts")),
            "par_nature": dict(sorted(Counter(scrub(e.get("nature") or "autre")
                                              for e in liste).items())),
            "par_gravite": dict(sorted(Counter(str(e.get("gravite")) for e in liste
                                               if _num(e.get("gravite")) is not None).items())),
        }

    sa = an.get("saturations")
    saturations = None
    if isinstance(sa, dict):
        saturations = {
            "scans_disponibles": sa.get("scans_disponibles") is True,
            "par_lieu": [{"lieu": scrub(p.get("lieu")), "signaux": _num(p.get("signaux")),
                          "niveau_max": scrub(p.get("niveau_max")), "premier": _heure(p.get("premier")),
                          "dernier": _heure(p.get("dernier"))}
                         for p in (sa.get("par_lieu") or []) if isinstance(p, dict)][:MAX_PAR_LIEU],
        }

    de = an.get("delais")
    delais = None
    if isinstance(de, dict):
        delais = {"par_etape": {scrub(k): _stat(v)
                                for k, v in (de.get("par_etape") or {}).items()},
                  "demandes_par_type": _int_dict(de.get("demandes_par_type")) or {}}

    pr = an.get("procedures")
    procedures = None
    if isinstance(pr, dict):
        hp = pr.get("hors_procedure") if isinstance(pr.get("hors_procedure"), dict) else {}
        procedures = {
            "par_procedure": [{"code": scrub((p.get("wiki") or {}).get("code")),
                               "titre": scrub((p.get("wiki") or {}).get("titre")),
                               "episodes": _num(p.get("episodes"))}
                              for p in (pr.get("par_procedure") or [])
                              if isinstance(p, dict)][:MAX_PROCEDURES],
            "hors_procedure_episodes": _num(hp.get("episodes")),
        }
    return {"episodes": _num(an.get("episodes")), "charge": charge, "sans_fiche": sans_fiche,
            "saturations": saturations, "delais": delais, "procedures": procedures}


def _textes_retex(rr):
    out = {}
    for f in ("synthese", "points_forts", "points_amelioration", "recommandations", "secours"):
        v = _expurged(rr, f)
        if v is not None:
            out[f + "_expurge"] = v
    return out


def _textes_analyses(an):
    out = {}
    tfs = [t for t in an.get("temps_forts") or [] if isinstance(t, dict)]
    tfs.sort(key=lambda t: -(_num(t.get("score")) or 0))
    items = []
    for t in tfs[:MAX_TEMPS_FORTS]:
        it = {"debut": _heure(t.get("debut")), "fin": _heure(t.get("fin"))}
        for f in ("titre", "resume"):
            v = _expurged(t, f)
            if v is not None:
                it[f + "_expurge"] = v
        items.append(it)
    out["temps_forts"] = items
    liste = [e for e in ((an.get("sans_fiche") or {}).get("liste") or []) if isinstance(e, dict)]
    liste.sort(key=lambda e: (-(_num(e.get("gravite")) or 0), str(e.get("debut") or "")))
    items = []
    for e in liste[:MAX_SANS_FICHE]:
        it = {"nature": scrub(e.get("nature")), "gravite": _num(e.get("gravite")),
              "debut": _heure(e.get("debut")), "lieux": _str_list(e.get("lieux")) or []}
        v = _expurged(e, "resume")
        if v is not None:
            it["resume_expurge"] = v
        items.append(it)
    out["sans_fiche"] = items
    return out


def _medspec(ms, expurge):
    prec = ms.get("precision") if isinstance(ms.get("precision"), dict) else {}
    out = {k: _num(ms.get(k)) for k in ("episodes", "interventions",
                                         "interventions_avec_evacuation", "unites_engagees",
                                         "interventions_par_unite_max")}
    out["delais"] = {scrub(k): _stat(v) for k, v in (ms.get("delais") or {}).items()}
    out["delais_lecture"] = "median_s null : moins de 5 cas, non publie"
    out["problemes"] = _int_dict(ms.get("problemes")) or {}
    out["interventions_par_heure"] = _int_dict(ms.get("interventions_par_heure")) or {}
    out["verifiee"] = prec.get("verifiee") is True
    for k in ("echantillon", "justes", "taux"):
        if _num(prec.get(k)) is not None:
            out[k] = _num(prec.get(k))
    if expurge:
        note = _expurged(prec, "note")
        if isinstance(note, str):
            out["note_expurge"] = note
    return out


def block_radio(db, event, year):
    """Bloc `radio` du RETEX. Leve ValueError sans analyse courante (=> indisponible)."""
    year = int(year)
    docs = {}
    for d in db["radio_analyses"].find({"event": event, "year": year, "courant": True}):
        f = d.get("fichier")
        if f and (f not in docs or str(d.get("imported_at") or "") > str(
                docs[f].get("imported_at") or "")):
            docs[f] = d
    if not docs:
        raise ValueError("aucune analyse radio importee pour cette edition")
    expurge = {f: d.get("expurge") is True for f, d in docs.items()}
    data = {f: (d.get("data") if isinstance(d.get("data"), dict) else None)
            for f, d in docs.items()}
    recent = max(docs.values(), key=lambda d: str(d.get("imported_at") or ""))
    lot = db["radio_lots"].find_one({"_id": recent.get("lot_id")}) if recent.get("lot_id") else None
    versions = [d.get("version_lot") for d in docs.values() if _num(d.get("version_lot"))]

    an = data.get("analyses.json")
    chiffres = (_chiffres_analyses(an) if an else
                {"episodes": None, "charge": None, "sans_fiche": None, "saturations": None,
                 "delais": None, "procedures": None})
    comptage = ((lot or {}).get("manifest") or {}).get("comptage")
    if isinstance(comptage, dict):
        chiffres["comptage"] = {scrub(k): (_int_dict(v) if isinstance(v, dict) else _num(v))
                                for k, v in comptage.items()
                                if isinstance(v, dict) or _num(v) is not None}
    else:
        chiffres["comptage"] = None

    textes = {}
    rr = data.get("retex_radio.json")
    if rr and expurge.get("retex_radio.json"):
        textes["retex_radio"] = _textes_retex(rr)
    if an and expurge.get("analyses.json"):
        textes.update(_textes_analyses(an))

    ms = data.get("medspec_agregats.json")
    return {
        "version_lot": max(versions) if versions else (lot or {}).get("version"),
        "expurge": expurge,
        "fichiers_absents": [f for f in ANALYSIS_FILES if f not in docs],
        "chiffres": chiffres,
        "textes": textes,
        "medspec": _medspec(ms, expurge.get("medspec_agregats.json")) if ms else None,
        "affichage": {"retex_radio": rr},
    }
