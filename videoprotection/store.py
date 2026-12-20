"""Acces MongoDB du module videoprotection.

Le module n'ECRIT que dans ses collections vp_* ; cockpit_cameras et la
couche GPS `cameras` sont seulement LUES, sans les identifiants. Aucune
camera n'est jamais contactee (ni capture, ni preset, ni PTZ).

Collections :
  vp_autorisations   arrete en vigueur, pointeur vers le snapshot de reference
  vp_campagnes       une campagne de depot (donnees du Cerfa, unite de compte)
  vp_cameras         complement reglementaire d'une vue, cle UUID permanente
  vp_snapshots       references figees : insertion seule, SHA-256 verifie
  vp_rapprochement   propositions ligne 2025 <-> vue Cockpit
  vp_personnes, vp_evenements, vp_roles, vp_audit
  vp_decisions       propositions a valider (exclusions, remplacements, sorts)
  vp_versions        versions figees d'une campagne (SHA-256, insertion seule)
  vp_secteurs        secteurs des plans ; vp_textes (relecture des textes) ;
  vp_faits_imports, vp_faits : faits constates agreges (mois, secteur, type, nombre)

Retour arriere : apres un premier depot, les collections vp_* ne sont
JAMAIS supprimees (decision de Ludo, 19/12/2026).
"""
import os
import re
import uuid
from datetime import datetime, timezone

from pymongo import MongoClient, UpdateOne

from . import modele as M

_client = None
_db = None
_PROJ_CAM = {"name": 1, "ip": 1, "site": 1, "brand": 1, "model": 1, "group_path": 1,
             "enabled": 1, "map": 1, "channels": 1}


def nom_base():
    """titan en prod ; en dev, COCKPIT_VP_DB (titan_vp_*) permet une base de
    test dediee. Ignoree en prod."""
    prod = os.getenv("TITAN_ENV", "dev").strip().lower() in {"prod", "production"}
    if prod:
        return "titan"
    autre = os.getenv("COCKPIT_VP_DB", "").strip()
    if autre and re.fullmatch(r"titan_vp_[a-z0-9_]+", autre):
        return autre
    return "titan_dev"


def db():
    global _client, _db
    if _db is None:
        _client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017/"))
        _db = _client[nom_base()]
        _index(_db)
    return _db


def _index(d):
    d["vp_cameras"].create_index("cle", unique=True)
    d["vp_rapprochement"].create_index("vue_cle")
    d["vp_audit"].create_index([("at", -1)])
    d["vp_roles"].create_index("email", unique=True)
    d["vp_decisions"].create_index([("type", 1), ("camera_id", 1)])
    d["vp_decisions"].create_index([("type", 1), ("ligne", 1)])
    d["vp_documents"].create_index([("campagne_id", 1), ("rubrique", 1)])
    d["vp_versions"].create_index([("campagne_id", 1), ("numero", 1)], unique=True)
    d["vp_faits"].create_index([("campagne_id", 1), ("import_id", 1)])
    d["vp_faits_imports"].create_index([("campagne_id", 1), ("le", -1)])
    d["vp_textes"].create_index([("cle", 1), ("empreinte", 1)])
    d["vp_secteurs"].create_index([("etat", 1), ("ordre", 1)])


def maintenant():
    return datetime.now(timezone.utc)


def audit(d, qui, action, cible=None, avant=None, apres=None, detail=None):
    e = {"at": maintenant(), "by": qui, "action": action}
    for k, v in (("cible", cible), ("avant", avant), ("apres", apres), ("detail", detail)):
        if v is not None:
            e[k] = v
    d["vp_audit"].insert_one(e)


# ---------------------------------------------------------------- roles
ROLES = {"lecture": "Lecture", "saisie": "Saisie", "dpo": "DPO", "signataire": "Signataire"}


