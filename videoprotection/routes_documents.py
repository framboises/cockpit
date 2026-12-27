"""Plans (masse, secteurs, zones couvertes), secteurs, affiche et droit
d'acces, faits constates agreges. Meme blueprint et memes droits.

Aucun appel reseau : le fond de plan vient du cache local rempli par
scripts/vp_fonds.py. Chaque document genere est trace dans vp_audit et servi
sans cache navigateur.
"""
import hashlib
import io
import os
import re
import tempfile
import uuid

from flask import current_app, jsonify, request, send_file

from . import faits as F
from . import modele as M
from . import plans as P
from . import production as PR
from . import rubriques as R
from . import store as S
from . import textes as T
from .routes import _acces, _paris, _qui, vp_bp

TAILLE_MAX_FAITS = 2 * 1024 * 1024


def _rep_fonds():
    return os.path.join(current_app.root_path, "uploads", "videoprotection", "fonds")


def _pdf(nom, fn):
    fd, sortie = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        info = fn(sortie)
        with open(sortie, "rb") as s:
            contenu = s.read()
    finally:
        os.remove(sortie)
    r = send_file(io.BytesIO(contenu), mimetype="application/pdf", as_attachment=True, download_name=nom)
    r.headers["Cache-Control"] = "no-store"
    return r, info


def _cams(d):
    vues, fiches = S.synchroniser(d, "Plans")
    dossier = S.vues_du_dossier(vues, fiches)
    return P.cameras_du_plan(dossier, {c: (f.get("champs") or {}) for c, f in fiches.items()})


def _secteurs(d):
    return [dict(s, id=s["_id"]) for s in d["vp_secteurs"].find({"etat": {"$in": ["propose", "valide"]}},
                                                                 sort=[("ordre", 1)])]


# ---------------------------------------------------------------- secteurs
@vp_bp.route("/api/videoprotection/secteurs")
@_acces("lecture")
def secteurs():
    d = S.db()
    cams = _cams(d)
    secs = _secteurs(d)
    gard, ecartes = P.filtrer_eloignes(cams)
    par, ratt = P.repartir(gard, secs)
    nom = {c["id"]: "%s %s" % (c["numero"], c["nom"]) for c in cams}
    rep = _rep_fonds()
    fonds = {z: sum(len(fs) for _, _, fs in os.walk(os.path.join(rep, P.COUCHE, str(z)))) for z in sorted(set(P.ZOOMS.values()))}
    return jsonify({
        "secteurs": [{"id": s["id"], "nom": s["nom"], "etat": s["etat"], "ordre": s.get("ordre"),
                      "cameras": [nom.get(c["id"], "") for c in par.get(s["id"], [])]} for s in secs],
        "rattachees": [nom[i] for i in ratt],
        "sans_position": ["%s %s" % (c["numero"], c["nom"]) for c in cams if c.get("lat") is None]
                         + ["%s %s (position eloignee du site)" % (c["numero"], c["nom"]) for c in ecartes],
        "total": len(cams),
        "angles": {"dessines": sum(1 for c in cams for v in c["vues"] if v.get("cone")),
                   "total": sum(len(c["vues"]) for c in cams)},
        "fonds": fonds, "types": P.TYPES_PLAN,
    })


