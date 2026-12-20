"""Imports du premier remplissage (scripts/vp_import_*.py).

Rejouables : rien n'est ecrase. Une campagne, une personne ou un
rapprochement deja present (ou deja decide par une personne) est conserve.
Toute valeur importee est "a confirmer" ; un champ vide est "a fournir".
"""
import hashlib
import uuid

from . import modele as M
from . import store as S

HORS_DONNEES = {"_lire", "_provenance", "personnes", "personnes_a_nommer", "epreuves"}


def _etats(obj, prefixe=""):
    out = {}
    for k, v in obj.items():
        chemin = prefixe + k
        if chemin.startswith("cameras"):
            out[chemin] = "calcule"
        elif isinstance(v, dict):
            out.update(_etats(v, chemin + "."))
        elif v in ("", None) or v == []:
            out[chemin] = "a_fournir"
        else:
            out[chemin] = "a_confirmer"
    return out


def import_initial(d, donnees, source, qui):
    """donnees_initiales.json -> autorisation, campagne, personnes, epreuves."""
    rapport = []
    num = str(donnees.get("numero_dossier") or "").strip()
    prov = donnees.get("_provenance") or {}
    if num and not d["vp_autorisations"].find_one({"_id": num}):
        d["vp_autorisations"].insert_one({
            "_id": num, "numero": num, "date": "2026-02-05",
            "totaux": {"interieures": 2, "exterieures": 176, "voie_publique": 25, "total": 203},
            "conservation_jours": donnees.get("conservation_jours"),
            "etat": "a_confirmer",
            "provenance": "%s %s" % (prov.get("numero_dossier", ""), prov.get("cameras", "")),
            "reference": None, "references_passees": [],
            "cree_le": S.maintenant(), "cree_par": qui})
        rapport.append("autorisation %s creee (a confirmer)" % num)
    else:
        rapport.append("autorisation deja presente : conservee")
    if d["vp_campagnes"].find_one({"source": source}):
        rapport.append("campagne deja importee depuis %s : conservee" % source)
        return rapport
    corps = {k: v for k, v in donnees.items() if k not in HORS_DONNEES}
    camp = {"_id": str(uuid.uuid4()), "nom": "Modification de l'autorisation %s" % num,
            "statut": "brouillon", "autorisation_id": num or None, "unite_compte": "vue",
            "donnees": corps, "etats": _etats(corps), "provenance": prov,
            "source": source, "cree_le": S.maintenant(), "cree_par": qui}
    d["vp_campagnes"].insert_one(camp)
    for i, p in enumerate(donnees.get("personnes") or []):
        d["vp_personnes"].insert_one(dict(p, _id=str(uuid.uuid4()), campagne_id=camp["_id"], ordre=i,
                                          type="nominative", etat="a_confirmer",
                                          provenance=prov.get("personnes", "")))
    for i, p in enumerate(donnees.get("personnes_a_nommer") or []):
        d["vp_personnes"].insert_one(dict(p, _id=str(uuid.uuid4()), campagne_id=camp["_id"], ordre=100 + i,
                                          type="a_nommer", etat="a_fournir"))
    for i, e in enumerate(donnees.get("epreuves") or []):
        d["vp_evenements"].insert_one(dict(e, _id=str(uuid.uuid4()), campagne_id=camp["_id"], ordre=i,
                                           type="epreuve", etat="a_confirmer",
                                           provenance=prov.get("epreuves", "")))
    S.audit(d, qui, "import_initial", cible=camp["_id"], detail={"source": source})
    nb = sum(1 for e in camp["etats"].values() if e == "a_fournir")
    rapport.append("campagne creee : %d champs a confirmer, %d a fournir, %d personnes, %d epreuves" % (
        sum(1 for e in camp["etats"].values() if e == "a_confirmer"), nb,
        len(donnees.get("personnes") or []), len(donnees.get("epreuves") or [])))
    return rapport


# ---------------------------------------------------------------- xlsx
def lire_xlsx(chemin):
    import openpyxl
    wb = openpyxl.load_workbook(chemin, read_only=True, data_only=True)
    feuilles = {}
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        tete = [str(h or "").strip() for h in rows[0]]
        feuilles[ws.title] = [dict(zip(tete, r)) for r in rows[1:] if any(x is not None for x in r)]
    return feuilles