def roles_de(d, payload):
    """Liste NOMINATIVE seulement (vp_roles, par courriel), refus par defaut.
    Etre admin de Cockpit ne donne aucun acces : le dossier montre
    l'emplacement des cameras et les zones couvertes (decision du 20/12/2026).
    La liste se gere par scripts/vp_roles.py, jamais depuis la page."""
    payload = payload or {}
    email = str(payload.get("email") or "").strip().lower()
    if not email:
        return set()
    doc = d["vp_roles"].find_one({"email": email}) or {}
    return {r for r in doc.get("roles") or [] if r in ROLES}


# ---------------------------------------------------------------- cameras
def lire_vues(d):
    """Vues de Cockpit (lecture seule), IP jamais renvoyee."""
    from cameras import is_piste_device, is_cellular
    appareils = list(d["cockpit_cameras"].find({}, _PROJ_CAM))
    # Origine SeeTec testee en base : la ligne d'export brute n'est jamais lue
    seetec = set(d["cockpit_cameras"].distinct("_id", {"source.seetec": {"$exists": True, "$nin": [False, None]}}))
    for a in appareils:
        a["_seetec"] = a["_id"] in seetec
    geo = M.index_geo(d["cameras"].find({}, {"features": 1}))
    return M.vues_cockpit(appareils, geo, is_piste_device, is_cellular)


MOTIF_PISTE = ("Camera de piste (groupe Pistes, enregistreur de piste ou sous-reseau piste) : "
               "exclue du dossier par la regle de securite piste. A valider : ne sert-elle "
               "qu'a la course, sans surveiller le public ?")


def synchroniser(d, qui="Synchronisation"):
    """Cree la fiche reglementaire des vues nouvelles (UUID permanent), met
    a jour les PROPOSITIONS (jamais une valeur validee), garde la trace des
    noms successifs, et marque les vues disparues de Cockpit sans les
    supprimer. -> (vues Cockpit, fiches vp par cle)"""
    vues = lire_vues(d)
    fiches = {f["cle"]: f for f in d["vp_cameras"].find({})}
    faits = M.faits_inventaire([v for v in vues if not v["piste"]], rapprochements_decores(d), lignes_2025(d))
    dec = decisions_par_app(d)
    quand, ops, presentes = maintenant(), [], set()
    for v in vues:
        presentes.add(v["cle"])
        f = fiches.get(v["cle"])
        props = {} if v["piste"] else M.propositions(v, faits.get(v["cle"], ()), dec.get(v["camera_id"]))
        if f is None:
            champs, _ = M.fusionner({}, props, quand)
            doc = {"_id": str(uuid.uuid4()), "cle": v["cle"], "camera_id": v["camera_id"], "canal": v["canal"],
                   "champs": champs, "alias": {"noms": [v["nom"]], "ids_2025": []},
                   "piste": v["piste"], "cree_le": quand, "cree_par": qui}
            if v["piste"]:
                doc["exclusion"] = {"motif": MOTIF_PISTE, "etat": "propose", "inclure": False}
            ops.append(UpdateOne({"cle": v["cle"]}, {"$setOnInsert": doc}, upsert=True))
            fiches[v["cle"]] = doc
            continue
        champs, modifie = M.fusionner(f.get("champs"), props, quand)
        maj = {}
        if modifie:
            maj["champs"] = champs
        if v["nom"] not in (f.get("alias") or {}).get("noms", []):
            maj["alias.noms"] = list((f.get("alias") or {}).get("noms", [])) + [v["nom"]]
        if f.get("absente_cockpit"):
            maj["absente_cockpit"] = False
        if maj:
            ops.append(UpdateOne({"_id": f["_id"]}, {"$set": maj}))
            f.update({"champs": champs} if modifie else {})
    for cle, f in fiches.items():
        if cle not in presentes and not f.get("absente_cockpit"):
            ops.append(UpdateOne({"_id": f["_id"]}, {"$set": {"absente_cockpit": True, "absente_depuis": quand}}))
    if ops:
        d["vp_cameras"].bulk_write(ops, ordered=False)
        fiches = {f["cle"]: f for f in d["vp_cameras"].find({})}
    return vues, fiches


def vues_du_dossier(vues, fiches):
    """Vues hors piste, plus les vues de piste explicitement incluses."""
    out = []
    for v in vues:
        f = fiches.get(v["cle"]) or {}
        if v["piste"] and not (f.get("exclusion") or {}).get("inclure"):
            continue
        out.append(v)
    return out