@vp_bp.route("/api/videoprotection/secteurs/proposer", methods=["POST"])
@_acces("saisie")
def secteurs_proposer():
    """Nouvelle proposition automatique. Refusee des qu'un secteur est valide
    (les secteurs valides ne sont jamais recalcules). Les anciennes
    propositions sont gardees, marquees "remplacee"."""
    d = S.db()
    if d["vp_secteurs"].find_one({"etat": "valide"}):
        return jsonify({"error": "Des secteurs sont valides : modifiez-les un par un"}), 409
    try:
        nombre = int((request.get_json(silent=True) or {}).get("nombre") or 0) or None
    except (TypeError, ValueError):
        nombre = None
    if nombre is not None and not 2 <= nombre <= 20:
        return jsonify({"error": "Entre 2 et 20 secteurs"}), 400
    props = P.proposer_secteurs(_cams(d), nombre)
    quand = S.maintenant()
    d["vp_secteurs"].update_many({"etat": "propose"}, {"$set": {"etat": "remplace", "remplace_le": quand}})
    for i, s in enumerate(props):
        d["vp_secteurs"].insert_one({"_id": str(uuid.uuid4()), "nom": s["nom"], "ordre": i, "camera_ids": s["camera_ids"],
                                     "centre": list(s["centre"]), "etat": "propose", "cree_le": quand, "cree_par": _qui(),
                                     "source": "Proposition automatique (regroupement des positions), a renommer et valider"})
    S.audit(d, _qui(), "secteurs_proposes", detail={"nombre": len(props)})
    return jsonify({"ok": True, "nombre": len(props)})


@vp_bp.route("/api/videoprotection/secteurs/<sid>", methods=["POST"])
@_acces("saisie")
def secteur_maj(sid):
    d = S.db()
    s = d["vp_secteurs"].find_one({"_id": sid, "etat": {"$in": ["propose", "valide"]}})
    b = request.get_json(silent=True) or {}
    if not s:
        return jsonify({"error": "Secteur inconnu"}), 404
    maj = {}
    nom = str(b.get("nom") or "").strip()[:80]
    if nom:
        maj["nom"] = nom
    if b.get("action") == "valider":
        maj.update(etat="valide", valide_par=_qui(), valide_le=S.maintenant())
    if not maj:
        return jsonify({"error": "Rien a modifier"}), 400
    d["vp_secteurs"].update_one({"_id": sid}, {"$set": maj})
    S.audit(d, _qui(), "secteur", cible=sid, avant={"nom": s["nom"], "etat": s["etat"]}, apres=maj)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- classement par secteur
# Emplacement des vues a classer, secteur par secteur : cas douteux en tete
# (aucune proposition, motif affiche), propositions "exterieure, a confirmer"
# validables en lot dans le secteur. Vignette = DERNIERE capture deja
# enregistree par Cockpit (uploads/camera_snapshots) : aucune camera n'est
# contactee, jamais une camera de piste.
SANS_SECTEUR = "_sans"
_ID_CAM = re.compile(r"^[0-9a-f]{24}$")


def _fichier_capture(cle):
    cid, _, canal = str(cle).partition(":")
    if not _ID_CAM.match(cid) or not canal.isdigit():
        return None
    n = int(canal)
    nom = "%s_ch%d_latest.jpg" % (cid, n) if n != 1 else "%s_latest.jpg" % cid
    chemin = os.path.join(current_app.root_path, "uploads", "camera_snapshots", nom)
    return chemin if os.path.isfile(chemin) else None


def date_capture(vue):
    """Date (heure du serveur, Paris) de la derniere capture deja enregistree
    d'une vue, ou None. Jamais pour une vue de piste ; aucun appel reseau."""
    from datetime import datetime
    if vue.get("piste"):
        return None
    chemin = _fichier_capture(vue.get("cle"))
    if not chemin:
        return None
    try:
        return datetime.fromtimestamp(os.path.getmtime(chemin)).strftime("%d/%m/%Y %H:%M")
    except OSError:
        return None


