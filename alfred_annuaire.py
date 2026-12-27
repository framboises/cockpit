"""Outil Alfred cockpit_annuaire : << qui est Prenom Nom ? >> -> fonction, direction, service.

Decision du proprietaire (12/12/2026, accord DPO) :
- Droit : comptes du domaine (salaries ACO), super_admin, et membres des groupes Cockpit
  des operateurs du PC Organisation et des operateurs video (ALFRED_ANNUAIRE_GROUPES,
  noms de groupes separes par des virgules). Le droit est calcule par Cockpit a la creation
  du jeton de portee (indicateur signe "an"), jamais lu dans la question. Canal WhatsApp
  (vue sans jeton) : refuse.
- Sortie : nom affiche, fonction, direction, service. JAMAIS l'email, le telephone, le
  responsable, l'equipe ni aucun autre champ de `users` (qui porte aussi des secrets MFA,
  passkeys...) : projection en liste blanche, rien d'autre ne quitte la base.
- Pas d'enumeration : prenom ET nom exigés, nom exact (accents et casse ignores), prenom
  exact ou debut d'au moins 3 lettres ; aucune recherche par fonction, direction ou service ;
  au plus 3 fiches, au-dela << precisez >> sans nombre ni nom.
- Personne visible = memes regles que l'annuaire de homev2 (organisation.filtre_visibles /
  est_visible) : compte interne (domaine ou local) actif ; un externe, une borne, un compte
  inactif ou desactive repond comme une personne absente.
- Debit : RATE_10MIN recherches par operateur sur 10 min (journal alfred_tool_calls).
"""
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from base_comptes import base_comptes

NOM_OUTIL = "cockpit_annuaire"
RATE_10MIN = int(os.getenv("ALFRED_ANNUAIRE_RATE_10MIN", "20"))
GROUPES_DEFAUT = "PCORG,ENCADREMENT PCORG"
MAX_FICHES = 3
PREFIXE_MIN = 3

# Projection UNIQUE de la collection users pour cet outil.
FICHE = {"_id": 0, "prenom": 1, "nom": 1, "titre": 1, "direction": 1, "service": 1,
         "type_compte": 1, "domain_user": 1, "actif": 1, "disabled": 1}
DROIT = {"_id": 1, "type_compte": 1, "domain_user": 1, "actif": 1, "disabled": 1, "global_roles": 1}
TYPES_COMPTE = {"domaine", "local", "externe", "borne"}
TYPES_INTERNES = {"domaine", "local"}

REFUS_DROIT = ("L'annuaire n'est consultable que par les salariés de l'ACO, les opérateurs du "
               "PC Organisation et les opérateurs vidéo.")
CONSIGNE = ("Recopier le champ resume sans le reformuler. Ne rien ajouter : ni email, ni téléphone, "
            "ni responsable, ni équipe, ni autre personne.")


def groupes_autorises():
    brut = os.getenv("ALFRED_ANNUAIRE_GROUPES", GROUPES_DEFAUT)
    return {g.strip().upper() for g in brut.split(",") if g.strip()}


def _type_compte(u):
    v = str(u.get("type_compte") or "").strip().lower()
    if v in TYPES_COMPTE:
        return v
    return "domaine" if u.get("domain_user") else "local"


def _actif(u):
    return bool(u) and u.get("actif") is not False and not u.get("disabled")


def visible(u):
    """Regle de l'annuaire de homev2 : interne (domaine ou local) et actif."""
    return _actif(u) and _type_compte(u) in TYPES_INTERNES


def droit_annuaire(db, email):
    """Le demandeur peut-il consulter l'annuaire ? Lu en base, jamais dans le jeton du portail."""
    e = str(email or "").strip().lower()
    if not e:
        return False
    try:
        u = base_comptes(db)["users"].find_one({"$or": [{"email_normalise": e}, {"email": e}]}, DROIT)
        if not _actif(u) or _type_compte(u) == "borne":
            return False
        if _type_compte(u) == "domaine" or "super_admin" in (u.get("global_roles") or []):
            return True
        ug = db["cockpit_user_groups"].find_one({"user_id": u["_id"]}, {"groups": 1})
        gids = (ug or {}).get("groups") or []
        if not gids:
            return False
        noms = {str(g.get("name") or "").strip().upper()
                for g in db["cockpit_groups"].find({"_id": {"$in": gids}}, {"name": 1})}
        return bool(noms & groupes_autorises())
    except Exception:
        return False  # droit illisible : refus


