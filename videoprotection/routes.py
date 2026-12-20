"""Blueprint du module Dossier videoprotection : /videoprotection.

Acces : connecte a Cockpit (role_required("user")) PUIS un role du module
(store.roles_de : liste nominative vp_roles seulement, admins de Cockpit
compris ; refus par defaut, refus et consultations traces dans vp_audit). Ecritures : role "saisie", CSRF actif, chaque ecriture tracee dans
vp_audit. Aucune camera n'est contactee : les vues sont lues dans
cockpit_cameras (sans IP ni identifiants renvoyes au navigateur).
"""
import logging
from functools import wraps

from flask import Blueprint, abort, jsonify, render_template, request

from . import modele as M
from . import store as S

vp_bp = Blueprint("videoprotection", __name__)
MAX_LOT = 2000


def _payload():
    return getattr(request, "user_payload", {}) or {}


def _qui():
    p = _payload()
    nom = ("%s %s" % (p.get("firstname", ""), p.get("lastname", ""))).strip()
    return nom or p.get("email") or "?"


CONSULTES = ("application/pdf", "application/zip", "application/octet-stream", "image/")


def _consultation(rv):
    """Trace chaque consultation : ouverture de la page et tout fichier servi
    (plans, Cerfa, pieces, dossier, fonds). Les appels JSON ne sont pas
    traces un par un (ils ne livrent ni plan ni piece)."""
    try:
        if request.method != "GET":
            return
        from flask import make_response
        mt = make_response(rv).mimetype if request.path != "/videoprotection" else "text/html"
        if request.path == "/videoprotection" or mt.startswith(CONSULTES):
            p = _payload()
            S.audit(S.db(), _qui(), "consultation", cible=request.path,
                    detail={"email": str(p.get("email") or "").lower(), "type": mt})
    except Exception:  # noqa: BLE001 - la trace ne doit jamais bloquer la page
        logging.getLogger(__name__).warning("videoprotection : consultation non tracee (%s)", request.path)


def _acces(role):
    def deco(f):
        @wraps(f)
        def enveloppe(*a, **k):
            from app import role_required

            def interne(*a2, **k2):
                roles = S.roles_de(S.db(), _payload())
                if role not in roles:
                    try:
                        S.audit(S.db(), _qui(), "acces_refuse", cible=request.path,
                                detail={"email": str(_payload().get("email") or "").lower(), "role": role})
                    except Exception:  # noqa: BLE001
                        logging.getLogger(__name__).warning("videoprotection : refus non trace")
                    if request.path.startswith("/api/"):
                        return jsonify({"error": "Acces refuse : role %s du module requis" % role}), 403
                    abort(403)
                request.vp_roles = roles
                rv = f(*a2, **k2)
                _consultation(rv)
                return rv
            interne.__name__ = f.__name__
            return role_required("user")(interne)(*a, **k)
        return enveloppe
    return deco


@vp_bp.app_context_processor
def _contexte():
    def vp_autorise():
        try:
            return bool(S.roles_de(S.db(), _payload()))
        except Exception:
            return False
    return {"vp_autorise": vp_autorise}


# ---------------------------------------------------------------- page
@vp_bp.route("/videoprotection")
@_acces("lecture")
def page():
    p = _payload()
    return render_template("videoprotection.html", user_roles=p.get("roles", []),
                           user_firstname=p.get("firstname", ""), user_lastname=p.get("lastname", ""),
                           user_email=p.get("email", ""), vp_roles=sorted(request.vp_roles))


# ---------------------------------------------------------------- etat
def _paris(dt):
    """Date UTC de MongoDB -> ISO en heure de Paris (affichage)."""
    if not dt:
        return None
    from datetime import timezone
    from zoneinfo import ZoneInfo
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo("Europe/Paris")).isoformat()


def _champs_json(champs):
    return {k: {"v": c.get("v"), "etat": c.get("etat"), "src": c.get("src", ""), "by": c.get("by", ""),
                "origine": c.get("origine", ""), "faible": bool(c.get("faible"))}
            for k, c in (champs or {}).items() if k in M.CHAMPS}