def _a_classer(d):
    """-> (secteurs, {sid: [vue a classer]}) : perimetre circuit, pas hors
    service, ni regime voie publique ni emplacement valide. Jamais de piste."""
    vues, fiches = S.synchroniser(d, "Classement")
    hors_piste = [v for v in vues if not v["piste"]]
    faits = M.faits_inventaire(hors_piste, S.rapprochements_decores(d), S.lignes_2025(d))
    secteurs = _secteurs(d)
    sect_de = {cid: s["id"] for s in secteurs for cid in s["camera_ids"]}
    out = {}
    for v in hors_piste:
        f = fiches.get(v["cle"]) or {}
        ch = f.get("champs") or {}
        if M.perimetre_de(ch) != "circuit" or (ch.get("en_service") or {}).get("v") is False:
            continue
        em = ch.get("emplacement") or {}
        if (ch.get("regime") or {}).get("v") == "voie_publique" or em.get("etat") == "valide":
            continue
        prop = em if em.get("etat") == "propose" else None
        doute = None if prop else M.indice_emplacement(v, faits.get(v["cle"], ()))[1]
        vpc = ch.get("voie_publique_champ") or {}
        out.setdefault(sect_de.get(v["camera_id"], SANS_SECTEUR), []).append({
            "uuid": f.get("_id"), "nom": v["nom"], "appareil": v["appareil"], "canal": v["canal"],
            "proposition": {"v": prop["v"], "lib": M.EMPLACEMENTS.get(prop["v"], prop["v"]), "src": prop.get("src", ""),
                            "origine": prop.get("origine", "")} if prop else None,
            "doute": doute,
            "voie_publique_champ": {"v": vpc.get("v"), "lib": M.VOIE_CHAMP.get(vpc.get("v"), ""), "etat": vpc.get("etat"),
                                    "src": vpc.get("src", "")} if vpc else None,
            "capture": bool(_fichier_capture(v["cle"]))})
    for liste in out.values():
        liste.sort(key=lambda x: (x["proposition"] is not None, M.naturel(x["appareil"] + " " + x["nom"])))
    return secteurs, out


@vp_bp.route("/api/videoprotection/classement")
@_acces("lecture")
def classement():
    d = S.db()
    secteurs, par = _a_classer(d)
    lignes = [{"id": s["id"], "nom": s["nom"], "etat": s["etat"]} for s in secteurs]
    if par.get(SANS_SECTEUR):
        lignes.append({"id": SANS_SECTEUR, "nom": "Sans secteur", "etat": ""})
    for s in lignes:
        vs = par.get(s["id"]) or []
        s.update(vues=vs, doutes=sum(1 for v in vs if not v["proposition"]),
                 propositions=sum(1 for v in vs if v["proposition"]))
    return jsonify({"secteurs": lignes, "emplacements": M.EMPLACEMENTS})


@vp_bp.route("/api/videoprotection/vues/<uuid_vue>/capture")
@_acces("lecture")
def vue_capture(uuid_vue):
    """Derniere capture deja enregistree d'une vue du dossier, hors piste."""
    d = S.db()
    f = d["vp_cameras"].find_one({"_id": str(uuid_vue)}, {"cle": 1, "piste": 1})
    chemin = _fichier_capture(f["cle"]) if f and not f.get("piste") else None
    if not chemin:
        return jsonify({"error": "Aucune capture enregistree"}), 404
    r = send_file(chemin, mimetype="image/jpeg", max_age=0)
    r.headers["Cache-Control"] = "no-store"
    return r


@vp_bp.route("/api/videoprotection/classement/valider", methods=["POST"])
@_acces("saisie")
def classement_valider():
    """Valide en lot les propositions d'emplacement COCHEES d'un secteur. Une
    vue sans proposition (cas douteux) ou hors du secteur n'est jamais
    touchee ; une valeur deja validee non plus."""
    d = S.db()
    b = request.get_json(silent=True) or {}
    sid = str(b.get("secteur") or "")
    uuids = {str(u) for u in (b.get("uuids") or [])}
    _, par = _a_classer(d)
    if sid not in par or not uuids:
        return jsonify({"error": "Secteur ou selection invalide"}), 400
    permis = {v["uuid"] for v in par[sid] if v["proposition"]}
    cibles = sorted(uuids & permis)
    qui, quand, n = _qui(), S.maintenant(), 0
    for f in d["vp_cameras"].find({"_id": {"$in": cibles}, "piste": {"$ne": True}}):
        ch = dict(f.get("champs") or {})
        em = ch.get("emplacement") or {}
        if em.get("etat") != "propose":
            continue
        ch["emplacement"] = dict(em, etat="valide", by=qui, at=quand)
        d["vp_cameras"].update_one({"_id": f["_id"]}, {"$set": {"champs": ch}})
        n += 1
    S.audit(d, qui, "classement_lot", cible=sid, detail={"demandees": len(uuids), "validees": n,
                                                         "refusees": len(uuids) - len(cibles), "uuids": cibles})
    return jsonify({"ok": True, "validees": n, "refusees": len(uuids) - len(cibles)})


