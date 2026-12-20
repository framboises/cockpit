"""Saisie de la campagne (17 rubriques), personnes, epreuves, pieces jointes,
controles et Cerfa. Meme blueprint et memes droits que routes.py.

Sauvegarde champ par champ : chaque ecriture est tracee dans vp_audit (avant /
apres). Pieces : rangees hors static (uploads/videoprotection/<campagne>),
servies apres controle du role, chaque consultation journalisee.
"""
import hashlib
import io
import os
import tempfile
import uuid

from flask import current_app, jsonify, request, send_file

from . import cerfa_13806 as C
from . import dossier as DOS
from . import modele as M
from . import rubriques as R
from . import store as S
from .routes import _acces, _paris, _qui, vp_bp

TYPES_PIECES = {".pdf": (b"%PDF", "application/pdf"), ".png": (b"\x89PNG", "image/png"),
                ".jpg": (b"\xff\xd8", "image/jpeg"), ".jpeg": (b"\xff\xd8", "image/jpeg")}
TAILLE_MAX_PIECE = 20 * 1024 * 1024


def _camp(d):
    camp = S.campagne_courante(d)
    if not camp:
        raise LookupError
    return camp


def _provenance(prov, chemin):
    parties = chemin.split(".")
    for i in range(len(parties), 0, -1):
        k = ".".join(parties[:i])
        if prov.get(k):
            return prov[k]
    return ""


def _personne_json(p):
    return dict({k: p.get(k, "") for k in R.CHAMPS_PERSONNE}, id=p["_id"], type=p.get("type"), etat=p.get("etat"),
                provenance=p.get("provenance", ""), ordre=p.get("ordre", 0))


def _epreuve_json(e):
    b, a = R.verifier_epreuve(e)
    return dict({k: e.get(k, "") for k in R.CHAMPS_EPREUVE}, id=e["_id"], etat=e.get("etat"),
                provenance=e.get("provenance", ""), bloquants=b, avertissements=a)


@vp_bp.route("/api/videoprotection/campagne")
@_acces("lecture")
def campagne():
    d = S.db()
    try:
        camp = _camp(d)
    except LookupError:
        return jsonify({"error": "Aucune campagne"}), 404
    don, etats, prov = camp.get("donnees") or {}, camp.get("etats") or {}, camp.get("provenance") or {}
    rubs = []
    for r in R.RUBRIQUES:
        champs = []
        for c in r["champs"]:
            v = R.lire(don, c["chemin"])
            champs.append(dict({k: c[k] for k in c if k != "options"}, options=c.get("options"),
                               valeur=v, etat=R.etat_de(etats, c["chemin"], v),
                               provenance=_provenance(prov, c["chemin"])))
        rubs.append({"id": r["id"], "titre": r["titre"], "cerfa": r["cerfa"], "ref": r["ref"],
                     "note": r.get("note", ""), "liste": r.get("liste"), "champs": champs})
    av = R.avancement(don, etats)
    tot = sum(a["total"] for a in av.values())
    faits = sum(a["faits"] for a in av.values())
    personnes = [_personne_json(p) for p in d["vp_personnes"].find({"campagne_id": camp["_id"]}, sort=[("ordre", 1)])]
    epreuves = [_epreuve_json(e) for e in d["vp_evenements"].find({"campagne_id": camp["_id"]}, sort=[("ordre", 1)])]
    docs = [{"id": x["_id"], "rubrique": x.get("rubrique"), "nom": x.get("nom_original"), "taille": x.get("taille"),
             "type": x.get("type"), "par": x.get("depose_par"), "le": _paris(x.get("depose_le")), "etat": x.get("etat")}
            for x in d["vp_documents"].find({"campagne_id": camp["_id"]}, sort=[("depose_le", -1)])]
    return jsonify({
        "campagne": {"id": camp["_id"], "nom": camp.get("nom"), "unite_compte": camp.get("unite_compte", "vue")},
        "rubriques": rubs, "avancement": av, "pourcentage": round(100 * faits / tot) if tot else 0,
        "etats_lib": R.ETATS_CHAMP, "finalites": R.FINALITES,
        "personnes": personnes, "epreuves": epreuves, "documents": docs,
        "personnes_provenance": _provenance(prov, "personnes"),
    })


