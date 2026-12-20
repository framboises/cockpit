"""Verrouillage, versions figees et campagne suivante (lot 3, point 1).

- Version : photographie complete du dossier (store.contenu_version), en
  insertion seule, empreinte SHA-256 verifiee a chaque affichage.
- Verrouiller (depot) : une version "deposee" puis la campagne refuse TOUTE
  ecriture du module (before_request), jusqu'au deverrouillage motive.
  Verrouiller un dossier incomplet (Cerfa a deposer bloque) exige un motif.
- Campagne suivante : la campagne verrouillee est archivee (jamais
  supprimee) ; la nouvelle reprend ses donnees "a confirmer", ses personnes
  (a confirmer) et le nom de ses epreuves (dates a saisir). La version
  deposee devient la reference "deposee, non confirmee par la prefecture".
"""
import uuid

from flask import jsonify, request

from . import dossier as DOS
from . import modele as M
from . import rubriques as R
from . import store as S
from .routes import _acces, _paris, _qui, vp_bp

MOTIF_MIN = 8
# Ecritures admises sur une campagne verrouillee
ECRITURES_VERROU = {"videoprotection.campagne_deverrouiller", "videoprotection.campagne_suivante",
                    # produit le dossier depuis la version deposee, ne modifie pas la campagne
                    "videoprotection.dossier_generer"}


@vp_bp.before_request
def _refus_si_verrouillee():
    if request.method != "POST" or not request.path.startswith("/api/videoprotection"):
        return None
    if request.endpoint in ECRITURES_VERROU:
        return None
    camp = S.campagne_courante(S.db())
    if S.verrouillee(camp):
        return jsonify({"error": "Campagne verrouillee (deposee) : aucune modification. Deverrouiller avec un motif, "
                                 "ou preparer la campagne suivante.", "verrouillee": True}), 423
    return None


def _resume(contenu):
    nb = contenu.get("nombres") or {}
    return {"nombres": nb.get("nombres"), "provisoires": nb.get("provisoires"), "complet": nb.get("complet"),
            "unite": nb.get("unite"), "vues": len(contenu.get("vues") or []),
            "personnes": sum(1 for p in contenu.get("personnes") or [] if p.get("type") == "nominative"
                             and p.get("etat") != "retiree"),
            "evolutions": {k: v for k, v in ((contenu.get("evolutions") or {}).get("lignes") or {}).items()}}


@vp_bp.route("/api/videoprotection/versions")
@_acces("lecture")
def versions():
    d = S.db()
    camp = S.campagne_courante(d) or {}
    campagnes = {c["_id"]: c for c in d["vp_campagnes"].find({}, {"nom": 1, "statut": 1, "cree_le": 1})}
    docs = list(d["vp_versions"].find({}, sort=[("cree_le", 1)]))
    out, precedente = [], {}
    for v in docs:
        p = precedente.get(v["campagne_id"])
        out.append({"id": v["_id"], "campagne": (campagnes.get(v["campagne_id"]) or {}).get("nom", ""),
                    "campagne_id": v["campagne_id"], "courante": v["campagne_id"] == camp.get("_id"),
                    "numero": v["numero"], "libelle": v.get("libelle", ""), "nature": v.get("nature", "figee"),
                    "cree_le": _paris(v.get("cree_le")), "cree_par": v.get("cree_par", ""),
                    "sha256": v.get("sha256"), "integre": M.empreinte(v.get("contenu")) == v.get("sha256"),
                    "resume": _resume(v.get("contenu") or {}),
                    "ecarts": M.ecarts_versions(p["contenu"], v["contenu"]) if p else None})
        precedente[v["campagne_id"]] = v
    out.reverse()
    return jsonify({"versions": out, "campagne": {"id": camp.get("_id"), "nom": camp.get("nom"),
                                                  "statut": camp.get("statut"),
                                                  "statut_lib": S.STATUTS_CAMPAGNE.get(camp.get("statut"), ""),
                                                  "verrouillee": S.verrouillee(camp),
                                                  "verrou": camp.get("verrou")},
                    "precedentes": [{"id": c["_id"], "nom": c.get("nom"), "statut": c.get("statut")}
                                    for c in campagnes.values() if c["_id"] != camp.get("_id")]})


