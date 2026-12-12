"""cockpit_annuaire : droit, anti-enumeration, liste blanche des champs."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import alfred_annuaire as A  # noqa: E402


def _match(doc, q):
    for k, v in q.items():
        if k == "$or":
            if not any(_match(doc, s) for s in v):
                return False
            continue
        val = doc.get(k)
        if isinstance(v, dict):
            for op, x in v.items():
                if op == "$ne" and val == x:
                    return False
                if op == "$in" and val not in x:
                    return False
                if op == "$gte" and not (val is not None and val >= x):
                    return False
        elif val != v:
            return False
    return True


class Col:
    def __init__(self, docs):
        self.docs = docs
        self.projections = []

    def find(self, q=None, proj=None):
        self.projections.append(proj)
        out = []
        for d in self.docs:
            if _match(d, q or {}):
                if proj and any(v == 1 for v in proj.values()):
                    d = {k: d[k] for k in d if proj.get(k) == 1}
                out.append(d)
        return out

    def find_one(self, q=None, proj=None):
        r = self.find(q, proj)
        return r[0] if r else None

    def count_documents(self, q):
        return len([d for d in self.docs if _match(d, q)])


SECRET = {"mfa_totp_secret": "XYZ", "passkeys": ["p"], "email": "x@aco.fr", "global_roles": []}
USERS = [
    dict(SECRET, _id=1, email="l.arnault@aco.fr", email_normalise="l.arnault@aco.fr", prenom="Ludovic",
         nom="Arnault", titre="Responsable sûreté", direction="DIRECTION DES OPÉRATIONS", service="SAFER",
         type_compte="domaine", actif=True),
    dict(SECRET, _id=2, email="op@ext.fr", email_normalise="op@ext.fr", prenom="Paul", nom="Martin",
         titre="Opérateur", direction="DIRECTION DES OPÉRATIONS", service="", type_compte="local", actif=True),
    dict(SECRET, _id=3, email="ex@ext.fr", email_normalise="ex@ext.fr", prenom="Eve", nom="Externe",
         titre="Consultante", direction="X", type_compte="externe", actif=True),
    dict(SECRET, _id=4, email="d@aco.fr", email_normalise="d@aco.fr", prenom="Denis", nom="Parti",
         titre="Ancien", direction="X", type_compte="domaine", actif=False),
    dict(SECRET, _id=5, email="jp@aco.fr", email_normalise="jp@aco.fr", prenom="Jean-Pierre",
         nom="Le Gall", titre=None, direction="COMMUNICATION", type_compte="domaine", actif=True),
] + [dict(SECRET, _id=10 + i, email="m%d@aco.fr" % i, email_normalise="m%d@aco.fr" % i, prenom="Marie",
          nom="Durand", titre="T", direction="D", type_compte="domaine", actif=True) for i in range(4)]


def db(users=USERS, groups=None, ug=None, calls=None):
    return {"users": Col(list(users)), "cockpit_groups": Col(groups or []),
            "cockpit_user_groups": Col(ug or []), "alfred_tool_calls": Col(calls or [])}


CTX = {"annuaire": True, "email": "l.arnault@aco.fr"}


def test_droit_domaine_et_super_admin():
    d = db()
    assert A.droit_annuaire(d, "l.arnault@aco.fr") is True
    assert A.droit_annuaire(d, "op@ext.fr") is False          # local sans groupe
    assert A.droit_annuaire(d, "d@aco.fr") is False           # desactive
    assert A.droit_annuaire(d, "inconnu@aco.fr") is False
    sa = [dict(USERS[2], global_roles=["super_admin"])]
    assert A.droit_annuaire(db(users=sa), "ex@ext.fr") is True


def test_droit_par_groupe_pc_org():
    d = db(groups=[{"_id": "g1", "name": "PCORG"}, {"_id": "g2", "name": "CMS"}],
           ug=[{"user_id": 2, "groups": ["g1"]}])
    assert A.droit_annuaire(d, "op@ext.fr") is True
    d = db(groups=[{"_id": "g2", "name": "CMS"}], ug=[{"user_id": 2, "groups": ["g2"]}])
    assert A.droit_annuaire(d, "op@ext.fr") is False


def test_groupes_configurables(monkeypatch):
    monkeypatch.setenv("ALFRED_ANNUAIRE_GROUPES", "PCORG, VIDEO")
    assert A.groupes_autorises() == {"PCORG", "VIDEO"}
    d = db(groups=[{"_id": "g3", "name": "Video"}], ug=[{"user_id": 2, "groups": ["g3"]}])
    assert A.droit_annuaire(d, "op@ext.fr") is True


def test_refus_sans_droit():
    r = A.t_annuaire(db(), {"personne": "Ludovic Arnault"}, {"annuaire": False})
    assert r["refus"] == "droit" and "Arnault" not in r["resume"]
    r = A.t_annuaire(db(), {"personne": "Ludovic Arnault"}, {})
    assert r["refus"] == "droit"


def test_fiche_liste_blanche():
    d = db()
    r = A.t_annuaire(d, {"personne": "ludovic ARNAULT"}, CTX)
    assert r["trouve"] is True
    assert r["resume"] == "Ludovic Arnault : Responsable sûreté, service SAFER, DIRECTION DES OPÉRATIONS."
    assert r["donnees"]["personnes"] == [{"nom": "Ludovic Arnault", "fonction": "Responsable sûreté",
                                          "direction": "DIRECTION DES OPÉRATIONS", "service": "SAFER"}]
    assert "@" not in str(r) and "XYZ" not in str(r)
    # projection en liste blanche : jamais d'email ni de secret lus
    proj = d["users"].projections[-1]
    assert proj == A.FICHE and "email" not in proj and "mfa_totp_secret" not in proj


def test_ordre_prefixe_accents_et_composes():
    assert A.t_annuaire(db(), {"personne": "Arnault Ludo"}, CTX)["trouve"] is True
    assert A.t_annuaire(db(), {"personne": "Lu Arnault"}, CTX)["trouve"] is False      # prefixe < 3
    r = A.t_annuaire(db(), {"personne": "jean pierre le gall"}, CTX)
    assert r["trouve"] is True and "fonction non renseignée" in r["resume"]
    assert A.t_annuaire(db(), {"personne": "Jean-Pierre Le-Gall"}, CTX)["trouve"] is True


def test_nom_seul_ou_partiel_refuse():
    for q in ("Arnault", "Arn Ludovic", "", "Ludovic Arnaul", "Ludovic Arnaultx"):
        assert A.t_annuaire(db(), {"personne": q}, CTX)["trouve"] is False


def test_joker_et_requetes_par_service_refuses():
    for q in ("Ludovic *", "L% Arnault", "a.* arnault", "SAFER 2", "x@aco.fr"):
        r = A.t_annuaire(db(), {"personne": q}, CTX)
        assert r["trouve"] is False and "Arnault" not in r["resume"]
    r = A.t_annuaire(db(), {"personne": "service SAFER"}, CTX)
    assert r["trouve"] is False and r["vue"] == "introuvable"


def test_externe_et_desactive_comme_absents():
    a = A.t_annuaire(db(), {"personne": "Eve Externe"}, CTX)
    b = A.t_annuaire(db(), {"personne": "Denis Parti"}, CTX)
    c = A.t_annuaire(db(), {"personne": "Personne Inconnue"}, CTX)
    assert a["resume"] == b["resume"] == c["resume"] == "Aucune personne de ce nom dans l'annuaire."


def test_plus_de_trois_precisez_sans_nom():
    r = A.t_annuaire(db(), {"personne": "Marie Durand"}, CTX)
    assert r["vue"] == "ambigu" and "Durand" not in r["resume"] and "4" not in r["resume"]


def test_limite_de_debit():
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    calls = [{"tool": "cockpit_annuaire", "email": "l.arnault@aco.fr", "created_at": now - timedelta(minutes=1)}
             for _ in range(A.RATE_10MIN)]
    r = A.t_annuaire(db(calls=calls), {"personne": "Ludovic Arnault"}, CTX)
    assert r["refus"] == "debit"
    vieux = [dict(c, created_at=now - timedelta(minutes=30)) for c in calls]
    assert A.t_annuaire(db(calls=vieux), {"personne": "Ludovic Arnault"}, CTX)["trouve"] is True


def test_jeton_porte_le_droit(monkeypatch):
    import alfred_chat
    monkeypatch.setattr(alfred_chat, "TOOLS_SECRET", "s" * 40)
    tok = alfred_chat.make_scope("a@b.fr", "E", "2026", None, [], annuaire=True)
    assert alfred_chat.read_scope(tok)["annuaire"] is True
    tok = alfred_chat.make_scope("a@b.fr", "E", "2026", None, [])
    assert alfred_chat.read_scope(tok)["annuaire"] is False
