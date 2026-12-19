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
VOIE_CHAMP = {"oui": "Oui", "non": "Non", "masquee": "Masquee", "a_verifier": "A verifier"}
ENTITES = {"aco": "ACO", "musee": "Musee", "technoparc": "Technoparc", "autre": "Autre"}
PERMANENCES = {"permanente": "Permanente", "temporaire": "Temporaire"}
EN_SERVICE = {True: "En service", False: "Hors service"}
ENREGISTREMENT = {True: "Avec enregistrement", False: "Sans enregistrement"}
# Perimetre de la campagne : le musee fait l'objet d'une demande separee
# (prefecture, 14/05/2024) ; Technoparc en attente (responsable a determiner)
PERIMETRES = {"circuit": "Circuit (ACO)", "musee": "Musee (demande separee)",
              "technoparc_attente": "Technoparc (en attente, responsable a determiner)",
              "hors_dossier": "Hors dossier"}
# Categories de la rubrique 4-1 du Cerfa : interieures / exterieures, la voie
# publique venant du regime
EMPLACEMENTS = {"interieure": "Interieure", "exterieure": "Exterieure"}
MASQUES = {"a_refaire": "A refaire (capture masquee exigee)", "a_verifier": "A verifier",
           "conforme": "Conformes", "sans_objet": "Sans objet"}
CHAMPS = {"perimetre": PERIMETRES, "en_service": EN_SERVICE, "regime": REGIMES,
          "voie_publique_champ": VOIE_CHAMP, "emplacement": EMPLACEMENTS, "entite": ENTITES,
          "permanence": PERMANENCES, "enregistrement": ENREGISTREMENT, "masques": MASQUES}
CHAMPS_BOOL = {"en_service", "enregistrement"}
ETATS = ("propose", "valide")
ORIGINES = {"inventaire_2025": "Inventaire 2025", "nom": "Nom", "site": "Site", "cockpit": "Cockpit",
            "decision": "Decision enregistree", "saisie": "Saisie"}
# Travaux de remplacement (suivi de l'installateur)
TRAVAUX = {"termine": "Termine", "prevu": "Prevu, non termine (a confirmer)"}

UNITES = {"vue": "1 vue = 1 camera", "appareil": "1 appareil = 1 camera"}

# Entite proposee d'apres le site SeeTec (proposition, jamais validee seule)
ENTITE_PAR_SITE = {"enceinte generale": "aco", "musee m24": "musee", "technoparc": "technoparc"}
# Sites ouverts au public au sens de la finalite de l'arrete en vigueur : la
# proposition qui en decoule est FAIBLE ("a confirmer"), jamais validable en
# lot sans filtre par site
SITES_OUVERTS = {"enceinte generale", "musee m24"}
VOIE_RE = re.compile(r"\b(rue|route|avenue|boulevard|chemin|rond[ -]?point|giratoire|carrefour|rd ?\d+|d ?\d{3})\b")
# Noms evoquant un lieu non ouvert au public : signales, rien n'est deduit
NON_PUBLIC_RE = re.compile(r"\b(bureaux?|local|locaux|technique|stock|stockage|reserve|personnel|vestiaires?|"
                           r"ateliers?|magasin|archives?|serveurs?|baie|tgbt|entrepot|onduleur|salle de pause)\b")
# Commentaires de l'inventaire 2025 (feuille "Inventaire 2025 (205)")
COMMENTAIRE_MASQUE = "masque pour la voie publique"
COMMENTAIRE_EPREUVES = "uniquement posee pour les epreuves"
# Decision sur une ligne 2025 sans correspondance
SORTS_2025 = {"retiree": "Retiree", "renommee": "Renommee", "deplacee": "Deplacee", "jamais_posee": "Jamais posee",
              "remplacee": "Remplacee par une camera actuelle", "doublon": "Doublon d'une autre ligne 2025",
              "a_reposer": "Camera 4G reposee aux epreuves", "a_retrouver": "Laissee en place, a retrouver dans Cockpit",
              "a_confirmer_terrain": "A confirmer sur le terrain"}
# Sorts qui retirent la ligne du compte des cameras actuelles
SORTS_RETIREES = {"retiree", "jamais_posee", "doublon"}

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
                "appareil_actif": d.get("enabled") is not False, "canal_actif": c.get("enabled") is not False,
                "actif": d.get("enabled") is not False and c.get("enabled") is not False,
                "alerte_nom": alerte_non_public(c.get("name") or d.get("name") or ""),
                "angle": isinstance(v, dict) and v.get("az") is not None,
                "lat": pos[0] if pos else None, "lng": pos[1] if pos else None,
            })
    out.sort(key=lambda x: (naturel(x["appareil"]), x["canal"]))
    return out


