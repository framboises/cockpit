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
    """Admins de Cockpit : tous les roles. Sinon vp_roles, refus par defaut."""
    payload = payload or {}
    if "admin" in (payload.get("roles") or []):
        return set(ROLES)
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
    """{camera_id: {"exclusion": {...}, "remplacement": {...}}} (non rejetees)."""
    out = {}
    for x in decisions(d, ("exclusion", "remplacement")):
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
    return ((snapshot_2025(d) or {}).get("contenu") or {}).get("lignes") or []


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