# ---------------------------------------------------------------- decisions
TYPES_DECISION = ("exclusion", "remplacement", "sort_2025")


def decisions(d, types=TYPES_DECISION, actives=True):
    q = {"type": {"$in": list(types)}}
    if actives:
        q["etat"] = {"$ne": "rejete"}
    return sorted(d["vp_decisions"].find(q), key=lambda x: (x.get("type") or "", str(x.get("cree_le") or "")))


def decisions_par_app(d):
    """{camera_id: {"exclusion": {...}, "remplacement": {...}, "exploitant": {...}}}
    (non rejetees). "exploitant" : exploitant de la camera a confirmer, porte
    par la proposition d'entite (hors liste des decisions a valider)."""
    out = {}
    for x in decisions(d, ("exclusion", "remplacement", "exploitant", "emplacement")):
        out.setdefault(x["camera_id"], {})[x["type"]] = x
    return out


def rapprochements_decores(d):
    """Rapprochements 2025, completes en memoire par les decisions : ligne
    remplacee par un appareil (relation), sort propose d'une ligne orpheline.
    Rien n'est reecrit dans vp_rapprochement."""
    rapp = [dict(r) for r in d["vp_rapprochement"].find({})]
    par_ligne = {r.get("ligne"): r for r in rapp if r.get("ligne") is not None}
    for x in decisions(d, ("remplacement", "sort_2025")):
        if x["type"] == "remplacement":
            for ln in x.get("lignes") or []:
                r = par_ligne.get(ln)
                if r is not None and r.get("decision") != "rejete":
                    r.update(relation="remplacee_par", cible_app=x["camera_id"], relation_etat=x["etat"],
                             relation_id=x["_id"])
        else:
            r = par_ligne.get(x.get("ligne"))
            if r is not None:
                r["sort_propose"] = {"v": x["sort"], "ref": x.get("ref", ""), "note": x.get("note", ""),
                                     "source": x.get("source", ""), "etat": x["etat"], "id": x["_id"]}
    return rapp


def snapshot_2025(d):
    """Reference importee de l'inventaire 2025 (la premiere, figee)."""
    return d["vp_snapshots"].find_one({"contenu.source_sha256": {"$exists": True}}, sort=[("cree_le", 1)])


def lignes_2025(d):
    """Lignes de la reference 2025, numerotees (ID en double rendus uniques,
    modele.numeroter_lignes) : la reference elle-meme n'est jamais modifiee."""
    return M.numeroter_lignes(((snapshot_2025(d) or {}).get("contenu") or {}).get("lignes") or [])


def etat_appareils(d):
    """Dernier etat connu en base de chaque appareil (lecture seule, sans IP
    ni identifiants) : actif, canaux actifs, fiche creee / mise a jour."""
    out = {}
    for c in d["cockpit_cameras"].find({}, {"enabled": 1, "channels.enabled": 1, "createdAt": 1, "updatedAt": 1,
                                            "site": 1, "model": 1, "name": 1}):
        ch = c.get("channels") or []
        out[str(c["_id"])] = {"actif": c.get("enabled") is not False,
                              "canaux": len(ch), "canaux_actifs": sum(1 for x in ch if x.get("enabled") is not False),
                              "cree_le": c.get("createdAt"), "maj_le": c.get("updatedAt"),
                              "site": c.get("site") or "", "modele": c.get("model") or "", "nom": c.get("name") or ""}
    return out


# ---------------------------------------------------------------- verrou et versions
STATUTS_CAMPAGNE = {"brouillon": "En preparation", "verrouillee": "Verrouillee (deposee)",
                    "archivee": "Archivee (campagne suivante preparee)"}


def verrouillee(camp):
    return bool(camp) and camp.get("statut") in ("verrouillee", "archivee")


FORMAT_VERSION = 2      # 2 : la version suffit a regenerer plans, Cerfa, textes et tableaux (lot 4)


def _iso(dt):
    return dt.isoformat() if hasattr(dt, "isoformat") else dt