def _ref_meta(doc, courant):
    return {"id": doc["_id"], "libelle": doc.get("libelle"), "statut": doc.get("statut"),
            "statut_lib": M.STATUT_REFERENCE.get(doc.get("statut"), doc.get("statut")),
            "note": doc.get("note", ""), "cree_le": _paris(doc.get("cree_le")),
            "cree_par": doc.get("cree_par"), "remplace": doc.get("remplace"),
            "nb_lignes": len((doc.get("contenu") or {}).get("lignes") or []),
            "sha256": doc.get("sha256"), "integre": S.verifier_snapshot(doc), "courant": doc["_id"] == courant}


def _listes():
    """Libelles des champs pour le navigateur (cles booleennes en "true" / "false")."""
    return {c: {(str(k).lower() if isinstance(k, bool) else k): lib for k, lib in vals.items()}
            for c, vals in M.CHAMPS.items()}


def _evolutions(dossier, champs_par_cle, rapp, d, unite):
    """Evolutions depuis 2025 + detail par camera (nom, site, date de
    creation de la fiche dans Cockpit, lignes 2025 avec leur nom)."""
    remp = {k: v["remplacement"] for k, v in S.decisions_par_app(d).items() if "remplacement" in v}
    lignes = S.lignes_2025(d)
    ev = M.evolutions(dossier, champs_par_cle, rapp, remp, lignes, unite)
    par_ln = {ln["id"]: ln for ln in lignes}
    etat = S.etat_appareils(d)
    noms = {v["cle"]: v["nom"] for v in dossier}
    for c in ev["cameras"]:
        e = etat.get(c["camera_id"]) or {}
        c.update(appareil=e.get("nom", ""), nom=noms.get(c["cle"], "") if c["cle"] else "", site=e.get("site", ""),
                 cree_le=_paris(e.get("cree_le")),
                 lignes=[{"ligne": i, "numero": (par_ln.get(i) or {}).get("numero", str(i)),
                          "nom_2025": (par_ln.get(i) or {}).get("nom", "")} for i in c["lignes"]])
        c.pop("camera_id", None)
        c.pop("cle", None)
    ev["cameras"].sort(key=lambda c: (list(M.EVOLUTIONS).index(c["statut"]), M.naturel(c["appareil"])))
    ev["detail_lignes"] = [{"ligne": i, "numero": (par_ln.get(i) or {}).get("numero", str(i)),
                            "nom_2025": (par_ln.get(i) or {}).get("nom", ""), "statut": st}
                           for i, st in sorted(ev.pop("par_ligne").items())]
    ev["libelles"] = M.EVOLUTIONS
    ev["motifs_lib"] = M.MOTIFS_EVOLUTION
    return ev