def alerte_non_public(nom):
    """Mot du nom evoquant un bureau, un local technique, un stock ou une
    zone reservee au personnel (signalement seulement), sinon ""."""
    m = NON_PUBLIC_RE.search(sans_accent(nom))
    return m.group(0) if m else ""


def faits_inventaire(vues, rapprochements, lignes_2025):
    """Commentaires de l'inventaire 2025 reportes par le rapprochement (non
    rejete). Une ligne rattachee a un appareil multi-vues vaut pour TOUTES ses
    vues, en "a verifier". -> {cle vue: [fait]} ; fait = {ligne, type
    ("masque" | "epreuves"), multi, decision}"""
    par_ligne = {ln["id"]: ln for ln in lignes_2025}
    vues_app = {}
    for v in vues:
        vues_app.setdefault(v["camera_id"], []).append(v["cle"])
    app_de = {v["cle"]: v["camera_id"] for v in vues}
    out = {}
    for r in rapprochements:
        ln = par_ligne.get(r.get("ligne"))
        if not ln or not r.get("vue_cle") or r.get("decision") == "rejete" or r["vue_cle"] not in app_de:
            continue
        com = sans_accent(ln.get("commentaire"))
        typ = "masque" if COMMENTAIRE_MASQUE in com else "epreuves" if COMMENTAIRE_EPREUVES in com else None
        if not typ:
            continue
        soeurs = vues_app[app_de[r["vue_cle"]]]
        for cle in soeurs:
            out.setdefault(cle, []).append({"ligne": ln["id"], "type": typ, "multi": len(soeurs) > 1,
                                            "decision": r.get("decision")})
    return out


def _p(v, src, origine, faible=False):
    return (v, src, origine, faible)


def propositions(vue, faits=(), decisions=None):
    """Valeurs proposees pour une vue : (valeur, source lisible, origine,
    faible). Priorite : decisions enregistrees (exclusion, remplacement),
    inventaire 2025, puis nom, puis site / Cockpit. Ne propose rien sans
    indice : un champ sans proposition reste "a qualifier".
    decisions : {"exclusion": {motif, source}, "remplacement": {travaux, date,
    source}} portes par la fiche (propositions eux aussi, a valider)."""
    p = {}
    decisions = decisions or {}
    site = sans_accent(vue["site"])
    nom = sans_accent(vue["nom"] + " " + vue["appareil"])
    # Perimetre de la campagne
    ex = decisions.get("exclusion") or {}
    if ex.get("motif"):
        p["perimetre"] = _p("hors_dossier", "Exclusion proposee : %s%s" % (
            ex["motif"], " (%s)" % ex["source"] if ex.get("source") else ""), "decision")
    elif site == "musee m24":
        p["perimetre"] = _p("musee", "Musee : demande separee (prefecture, 14/05/2024)", "site")
    elif site == "technoparc":
        p["perimetre"] = _p("technoparc_attente", "Technoparc : en attente, responsable a determiner", "site")
    elif site == "stock":
        p["perimetre"] = _p("hors_dossier", "Site Stock : hors dossier par defaut, a confirmer", "site")
    elif re.match(r"\s*test\b", nom):
        p["perimetre"] = _p("hors_dossier", "Appareil de test : hors dossier par defaut, a confirmer", "nom")
    else:
        p["perimetre"] = _p("circuit", "Site %s" % (vue["site"] or "non renseigne"), "site")
    if not vue.get("hors_seetec"):
        p["en_service"] = _p(vue["actif"], "Appareil et canal actifs" if vue["actif"]
                             else "Appareil ou canal desactive", "cockpit")
    if site in ENTITE_PAR_SITE:
        p["entite"] = _p(ENTITE_PAR_SITE[site], "Site %s" % vue["site"], "site")
    rp = decisions.get("remplacement") or {}
    if rp.get("travaux") == "termine":
        p["masques"] = _p("a_refaire", "Camera remplacee (travaux termines%s%s) : masques a refaire, capture masquee exigee" % (
            " le %s" % rp["date"] if rp.get("date") else "", ", %s" % rp["source"] if rp.get("source") else ""), "decision")

    # 1. Inventaire 2025 (commentaires reportes par le rapprochement)
    for f in faits:
        ref = "Ligne 2025 n. %s%s" % (f["ligne"], "" if f.get("decision") == "confirme" else " (rapprochement propose)")
        if f["type"] == "masque":
            p.setdefault("voie_publique_champ", _p(
                "a_verifier" if f["multi"] else "masquee",
                "%s : \"Masque pour la voie publique\"%s, a verifier" % (
                    ref, " (appareil multi-vues : laquelle ?)" if f["multi"] else ""), "inventaire_2025"))
        else:
            if not f["multi"]:
                p.setdefault("regime", _p("voie_publique", "%s : \"Uniquement posee pour les epreuves\"" % ref,
                                          "inventaire_2025"))
            p.setdefault("voie_publique_champ", _p(
                "a_verifier" if f["multi"] else "oui",
                "%s : camera posee pour les epreuves%s" % (ref, " (appareil multi-vues)" if f["multi"] else ""),
                "inventaire_2025"))
            p.setdefault("permanence", _p("temporaire", "%s : posee pour les epreuves" % ref, "inventaire_2025"))
            p.setdefault("enregistrement", _p(False, "%s : pas d'enregistrement (conservation 2025)" % ref,
                                              "inventaire_2025"))

    # 2. Nom : un indice de voie publique, jamais un regime (decision du
    # 19/12/2026 : seules les 4G des epreuves gardent le regime voie publique)
    m = VOIE_RE.search(nom)
    if m:
        p.setdefault("voie_publique_champ", _p("a_verifier", "Nom de la camera : \"%s\"" % m.group(0), "nom"))

    # 3. Site / Cockpit (jamais sur un nom qui evoque la voie publique : le
    # regime reste "a confirmer")
    if site in SITES_OUVERTS and not vue.get("alerte_nom") and not m:
        p.setdefault("regime", _p("ouvert_public", "Site %s ouvert au public : a confirmer" % vue["site"],
                                  "site", faible=True))
    if vue["cellulaire"]:
        p.setdefault("permanence", _p("temporaire", "Liaison 4G", "cockpit"))
    elif not vue["piste"]:
        p.setdefault("permanence", _p("permanente", "Liaison au reseau ACO", "cockpit"))
    return p