# ---------------------------------------------------------------- plans
@vp_bp.route("/api/videoprotection/plans/<type_plan>")
@_acces("lecture")
def plan(type_plan):
    if type_plan not in P.TYPES_PLAN:
        return jsonify({"error": "Plan inconnu"}), 404
    r, info = _document("plan_" + type_plan)
    if isinstance(r, tuple):
        return r
    r.headers["X-Plan-Fond-Complet"] = "1" if info.get("fond_complet", True) else "0"
    r.headers["X-Plan-Zones-Incompletes"] = "1" if info.get("zones_incompletes") else "0"
    return r


def _document(type_doc):
    """Document unitaire par la source unique (production.document) :
    version deposee si la campagne est verrouillee (document conserve servi
    tel quel), etat courant sinon. -> (reponse, info) ou ((json, code), None)"""
    from . import production as PR
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        return (jsonify({"error": "Aucune campagne"}), 404), None
    try:
        nom, contenu, info = PR.document(d, current_app.root_path, camp, type_doc, _qui())
    except PR.Refus as e:
        return (jsonify({"error": str(e)}), 409), None
    S.audit(d, _qui(), "document_genere", cible=camp["_id"],
            detail={"type": type_doc, "projet": info.get("projet"), "conserve": bool(info.get("conserve"))})
    r = send_file(io.BytesIO(contenu), mimetype="application/pdf", as_attachment=True, download_name=nom)
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Document-Sha256"] = hashlib.sha256(contenu).hexdigest()
    return r, info


# ---------------------------------------------------------------- affiche et droit d'acces
def _relectures(d):
    out = {}
    don = (S.campagne_courante(d) or {}).get("donnees") or {}
    for cle in T.MODELES:
        emp = T.empreinte_modele(cle, don)
        r = d["vp_textes"].find_one({"cle": cle, "empreinte": emp}, sort=[("relu_le", -1)])
        out[cle] = {"titre": T.MODELES[cle][0], "empreinte": emp, "fondements": T.FONDEMENTS[cle],
                    "relu": bool(r), "relu_par": (r or {}).get("relu_par", ""), "relu_le": _paris((r or {}).get("relu_le")),
                    "ancienne_relecture": bool(not r and d["vp_textes"].find_one({"cle": cle}))}
    return out


@vp_bp.route("/api/videoprotection/textes")
@_acces("lecture")
def textes():
    d = S.db()
    camp = S.campagne_courante(d) or {}
    don = camp.get("donnees") or {}
    out = _relectures(d)
    for cle in out:
        blocs, manques = T.MODELES[cle][1](don)
        out[cle].update(blocs=[{"titre": t, "texte": x} for t, x in blocs], manques=manques)
    return jsonify({"textes": out})


@vp_bp.route("/api/videoprotection/textes/<cle>/relu", methods=["POST"])
@_acces("saisie")
def texte_relu(cle):
    """Relecture d'un modele (cette version du texte seulement)."""
    if cle not in T.MODELES:
        return jsonify({"error": "Texte inconnu"}), 404
    d = S.db()
    emp = T.empreinte_modele(cle, (S.campagne_courante(d) or {}).get("donnees") or {})
    d["vp_textes"].insert_one({"_id": str(uuid.uuid4()), "cle": cle, "empreinte": emp, "relu_par": _qui(),
                               "relu_le": S.maintenant(),
                               "note": str((request.get_json(silent=True) or {}).get("note") or "")[:300]})
    S.audit(d, _qui(), "texte_relu", cible=cle, detail={"empreinte": emp})
    return jsonify({"ok": True})