@vp_bp.route("/api/videoprotection/campagne/champ", methods=["POST"])
@_acces("saisie")
def campagne_champ():
    """{chemin, valeur, action: enregistrer | confirmer}. Une valeur saisie est
    confirmee ; vide, elle passe "a fournir"."""
    d = S.db()
    camp = _camp(d)
    b = request.get_json(silent=True) or {}
    chemin, action = b.get("chemin"), b.get("action", "enregistrer")
    if chemin not in R.CHAMPS or action not in ("enregistrer", "confirmer"):
        return jsonify({"error": "Champ inconnu"}), 400
    avant = R.lire(camp.get("donnees") or {}, chemin)
    etats = {k: v for k, v in (camp.get("etats") or {}).items() if isinstance(v, str)}
    if action == "confirmer":
        if R.vide(avant):
            return jsonify({"error": "Champ vide : rien a confirmer"}), 400
        etats[chemin] = "confirme"
        d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"etats": etats}})
        S.audit(d, _qui(), "campagne_confirmer", cible=camp["_id"], detail={"chemin": chemin})
        return jsonify({"ok": True, "etat": "confirme"})
    try:
        valeur = R.convertir(chemin, b.get("valeur"))
    except R.Invalide as e:
        return jsonify({"error": str(e)}), 400
    etats[chemin] = "a_fournir" if R.vide(valeur) else "confirme"
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"donnees." + chemin: valeur, "etats": etats}})
    S.audit(d, _qui(), "campagne_champ", cible=camp["_id"], avant=avant, apres=valeur, detail={"chemin": chemin})
    return jsonify({"ok": True, "valeur": valeur, "etat": etats[chemin]})


@vp_bp.route("/api/videoprotection/campagne/rubrique/<rid>/confirmer", methods=["POST"])
@_acces("saisie")
def rubrique_confirmer(rid):
    """"Tout est exact" : confirme les champs repris NON VIDES de la rubrique
    (les champs vides restent "a fournir") et ses personnes / epreuves."""
    d = S.db()
    camp = _camp(d)
    r = R.PAR_ID.get(rid)
    if not r:
        return jsonify({"error": "Rubrique inconnue"}), 400
    don = camp.get("donnees") or {}
    etats = {k: v for k, v in (camp.get("etats") or {}).items() if isinstance(v, str)}
    n = 0
    for c in r["champs"]:
        if R.etat_de(etats, c["chemin"], R.lire(don, c["chemin"])) == "a_confirmer":
            etats[c["chemin"]] = "confirme"
            n += 1
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"etats": etats}})
    refus = 0
    if r.get("liste") == "personnes":
        for p in d["vp_personnes"].find({"campagne_id": camp["_id"], "type": "nominative", "etat": "a_confirmer"}):
            if R.verifier_personne(p):
                refus += 1
                continue
            d["vp_personnes"].update_one({"_id": p["_id"]}, {"$set": {"etat": "confirme"}})
            n += 1
    if r.get("liste") == "epreuves":
        for e in d["vp_evenements"].find({"campagne_id": camp["_id"], "etat": "a_confirmer"}):
            if R.verifier_epreuve(e)[0]:
                refus += 1
                continue
            d["vp_evenements"].update_one({"_id": e["_id"]}, {"$set": {"etat": "confirme"}})
            n += 1
    S.audit(d, _qui(), "rubrique_confirmer", cible=camp["_id"], detail={"rubrique": rid, "confirmes": n, "refuses": refus})
    return jsonify({"ok": True, "confirmes": n, "refuses": refus})