@vp_bp.route("/api/videoprotection/etat")
@_acces("lecture")
def etat():
    d = S.db()
    vues, fiches = S.synchroniser(d, _qui())
    dossier = S.vues_du_dossier(vues, fiches)
    rapp = S.rapprochements_decores(d)
    presence = M.presence_2025(rapp)
    ids_par_cle = {}
    for r in rapp:
        if r.get("vue_cle") and r.get("ligne") is not None and r.get("decision") != "rejete":
            ids_par_cle.setdefault(r["vue_cle"], []).append(r["ligne"])
    champs_par_cle = {c: (f.get("champs") or {}) for c, f in fiches.items()}
    from .routes_documents import date_capture  # import tardif : routes_documents importe ce module
    lignes = []
    for v in dossier:
        f = fiches.get(v["cle"]) or {}
        lignes.append(dict({k: v[k] for k in ("cle", "appareil", "nom", "canal", "site", "ptz", "cellulaire", "actif",
                                               "angle", "hors_seetec", "canal_non_declare", "piste", "alerte_nom")},
                           uuid=f.get("_id"), champs=_champs_json(f.get("champs")), capture=date_capture(v),
                           presence=presence.get(v["cle"], ""), ids_2025=sorted(ids_par_cle.get(v["cle"], []))))
    piste = []
    for v in vues:
        if not v["piste"]:
            continue
        f = fiches.get(v["cle"]) or {}
        ex = f.get("exclusion") or {}
        piste.append({"uuid": f.get("_id"), "appareil": v["appareil"], "nom": v["nom"], "canal": v["canal"],
                      "site": v["site"], "motif": ex.get("motif", ""), "etat": ex.get("etat", "propose"),
                      "inclure": bool(ex.get("inclure")), "by": ex.get("by", "")})
    aut = S.autorisation_courante(d) or {}
    courant = aut.get("reference")
    refs = [_ref_meta(s, courant) for s in d["vp_snapshots"].find({}, sort=[("cree_le", -1)])]
    camp = S.campagne_courante(d) or {}
    etats = {}
    for e in (camp.get("etats") or {}).values():
        etats[e] = etats.get(e, 0) + 1
    absentes = [f.get("alias", {}).get("noms", ["?"])[-1] for f in fiches.values() if f.get("absente_cockpit")]
    return jsonify({
        "vues": lignes,
        "totaux": M.totaux(dossier),
        "totaux_perimetre": M.totaux_perimetre(dossier, champs_par_cle),
        "piste": piste,
        "piste_totaux": {"vues": len(piste), "appareils": len({p["appareil"] for p in piste}),
                         "incluses": sum(1 for p in piste if p["inclure"])},
        "tableau": M.tableau(dossier, presence, champs_par_cle),
        "angles": [{"cle": a["cle"], "priorite": a["priorite"], "priorite_lib": M.PRIORITE_LIB[a["priorite"]]}
                   for a in M.ordre_angles(dossier, champs_par_cle, presence)],
        "absentes_cockpit": absentes,
        "autorisation": {"numero": aut.get("numero"), "date": aut.get("date"), "totaux": aut.get("totaux"),
                         "etat": aut.get("etat"), "reference": courant} if aut else None,
        "references": refs,
        "campagne": {"id": camp.get("_id"), "nom": camp.get("nom"), "statut": camp.get("statut"),
                     "statut_lib": S.STATUTS_CAMPAGNE.get(camp.get("statut"), camp.get("statut")),
                     "verrouillee": S.verrouillee(camp),
                     "unite_compte": camp.get("unite_compte", "vue"), "etats": etats} if camp else None,
        "evolutions": _evolutions(dossier, champs_par_cle, rapp, d, camp.get("unite_compte", "vue")),
        "nombres": M.nombres_cerfa(dossier, champs_par_cle, camp.get("unite_compte", "vue")),
        # Comparaison affichee, jamais reprise dans le Cerfa : declaration
        # precedente (saisie par commande), arrete, module (valide / propose)
        "comparaison": {
            "declaration_precedente": aut.get("declaration_precedente"),
            "arrete": aut.get("totaux"), "arrete_numero": aut.get("numero"),
            "module_valide": M.nombres_cerfa(dossier, champs_par_cle, camp.get("unite_compte", "vue"))["provisoires"],
            "module_propose": M.nombres_cerfa(dossier, champs_par_cle, camp.get("unite_compte", "vue"),
                                              avec_propositions=True)},
        "listes": dict(_listes(), unites=M.UNITES, statuts_reference=M.STATUT_REFERENCE, origines=M.ORIGINES,
                       sorts_2025=M.SORTS_2025),
        "roles": sorted(request.vp_roles),
    })