def fusionner(champs, props, quand, qui="Proposition automatique"):
    """Applique les propositions sans jamais toucher a une valeur validee ;
    une ancienne proposition sans indice actuel est retiree.
    -> (nouveaux champs, modifie?)"""
    out, modifie = dict(champs or {}), False
    for k in list(out):
        if out[k].get("etat") == "propose" and k not in props:
            del out[k]
            modifie = True
    for k, (v, src, origine, faible) in props.items():
        cur = out.get(k)
        if cur and cur.get("etat") == "valide":
            continue
        if not cur or (cur.get("v"), cur.get("src"), cur.get("origine"), bool(cur.get("faible"))) != (v, src, origine, faible):
            out[k] = {"v": v, "etat": "propose", "src": src, "origine": origine, "faible": faible,
                      "by": qui, "at": quand}
            modifie = True
    return out, modifie


def valeur_valide(champ, valeur):
    if champ not in CHAMPS:
        return False
    return valeur in CHAMPS[champ]


def perimetre_de(champs):
    return ((champs or {}).get("perimetre") or {}).get("v") or "circuit"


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


def tableau(vues, presence, champs_par_cle=None):
    """Point 5 : vues et appareils par perimetre, site, type, actif dans
    Cockpit et presence dans l'inventaire 2025. Un appareil compte dans
    chaque ligne ou il a au moins une vue (un total d'appareils n'est pas la
    somme des lignes : il est calcule a part)."""
    champs_par_cle = champs_par_cle or {}
    lignes = {}
    for v in vues:
        cle = (perimetre_de(champs_par_cle.get(v["cle"])), v["site"] or "(sans site)", "PTZ" if v["ptz"] else "Fixe",
               "Actif" if v["actif"] else "Desactive", PRESENCE_LIB[presence.get(v["cle"], "")])
        e = lignes.setdefault(cle, {"vues": 0, "appareils": set()})
        e["vues"] += 1
        e["appareils"].add(v["camera_id"])
    ordre = list(PERIMETRES)
    out = [{"perimetre": k[0], "perimetre_lib": PERIMETRES.get(k[0], k[0]), "site": k[1], "type": k[2],
            "cockpit": k[3], "inventaire_2025": k[4], "vues": e["vues"], "appareils": len(e["appareils"])}
           for k, e in lignes.items()]
    out.sort(key=lambda r: (ordre.index(r["perimetre"]) if r["perimetre"] in ordre else 9, naturel(r["site"]),
                            r["type"], r["cockpit"], r["inventaire_2025"]))
    return out


def totaux(vues):
    return {"vues": len(vues), "appareils": len({v["camera_id"] for v in vues})}