# ---------------------------------------------------------------- atelier de l'affichette
def _perso_propre(don, b):
    """Textes recus de l'atelier -> donnees.affiche_perso : seulement les
    blocs du modele, sans les valeurs vides ou egales au modele."""
    at = T.atelier_affiche(don)
    defaut = {x["cle"]: x for x in at["blocs"]}
    blocs = {}
    for cle, v in ((b or {}).get("blocs") or {}).items():
        if cle not in defaut or not isinstance(v, dict):
            continue
        titre = str(v.get("titre") or "").strip()[:80]
        texte = str(v.get("texte") or "").strip()[:900]
        titre = "" if titre == defaut[cle]["titre_modele"] else titre
        texte = "" if texte == defaut[cle]["texte_modele"] else texte
        if titre or texte:
            blocs[cle] = {"titre": titre, "texte": texte}
    entete = {}
    for k, n in (("l1", 40), ("l2", 40), ("lieu", 80)):
        x = str(((b or {}).get("entete") or {}).get(k) or "").strip()[:n]
        if x and x != T.ENTETE_AFFICHE[k]:
            entete[k] = x
    return {"blocs": blocs, "entete": entete}


@vp_bp.route("/api/videoprotection/affiche")
@_acces("lecture")
def affiche_atelier():
    d = S.db()
    camp = S.campagne_courante(d) or {}
    don = camp.get("donnees") or {}
    out = T.atelier_affiche(don)
    out.update(_relectures(d)["affiche"], verrouillee=bool(camp and S.verrouillee(camp)))
    return jsonify(out)


def _apercu_png(don):
    import base64
    import tempfile
    import fitz
    fd, chemin = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        info = T.rendre("affiche", don, chemin)
        with fitz.open(chemin) as doc:
            png = doc[0].get_pixmap(dpi=110).tobytes("png")
        return base64.b64encode(png).decode("ascii"), info
    finally:
        try:
            os.remove(chemin)
        except OSError:
            pass


@vp_bp.route("/api/videoprotection/affiche/apercu", methods=["POST"])
@_acces("lecture")
def affiche_apercu():
    """Apercu de l'affichette avec les textes en cours de saisie (rien n'est enregistre)."""
    d = S.db()
    camp = S.campagne_courante(d) or {}
    don = dict(camp.get("donnees") or {})
    don["affiche_perso"] = _perso_propre(don, request.get_json(silent=True) or {})
    png, info = _apercu_png(don)
    return jsonify({"png": png, "manques": info["manques"]})


@vp_bp.route("/api/videoprotection/affiche", methods=["POST"])
@_acces("saisie")
def affiche_enregistrer():
    """Textes de l'affichette pour la campagne courante. Une modification
    change l'empreinte du texte : l'affichette est de nouveau a relire."""
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        return jsonify({"error": "Aucune campagne"}), 404
    if S.verrouillee(camp):
        return jsonify({"error": "Campagne deposee : l'affichette ne se modifie plus"}), 409
    don = camp.get("donnees") or {}
    avant = T.perso_affiche(don)
    perso = _perso_propre(don, request.get_json(silent=True) or {})
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"donnees.affiche_perso": perso}})
    S.audit(d, _qui(), "affiche_textes", cible=camp["_id"], avant=avant, apres=perso)
    return jsonify({"ok": True, "modifies": len(perso["blocs"]) + len(perso["entete"])})


@vp_bp.route("/api/videoprotection/textes/<cle>.pdf")
@_acces("lecture")
def texte_pdf(cle):
    if cle not in T.MODELES:
        return jsonify({"error": "Texte inconnu"}), 404
    r, _ = _document(cle)
    return r


# ---------------------------------------------------------------- dossier complet (tache de fond)
JOB_PERIME_S = 15 * 60