@vp_bp.route("/api/videoprotection/comptes")
@_acces("lecture")
def comptes():
    """Passage du dossier des cameras (vues actives) au tri, lignes 2025 sans
    correspondance (decision saisie ou proposee), doublons, decisions."""
    d = S.db()
    vues = S.lire_vues(d)
    rapp = S.rapprochements_decores(d)
    lignes = {ln["id"]: ln for ln in S.lignes_2025(d)}
    nom_vue = {v["cle"]: "%s / %s (canal %s)" % (v["appareil"], v["nom"], v["canal"]) for v in vues}
    app_nom = {v["camera_id"]: v["appareil"] for v in vues}
    sans = []
    for r in sorted(rapp, key=lambda r: r.get("ligne") or 0):
        if r.get("ligne") is None or (r.get("vue_cle") and r.get("decision") != "rejete"):
            continue
        ln = lignes.get(r["ligne"]) or {}
        sp = r.get("sort_propose") or {}
        sans.append({"id": r["_id"], "ligne": r["ligne"], "numero": ln.get("numero", str(r["ligne"])),
                     "nom_2025": ln.get("nom", ""), "type_2025": ln.get("type", ""),
                     "a_decider_note": r.get("note", "") if str(r.get("statut", "")).startswith("A decider") else "",
                     "commentaire": ln.get("commentaire", ""), "anomalie": ln.get("anomalie", ""),
                     "rejete": r.get("decision") == "rejete", "sort": r.get("sort_2025"),
                     "sort_note": r.get("sort_note", ""), "sort_par": r.get("sort_par", ""),
                     "propose": {"v": sp.get("v"), "ref": sp.get("ref", ""), "note": sp.get("note", ""),
                                 "source": sp.get("source", ""), "etat": sp.get("etat"), "id": sp.get("id")} if sp else None,
                     "remplacee_par": app_nom.get(r.get("cible_app")) if r.get("relation") == "remplacee_par" else None})
    meme_vue, meme_app = M.doublons_2025(rapp, vues)
    lg = lambda i: {"ligne": i, "numero": (lignes.get(i) or {}).get("numero", str(i)),
                    "nom_2025": (lignes.get(i) or {}).get("nom", "")}
    dbl = lambda ids: [lg(i) for i in ids]
    etat_app = S.etat_appareils(d)
    dec = []
    for x in S.decisions(d, ("exclusion", "remplacement", "remplacement_libre"), actives=False):
        e = etat_app.get(x.get("camera_id")) or {}
        dec.append({"id": x["_id"], "type": x["type"], "appareil": app_nom.get(x.get("camera_id"), x.get("appareil", "")),
                    "motif": x.get("motif", ""), "travaux": x.get("travaux"), "travaux_lib": M.TRAVAUX.get(x.get("travaux"), ""),
                    "date": x.get("date"), "devis": x.get("devis", ""),
                    "lignes": [lg(i) for i in x.get("lignes") or []],
                    "source": x.get("source", ""), "note": x.get("note", ""), "etat": x["etat"],
                    "rejet_motif": x.get("rejet_motif", ""), "motif_saisi": x.get("motif_saisi", ""),
                    "unitaire": bool(x.get("unitaire")),
                    # Dernier etat connu en base (cockpit_cameras, lecture seule)
                    "cockpit": {"actif": e.get("actif"), "canaux": e.get("canaux"), "canaux_actifs": e.get("canaux_actifs"),
                                "site": e.get("site", ""), "modele": e.get("modele", ""),
                                "maj_le": _paris(e.get("maj_le")), "cree_le": _paris(e.get("cree_le"))} if e else None,
                    "motif_requis": _motif_requis(x, e),
                    "par": x.get("valide_par", ""), "le": _paris(x.get("valide_le"))})
    return jsonify({
        "explication": M.explication_comptes(vues),
        "sans_correspondance": sans,
        "meme_vue": [{"vue": nom_vue.get(k, k), "lignes": dbl(ids)} for k, ids in meme_vue.items()],
        "meme_appareil": [{"appareil": app_nom.get(k, k), "lignes": dbl(ids)} for k, ids in meme_app.items()],
        "decisions": dec,
        "sorts": M.SORTS_2025,
    })


@vp_bp.route("/api/videoprotection/rapprochement/<rid>/sort", methods=["POST"])
@_acces("saisie")
def rapprochement_sort(rid):
    """Decision saisie sur une ligne 2025 sans correspondance (ou vide pour
    annuler). Une proposition (vp_decisions) se valide par /decisions/<id>."""
    d = S.db()
    r = d["vp_rapprochement"].find_one({"_id": rid})
    b = request.get_json(silent=True) or {}
    sort = b.get("sort") or None
    if not r or r.get("ligne") is None or (sort is not None and sort not in M.SORTS_2025):
        return jsonify({"error": "Requete invalide"}), 400
    maj = {"sort_2025": sort, "sort_note": str(b.get("note") or "")[:300], "sort_par": _qui(), "sort_le": S.maintenant()}
    d["vp_rapprochement"].update_one({"_id": rid}, {"$set": maj})
    S.audit(d, _qui(), "sort_2025", cible=rid, avant=r.get("sort_2025"), apres=sort)
    return jsonify({"ok": True})


