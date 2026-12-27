"""Campagne -> donnees du Cerfa, et controles de completude (cahier, section 7).

Lecture seule. Les nombres de cameras sont TOUJOURS calcules depuis les
valeurs validees (modele.nombres_cerfa), jamais saisis.
"""
import re
from datetime import date

from . import cerfa_13806 as C
from . import modele as M
from . import rubriques as R
from . import store as S
from . import textes as T


def personnes_nominatives(d, camp):
    return list(d["vp_personnes"].find({"campagne_id": camp["_id"], "type": "nominative", "etat": {"$ne": "retiree"}},
                                       sort=[("ordre", 1)]))


def etat_cameras(d):
    """(vues du dossier, champs par cle, fiches)"""
    vues, fiches = S.synchroniser(d, "Controles")
    dossier = S.vues_du_dossier(vues, fiches)
    return dossier, {c: (f.get("champs") or {}) for c, f in fiches.items()}, fiches


def donnees_cerfa(d, camp, dossier=None, champs_par_cle=None):
    """Dictionnaire au format de donnees_initiales.json pour cerfa_13806."""
    if dossier is None:
        dossier, champs_par_cle, _ = etat_cameras(d)
    don = dict(camp.get("donnees") or {})
    don["personnes"] = [{k: p.get(k, "") for k in ("nom", "prenom", "fonction")} for p in personnes_nominatives(d, camp)]
    nb = M.nombres_cerfa(dossier, champs_par_cle, camp.get("unite_compte", "vue"))
    don["cameras"] = nb["nombres"]
    return don, nb


def _lien_cerfa(texte):
    m = re.match(r"Rubrique ([\d-]+)", texte)
    return {"onglet": "campagne", "rubrique": R.CERFA_VERS.get(m.group(1), "nature")} if m else None


def _item(niveau, texte, lien=None, n=None):
    return {"niveau": niveau, "texte": texte, "lien": lien, "n": n}


def gardes_depot(camp, nb):
    """Conditions posees le 19/12/2026 pour la version du Cerfa A DEPOSER :
    certification tranchee, courriel du declarant, nombres de cameras."""
    don = camp.get("donnees") or {}
    manques = []
    if R.lire(don, "installateur.certifie") not in (True, False):
        manques.append(("Certification de l'installateur non tranchee", {"onglet": "campagne", "rubrique": "installateur",
                                                                         "chemin": "installateur.certifie"}))
    if not R.lire(don, "declarant.mail"):
        manques.append(("Courriel du declarant absent", {"onglet": "campagne", "rubrique": "declarant",
                                                         "chemin": "declarant.mail"}))
    if not nb["complet"]:
        manques.append(("Nombres de cameras non calculables (valeurs a valider dans le tri)", {"onglet": "controles"}))
    return manques