def totaux_perimetre(vues, champs_par_cle):
    """{perimetre: {vues, appareils}} ; un appareil a cheval sur deux
    perimetres compte dans chacun."""
    out = {k: {"vues": 0, "appareils": set()} for k in PERIMETRES}
    for v in vues:
        e = out.setdefault(perimetre_de(champs_par_cle.get(v["cle"])), {"vues": 0, "appareils": set()})
        e["vues"] += 1
        e["appareils"].add(v["camera_id"])
    return {k: {"vues": e["vues"], "appareils": len(e["appareils"])} for k, e in out.items()}


def ordre_angles(vues, champs_par_cle, presence):
    """Vues du perimetre circuit sans angle de vue : la voie publique dans le
    champ d'abord (oui, masquee ou a verifier, ou regime voie publique), puis
    les nouvelles (aucun rapprochement 2025), puis le reste."""
    def rang(v):
        ch = champs_par_cle.get(v["cle"]) or {}
        if (ch.get("voie_publique_champ") or {}).get("v") in ("oui", "masquee", "a_verifier") \
                or (ch.get("regime") or {}).get("v") == "voie_publique":
            return 0
        if not presence.get(v["cle"]):
            return 1
        return 2
    manq = [v for v in vues if not v["angle"] and perimetre_de(champs_par_cle.get(v["cle"])) == "circuit"]
    manq.sort(key=lambda v: (rang(v), naturel(v["appareil"]), v["canal"]))
    return [dict(v, priorite=rang(v)) for v in manq]


PRIORITE_LIB = {0: "Voie publique dans le champ (masquee comprise)", 1: "Nouvelle (absente de 2025)", 2: "Autre"}


# ---------------------------------------------------------------- comptes
def explication_comptes(vues):
    """Passage du dossier des cameras (vues ACTIVES hors piste : appareil et
    canal actifs, meme regle que cameras._rel_all) au tri du module (toutes
    les vues hors piste). -> {base, ecarts [ligne par ligne], total}"""
    hors = [v for v in vues if not v["piste"]]
    base = [v for v in hors if v["actif"] and not v["canal_non_declare"]]
    ecarts = []
    for v in hors:
        if v["canal_non_declare"]:
            motif = "Appareil sans canal en base (ajoute hors export SeeTec)" if v.get("hors_seetec") \
                else "Appareil sans canal en base"
        elif not v["appareil_actif"]:
            motif = "Appareil desactive dans Cockpit"
        elif not v["canal_actif"]:
            motif = "Canal desactive dans Cockpit"
        else:
            continue
        ecarts.append({"cle": v["cle"], "appareil": v["appareil"], "nom": v["nom"], "canal": v["canal"],
                       "site": v["site"], "motif": motif})
    return {"base": totaux(base), "ecarts": ecarts, "total": totaux(hors)}


def doublons_2025(rapprochements, vues):
    """Lignes 2025 (rapprochement non rejete) qui pointent vers la meme vue,
    et vers le meme appareil (vues differentes). -> (meme_vue, meme_appareil)"""
    app = {v["cle"]: v["camera_id"] for v in vues}
    par_vue, par_app = {}, {}
    for r in rapprochements:
        if r.get("ligne") is None or not r.get("vue_cle") or r.get("decision") == "rejete":
            continue
        par_vue.setdefault(r["vue_cle"], set()).add(r["ligne"])
        if r["vue_cle"] in app:
            par_app.setdefault(app[r["vue_cle"]], set()).add(r["ligne"])
    meme_vue = {k: sorted(s) for k, s in par_vue.items() if len(s) > 1}
    meme_app = {k: sorted(s) for k, s in par_app.items() if len(s) > 1}
    return meme_vue, meme_app


# ---------------------------------------------------------------- evolutions depuis 2025
EVOLUTIONS = {"inchangee": "Inchangees (deja declarees)", "remplacee": "Remplacees",
              "ajoutee": "Ajoutees (aucune ligne 2025)", "retiree": "Retirees (ou doublons 2025)",
              "a_reposer": "4G reposees aux epreuves (absentes de Cockpit)", "a_decider": "Lignes 2025 a decider",
              "hors_campagne": "Hors campagne circuit (musee, Technoparc, hors dossier)"}


def sort_de(r):
    """Decision sur une ligne 2025 : saisie, sinon proposee."""
    return r.get("sort_2025") or ((r.get("sort_propose") or {}).get("v"))