def _norm(s):
    s = unicodedata.normalize("NFD", str(s or "").replace("’", "'"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return " ".join(re.sub(r"[-'.]", " ", s).split())


def mots_requete(raw):
    """Mots de la saisie, ou None si elle n'est pas un nom de personne (joker, chiffre...)."""
    s = str(raw or "").strip()
    if not s or len(s) > 80 or re.search(r"[*?%_\\/@\d$^|()\[\]{}<>=+]", s):
        return None
    mots = _norm(s).split()
    if any(not re.fullmatch(r"[a-z]+", m) for m in mots):
        return None
    return mots


def correspond(u, mots):
    """Nom exact + prenom exact ou debut >= 3 lettres, dans les deux ordres."""
    nom, prenom = _norm(u.get("nom")), _norm(u.get("prenom"))
    if not nom or not prenom:
        return False
    for k in range(1, len(mots)):
        for p, n in ((mots[:k], mots[k:]), (mots[k:], mots[:k])):
            jn, jp = " ".join(n), " ".join(p)
            if jn == nom and (jp == prenom or (len(jp) >= PREFIXE_MIN and prenom.startswith(jp))):
                return True
    return False


def _texte(v):
    return " ".join(str(v).split()) if isinstance(v, str) and v.strip() else None


def _trop_de_recherches(db, email):
    if not email:
        return False
    try:
        depuis = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=10)
        return db["alfred_tool_calls"].count_documents(
            {"tool": NOM_OUTIL, "email": email, "created_at": {"$gte": depuis}}) >= RATE_10MIN
    except Exception:
        return False


def t_annuaire(db, args, ctx):
    args = args or {}
    ctx = ctx or {}
    if not ctx.get("annuaire"):
        return {"disponible": False, "refus": "droit", "resume": REFUS_DROIT, "consigne": CONSIGNE}
    if _trop_de_recherches(db, ctx.get("email")):
        return {"disponible": False, "refus": "debit",
                "resume": "Trop de recherches dans l'annuaire en peu de temps : réessayez dans quelques minutes.",
                "consigne": CONSIGNE}
    mots = mots_requete(args.get("personne"))
    if not mots or len(mots) < 2 or sum(1 for m in mots if len(m) >= 2) < 2:
        return {"disponible": True, "trouve": False, "vue": "saisie",
                "resume": "Donnez le prénom et le nom de la personne (par exemple « Marie Dupont »). "
                          "L'annuaire ne se consulte ni par service, ni par fonction, ni par liste.",
                "consigne": CONSIGNE}
    trouves = []
    for u in base_comptes(db)["users"].find({"actif": {"$ne": False}}, FICHE):
        if visible(u) and correspond(u, mots):
            trouves.append(u)
            if len(trouves) > MAX_FICHES:
                break
    if not trouves:
        return {"disponible": True, "trouve": False, "vue": "introuvable",
                "resume": "Aucune personne de ce nom dans l'annuaire.", "consigne": CONSIGNE}
    if len(trouves) > MAX_FICHES:
        return {"disponible": True, "trouve": False, "vue": "ambigu",
                "resume": "Plusieurs personnes correspondent : précisez le prénom complet.",
                "consigne": CONSIGNE}
    fiches, lignes = [], []
    for u in trouves:
        f = {"nom": " ".join(x for x in (_texte(u.get("prenom")), _texte(u.get("nom"))) if x),
             "fonction": _texte(u.get("titre")), "direction": _texte(u.get("direction")),
             "service": _texte(u.get("service"))}
        fiches.append(f)
        parts = [f["fonction"] or "fonction non renseignée"]
        if f["service"]:
            parts.append("service " + f["service"])
        parts.append(f["direction"] or "direction non renseignée")
        lignes.append("%s : %s." % (f["nom"], ", ".join(parts)))
    return {"disponible": True, "trouve": True, "vue": "fiche", "source": "annuaire TITAN (Microsoft Entra ID)",
            "donnees": {"personnes": fiches}, "resume": "\n".join(lignes), "consigne": CONSIGNE}