@vp_bp.route("/api/videoprotection/dossier", methods=["POST"])
@_acces("saisie")
def dossier_generer():
    """Lance la generation du dossier complet dans un processus detache
    (scripts/vp_dossier.py) : pas de fil ni de tache dans Cockpit. Une seule
    generation a la fois par campagne."""
    import subprocess
    import sys
    from datetime import timedelta
    from . import production as PR
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        return jsonify({"error": "Aucune campagne"}), 404
    try:
        PR.source(d, camp) if S.verrouillee(camp) else None
    except PR.Refus as e:
        return jsonify({"error": str(e)}), 409
    limite = S.maintenant() - timedelta(seconds=JOB_PERIME_S)
    encours = d["vp_jobs"].find_one({"campagne_id": camp["_id"], "etat": {"$in": ["en_attente", "en_cours"]},
                                     "cree_le": {"$gte": limite}})
    if encours:
        return jsonify({"ok": True, "job": encours["_id"], "deja": True})
    jid = str(uuid.uuid4())
    d["vp_jobs"].insert_one({"_id": jid, "type": "dossier", "campagne_id": camp["_id"], "etat": "en_attente",
                             "i": 0, "n": len(PR.ETAPES), "etape": "En attente", "cree_le": S.maintenant(),
                             "cree_par": _qui()})
    script = os.path.join(current_app.root_path, "scripts", "vp_dossier.py")
    drapeaux = 0
    if os.name == "nt":
        # Priorite basse : la generation ne prend jamais le pas sur Cockpit
        drapeaux = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
                    | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    journal = os.path.join(current_app.root_path, "uploads", "videoprotection", "productions")
    os.makedirs(journal, exist_ok=True)
    with open(os.path.join(journal, "vp_dossier.log"), "ab") as sortie:
        subprocess.Popen([sys.executable, script, "--job", jid], cwd=current_app.root_path, stdout=sortie,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=drapeaux,
                         close_fds=True)
    S.audit(d, _qui(), "dossier_lance", cible=jid)
    return jsonify({"ok": True, "job": jid})


@vp_bp.route("/api/videoprotection/dossier/jobs/<jid>")
@_acces("lecture")
def dossier_job(jid):
    d = S.db()
    j = d["vp_jobs"].find_one({"_id": jid})
    if not j:
        return jsonify({"error": "Tache inconnue"}), 404
    return jsonify({"etat": j["etat"], "i": j.get("i", 0), "n": j.get("n", 0), "etape": j.get("etape", ""),
                    "erreur": j.get("erreur"), "production": j.get("production_id"), "pages": j.get("pages"),
                    "projet": j.get("projet"), "sha256": j.get("sha256")})


@vp_bp.route("/api/videoprotection/productions")
@_acces("lecture")
def productions():
    d = S.db()
    camp = S.campagne_courante(d) or {}
    out = [{"id": p["_id"], "type": p["type"], "type_lib": PR.TYPES.get(p["type"], p["type"]),
            "nom": p["nom"], "projet": p["projet"], "version": p.get("version_numero"), "sha256": p["sha256"],
            "taille": p["taille"], "le": _paris(p["cree_le"]), "par": p.get("cree_par", ""),
            "pages": (p.get("info") or {}).get("pages")}
           for p in d["vp_productions"].find({"campagne_id": camp.get("_id")}, sort=[("cree_le", -1)]).limit(60)]
    return jsonify({"productions": out, "verrouillee": S.verrouillee(camp)})


@vp_bp.route("/api/videoprotection/productions/<pid>.pdf")
@_acces("lecture")
def production_pdf(pid):
    from . import production as PR
    d = S.db()
    p = d["vp_productions"].find_one({"_id": pid})
    if not p:
        return jsonify({"error": "Document inconnu"}), 404
    try:
        contenu = PR.lire_production(current_app.root_path, p)
    except (OSError, PR.Refus) as e:
        return jsonify({"error": "Document conserve illisible : %s" % e}), 409
    r = send_file(io.BytesIO(contenu), mimetype="application/pdf", as_attachment=True, download_name=p["nom"])
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Document-Sha256"] = p["sha256"]
    return r


