"""Logique pure du module videoprotection : aucune base, aucun reseau.

Unite : une VUE = un canal d'un appareil de cockpit_cameras (un dome
"1 PTZ + 4 fixes" = 5 vues sur 1 appareil). Les deux niveaux sont toujours
calcules ; l'unite retenue pour la prefecture est un reglage de campagne.

Champs reglementaires d'une vue : {"v": valeur, "etat": "propose" | "valide",
"src": origine lisible, "by", "at"}. Une proposition ne remplace JAMAIS une
valeur validee par une personne.
"""
import difflib
import hashlib
import json
import math
import re
import unicodedata
from datetime import date, datetime

REGIMES = {"ouvert_public": "Ouvert au public", "voie_publique": "Voie publique",
           "non_ouvert_public": "Non ouvert au public"}
ENTITES = {"aco": "ACO", "musee": "Musee", "technoparc": "Technoparc", "autre": "Autre"}
PERMANENCES = {"permanente": "Permanente", "temporaire": "Temporaire"}
EN_SERVICE = {True: "En service", False: "Hors service"}
CHAMPS = {"en_service": EN_SERVICE, "regime": REGIMES, "entite": ENTITES, "permanence": PERMANENCES}
ETATS = ("propose", "valide")

UNITES = {"vue": "1 vue = 1 camera", "appareil": "1 appareil = 1 camera"}

# Entite proposee d'apres le site SeeTec (proposition, jamais validee seule)
ENTITE_PAR_SITE = {"enceinte generale": "aco", "musee m24": "musee", "technoparc": "technoparc"}
# Sites ouverts au public au sens de la finalite de l'arrete en vigueur
SITES_OUVERTS = {"enceinte generale", "musee m24"}
VOIE_RE = re.compile(r"\b(rue|route|avenue|boulevard|chemin|rond[ -]?point|giratoire|carrefour|rd ?\d+|d ?\d{3})\b")

STATUT_REFERENCE = {
    "provisoire_non_confirme": "Provisoire, non confirmee par la prefecture",
    "confirme_prefecture": "Confirmee par la prefecture",
}


# ---------------------------------------------------------------- outils
def sans_accent(s):
    s = unicodedata.normalize("NFKD", str(s or ""))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def naturel(s):
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s or "")]