@vp_bp.route("/api/videoprotection/versions", methods=["POST"])
@_acces("saisie")
def version_creer():
    d = S.db()
    camp = S.campagne_courante(d)
    libelle = str((request.get_json(silent=True) or {}).get("libelle") or "").strip()[:120]
    if not camp or not libelle:
        return jsonify({"error": "Libelle obligatoire"}), 400
    v = S.creer_version(d, camp, libelle, _qui())
    return jsonify({"ok": True, "id": v["_id"], "numero": v["numero"], "sha256": v["sha256"]})


@vp_bp.route("/api/videoprotection/campagne/verrouiller", methods=["POST"])
@_acces("signataire")
def campagne_verrouiller():
    """Fige une version "deposee" puis verrouille. Dossier incomplet (Cerfa
    a deposer bloque) : motif obligatoire, garde dans le verrou."""
    d = S.db()
    camp = S.campagne_courante(d)
    b = request.get_json(silent=True) or {}
    libelle = str(b.get("libelle") or "").strip()[:120] or "Dossier depose"
    motif = str(b.get("motif") or "").strip()[:300]
    if not camp:
        return jsonify({"error": "Aucune campagne"}), 404
    ctl = DOS.controles(d)
    incomplet = not ctl["depot"]["possible"]
    if incomplet and len(motif) < MOTIF_MIN:
        return jsonify({"error": "Dossier incomplet (Cerfa a deposer bloque) : motif du verrouillage obligatoire",
                        "manques": [m["texte"] for m in ctl["depot"]["manques"]], "motif_requis": True}), 409
    v = S.creer_version(d, camp, libelle, _qui(), nature="deposee")
    verrou = {"le": S.maintenant(), "par": _qui(), "version_id": v["_id"], "numero": v["numero"],
              "incomplet": incomplet, "motif": motif}
    d["vp_campagnes"].update_one({"_id": camp["_id"], "statut": "brouillon"},
                                 {"$set": {"statut": "verrouillee", "verrou": verrou}})
    S.audit(d, _qui(), "campagne_verrouillee", cible=camp["_id"], detail={"version": v["numero"], "incomplet": incomplet,
                                                                         "motif": motif})
    return jsonify({"ok": True, "version": v["numero"], "incomplet": incomplet})


@vp_bp.route("/api/videoprotection/campagne/deverrouiller", methods=["POST"])
@_acces("signataire")
def campagne_deverrouiller():
    d = S.db()
    camp = S.campagne_courante(d)
    motif = str((request.get_json(silent=True) or {}).get("motif") or "").strip()[:300]
    if not camp or camp.get("statut") != "verrouillee":
        return jsonify({"error": "Campagne non verrouillee"}), 400
    if len(motif) < MOTIF_MIN:
        return jsonify({"error": "Motif du deverrouillage obligatoire", "motif_requis": True}), 400
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"statut": "brouillon"},
                                                        "$push": {"deverrouillages": {"le": S.maintenant(), "par": _qui(),
                                                                                      "motif": motif,
                                                                                      "verrou": camp.get("verrou")}},
                                                        "$unset": {"verrou": ""}})
    S.audit(d, _qui(), "campagne_deverrouillee", cible=camp["_id"], detail={"motif": motif})
    return jsonify({"ok": True})