MOTIF_SAISI_MIN = 8


def _motif_requis(x, etat_app):
    """Une exclusion "a confirmer une par une" (anciennes cameras du musee)
    d'un appareil ACTIF en base ne se valide qu'avec un motif saisi."""
    return bool(x.get("type") == "exclusion" and x.get("unitaire") and (etat_app or {}).get("actif")
                and (etat_app or {}).get("canaux_actifs", 1) > 0)


@vp_bp.route("/api/videoprotection/decisions/<did>", methods=["POST"])
@_acces("saisie")
def decision(did):
    """Valider, rejeter ou remettre en proposition UNE decision (jamais en
    lot). Valider une exclusion valide aussi le perimetre "hors dossier" de
    ses vues ; valider le sort propose d'une ligne 2025 l'enregistre comme
    decision saisie. Exclusion "ancienne camera" d'un appareil actif : motif
    saisi obligatoire."""
    d = S.db()
    x = d["vp_decisions"].find_one({"_id": did})
    b = request.get_json(silent=True) or {}
    action = b.get("action")
    etat = {"valider": "valide", "rejeter": "rejete", "annuler": "propose"}.get(action)
    if not x or not etat:
        return jsonify({"error": "Requete invalide"}), 400
    qui, quand = _qui(), S.maintenant()
    maj = {"etat": etat, "valide_par": qui, "valide_le": quand}
    if action == "valider" and _motif_requis(x, S.etat_appareils(d).get(x.get("camera_id"))):
        motif = str(b.get("motif") or "").strip()[:300]
        if len(motif) < MOTIF_SAISI_MIN:
            return jsonify({"error": "Appareil actif en base : saisir le motif de l'exclusion (%d caracteres au moins)"
                            % MOTIF_SAISI_MIN, "motif_requis": True}), 400
        maj["motif_saisi"] = motif
    d["vp_decisions"].update_one({"_id": did}, {"$set": maj})
    if x["type"] == "sort_2025":
        r = d["vp_rapprochement"].find_one({"ligne": x["ligne"]})
        if r and action == "valider":
            d["vp_rapprochement"].update_one({"_id": r["_id"]}, {"$set": {
                "sort_2025": x["sort"], "sort_note": " ; ".join(t for t in (x.get("ref"), x.get("note")) if t)[:300],
                "sort_par": qui, "sort_le": quand}})
        elif r and r.get("sort_2025") == x["sort"] and r.get("sort_par") == x.get("valide_par"):
            d["vp_rapprochement"].update_one({"_id": r["_id"]}, {"$set": {"sort_2025": None}})
    S.synchroniser(d, qui)   # propositions recalculees (perimetre, masques)
    if x["type"] == "exclusion" and action == "valider":
        for f in d["vp_cameras"].find({"camera_id": x["camera_id"], "piste": {"$ne": True}}):
            ch = dict(f.get("champs") or {})
            if (ch.get("perimetre") or {}).get("etat") != "valide":
                ch["perimetre"] = {"v": "hors_dossier", "etat": "valide", "src": "Exclusion : %s" % (
                    maj.get("motif_saisi") or x.get("motif", "")),
                                   "origine": "decision", "faible": False, "by": qui, "at": quand}
                d["vp_cameras"].update_one({"_id": f["_id"]}, {"$set": {"champs": ch}})
    S.audit(d, qui, "decision_" + action, cible=did, avant=x["etat"], apres=etat,
            detail={"type": x["type"], "camera_id": x.get("camera_id"), "ligne": x.get("ligne")})
    return jsonify({"ok": True})


# ---------------------------------------------------------------- tri (actions groupees)
def _valeur(champ, brut):
    if champ in M.CHAMPS_BOOL:
        if brut in (True, "true", "oui", 1):
            return True
        if brut in (False, "false", "non", 0):
            return False
        return None
    return brut if M.valeur_valide(champ, brut) else None