# ---------------------------------------------------------------- personnes
@vp_bp.route("/api/videoprotection/personnes", methods=["POST"])
@_acces("saisie")
def personne_enregistrer():
    d = S.db()
    camp = _camp(d)
    b = request.get_json(silent=True) or {}
    p = {k: b.get(k) for k in R.CHAMPS_PERSONNE}
    for k in ("direct", "enregistrements", "export"):
        p[k] = bool(p.get(k))
    for k in R.CHAMPS_PERSONNE:
        if k not in ("direct", "enregistrements", "export"):
            p[k] = str(p.get(k) or "").strip()[:300]
    err = R.verifier_personne(p)
    if err:
        return jsonify({"error": " ; ".join(err)}), 400
    pid = b.get("id")
    if pid:
        avant = d["vp_personnes"].find_one({"_id": pid, "campagne_id": camp["_id"], "type": "nominative"})
        if not avant:
            return jsonify({"error": "Personne inconnue"}), 404
        d["vp_personnes"].update_one({"_id": pid}, {"$set": dict(p, etat="confirme")})
    else:
        avant = None
        ordre = (d["vp_personnes"].find_one({"campagne_id": camp["_id"], "type": "nominative"}, sort=[("ordre", -1)]) or {}).get("ordre", -1) + 1
        pid = str(uuid.uuid4())
        d["vp_personnes"].insert_one(dict(p, _id=pid, campagne_id=camp["_id"], type="nominative", etat="confirme",
                                          ordre=ordre, provenance="Saisie du %s" % S.maintenant().strftime("%d/%m/%Y")))
    S.audit(d, _qui(), "personne_enregistree", cible=pid,
            avant={k: avant.get(k) for k in R.CHAMPS_PERSONNE} if avant else None, apres=p)
    return jsonify({"ok": True, "id": pid})


@vp_bp.route("/api/videoprotection/personnes/<pid>/<action>", methods=["POST"])
@_acces("saisie")
def personne_action(pid, action):
    """retirer (fin d'habilitation, la ligne est gardee), retablir, monter,
    descendre, supprimer (ligne effacee de la liste : erreur de saisie,
    personne en trop ; la fiche complete reste dans le journal vp_audit)."""
    d = S.db()
    camp = _camp(d)
    p = d["vp_personnes"].find_one({"_id": pid, "campagne_id": camp["_id"]})
    if not p or action not in ("retirer", "retablir", "monter", "descendre", "supprimer"):
        return jsonify({"error": "Requete invalide"}), 400
    if action == "supprimer":
        if S.verrouillee(camp):
            return jsonify({"error": "Campagne deposee : la liste ne se modifie plus"}), 409
        d["vp_personnes"].delete_one({"_id": pid, "campagne_id": camp["_id"]})
        S.audit(d, _qui(), "personne_supprimee", cible=pid, avant={k: v for k, v in p.items() if k != "_id"})
        return jsonify({"ok": True})
    if action == "retirer":
        d["vp_personnes"].update_one({"_id": pid}, {"$set": {"etat": "retiree", "retiree_le": S.maintenant()}})
    elif action == "retablir":
        d["vp_personnes"].update_one({"_id": pid}, {"$set": {"etat": "a_confirmer"}, "$unset": {"retiree_le": ""}})
    else:
        sens = -1 if action == "monter" else 1
        voisin = d["vp_personnes"].find_one({"campagne_id": camp["_id"], "type": p.get("type"),
                                             "ordre": {"$lt" if sens < 0 else "$gt": p.get("ordre", 0)}},
                                            sort=[("ordre", -sens)])
        if voisin:
            d["vp_personnes"].update_one({"_id": pid}, {"$set": {"ordre": voisin["ordre"]}})
            d["vp_personnes"].update_one({"_id": voisin["_id"]}, {"$set": {"ordre": p.get("ordre", 0)}})
    S.audit(d, _qui(), "personne_" + action, cible=pid)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- epreuves