def nouvelle_campagne(camp, version, nom, qui, quand):
    """Documents de la campagne suivante (logique pure, testee) :
    -> (campagne, personnes, epreuves)"""
    nid = str(uuid.uuid4())
    origine = "Repris de \"%s\" (version %s), a confirmer" % (camp.get("nom", ""), version["numero"])
    don = camp.get("donnees") or {}
    etats, prov = {}, {}
    for chemin in R.CHAMPS:
        v = R.lire(don, chemin)
        etats[chemin] = "a_fournir" if R.vide(v) else "a_confirmer"
        if not R.vide(v):
            prov[chemin] = origine
    nouv = {"_id": nid, "nom": nom, "statut": "brouillon", "autorisation_id": camp.get("autorisation_id"),
            "cree_le": quand, "cree_par": qui, "donnees": don, "etats": etats, "provenance": prov,
            "unite_compte": camp.get("unite_compte", "vue"), "precedente": camp["_id"],
            "version_reference": version["_id"], "source": origine}
    personnes = []
    for p in version["contenu"].get("personnes") or []:
        if p.get("etat") == "retiree":
            continue
        personnes.append(dict({k: v for k, v in p.items() if k not in ("_id", "retiree_le")}, _id=str(uuid.uuid4()),
                              campagne_id=nid, etat="a_confirmer", provenance=origine))
    epreuves = []
    for e in version["contenu"].get("epreuves") or []:
        if e.get("etat") == "retiree":
            continue
        epreuves.append({"_id": str(uuid.uuid4()), "campagne_id": nid, "type": e.get("type", "epreuve"),
                         "nom": e.get("nom", ""), "debut": "", "fin": "", "debut_demasquage": "", "fin_demasquage": "",
                         "note": "", "ordre": e.get("ordre", 0), "cameras": [], "etat": "a_confirmer",
                         "provenance": "Repris de \"%s\" : dates a saisir" % camp.get("nom", "")})
    return nouv, personnes, epreuves


@vp_bp.route("/api/videoprotection/campagne/suivante", methods=["POST"])
@_acces("signataire")
def campagne_suivante():
    d = S.db()
    camp = S.campagne_courante(d)
    nom = str((request.get_json(silent=True) or {}).get("nom") or "").strip()[:120]
    if not camp or camp.get("statut") != "verrouillee":
        return jsonify({"error": "Verrouiller (deposer) la campagne avant de preparer la suivante"}), 400
    if not nom:
        return jsonify({"error": "Nom de la nouvelle campagne obligatoire"}), 400
    version = d["vp_versions"].find_one({"_id": (camp.get("verrou") or {}).get("version_id")})
    if not version or M.empreinte(version.get("contenu")) != version.get("sha256"):
        return jsonify({"error": "Version deposee introuvable ou alteree"}), 409
    qui, quand = _qui(), S.maintenant()
    nouv, personnes, epreuves = nouvelle_campagne(camp, version, nom, qui, quand)
    d["vp_campagnes"].insert_one(nouv)
    for p in personnes:
        d["vp_personnes"].insert_one(p)
    for e in epreuves:
        d["vp_evenements"].insert_one(e)
    d["vp_campagnes"].update_one({"_id": camp["_id"]}, {"$set": {"statut": "archivee", "suivante": nouv["_id"],
                                                                "archivee_le": quand}})
    # La version deposee devient la reference (non confirmee par la prefecture)
    aut = S.autorisation_courante(d)
    contenu = {"source": "Version %s deposee de \"%s\"" % (version["numero"], camp.get("nom", "")),
               "version_id": version["_id"], "version_sha256": version["sha256"],
               "unite_compte": version["contenu"]["campagne"].get("unite_compte"),
               "nombres": (version["contenu"].get("nombres") or {}).get("nombres"),
               "lignes": version["contenu"].get("vues") or []}
    snap = S.creer_snapshot(d, "Dossier depose : %s" % camp.get("nom", ""), "depose_non_confirme", contenu, qui,
                            remplace=(aut or {}).get("reference"))
    if aut:
        d["vp_autorisations"].update_one({"_id": aut["_id"]}, {"$set": {"reference": snap["_id"]},
                                                               "$push": {"references_passees": aut.get("reference")}})
    S.audit(d, qui, "campagne_suivante", cible=nouv["_id"], detail={"precedente": camp["_id"], "nom": nom,
                                                                     "personnes": len(personnes), "epreuves": len(epreuves),
                                                                     "reference": snap["_id"]})
    return jsonify({"ok": True, "id": nouv["_id"], "personnes": len(personnes), "epreuves": len(epreuves)})