def evolutions(vues, champs_par_cle, rapprochements, remplacements):
    """Autorise / inventaire 2025 / appareils / vues, par statut, pour le
    perimetre circuit. Les rapprochements et decisions PROPOSES comptent (le
    tableau le dit) ; un rapprochement rejete ne compte pas.
    remplacements : {camera_id: {"travaux": "termine" | "prevu", ...}}
    -> {"lignes": {statut: {lignes_2025, appareils, vues}}, "remplacement_prevu": {appareils, vues}}"""
    app_de = {v["cle"]: v["camera_id"] for v in vues}
    per_app = {}
    for v in vues:
        if perimetre_de(champs_par_cle.get(v["cle"])) == "circuit":
            per_app.setdefault(v["camera_id"], []).append(v["cle"])
    hors = {v["camera_id"] for v in vues} - set(per_app)
    lignes_app = {}
    orphelines = []
    for r in rapprochements:
        if r.get("ligne") is None:
            continue
        app = None
        if r.get("relation") == "remplacee_par" and r.get("cible_app") and r.get("relation_etat") != "rejete":
            app = r["cible_app"]
        elif r.get("vue_cle") and r.get("decision") != "rejete":
            app = app_de.get(r["vue_cle"])
        if app:
            lignes_app.setdefault(app, []).append(r["ligne"])
        else:
            orphelines.append(r)
    out = {k: {"lignes_2025": 0, "appareils": 0, "vues": 0} for k in EVOLUTIONS}
    prevu = {"appareils": 0, "vues": 0}
    for app, cles in per_app.items():
        rp = (remplacements.get(app) or {}).get("travaux")
        st = "remplacee" if rp == "termine" else "inchangee" if app in lignes_app else "ajoutee"
        out[st]["appareils"] += 1
        out[st]["vues"] += len(cles)
        out[st]["lignes_2025"] += len(lignes_app.get(app, []))
        if rp == "prevu":
            prevu["appareils"] += 1
            prevu["vues"] += len(cles)
    for app in hors:
        out["hors_campagne"]["lignes_2025"] += len(lignes_app.get(app, []))
    for app in set(lignes_app) - set(app_de.values()):     # cible absente des vues
        out["a_decider"]["lignes_2025"] += len(lignes_app[app])
    for r in orphelines:
        s = sort_de(r)
        st = "retiree" if s in SORTS_RETIREES else "a_reposer" if s == "a_reposer" else "a_decider"
        out[st]["lignes_2025"] += 1
    return {"lignes": out, "remplacement_prevu": prevu}


# ---------------------------------------------------------------- nombres du Cerfa (rubrique 4-1)
def nombres_cerfa(vues, champs_par_cle, unite="appareil"):
    """Nombres de cameras par categorie, calcules sur les valeurs VALIDEES
    seulement : perimetre circuit, en service, puis voie publique (regime)
    sinon emplacement. Par appareil : voie publique si une de ses vues l'est,
    sinon exterieure si une vue l'est, sinon interieure. Tant qu'une valeur
    manque, les nombres restent vides (None) et les manques sont comptes."""
    def val(cle, champ):
        c = (champs_par_cle.get(cle) or {}).get(champ) or {}
        return c.get("v") if c.get("etat") == "valide" else None
    manques = {"perimetre": 0, "en_service": 0, "categorie": 0}
    retenues = []
    for v in vues:
        per = val(v["cle"], "perimetre")
        if per is None:
            manques["perimetre"] += 1
            continue
        if per != "circuit":
            continue
        es = val(v["cle"], "en_service")
        if es is None:
            manques["en_service"] += 1
            continue
        if es is True:
            retenues.append(v)

    def cat(cle):
        if val(cle, "regime") == "voie_publique":
            return "voie_publique"
        e = val(cle, "emplacement")
        return {"interieure": "interieures", "exterieure": "exterieures"}.get(e)
    groupes = {}
    for v in retenues:
        groupes.setdefault(v["camera_id"] if unite == "appareil" else v["cle"], []).append(cat(v["cle"]))
    n = {"interieures": 0, "exterieures": 0, "voie_publique": 0}
    for cats in groupes.values():
        if "voie_publique" in cats:
            n["voie_publique"] += 1
        elif None in cats:
            manques["categorie"] += 1
        elif "exterieures" in cats:
            n["exterieures"] += 1
        else:
            n["interieures"] += 1
    complet = not any(manques.values())
    res = dict(n, total=sum(n.values())) if complet else {"interieures": None, "exterieures": None,
                                                         "voie_publique": None, "total": None}
    return {"nombres": res, "provisoires": dict(n, total=sum(n.values())), "manques": manques,
            "unite": unite, "complet": complet}