@vp_bp.route("/api/videoprotection/a-traiter")
@_acces("lecture")
def a_traiter():
    """Vues sans angle (voie publique d'abord), cameras sans position, ecart
    entre les vues de la campagne et celles des plans."""
    from . import production as PR
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        return jsonify({"error": "Aucune campagne"}), 404
    try:
        src, _ = PR.source(d, camp)
    except PR.Refus as e:
        return jsonify({"error": str(e)}), 409
    out = PR.a_traiter(src)
    out["bordereau"] = PR.bordereau(src)
    return jsonify(out)


# ---------------------------------------------------------------- faits constates (agreges)
@vp_bp.route("/api/videoprotection/faits")
@_acces("lecture")
def faits():
    d = S.db()
    camp = S.campagne_courante(d) or {}
    imps = list(d["vp_faits_imports"].find({"campagne_id": camp.get("_id")}, sort=[("le", -1)]))
    valides = [i["_id"] for i in imps if i["etat"] == "valide"]
    lignes = list(d["vp_faits"].find({"import_id": {"$in": valides}}, {"_id": 0, "mois": 1, "secteur": 1, "type": 1,
                                                                        "nombre": 1}))
    return jsonify({
        "imports": [{"id": i["_id"], "fichier": i["fichier"], "le": _paris(i["le"]), "par": i["par"], "etat": i["etat"],
                     "lignes": i["lignes"], "refus": i["refus"], "periode": i["periode"], "total": i["total"],
                     "secteurs": i["secteurs"], "types": i["types"]} for i in imps],
        "synthese": F.synthese(lignes),
        "colonnes": "mois (AAAA-MM) ; secteur ; type de fait ; nombre",
    })


@vp_bp.route("/api/videoprotection/faits", methods=["POST"])
@_acces("saisie")
def faits_importer():
    d = S.db()
    camp = S.campagne_courante(d)
    f = request.files.get("fichier")
    if not camp or not f:
        return jsonify({"error": "Fichier manquant"}), 400
    contenu = f.read(TAILLE_MAX_FAITS + 1)
    if len(contenu) > TAILLE_MAX_FAITS:
        return jsonify({"error": "Fichier trop gros (2 Mo au plus)"}), 400
    nom = os.path.basename(f.filename or "faits")[:150]
    try:
        a = F.analyser(F.lire_tableau(nom, contenu))
    except F.Refus as e:
        return jsonify({"error": str(e)}), 400
    except Exception:
        return jsonify({"error": "Fichier illisible"}), 400
    iid = str(uuid.uuid4())
    d["vp_faits_imports"].insert_one({"_id": iid, "campagne_id": camp["_id"], "fichier": nom,
                                      "sha256": hashlib.sha256(contenu).hexdigest(), "le": S.maintenant(), "par": _qui(),
                                      "etat": "a_valider", "lignes": len(a["lignes"]),
                                      "refus": [{"ligne": n, "motif": m} for n, m in a["refus"]][:200],
                                      "periode": list(a["periode"]), "total": a["total"],
                                      "secteurs": a["secteurs"], "types": a["types"]})
    for x in a["lignes"]:
        d["vp_faits"].insert_one(dict(x, campagne_id=camp["_id"], import_id=iid))
    S.audit(d, _qui(), "faits_importes", cible=iid, detail={"fichier": nom, "lignes": len(a["lignes"]),
                                                             "refus": len(a["refus"])})
    return jsonify({"ok": True, "id": iid, "lignes": len(a["lignes"]), "refus": len(a["refus"])})


@vp_bp.route("/api/videoprotection/faits/<iid>/<action>", methods=["POST"])
@_acces("saisie")
def faits_action(iid, action):
    """valider (libelles relus : l'import compte) ou retirer (garde, ne compte plus)."""
    d = S.db()
    i = d["vp_faits_imports"].find_one({"_id": iid})
    if not i or action not in ("valider", "retirer"):
        return jsonify({"error": "Requete invalide"}), 400
    d["vp_faits_imports"].update_one({"_id": iid}, {"$set": {"etat": "valide" if action == "valider" else "retire",
                                                            "decide_par": _qui(), "decide_le": S.maintenant()}})
    S.audit(d, _qui(), "faits_" + action, cible=iid)
    return jsonify({"ok": True})