def _feuille(feuilles, debut):
    for nom, lignes in feuilles.items():
        if M.sans_accent(nom).startswith(debut):
            return lignes
    raise KeyError("feuille %s absente" % debut)


def _col(ligne, debut):
    for k, v in ligne.items():
        if M.sans_accent(k).startswith(debut):
            return v
    return None


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def lignes_2025(feuilles):
    out = []
    for r in _feuille(feuilles, "inventaire 2025"):
        if _col(r, "id 2025") is None:
            continue
        out.append({"id": int(_col(r, "id 2025")), "nom": _col(r, "nom") or "", "type": _col(r, "type") or "",
                    "conservation": _col(r, "conservation") or "", "commentaire": _col(r, "commentaire") or "",
                    "lat": _num(_col(r, "latitude")), "lng": _num(_col(r, "longitude")),
                    "repere_ptz_2026": _col(r, "repere ptz") or "", "anomalie": _col(r, "anomalie") or ""})
    return out


def import_rapprochement(d, chemin, qui):
    rapport = []
    with open(chemin, "rb") as f:
        sha_fichier = hashlib.sha256(f.read()).hexdigest()
    feuilles = lire_xlsx(chemin)
    lignes = lignes_2025(feuilles)

    # 1. Reference provisoire figee (jamais modifiee, remplacable)
    snap = d["vp_snapshots"].find_one({"contenu.source_sha256": sha_fichier})
    if not snap:
        contenu = {"source": "Inventaire joint au dossier 2025 (Rapprochement_cameras_2025_2026.xlsx)",
                   "source_sha256": sha_fichier, "lignes": lignes}
        snap = S.creer_snapshot(
            d, "Inventaire 2025 (%d lignes)" % len(lignes), "provisoire_non_confirme", contenu, qui,
            note="%d lignes pour 203 cameras autorisees : liste reellement instruite non confirmee "
                 "par la prefecture." % len(lignes))
        rapport.append("reference provisoire creee : %d lignes, sha256 %s" % (len(lignes), snap["sha256"][:12]))
    else:
        rapport.append("reference deja importee : conservee")
    aut = S.autorisation_courante(d)
    if aut and not aut.get("reference"):
        d["vp_autorisations"].update_one({"_id": aut["_id"]}, {"$set": {"reference": snap["_id"]}})
        rapport.append("reference rattachee a l'autorisation %s" % aut["_id"])

    # 2. Fiches reglementaires des vues (UUID)
    vues, fiches = S.synchroniser(d, qui)
    vues_ok = [v for v in vues if not v["piste"]]
    rapport.append("vues Cockpit : %d (hors piste %d), fiches vp_cameras : %d" % (
        len(vues), len(vues_ok), len(fiches)))

    # 3. PTZ : rapprochement du fichier (fait par une personne sur la base du dossier PTZ)
    par_app = {}
    for v in vues_ok:
        if v["ptz"]:
            par_app.setdefault(M.sans_accent(v["appareil"]).strip(), []).append(v)
            par_app.setdefault(M.sans_accent(v["nom"]).strip(), []).append(v)
    utilisees, ptz_ids, non_trouves, n_ptz = set(), set(), [], 0
    for r in _feuille(feuilles, "ptz 2026"):
        nom26 = str(_col(r, "nom 2026") or "").strip()
        if not nom26:
            continue
        cands = [v for v in par_app.get(M.sans_accent(nom26), []) if v["cle"] not in utilisees]
        if not cands:
            non_trouves.append(nom26)
            continue
        v = cands[0]
        utilisees.add(v["cle"])
        id25 = _col(r, "id 2025")
        id25 = int(id25) if id25 is not None else None
        if id25 is not None:
            ptz_ids.add(id25)
        _id = "2025:%d" % id25 if id25 is not None else "vue:%s" % v["cle"]
        doc = {"_id": _id, "ligne": id25, "vue_cle": v["cle"], "statut": _col(r, "statut propose") or "",
               "ecart_m": _num(_col(r, "ecart")), "observation": _col(r, "observation") or "",
               "repere_2026": _col(r, "repere dossier") or "", "source": "fichier (PTZ)",
               "decision": None, "cree_le": S.maintenant()}
        res = d["vp_rapprochement"].update_one({"_id": _id}, {"$setOnInsert": doc}, upsert=True)
        n_ptz += 1 if res.upserted_id else 0
    rapport.append("PTZ du fichier : %d propositions nouvelles, %d noms introuvables dans Cockpit%s" % (
        n_ptz, len(non_trouves), (" : " + ", ".join(non_trouves)) if non_trouves else ""))

    # 4. Autres lignes 2025 (fixes, domes introuvables) : proposition automatique
    deja = {r["vue_cle"] for r in d["vp_rapprochement"].find({"vue_cle": {"$ne": None}})} | utilisees
    reste = [ln for ln in lignes if ln["id"] not in ptz_ids
             and not d["vp_rapprochement"].find_one({"_id": "2025:%d" % ln["id"]})]
    props = M.rapprocher(reste, vues_ok, deja)
    n_auto = 0
    for ln in reste:
        p = props.get(ln["id"])
        doc = {"_id": "2025:%d" % ln["id"], "ligne": ln["id"], "vue_cle": p["cle"] if p else None,
               "statut": p["statut"] if p else "Sans correspondance", "ecart_m": p["ecart_m"] if p else None,
               "score": p["score"] if p else None, "observation": ln["anomalie"] or "",
               "source": "automatique (nom et distance)", "decision": None, "cree_le": S.maintenant()}
        d["vp_rapprochement"].update_one({"_id": doc["_id"]}, {"$setOnInsert": doc}, upsert=True)
        n_auto += 1 if p else 0
    rapport.append("autres lignes 2025 : %d, dont %d avec proposition automatique" % (len(reste), n_auto))
    # 5. Commentaires 2025 reportes par le rapprochement (voie publique, epreuves)
    S.synchroniser(d, qui)
    S.audit(d, qui, "import_rapprochement", detail={"fichier_sha256": sha_fichier, "rapport": rapport})
    return rapport