def contenu_version(d, camp):
    """Tout ce qui fait le dossier a un instant donne (pour une version
    figee) : campagne, personnes, epreuves, pieces (empreintes), champs et
    positions des vues, secteurs, relectures des textes, faits constates
    valides, decisions, rapprochements, nombres et evolutions. Une campagne
    verrouillee genere TOUS ses documents depuis ce contenu (format 2).
    Pas d'IP ni d'identifiant de connexion."""
    from . import dossier as DOS
    from . import textes as T
    vues, fiches = synchroniser(d, "Version")
    dossier = vues_du_dossier(vues, fiches)
    champs = {c: (f.get("champs") or {}) for c, f in fiches.items()}
    rapp = rapprochements_decores(d)
    remp = {k: v["remplacement"] for k, v in decisions_par_app(d).items() if "remplacement" in v}
    unite = camp.get("unite_compte", "vue")
    lignes = lignes_2025(d)
    ev = M.evolutions(dossier, champs, rapp, remp, lignes, unite)
    ev_app = ev if unite == "appareil" else M.evolutions(dossier, champs, rapp, remp, lignes, "appareil")
    _, nb = DOS.donnees_cerfa(d, camp, dossier, champs)
    sans = lambda x, *k: {a: b for a, b in x.items() if a not in k}
    textes = {}
    for cle in T.MODELES:
        emp = T.empreinte_modele(cle, camp.get("donnees") or {})
        r = d["vp_textes"].find_one({"cle": cle, "empreinte": emp}, sort=[("relu_le", -1)])
        textes[cle] = {"empreinte": emp, "relu": bool(r), "relu_par": (r or {}).get("relu_par", ""),
                       "relu_le": _iso((r or {}).get("relu_le"))}
    imps = list(d["vp_faits_imports"].find({"campagne_id": camp["_id"], "etat": "valide"}, sort=[("le", 1)]))
    faits = sorted(({k: x.get(k) for k in ("mois", "secteur", "type", "nombre")}
                    for x in d["vp_faits"].find({"import_id": {"$in": [i["_id"] for i in imps]}})),
                   key=lambda x: (x["mois"], x["secteur"], x["type"]))
    aut = autorisation_courante(d) or {}
    par_ln = {ln["id"]: ln for ln in lignes}
    return {
        "format": FORMAT_VERSION,
        "campagne": {"id": camp["_id"], "nom": camp.get("nom"), "unite_compte": unite,
                     "donnees": camp.get("donnees") or {}, "etats": camp.get("etats") or {}},
        "autorisation": {"numero": aut.get("numero"), "date": _iso(aut.get("date")), "totaux": aut.get("totaux")},
        "positions": sorted(({"uuid": fiches[v["cle"]]["_id"], "cle": v["cle"], "camera_id": v["camera_id"],
                              "lat": v.get("lat"), "lng": v.get("lng"), "cone": v.get("cone")}
                             for v in dossier), key=lambda x: x["uuid"]),
        "secteurs": [{"id": s["_id"], "nom": s["nom"], "etat": s["etat"], "ordre": s.get("ordre"),
                      "camera_ids": s.get("camera_ids") or [], "centre": s.get("centre")}
                     for s in d["vp_secteurs"].find({"etat": {"$in": ["propose", "valide"]}}, sort=[("ordre", 1)])],
        "textes": textes,
        "faits": {"imports": [{"fichier": i.get("fichier"), "periode": i.get("periode"), "total": i.get("total"),
                               "sha256": i.get("sha256")} for i in imps], "lignes": faits},
        "cameras_evolution": sorted(({"camera_id": c["camera_id"], "statut": c["statut"], "motifs": c["motifs"],
                                      "lignes": [{"ligne": i, "numero": (par_ln.get(i) or {}).get("numero", str(i)),
                                                  "nom_2025": (par_ln.get(i) or {}).get("nom", "")} for i in c["lignes"]],
                                      "travaux": c.get("travaux")} for c in ev_app["cameras"]),
                                    key=lambda c: c["camera_id"]),
        "lignes_2025": {"total": ev_app["total_lignes"], "par_statut": {k: v["lignes_2025"] for k, v in ev_app["lignes"].items()},
                        "sans_suite": [{"numero": (par_ln.get(i) or {}).get("numero", str(i)),
                                        "nom_2025": (par_ln.get(i) or {}).get("nom", ""), "statut": st}
                                       for i, st in sorted(ev_app["par_ligne"].items())
                                       if st in ("retiree", "a_reposer", "a_decider")]},
        "personnes": [sans(p, "campagne_id") for p in d["vp_personnes"].find({"campagne_id": camp["_id"]}, sort=[("ordre", 1)])],
        "epreuves": [sans(e, "campagne_id") for e in d["vp_evenements"].find({"campagne_id": camp["_id"]}, sort=[("ordre", 1)])],
        "pieces": [{k: x.get(k) for k in ("_id", "rubrique", "nom_original", "sha256", "taille", "etat")}
                   for x in d["vp_documents"].find({"campagne_id": camp["_id"]}, sort=[("depose_le", 1)])],
        "vues": sorted(({"uuid": fiches[v["cle"]]["_id"], "appareil": v["appareil"], "nom": v["nom"], "canal": v["canal"],
                         "site": v["site"], "ptz": v["ptz"], "angle": bool(v.get("angle")),
                         "champs": {k: {"v": c.get("v"), "etat": c.get("etat")} for k, c in champs.get(v["cle"], {}).items()}}
                        for v in dossier), key=lambda x: (M.naturel(x["appareil"]), x["canal"])),
        "decisions": [{k: x.get(k) for k in ("_id", "type", "camera_id", "ligne", "devis", "motif", "sort", "travaux",
                                             "lignes", "etat", "motif_saisi")} for x in decisions(
            d, ("exclusion", "remplacement", "remplacement_libre", "sort_2025"), actives=False)],
        "rapprochements": sorted(({k: r.get(k) for k in ("ligne", "vue_cle", "decision", "sort_2025")}
                                  for r in rapp if r.get("ligne") is not None), key=lambda r: r["ligne"]),
        "nombres": nb, "evolutions": {"lignes": ev["lignes"], "motifs": ev["motifs"]},
    }