def controles(d):
    camp = S.campagne_courante(d) or {}
    if not camp:
        return {"bloquants": [_item("bloquant", "Aucune campagne")], "avertissements": [], "depot": {"possible": False}}
    dossier, champs_par_cle, fiches = etat_cameras(d)
    don, nb = donnees_cerfa(d, camp, dossier, champs_par_cle)
    out = []
    # A. Cerfa
    err, avert = C.controler(don)
    for e in err:
        out.append(_item("bloquant", "Cerfa : " + e, _lien_cerfa(e)))
    for a in avert:
        out.append(_item("avertissement", "Cerfa : " + a, _lien_cerfa(a)))
    # B. Cameras du perimetre circuit
    m = nb["manques"]
    if m["perimetre"]:
        out.append(_item("bloquant", "%d vue(s) sans perimetre valide" % m["perimetre"],
                         {"onglet": "tri", "filtre": {"perimetre": "_nonval"}}, m["perimetre"]))
    if m["en_service"]:
        out.append(_item("bloquant", "%d vue(s) du circuit sans \"en service\" valide" % m["en_service"],
                         {"onglet": "tri", "filtre": {"perimetre": "v:circuit", "en_service": "_nonval"}}, m["en_service"]))
    if m["categorie"]:
        out.append(_item("bloquant", "%d %s du circuit sans categorie (voie publique validee ou emplacement interieur / "
                         "exterieur valide)" % (m["categorie"], "appareil(s)" if nb["unite"] == "appareil" else "vue(s)"),
                         {"onglet": "tri", "filtre": {"perimetre": "v:circuit", "emplacement": "_nonval"}}, m["categorie"]))

    def val(cle, champ):
        c = champs_par_cle.get(cle, {}).get(champ) or {}
        return c.get("v"), c.get("etat")
    circuit = [v for v in dossier if M.perimetre_de(champs_par_cle.get(v["cle"])) == "circuit"]
    sans_regime = sum(1 for v in circuit if val(v["cle"], "regime")[1] != "valide")
    if sans_regime:
        out.append(_item("bloquant", "%d vue(s) du circuit sans regime valide" % sans_regime,
                         {"onglet": "tri", "filtre": {"perimetre": "v:circuit", "regime": "_nonval"}}, sans_regime))
    vp_ouvert = 0
    for v in circuit:
        vpc, _ = val(v["cle"], "voie_publique_champ")
        if vpc in ("oui", "masquee", "a_verifier"):
            reg = val(v["cle"], "regime")
            mq = val(v["cle"], "masques")
            if not (reg == ("voie_publique", "valide") or mq == ("conforme", "valide")):
                vp_ouvert += 1
    if vp_ouvert:
        out.append(_item("bloquant", "%d vue(s) voyant ou pouvant voir la voie publique sans cadre (regime voie "
                         "publique valide) ni masque verifie" % vp_ouvert,
                         {"onglet": "tri", "filtre": {"perimetre": "v:circuit", "voie_publique_champ": "_nonval"}}, vp_ouvert))
    refaire = sum(1 for v in circuit if val(v["cle"], "masques")[0] == "a_refaire")
    if refaire:
        out.append(_item("bloquant", "%d vue(s) de cameras remplacees : masques a refaire, capture masquee exigee" % refaire,
                         {"onglet": "tri", "filtre": {"masques": "v:a_refaire"}}, refaire))
    autre = sum(1 for v in circuit if val(v["cle"], "entite")[0] not in (None, "aco") and val(v["cle"], "entite")[1] != "valide")
    if autre:
        out.append(_item("bloquant", "%d vue(s) du circuit d'une entite autre que l'ACO sans decision" % autre,
                         {"onglet": "tri", "filtre": {"perimetre": "v:circuit", "entite": "_nonval"}}, autre))
    # Decisions et lignes 2025
    dec = S.decisions(d)
    attente = sum(1 for x in dec if x["etat"] == "propose")
    if attente:
        out.append(_item("avertissement", "%d decision(s) proposee(s) a valider (exclusions, remplacements, lignes 2025)" % attente,
                         {"onglet": "comptes"}, attente))
    rapp = S.rapprochements_decores(d)
    sans = sum(1 for r in rapp if r.get("ligne") is not None and not r.get("vue_cle") and not r.get("relation")
               and not M.sort_de(r))
    if sans:
        out.append(_item("avertissement", "%d ligne(s) 2025 sans correspondance ni decision" % sans, {"onglet": "comptes"}, sans))
    piste = sum(1 for f in fiches.values() if f.get("piste") and (f.get("exclusion") or {}).get("etat") != "valide")
    if piste:
        out.append(_item("avertissement", "%d motif(s) d'exclusion de piste a valider" % piste, {"onglet": "piste"}, piste))
    # C. Campagne
    if not R.lire(don, "conservation_justification"):
        out.append(_item("bloquant", "Justification de la duree de conservation absente",
                         {"onglet": "campagne", "rubrique": "conservation", "chemin": "conservation_justification"}))
    risques = R.lire(don, "rapport_presentation.risques")
    if R.vide(risques):
        out.append(_item("bloquant", "Rapport de presentation : description des risques absente (obligatoire)",
                         {"onglet": "campagne", "rubrique": "site", "chemin": "rapport_presentation.risques"}))
    elif "COMPL" in M.sans_accent(str(risques)).upper() and "[" in str(risques):
        out.append(_item("bloquant", "Rapport de presentation : description des risques a completer (secteurs exposes)",
                         {"onglet": "campagne", "rubrique": "site", "chemin": "rapport_presentation.risques"}))
    # Page web des informations completes : facultative (20/12/2026), sauf si
    # l'affiche y renvoie (elle n'y renvoie que si elle est saisie)
    if R.vide(R.lire(don, "affichage.page_web")):
        out.append(_item("avertissement", "Page web des informations completes non renseignee (facultatif : l'affiche "
                                          "renvoie au service du droit d'acces)",
                         {"onglet": "campagne", "rubrique": "affichage", "chemin": "affichage.page_web"}))
    # Faits constates : facultatifs (decision du 20/12/2026), jamais bloquants
    faits_ok = d["vp_faits_imports"].find_one({"campagne_id": camp["_id"], "etat": "valide"})
    if not faits_ok and R.vide(R.lire(don, "rapport_presentation.faits_constates")):
        out.append(_item("avertissement", "Faits constates absents (facultatif) : importez un tableau agrege ou "
                                          "saisissez le texte", {"onglet": "plans"}))
    elif d["vp_faits_imports"].find_one({"campagne_id": camp["_id"], "etat": "a_valider"}):
        out.append(_item("avertissement", "Import de faits constates a valider", {"onglet": "plans"}))
    for cle, (titre, _) in T.MODELES.items():
        if not d["vp_textes"].find_one({"cle": cle, "empreinte": T.empreinte_modele(cle, don)}):
            out.append(_item("avertissement", "%s : texte a relire (projet)" % titre, {"onglet": "plans"}))
    if not d["vp_secteurs"].find_one({"etat": "valide"}):
        out.append(_item("avertissement", "Secteurs des plans proposes, non valides", {"onglet": "plans"}))
    # AIPD facultative, non jointe (decision du 20/12/2026) : toutes les pieces
    # de l'article R. 252-3 sont alors produites (bordereau)
    if not R.lire(don, "aipd.date"):
        out.append(_item("avertissement", "AIPD non jointe (facultative) : le rapport de presentation expose chaque "
                                          "piece de l'article R. 252-3", {"onglet": "campagne", "rubrique": "aipd",
                                                                          "chemin": "aipd.date"}))
    if not R.lire(don, "cse.date_consultation"):
        out.append(_item("avertissement", "Consultation du CSE non datee",
                         {"onglet": "campagne", "rubrique": "cse", "chemin": "cse.date_consultation"}))
    for p in d["vp_personnes"].find({"campagne_id": camp["_id"], "type": "a_nommer"}):
        out.append(_item("avertissement", "Personnes a nommer : %s (%s), une ligne par personne" % (
            p.get("employeur", ""), p.get("fonction", "")), {"onglet": "campagne", "rubrique": "personnes"}))
    auj = date.today()
    for p in personnes_nominatives(d, camp):
        ech = p.get("carte_echeance")
        if ech:
            try:
                reste = (date.fromisoformat(ech) - auj).days
            except ValueError:
                reste = None
            if reste is not None and reste < 60:
                out.append(_item("avertissement", "Carte professionnelle de %s %s : echeance le %s" % (
                    p.get("prenom", ""), p.get("nom", ""), ech), {"onglet": "campagne", "rubrique": "personnes"}))
    for e in d["vp_evenements"].find({"campagne_id": camp["_id"], "etat": {"$ne": "retiree"}}, sort=[("ordre", 1)]):
        b, a = R.verifier_epreuve(e, annee_min=auj.year)
        for x in b:
            out.append(_item("bloquant", "Epreuve %s : %s" % (e.get("nom", "?"), x), {"onglet": "campagne", "rubrique": "epreuves"}))
        for x in a:
            out.append(_item("avertissement", "Epreuve %s : %s" % (e.get("nom", "?"), x), {"onglet": "campagne", "rubrique": "epreuves"}))
    etats = camp.get("etats") or {}
    for r in R.RUBRIQUES:
        n = sum(1 for c in r["champs"] if R.etat_de(etats, c["chemin"], R.lire(don, c["chemin"])) == "a_confirmer")
        if n:
            out.append(_item("avertissement", "%s : %d champ(s) repris a confirmer" % (r["titre"], n),
                             {"onglet": "campagne", "rubrique": r["id"]}, n))
    aut = S.autorisation_courante(d) or {}
    if aut.get("etat") == "a_confirmer":
        out.append(_item("avertissement", "Autorisation de reference %s a confirmer" % aut.get("numero", ""), {"onglet": "ref"}))
    tot = aut.get("totaux") or {}
    prov = nb["provisoires"]
    for k, lib in (("interieures", "interieures"), ("exterieures", "exterieures"), ("voie_publique", "voie publique")):
        if tot.get(k) is not None and prov.get(k, 0) > tot[k]:
            out.append(_item("avertissement", "Cameras %s : %d validees pour %d autorisees" % (lib, prov[k], tot[k]),
                             {"onglet": "synth"}))
    gardes = gardes_depot(camp, nb)
    return {
        "bloquants": [x for x in out if x["niveau"] == "bloquant"],
        "avertissements": [x for x in out if x["niveau"] == "avertissement"],
        "nombres": nb,
        "depot": {"possible": not gardes and not err,
                  "manques": [{"texte": t, "lien": l} for t, l in gardes],
                  "erreurs_cerfa": len(err)},
    }