def distance_m(a, b):
    if not a or not b:
        return None
    r = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _defaut_json(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    return str(o)


def canonique(obj):
    """JSON canonique (cles triees, sans espaces) : base de l'empreinte."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=_defaut_json)


def empreinte(obj):
    return hashlib.sha256(canonique(obj).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- positions
def index_geo(couches):
    """Couche GPS `cameras` (FeatureCollection, propriete IP) -> {ip: [points]}."""
    par_ip = {}
    for doc in couches:
        for f in doc.get("features") or []:
            props, geom = f.get("properties") or {}, f.get("geometry") or {}
            coords = geom.get("coordinates") or []
            ip = str(props.get("IP") or "").strip()
            if geom.get("type") != "Point" or len(coords) < 2 or not ip:
                continue
            par_ip.setdefault(ip, []).append({"lat": float(coords[1]), "lng": float(coords[0]),
                                              "seetec": props.get("SEETEC NAME") or "",
                                              "name": props.get("NEW NAME") or ""})
    return par_ip


def _cle_nom(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def position_appareil(d, geo):
    """Meme regle que la page Detection : position manuelle, sinon couche GPS
    par IP puis par nom d'un canal. Une IP = un lieu."""
    manuel = d.get("map") or next((c["map"] for c in d.get("channels") or [] if c.get("map")), None)
    if manuel and manuel.get("lat") is not None:
        return float(manuel["lat"]), float(manuel.get("lng", manuel.get("lon")))
    pts = geo.get(str(d.get("ip") or "")) or []
    if not pts:
        return None
    for ch in [{"name": d.get("name")}] + list(d.get("channels") or []):
        voulu = _cle_nom(ch.get("name"))
        for p in pts:
            if voulu and (_cle_nom(p["seetec"]) == voulu or (_cle_nom(p["name"]) and voulu.endswith(_cle_nom(p["name"])))):
                return p["lat"], p["lng"]
    return (pts[0]["lat"], pts[0]["lng"]) if len(pts) == 1 else None


# ---------------------------------------------------------------- vues Cockpit
def vues_cockpit(appareils, geo, est_piste, est_cellulaire):
    """Une entree par canal. Ne renvoie jamais l'IP (reste cote serveur)."""
    out = []
    for d in appareils:
        piste = bool(est_piste(d))
        pos = position_appareil(d, geo)
        cell = bool(est_cellulaire(d)) and not piste
        # Appareil sans canal en base : une vue "canal non declare" (a completer
        # dans Cockpit), pour ne pas perdre la camera
        canaux = d.get("channels") or [{"no": 1, "_non_declare": True}]
        for c in canaux:
            no = c.get("no") or 1
            v = c.get("view")
            out.append({
                "cle": "%s:%s" % (d["_id"], no),
                "camera_id": str(d["_id"]), "canal": no, "canal_non_declare": bool(c.get("_non_declare")),
                "appareil": d.get("name") or "", "nom": c.get("name") or d.get("name") or "",
                "site": d.get("site") or "", "marque": d.get("brand") or "",
                "ptz": c.get("optics") == "mobile", "optique_connue": c.get("optics") in ("mobile", "fixe"),
                "cellulaire": cell, "piste": piste,
                "hors_seetec": not d.get("_seetec"),
                "actif": d.get("enabled") is not False and c.get("enabled") is not False,
                "angle": isinstance(v, dict) and v.get("az") is not None,
                "lat": pos[0] if pos else None, "lng": pos[1] if pos else None,
            })
    out.sort(key=lambda x: (naturel(x["appareil"]), x["canal"]))
    return out


def propositions(vue):
    """Valeurs proposees pour une vue, avec leur origine. Ne propose rien
    sans indice : un champ sans proposition reste "a qualifier"."""
    p = {}
    if not vue.get("hors_seetec"):
        p["en_service"] = (vue["actif"], "Cockpit : appareil et canal actifs" if vue["actif"]
                           else "Cockpit : appareil ou canal desactive")
    site = sans_accent(vue["site"])
    if site in ENTITE_PAR_SITE:
        p["entite"] = (ENTITE_PAR_SITE[site], "Site %s" % vue["site"])
    m = VOIE_RE.search(sans_accent(vue["nom"] + " " + vue["appareil"]))
    if m:
        p["regime"] = ("voie_publique", "Nom de la camera : \"%s\"" % m.group(0))
    elif site in SITES_OUVERTS:
        p["regime"] = ("ouvert_public", "Site %s ouvert au public (finalite de l'arrete)" % vue["site"])
    if vue["cellulaire"]:
        p["permanence"] = ("temporaire", "Liaison 4G : cameras posees pour les epreuves (donnees initiales)")
    elif not vue["piste"]:
        p["permanence"] = ("permanente", "Liaison au reseau ACO")
    return p


def fusionner(champs, props, quand, qui="Proposition automatique"):
    """Applique les propositions sans jamais toucher a une valeur validee.
    -> (nouveaux champs, modifie?)"""
    out, modifie = dict(champs or {}), False
    for k, (v, src) in props.items():
        cur = out.get(k)
        if cur and cur.get("etat") == "valide":
            continue
        if not cur or cur.get("v") != v or cur.get("src") != src:
            out[k] = {"v": v, "etat": "propose", "src": src, "by": qui, "at": quand}
            modifie = True
    return out, modifie


def valeur_valide(champ, valeur):
    if champ not in CHAMPS:
        return False
    return valeur in CHAMPS[champ]


# ---------------------------------------------------------------- rapprochement
MOTS_VIDES = {"de", "du", "des", "la", "le", "les", "l", "d", "et", "a", "au", "aux", "en", "f"}


def jetons(nom):
    s = sans_accent(nom)
    s = re.sub(r"^\s*\[?f\]?\s*-\s*", "", s)          # "[F] - Porte Nord"
    s = re.sub(r"^\s*\d+\s*-\s*", "", s)               # "001 - Porte Nord"
    return [t for t in re.findall(r"[a-z0-9]+", s) if t not in MOTS_VIDES]


def similarite(a, b):
    ja, jb = jetons(a), jetons(b)
    if not ja or not jb:
        return 0.0
    sa, sb = set(ja), set(jb)
    jac = len(sa & sb) / len(sa | sb)
    seq = difflib.SequenceMatcher(None, " ".join(ja), " ".join(jb)).ratio()
    return round(max(jac, seq), 3)


def statut_auto(score, dist):
    proche = dist is not None and dist <= 50
    if score >= 0.85:
        return "Nom identique, position proche" if proche else (
            "Nom identique, position differente" if dist is not None else "Nom identique, position inconnue")
    if score >= 0.6 and proche:
        return "Nom proche, position proche"
    return None


def rapprocher(lignes, vues, deja_vues=()):
    """Proposition automatique un pour un entre lignes 2025 et vues Cockpit
    (fixes surtout : le fichier de rapprochement ne couvre que les PTZ).
    lignes : [{"id", "nom", "lat", "lng"}] ; vues : sorties de vues_cockpit.
    -> {id ligne: {"cle", "statut", "score", "ecart_m"}}"""
    pris = set(deja_vues)
    cands = []
    for ln in lignes:
        lp = (ln["lat"], ln["lng"]) if ln.get("lat") is not None else None
        for v in vues:
            if v["cle"] in pris or v["piste"]:
                continue
            vp = (v["lat"], v["lng"]) if v.get("lat") is not None else None
            dist = distance_m(lp, vp)
            if dist is not None and dist > 400:
                continue
            s_vue = similarite(ln["nom"], v["nom"])
            s_app = similarite(ln["nom"], v["appareil"])
            score = max(s_vue, s_app)
            st = statut_auto(score, dist)
            if st and s_app > s_vue and statut_auto(s_vue, dist) != st:
                # La ligne 2025 nomme l'APPAREIL : laquelle de ses vues ?
                st += " (nom de l'appareil, vue a preciser)"
            if st:
                cands.append((score, s_vue, -(dist if dist is not None else 1e6), ln["id"], v["cle"], st, dist))
    cands.sort(reverse=True)
    out, lignes_prises = {}, set()
    for score, _, _, lid, cle, st, dist in cands:
        if lid in lignes_prises or cle in pris:
            continue
        lignes_prises.add(lid)
        pris.add(cle)
        out[lid] = {"cle": cle, "statut": st, "score": score,
                    "ecart_m": round(dist) if dist is not None else None}
    return out


# ---------------------------------------------------------------- syntheses
def presence_2025(rapprochements):
    """{cle vue: "validee" | "proposee"} d'apres les rapprochements non rejetes."""
    out = {}
    for r in rapprochements:
        if not r.get("vue_cle") or r.get("ligne") is None or r.get("decision") == "rejete":
            continue
        etat = "validee" if r.get("decision") == "confirme" else "proposee"
        if out.get(r["vue_cle"]) != "validee":
            out[r["vue_cle"]] = etat
    return out


PRESENCE_LIB = {"validee": "Rapprochement valide", "proposee": "Rapprochement propose",
                "": "Sans correspondance proposee"}


def tableau(vues, presence):
    """Point 5 : vues et appareils par site, type, actif dans Cockpit et
    presence dans l'inventaire 2025. Un appareil compte dans chaque ligne ou
    il a au moins une vue (un total d'appareils n'est pas la somme des
    lignes : il est calcule a part)."""
    lignes = {}
    for v in vues:
        cle = (v["site"] or "(sans site)", "PTZ" if v["ptz"] else "Fixe",
               "Actif" if v["actif"] else "Desactive", PRESENCE_LIB[presence.get(v["cle"], "")])
        e = lignes.setdefault(cle, {"vues": 0, "appareils": set()})
        e["vues"] += 1
        e["appareils"].add(v["camera_id"])
    out = [{"site": k[0], "type": k[1], "cockpit": k[2], "inventaire_2025": k[3],
            "vues": e["vues"], "appareils": len(e["appareils"])} for k, e in lignes.items()]
    out.sort(key=lambda r: (naturel(r["site"]), r["type"], r["cockpit"], r["inventaire_2025"]))
    return out


def totaux(vues):
    return {"vues": len(vues), "appareils": len({v["camera_id"] for v in vues})}


def ordre_angles(vues, champs_par_cle, presence):
    """Point 7 : vues sans angle de vue, la voie publique d'abord (validee
    puis proposee), puis les nouvelles (aucun rapprochement 2025), puis le
    reste."""
    def rang(v):
        reg = (champs_par_cle.get(v["cle"]) or {}).get("regime") or {}
        if reg.get("v") == "voie_publique":
            return 0 if reg.get("etat") == "valide" else 1
        if not presence.get(v["cle"]):
            return 2
        return 3
    manq = [v for v in vues if not v["angle"]]
    manq.sort(key=lambda v: (rang(v), naturel(v["appareil"]), v["canal"]))
    return [dict(v, priorite=rang(v)) for v in manq]


PRIORITE_LIB = {0: "Voie publique (validee)", 1: "Voie publique (proposee)", 2: "Nouvelle (absente de 2025)", 3: "Autre"}