@vp_bp.route("/api/videoprotection/epreuves", methods=["POST"])
@_acces("saisie")
def epreuve_enregistrer():
    d = S.db()
    camp = _camp(d)
    b = request.get_json(silent=True) or {}
    e = {k: str(b.get(k) or "").strip()[:300] for k in R.CHAMPS_EPREUVE}
    err, _ = R.verifier_epreuve(e)
    if any(not x.startswith("Dates de l'epreuve absentes") for x in err):
        return jsonify({"error": " ; ".join(err)}), 400
    eid = b.get("id")
    if eid:
        avant = d["vp_evenements"].find_one({"_id": eid, "campagne_id": camp["_id"]})
        if not avant:
            return jsonify({"error": "Epreuve inconnue"}), 404
        d["vp_evenements"].update_one({"_id": eid}, {"$set": dict(e, etat="a_confirmer" if err else "confirme")})
    else:
        avant = None
        ordre = (d["vp_evenements"].find_one({"campagne_id": camp["_id"]}, sort=[("ordre", -1)]) or {}).get("ordre", -1) + 1
        eid = str(uuid.uuid4())
        d["vp_evenements"].insert_one(dict(e, _id=eid, campagne_id=camp["_id"], type="epreuve", ordre=ordre, cameras=[],
                                           etat="a_confirmer" if err else "confirme"))
    S.audit(d, _qui(), "epreuve_enregistree", cible=eid,
            avant={k: avant.get(k) for k in R.CHAMPS_EPREUVE} if avant else None, apres=e)
    return jsonify({"ok": True, "id": eid})


@vp_bp.route("/api/videoprotection/epreuves/<eid>/<action>", methods=["POST"])
@_acces("saisie")
def epreuve_action(eid, action):
    d = S.db()
    camp = _camp(d)
    e = d["vp_evenements"].find_one({"_id": eid, "campagne_id": camp["_id"]})
    if not e or action not in ("retirer", "retablir"):
        return jsonify({"error": "Requete invalide"}), 400
    d["vp_evenements"].update_one({"_id": eid}, {"$set": {"etat": "retiree" if action == "retirer" else "a_confirmer"}})
    S.audit(d, _qui(), "epreuve_" + action, cible=eid)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- pieces jointes
def _dossier_pieces(camp_id):
    return os.path.join(current_app.root_path, "uploads", "videoprotection", str(camp_id))


@vp_bp.route("/api/videoprotection/documents", methods=["POST"])
@_acces("saisie")
def document_deposer():
    d = S.db()
    camp = _camp(d)
    f = request.files.get("fichier")
    rub = request.form.get("rubrique") or "pieces"
    if not f or rub not in R.PAR_ID:
        return jsonify({"error": "Fichier ou rubrique manquant"}), 400
    nom = os.path.basename(f.filename or "piece")[:150]
    ext = os.path.splitext(nom)[1].lower()
    if ext not in TYPES_PIECES:
        return jsonify({"error": "Type refuse (PDF, PNG ou JPEG)"}), 400
    contenu = f.read(TAILLE_MAX_PIECE + 1)
    if len(contenu) > TAILLE_MAX_PIECE:
        return jsonify({"error": "Fichier trop gros (20 Mo au plus)"}), 400
    if not contenu.startswith(TYPES_PIECES[ext][0]):
        return jsonify({"error": "Contenu different de l'extension"}), 400
    did = str(uuid.uuid4())
    rep = _dossier_pieces(camp["_id"])
    os.makedirs(rep, exist_ok=True)
    with open(os.path.join(rep, did + ext), "wb") as s:
        s.write(contenu)
    doc = {"_id": did, "campagne_id": camp["_id"], "rubrique": rub, "nom_original": nom, "extension": ext,
           "type": TYPES_PIECES[ext][1], "taille": len(contenu), "sha256": hashlib.sha256(contenu).hexdigest(),
           "depose_par": _qui(), "depose_le": S.maintenant(), "etat": "actif"}
    d["vp_documents"].insert_one(doc)
    S.audit(d, _qui(), "document_depose", cible=did, detail={"rubrique": rub, "nom": nom, "taille": len(contenu)})
    return jsonify({"ok": True, "id": did})


