"""Plans (masse, secteurs, zones couvertes), secteurs, affiche et droit
d'acces, faits constates agreges. Meme blueprint et memes droits.

Aucun appel reseau : le fond de plan vient du cache local rempli par
scripts/vp_fonds.py. Chaque document genere est trace dans vp_audit et servi
sans cache navigateur.
"""
import hashlib
import io
import os
import tempfile
import uuid

from flask import current_app, jsonify, request, send_file

from . import faits as F
from . import modele as M
from . import plans as P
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


# ---------------------------------------------------------------- plans
@vp_bp.route("/api/videoprotection/plans/<type_plan>")
@_acces("lecture")
def plan(type_plan):
    if type_plan not in P.TYPES_PLAN:
        return jsonify({"error": "Plan inconnu"}), 404
    d = S.db()
    camp = S.campagne_courante(d) or {}
    don = camp.get("donnees") or {}
    secs = _secteurs(d)
    if type_plan != "masse" and not secs:
        return jsonify({"error": "Aucun secteur : proposez puis validez les secteurs"}), 409
    cams = _cams(d)
    entete = {"titre": camp.get("nom", ""), "site": "Circuit des 24 Heures",
              "numero": R.lire(don, "numero_dossier")}
    projet = not S.verrouillee(camp)
    r, info = _pdf("Plan_%s%s.pdf" % (type_plan, "_PROJET" if projet else ""),
                   lambda s: P.rendre(type_plan, cams, secs, _rep_fonds(), entete, s, projet=projet))
    S.audit(d, _qui(), "plan_genere", cible=camp.get("_id"), detail=dict(info, type=type_plan, projet=projet))
    r.headers["X-Plan-Fond-Complet"] = "1" if info["fond_complet"] else "0"
    return r


# ---------------------------------------------------------------- affiche et droit d'acces
def _relectures(d):
    out = {}
    for cle in T.MODELES:
        emp = T.empreinte_modele(cle)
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
    emp = T.empreinte_modele(cle)
    d["vp_textes"].insert_one({"_id": str(uuid.uuid4()), "cle": cle, "empreinte": emp, "relu_par": _qui(),
                               "relu_le": S.maintenant(),
                               "note": str((request.get_json(silent=True) or {}).get("note") or "")[:300]})
    S.audit(d, _qui(), "texte_relu", cible=cle, detail={"empreinte": emp})
    return jsonify({"ok": True})


@vp_bp.route("/api/videoprotection/textes/<cle>.pdf")
@_acces("lecture")
def texte_pdf(cle):
    if cle not in T.MODELES:
        return jsonify({"error": "Texte inconnu"}), 404
    d = S.db()
    camp = S.campagne_courante(d) or {}
    relu = _relectures(d)[cle]["relu"]
    r, info = _pdf("%s.pdf" % cle, lambda s: T.rendre(cle, camp.get("donnees") or {}, s, relu=relu))
    if info["projet"]:
        r.headers["Content-Disposition"] = "attachment; filename=%s_PROJET.pdf" % cle
    S.audit(d, _qui(), "texte_genere", cible=cle, detail={"projet": info["projet"], "manques": info["manques"]})
    return r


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