@vp_bp.route("/api/videoprotection/vues/lot", methods=["POST"])
@_acces("saisie")
def vues_lot():
    """Actions groupees. Un regime "ouvert au public" deduit du site (faible,
    "a confirmer") ne se valide en lot (plus d'une vue) QUE si la selection
    est filtree par site (`site`) et entierement dans ce site ; sinon ces
    regimes sont ignores et comptes dans la reponse."""
    d = S.db()
    b = request.get_json(silent=True) or {}
    uuids = [str(u) for u in (b.get("uuids") or [])][:MAX_LOT]
    action, champs = b.get("action"), b.get("champs") or ([b["champ"]] if b.get("champ") else list(M.CHAMPS))
    if not uuids or action not in ("definir", "valider", "effacer") or any(c not in M.CHAMPS for c in champs):
        return jsonify({"error": "Requete invalide"}), 400
    fiches = list(d["vp_cameras"].find({"_id": {"$in": uuids}, "piste": {"$ne": True}}))
    fiches += list(d["vp_cameras"].find({"_id": {"$in": uuids}, "piste": True, "exclusion.inclure": True}))
    quand, qui, n, ignores, par_decision = S.maintenant(), _qui(), 0, 0, 0
    valeur = None
    if action == "definir":
        if len(champs) != 1:
            return jsonify({"error": "Un seul champ a definir"}), 400
        valeur = _valeur(champs[0], b.get("valeur"))
        if valeur is None:
            return jsonify({"error": "Valeur invalide"}), 400
    site_ok = False
    if action == "valider" and "regime" in champs and len(fiches) > 1:
        site = str(b.get("site") or "").strip()
        sites = {v["cle"]: (v["site"] or "(sans site)") for v in S.lire_vues(d)}
        site_ok = bool(site) and all(sites.get(f["cle"]) == site for f in fiches)
    for f in fiches:
        ch = dict(f.get("champs") or {})
        for c in champs:
            if action == "definir":
                ch[c] = {"v": valeur, "etat": "valide", "src": "Saisie", "origine": "saisie", "by": qui, "at": quand}
            elif action == "valider" and ch.get(c) and ch[c].get("etat") == "propose":
                if c == "regime" and ch[c].get("faible") and len(fiches) > 1 and not site_ok:
                    ignores += 1
                    continue
                if c == "perimetre" and ch[c].get("origine") == "decision":
                    # Exclusion proposee : se valide par la decision, une par une
                    par_decision += 1
                    continue
                ch[c] = dict(ch[c], etat="valide", by=qui, at=quand)
            elif action == "effacer":
                ch.pop(c, None)
        if ch != (f.get("champs") or {}):
            d["vp_cameras"].update_one({"_id": f["_id"]}, {"$set": {"champs": ch}})
            n += 1
    S.audit(d, qui, "vues_lot", detail={"action": action, "champs": champs, "valeur": valeur, "site": b.get("site"),
                                        "demandees": len(uuids), "modifiees": n, "regimes_ignores": ignores,
                                        "exclusions_par_decision": par_decision, "uuids": uuids})
    if action == "effacer":
        S.synchroniser(d, qui)  # la proposition revient
    return jsonify({"ok": True, "modifiees": n, "regimes_ignores": ignores, "exclusions_par_decision": par_decision})


# ---------------------------------------------------------------- piste
@vp_bp.route("/api/videoprotection/piste/lot", methods=["POST"])
@_acces("saisie")
def piste_lot():
    d = S.db()
    b = request.get_json(silent=True) or {}
    uuids = [str(u) for u in (b.get("uuids") or [])][:MAX_LOT]
    action = b.get("action")
    sets = {"valider_motif": {"exclusion.etat": "valide"},
            "inclure": {"exclusion.inclure": True, "exclusion.etat": "valide"},
            "exclure": {"exclusion.inclure": False}}.get(action)
    if not uuids or sets is None:
        return jsonify({"error": "Requete invalide"}), 400
    sets = dict(sets, **{"exclusion.by": _qui(), "exclusion.at": S.maintenant()})
    res = d["vp_cameras"].update_many({"_id": {"$in": uuids}, "piste": True}, {"$set": sets})
    S.audit(d, _qui(), "piste_lot", detail={"action": action, "uuids": uuids, "modifiees": res.modified_count})
    return jsonify({"ok": True, "modifiees": res.modified_count})