@vp_bp.route("/api/videoprotection/documents/<did>")
@_acces("lecture")
def document_lire(did):
    d = S.db()
    doc = d["vp_documents"].find_one({"_id": did})
    if not doc:
        return jsonify({"error": "Piece inconnue"}), 404
    chemin = os.path.join(_dossier_pieces(doc["campagne_id"]), doc["_id"] + doc["extension"])
    with open(chemin, "rb") as s:
        contenu = s.read()
    if hashlib.sha256(contenu).hexdigest() != doc["sha256"]:
        return jsonify({"error": "Piece alteree : empreinte differente"}), 409
    S.audit(d, _qui(), "document_consulte", cible=did)
    r = send_file(io.BytesIO(contenu), mimetype=doc["type"], as_attachment=True, download_name=doc["nom_original"])
    r.headers["Cache-Control"] = "no-store"
    return r


@vp_bp.route("/api/videoprotection/documents/<did>/retirer", methods=["POST"])
@_acces("saisie")
def document_retirer(did):
    d = S.db()
    if not d["vp_documents"].find_one({"_id": did}):
        return jsonify({"error": "Piece inconnue"}), 404
    d["vp_documents"].update_one({"_id": did}, {"$set": {"etat": "retiree", "retiree_le": S.maintenant()}})
    S.audit(d, _qui(), "document_retire", cible=did)
    return jsonify({"ok": True})


# ---------------------------------------------------------------- controles et Cerfa
@vp_bp.route("/api/videoprotection/controles")
@_acces("lecture")
def controles():
    return jsonify(DOS.controles(S.db()))


@vp_bp.route("/api/videoprotection/cerfa")
@_acces("lecture")
def cerfa():
    """?version=projet : toujours possible, mention PROJET sur chaque page.
    ?version=depot : refusee tant que certification, courriel du declarant
    et nombres de cameras manquent, ou que le Cerfa a un point bloquant."""
    d = S.db()
    camp = _camp(d)
    version = request.args.get("version", "projet")
    if version not in ("projet", "depot"):
        return jsonify({"error": "Version inconnue"}), 400
    if S.verrouillee(camp):
        # Campagne verrouillee : le Cerfa vient de la version deposee, jamais
        # de l'etat courant (meme document a chaque telechargement)
        from .routes_documents import _document
        r, _ = _document("cerfa")
        return r
    don, nb = DOS.donnees_cerfa(d, camp)
    if version == "depot":
        manques = [t for t, _ in DOS.gardes_depot(camp, nb)]
        err, _ = C.controler(don)
        if manques or err:
            return jsonify({"error": "Version a deposer bloquee", "manques": manques, "erreurs": err}), 409
    fd, sortie = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)
    try:
        err, avert, annexe = C.remplir(don, sortie, brouillon=(version == "projet"), filigrane="PROJET")
        if version == "depot" and err:
            return jsonify({"error": "Version a deposer bloquee", "erreurs": err}), 409
        with open(sortie, "rb") as s:
            contenu = s.read()
    finally:
        os.remove(sortie)
    S.audit(d, _qui(), "cerfa_genere", cible=camp["_id"], detail={"version": version, "erreurs": len(err),
                                                                 "annexe": [a[0] for a in annexe]})
    nom = "Cerfa_13806-04_%s%s.pdf" % (camp.get("donnees", {}).get("numero_dossier") or "campagne",
                                       "_PROJET" if version == "projet" else "")
    r = send_file(io.BytesIO(contenu), mimetype="application/pdf", as_attachment=True, download_name=nom)
    r.headers["Cache-Control"] = "no-store"
    return r