def creer_version(d, camp, libelle, qui, nature="figee"):
    contenu = contenu_version(d, camp)
    n = d["vp_versions"].count_documents({"campagne_id": camp["_id"]}) + 1
    doc = {"_id": str(uuid.uuid4()), "campagne_id": camp["_id"], "numero": n, "libelle": libelle, "nature": nature,
           "cree_le": maintenant(), "cree_par": qui, "contenu": contenu, "sha256": M.empreinte(contenu)}
    d["vp_versions"].insert_one(doc)
    audit(d, qui, "version_creee", cible=doc["_id"], detail={"numero": n, "libelle": libelle, "nature": nature,
                                                              "sha256": doc["sha256"]})
    return doc


# ---------------------------------------------------------------- snapshots
def creer_snapshot(d, libelle, statut, contenu, qui, remplace=None, note=""):
    if statut not in M.STATUT_REFERENCE:
        raise ValueError("statut inconnu")
    doc = {"_id": str(uuid.uuid4()), "type": "reference", "libelle": libelle, "statut": statut,
           "note": note, "cree_le": maintenant(), "cree_par": qui, "remplace": remplace,
           "contenu": contenu, "sha256": M.empreinte(contenu)}
    d["vp_snapshots"].insert_one(doc)
    audit(d, qui, "snapshot_cree", cible=doc["_id"], detail={"libelle": libelle, "statut": statut,
                                                             "sha256": doc["sha256"], "remplace": remplace})
    return doc


def verifier_snapshot(doc):
    return bool(doc) and M.empreinte(doc.get("contenu")) == doc.get("sha256")


def autorisation_courante(d):
    return d["vp_autorisations"].find_one({}, sort=[("date", -1)])


def campagne_courante(d):
    return d["vp_campagnes"].find_one({"statut": {"$ne": "archivee"}}, sort=[("cree_le", -1)])