# ---------------------------------------------------------------- rapprochement
@vp_bp.route("/api/videoprotection/rapprochement")
@_acces("lecture")
def rapprochement():
    d = S.db()
    snap = d["vp_snapshots"].find_one({"contenu.lignes.0.id": {"$exists": True}, "contenu.source_sha256": {"$exists": True}},
                                      sort=[("cree_le", 1)])
    fiches = {f["cle"]: f for f in d["vp_cameras"].find({}, {"cle": 1, "alias": 1, "canal": 1})}
    noms = {}
    for v in S.lire_vues(d):
        noms[v["cle"]] = {"nom": v["nom"], "appareil": v["appareil"], "canal": v["canal"],
                          "uuid": (fiches.get(v["cle"]) or {}).get("_id"), "piste": v["piste"]}
    rapp = {r["_id"]: r for r in d["vp_rapprochement"].find({})}
    out = []
    for ln in M.numeroter_lignes((snap or {}).get("contenu", {}).get("lignes", [])):
        r = rapp.get("2025:%d" % ln["id"]) or {}
        vue = noms.get(r.get("vue_cle")) or {}
        out.append({"id": "2025:%d" % ln["id"], "ligne": ln["id"], "numero": ln["numero"],
                    "nom_2025": ln["nom"], "type_2025": ln["type"],
                    "commentaire": ln.get("commentaire", ""), "anomalie": ln.get("anomalie", ""),
                    "vue": vue.get("nom"), "appareil": vue.get("appareil"), "canal": vue.get("canal"),
                    "vue_uuid": vue.get("uuid"), "statut": r.get("statut", "Sans correspondance"),
                    "ecart_m": r.get("ecart_m"), "score": r.get("score"), "source": r.get("source", ""),
                    "repere_2026": r.get("repere_2026", ""), "decision": r.get("decision"),
                    "decide_par": r.get("decide_par", "")})
    nouvelles = [{"id": r["_id"], "vue": (noms.get(r["vue_cle"]) or {}).get("nom"), "statut": r.get("statut"),
                  "repere_2026": r.get("repere_2026", "")} for r in rapp.values() if r.get("ligne") is None]
    choix = sorted(({"uuid": v["uuid"], "lib": "%s / %s (canal %s)" % (v["appareil"], v["nom"], v["canal"])}
                    for v in noms.values() if v["uuid"] and not v["piste"]), key=lambda x: M.naturel(x["lib"]))
    return jsonify({"reference": (snap or {}).get("libelle"), "lignes": out, "nouvelles_ptz": nouvelles,
                    "choix": choix})


@vp_bp.route("/api/videoprotection/rapprochement/<rid>", methods=["POST"])
@_acces("saisie")
def rapprochement_decider(rid):
    d = S.db()
    r = d["vp_rapprochement"].find_one({"_id": rid})
    b = request.get_json(silent=True) or {}
    dec = b.get("decision")
    if not r or r.get("ligne") is None or dec not in ("confirme", "rejete", "relier", "annuler"):
        return jsonify({"error": "Requete invalide"}), 400
    maj = {"decide_par": _qui(), "decide_le": S.maintenant()}
    cle = r.get("vue_cle")
    if dec == "relier":
        f = d["vp_cameras"].find_one({"_id": str(b.get("vue_uuid") or "")})
        if not f or f.get("piste") and not (f.get("exclusion") or {}).get("inclure"):
            return jsonify({"error": "Vue inconnue"}), 400
        maj.update(vue_cle=f["cle"], decision="confirme", statut="Relie par une personne")
    else:
        if dec in ("confirme",) and not cle:
            return jsonify({"error": "Aucune vue proposee : utiliser Relier"}), 400
        maj["decision"] = None if dec == "annuler" else dec
    d["vp_rapprochement"].update_one({"_id": rid}, {"$set": maj})
    # Alias ID 2025 de la fiche : tenu a jour selon la decision
    d["vp_cameras"].update_many({"alias.ids_2025": r["ligne"]}, {"$pull": {"alias.ids_2025": r["ligne"]}})
    if maj.get("decision") == "confirme":
        d["vp_cameras"].update_one({"cle": maj.get("vue_cle", cle)}, {"$addToSet": {"alias.ids_2025": r["ligne"]}})
    S.audit(d, _qui(), "rapprochement", cible=rid,
            avant={"vue_cle": cle, "decision": r.get("decision")},
            apres={"vue_cle": maj.get("vue_cle", cle), "decision": maj.get("decision")})
    return jsonify({"ok": True})