def reparer_doublons_2025(d, qui, appliquer=False):
    """Lignes 2025 a ID en double (700 x 4) : la reference figee garde ses
    lignes, mais une seule proposition de rapprochement existait (cle
    "2025:700"). Les lignes suivantes (cles 70002, 70003...) recoivent leur
    proposition automatique ; celle de la premiere est recalculee si elle
    n'a jamais ete decidee par une personne. -> rapport (liste de textes)"""
    lignes = S.lignes_2025(d)
    groupes = {}
    for ln in lignes:
        groupes.setdefault(ln["id_2025"], []).append(ln)
    groupes = {k: v for k, v in groupes.items() if len(v) > 1}
    if not groupes:
        return ["aucune ligne a ID en double"]
    vues = [v for v in S.lire_vues(d) if not v["piste"]]
    rapport = []
    for id25, grp in groupes.items():
        premier = d["vp_rapprochement"].find_one({"_id": "2025:%d" % id25}) or {}
        recalcul = not premier or (premier.get("decision") is None and str(premier.get("source", "")).startswith("automatique"))
        a_faire = [ln for ln in grp if (ln["id"] == id25 and recalcul)
                   or (ln["id"] != id25 and not d["vp_rapprochement"].find_one({"_id": "2025:%d" % ln["id"]}))]
        deja = {r["vue_cle"] for r in d["vp_rapprochement"].find({"vue_cle": {"$ne": None}})
                if r["_id"] not in {"2025:%d" % ln["id"] for ln in a_faire}}
        props = M.rapprocher(a_faire, vues, deja)
        for ln in a_faire:
            p = props.get(ln["id"])
            doc = {"_id": "2025:%d" % ln["id"], "ligne": ln["id"], "vue_cle": p["cle"] if p else None,
                   "statut": p["statut"] if p else "Sans correspondance", "ecart_m": p["ecart_m"] if p else None,
                   "score": p["score"] if p else None, "observation": ln["anomalie"] or "",
                   "source": "automatique (nom et distance)", "decision": None, "cree_le": S.maintenant()}
            rapport.append("ligne %s %s -> %s" % (ln["numero"], ln["nom"], p["statut"] if p else "sans correspondance"))
            if appliquer:
                d["vp_rapprochement"].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    if appliquer:
        S.audit(d, qui, "reparer_doublons_2025", detail={"rapport": rapport})
    return rapport
