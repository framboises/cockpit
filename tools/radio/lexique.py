"""Etape 3 : correction par le lexique cumule et liste des termes inconnus nouveaux.

`lexique.json` (meme dossier) s'enrichit d'epreuve en epreuve : corrections
(forme entendue -> forme juste), termes valides, glossaire. Ecrire "PC Org",
jamais "PC Orga".
"""
import collections
import json
import os
import re

from .commun import log

LEXIQUE_DEFAUT = os.path.join(os.path.dirname(__file__), "lexique.json")
TERME_RE = re.compile(r"\b(?:[A-Z][A-Z0-9]{1,}|[A-Za-z]+\d+[A-Za-z]?)\b")


def charger(chemin=LEXIQUE_DEFAUT):
    with open(chemin, encoding="utf-8") as f:
        return json.load(f)


def correcteur(lexique):
    corr = {k: v for k, v in (lexique.get("corrections") or {}).items() if k.strip() and v.strip() and k != v}
    bas = {k.lower(): v for k, v in corr.items()}
    rx = None
    if corr:
        cles = sorted(corr, key=len, reverse=True)
        rx = re.compile(r"(?<![\w'])(" + "|".join(re.escape(k) for k in cles) + r")(?![\w])", re.I)

    def corriger(texte):
        if not texte:
            return texte
        c = rx.sub(lambda m: bas[m.group(0).lower()], texte) if rx else texte
        c = re.sub(r"\b(?:PC[ .]*)+PC Org\b", "PC Org", c)
        c = re.sub(r"\bPC Org(?:[ .,]+PC Org)+\b", "PC Org", c)
        return c
    return corriger


def appliquer(messages, lexique):
    corriger = correcteur(lexique)
    n = 0
    for m in messages:
        m["texte_corrige"] = corriger(m.get("texte", ""))
        n += m["texte_corrige"] != m.get("texte", "")
    log(f"Lexique : {n} messages corriges ({len(lexique.get('corrections') or {})} corrections connues)")
    return messages


def termes_nouveaux(messages, lexique, occurrences_min=3, exemples=3):
    """Sigles et codes (ex. P7, PCRU) absents du lexique : relecture facultative, ne bloque rien."""
    connus = set()
    for k, v in (lexique.get("corrections") or {}).items():
        connus.update({k.lower(), v.lower()})
        connus.update(w.lower() for w in re.findall(r"\w+", v))
    connus.update(t.lower() for t in (lexique.get("termes_valides") or []))
    connus.update(t.lower() for t in (lexique.get("glossaire") or {}))
    vus = collections.defaultdict(list)
    for m in messages:
        if m.get("statut") != "ok":
            continue
        for t in set(TERME_RE.findall(m.get("texte_corrige") or "")):
            if t.lower() not in connus:
                vus[t].append(m)
    res = []
    for t, ms in sorted(vus.items(), key=lambda kv: -len(kv[1])):
        if len(ms) < occurrences_min:
            continue
        res.append({"terme": t, "occurrences": len(ms), "exemples": [
            {"canal": m["canal"], "date": m["date"], "heure": m["heure"], "fichier": m["fichier"],
             "texte": m["texte_corrige"]} for m in ms[:exemples]]})
    log(f"Termes inconnus a relire (facultatif) : {len(res)}")
    return res