# ---------------------------------------------------------------- campagne et references
@vp_bp.route("/api/videoprotection/campagne/unite", methods=["POST"])
@_acces("saisie")
def campagne_unite():
    d = S.db()
    u = (request.get_json(silent=True) or {}).get("unite")
    camp = S.campagne_courante(d)
    if not camp or u not in M.UNITES:
        return jsonify({"error": "Requete invalide"}), 400
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"unite_compte": u}})
    S.audit(d, _qui(), "unite_compte", cible=camp["_id"], avant=camp.get("unite_compte"), apres=u)
    return jsonify({"ok": True})


@vp_bp.route("/api/videoprotection/references", methods=["POST"])
@_acces("saisie")
def reference_creer():
    """Nouvelle reference figee depuis l'etat actuel du tri. L'ancienne n'est
    jamais modifiee : seul le pointeur de l'autorisation change."""
    d = S.db()
    b = request.get_json(silent=True) or {}
    statut, libelle = b.get("statut"), str(b.get("libelle") or "").strip()[:120]
    if statut not in M.STATUT_REFERENCE or not libelle:
        return jsonify({"error": "Libelle et statut obligatoires"}), 400
    aut = S.autorisation_courante(d)
    if not aut:
        return jsonify({"error": "Aucune autorisation"}), 400
    vues, fiches = S.synchroniser(d, _qui())
    camp = S.campagne_courante(d) or {}
    lignes = []
    for v in S.vues_du_dossier(vues, fiches):
        f = fiches[v["cle"]]
        lignes.append({"uuid": f["_id"], "appareil": v["appareil"], "nom": v["nom"], "canal": v["canal"],
                       "site": v["site"], "type": "PTZ" if v["ptz"] else "Fixe",
                       "champs": {k: {"v": c.get("v"), "etat": c.get("etat")} for k, c in (f.get("champs") or {}).items()},
                       "ids_2025": sorted((f.get("alias") or {}).get("ids_2025") or [])})
    contenu = {"source": "Etat du tri du module", "unite_compte": camp.get("unite_compte", "vue"),
               "totaux": M.totaux(S.vues_du_dossier(vues, fiches)), "lignes": lignes}
    snap = S.creer_snapshot(d, libelle, statut, contenu, _qui(), remplace=aut.get("reference"),
                            note=str(b.get("note") or "")[:500])
    d["vp_autorisations"].update_one({"_id": aut["_id"]}, {"$set": {"reference": snap["_id"]},
                                                           "$push": {"references_passees": aut.get("reference")}})
    return jsonify({"ok": True, "id": snap["_id"], "sha256": snap["sha256"]})


@vp_bp.route("/api/videoprotection/references/<sid>/verifier")
@_acces("lecture")
def reference_verifier(sid):
    doc = S.db()["vp_snapshots"].find_one({"_id": sid})
    if not doc:
        return jsonify({"error": "Inconnue"}), 404
    return jsonify({"integre": S.verifier_snapshot(doc), "sha256": doc.get("sha256")})


# Saisie de la campagne, controles et Cerfa : memes blueprint et droits
from . import routes_campagne  # noqa: E402,F401
from . import routes_versions  # noqa: E402,F401
from . import routes_documents  # noqa: E402,F401
