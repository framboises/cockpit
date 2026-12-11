"""Vue `occupation` de l'outil Alfred `cockpit_lieux` : un espace Momentus
est-il reserve tel jour ou sur une periode (<< les Gardens sont-ils occupes
vendredi 13 ? >>).

Lecture seule. Calcul : momentus_lieux.bookings_for_rooms (copie partagee
avec Groundmaster et Looker, non modifiee ici). Resolution sur les NOMS DES
ESPACES Momentus (momentus_rooms), sans exiger de rattachement a la carte.

Regles (decisions du 11/12/2026) :
- annules, perdus, supprimes et prospects ecartes, comme la timeline SAISON ;
- client masque hors admin, meme regle que cockpit_agenda (types interne /
  travaux exceptes) ; JAMAIS de compte, de contact ni de montant, meme admin ;
- canal Cockpit seulement : refuse sur la vue complete sans jeton de portee
  (WhatsApp), absent de son manifeste ;
- << libre >> = aucune reservation Momentus, rien de plus (les installations
  d'un grand evenement ne sont pas dans Momentus).
"""

import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import alfred_agenda as AG
import momentus_lieux as ML

TZ_PARIS = ZoneInfo("Europe/Paris")
PERIODE_MAX_JOURS = 31
ESPACES_MAX = 12
CONNUS_MAX = 40
RESUME_MAX = 3800
PHASES_FR = {"reserve": "réservé", "exploitation": "exploitation", "demontage": "démontage",
             "bloque": "bloqué"}
MOTS_VIDES = {"le", "la", "les", "l", "de", "du", "des", "d", "a", "au", "aux", "en", "et",
              "salle", "salles", "espace", "espaces", "est", "sont", "occupe", "occupes",
              "occupee", "occupees", "libre", "libres", "reserve", "reserves", "reservee",
              "reservees", "dispo", "disponible", "disponibles", "privatise", "privatisee"}
SANS_CLIENT = AG.DEPARTEMENTS_SANS_CLIENT


def _hm(v):
    v = str(v or "").strip()
    return v[:5] if re.match(r"^\d{1,2}:\d{2}", v) else ""


def _mots(texte):
    return [w for w in AG._norm(texte).split() if w not in MOTS_VIDES and len(w) > 1]


def resoudre_espaces(db, texte):
    """Espaces actifs dont le nom (ou le site) contient tous les mots."""
    mots = _mots(texte)
    if not mots:
        return [], []
    rooms = list(db["momentus_rooms"].find({"_sync.deleted_at": None, "isActive": {"$ne": False}},
                                           {"name": 1, "venueName": 1, "conflictingRoomIds": 1}))
    trouves = []
    for r in rooms:
        t = AG._norm("%s %s" % (r.get("name") or "", r.get("venueName") or ""))
        if all(AG._contient(w, t) for w in mots):
            trouves.append(r)
    return trouves, rooms


def _libelles(rooms):
    """Nom d'affichage ; le site en plus quand deux espaces ont le meme nom."""
    noms = {}
    for r in rooms:
        noms.setdefault(AG._norm(r.get("name")), []).append(r)
    out = {}
    for r in rooms:
        n = (r.get("name") or "").strip()
        if len(noms[AG._norm(r.get("name"))]) > 1 and r.get("venueName"):
            n += " (%s)" % r["venueName"].strip()
        out[r["_id"]] = n
    return out


def _intitule(b, admin):
    typ = (b.get("type") or "").strip()
    if admin or b.get("internal") or any(d in AG._norm(typ) for d in SANS_CLIENT):
        return (b.get("name") or "").strip() or "Réservation Momentus"
    return "Réservation " + (typ.lower() or "Momentus")


def _jours(a, b):
    out, x = [], a
    while x <= b:
        out.append(x)
        x += timedelta(days=1)
    return out


def _creneaux(b, noms_cibles, jour):
    """Ce que la reservation `b` occupe le `jour` dans les espaces `noms_cibles`
    (noms Momentus) : liste de dicts (phase, debut, fin, journee, personnes)."""
    ds = jour.isoformat()
    fonctions = [f for f in b.get("functions") or [] if f.get("room") in noms_cibles
                 and (f.get("date") or "") <= ds <= (f.get("end_date") or f.get("date") or "")]
    phases = [p for p in b.get("phases") or [] if p.get("room") in noms_cibles
              and p["start"] <= ds <= p["end"]]
    if not fonctions and not phases:
        return None
    pers = [AG._personnes(f.get("attendance")) for f in fonctions]
    pers = max([n for n in pers if n] or [AG._personnes(b.get("attendance")) or 0]) or None
    debuts = [_hm(f.get("start_time")) for f in fonctions if _hm(f.get("start_time"))]
    fins = [_hm(f.get("end_time")) for f in fonctions if _hm(f.get("end_time"))]
    if not debuts:
        debuts = [_hm(p.get("start_time")) for p in phases
                  if _hm(p.get("start_time")) and p["start"] == ds]
        fins = [_hm(p.get("end_time")) for p in phases if _hm(p.get("end_time")) and p["end"] == ds]
    ordre = sorted({p.get("phase") for p in phases}, key=lambda x: ML.PHASE_ORDER.get(x, 9))
    phase = PHASES_FR.get(ordre[0], ordre[0]) if ordre else "réservé"
    return {"phase": phase, "debut": min(debuts) if debuts else None,
            "fin": max(fins) if fins else None, "journee": not debuts, "personnes": pers}


def t_occupation(db, args, ctx, now=None):
    args = args or {}
    ctx = ctx or {}
    if ctx.get("sans_main_courante"):
        return {"disponible": False, "vue": "hors_canal",
                "resume": "L'occupation des espaces Momentus n'est consultable que dans le chat de Cockpit."}
    texte = str(args.get("occupation") or "").strip()[:80]
    now = now or datetime.now(timezone.utc)
    p = now.astimezone(TZ_PARIS)
    quand = str(args.get("quand") or args.get("jour") or "").strip()[:60]
    f = AG.fenetre(quand, now) if quand else None
    note_quand = ""
    if f is None:
        if quand:
            note_quand = "Moment « %s » non compris : aujourd'hui. " % quand
        debut = p.replace(hour=0, minute=0, second=0, microsecond=0)
        f = (debut, debut + timedelta(days=1), AG._libelle_jour(debut, p))
    debut, fin, libelle = f
    d_from = debut.date()
    d_to = max(d_from, (fin - timedelta(microseconds=1)).date())
    if (d_to - d_from).days + 1 > PERIODE_MAX_JOURS:
        d_to = d_from + timedelta(days=PERIODE_MAX_JOURS - 1)
        libelle += " (limité à %d jours)" % PERIODE_MAX_JOURS
    resolu = {"occupation": texte, "du": d_from.isoformat(), "au": d_to.isoformat(), "fenetre": libelle}

    cibles, actifs = resoudre_espaces(db, texte)
    if not cibles:
        connus = sorted({(r.get("name") or "").strip() for r in actifs if r.get("name")})[:CONNUS_MAX]
        return {"disponible": True, "vue": "occupation_inconnue", "trouve": False, "resolu": resolu,
                "espaces_connus": connus,
                "resume": "Aucun espace Momentus ne correspond à « %s ». Espaces connus (extrait) : %s. "
                          "Demander lequel." % (texte, ", ".join(connus))}
    noms_cibles = _libelles(cibles)
    if len(cibles) > ESPACES_MAX:
        cands = sorted(noms_cibles.values())[:ESPACES_MAX]
        return {"disponible": True, "vue": "occupation_ambigu", "trouve": False, "resolu": resolu,
                "candidats": cands,
                "resume": "%d espaces Momentus correspondent à « %s », dont : %s. Demander lequel."
                          % (len(cibles), texte, ", ".join(cands))}

    # Un espace est aussi occupe par une reservation d'un espace qui le
    # contient ou le chevauche (<< Totalite des Terraces >> pour Terrace 3)
    lies = {r["_id"]: {r["_id"]} | set(r.get("conflictingRoomIds") or []) for r in cibles}
    tous_ids = set().union(*lies.values())
    nom_par_id = {r["_id"]: (r.get("name") or "").strip()
                  for r in db["momentus_rooms"].find({"_id": {"$in": list(tous_ids)}}, {"name": 1})}
    resas = [b for b in ML.bookings_for_rooms(db, list(tous_ids), d_from, d_to)
             if b.get("status") != "prospect"]
    admin = bool(ctx.get("admin") or ctx.get("mc_tout"))
    jours = _jours(d_from, d_to)

    espaces = []
    for r in sorted(cibles, key=lambda x: noms_cibles[x["_id"]]):
        noms = {nom_par_id.get(i) for i in lies[r["_id"]] if nom_par_id.get(i)}
        propre = (r.get("name") or "").strip()
        items = []
        for jour in jours:
            for b in resas:
                c = _creneaux(b, noms, jour)
                if not c:
                    continue
                via = sorted({x for x in b.get("rooms") or [] if x in noms and x != propre})
                items.append(dict(c, date=jour.isoformat(), statut=b.get("status"),
                                  type=(b.get("type") or "").strip(), intitule=_intitule(b, admin),
                                  via=via[0] if via and propre not in (b.get("rooms") or []) else None))
        espaces.append({"nom": noms_cibles[r["_id"]], "libre": not items, "reservations": items})

    def ligne(e, it):
        if it["journee"]:
            h = "toute la journée"
        else:
            h = (it["debut"] or "") + ("-" + it["fin"] if it.get("fin") and it["fin"] != it["debut"] else "")
        s = "- %s : %s %s, %s" % (e["nom"], it["phase"], h, it["intitule"])
        if it["type"] and AG._norm(it["type"]) not in AG._norm(it["intitule"]):
            s += " (%s)" % it["type"]
        if it.get("personnes"):
            s += ", %d pers." % it["personnes"]
        if it.get("via"):
            s += ", via « %s »" % it["via"]
        if it.get("statut") == "option":
            s += " [option, non confirmé]"
        return s

    un_jour = len(jours) == 1
    entete = "Occupation Momentus « %s », %s : %d espace%s." % (
        texte, libelle, len(espaces), "s" if len(espaces) > 1 else "")
    l = [note_quand + entete] if note_quand else [entete]
    if un_jour:
        for e in espaces:
            if e["libre"]:
                l.append("- %s : libre." % e["nom"])
            for it in e["reservations"]:
                l.append(ligne(e, it))
    else:
        libres = [e["nom"] for e in espaces if e["libre"]]
        if libres:
            l.append("Libres sur toute la période : %s." % ", ".join(libres))
        for jour in jours:
            ds = jour.isoformat()
            lignes = [ligne(e, it) for e in espaces for it in e["reservations"] if it["date"] == ds]
            if lignes:
                lj = AG._libelle_jour(datetime.combine(jour, datetime.min.time(), TZ_PARIS), p)
                l.append(lj[:1].upper() + lj[1:] + " :")
                l += lignes
        if not any(not e["libre"] for e in espaces):
            l.append("Aucune réservation Momentus sur la période.")
    l.append("« Libre » = aucune réservation Momentus ; cela ne dit rien des installations de "
             "l'événement en cours.")
    st = db["momentus_sync_state"].find_one({"_id": "state"}, {"last_success_at": 1}) or {}
    last = st.get("last_success_at")
    if isinstance(last, datetime):
        last = (last if last.tzinfo else last.replace(tzinfo=timezone.utc)).astimezone(TZ_PARIS)
        l.append("Données Momentus du %s." % last.strftime("%d/%m à %H:%M"))
    resume = "\n".join(l)
    if len(resume) > RESUME_MAX:
        resume = resume[: RESUME_MAX - 60].rsplit("\n", 1)[0] + "\n[liste coupée : préciser l'espace ou le jour]"
    donnees = {"du": d_from.isoformat(), "au": d_to.isoformat(), "espaces": [
        {"nom": e["nom"], "libre": e["libre"], "reservations": [
            {k: it.get(k) for k in ("date", "debut", "fin", "journee", "phase", "statut", "type",
                                    "personnes", "intitule", "via")} for it in e["reservations"]]}
        for e in espaces]}
    return {"disponible": True, "vue": "occupation", "trouve": True, "resolu": resolu,
            "donnees": donnees, "resume": resume}
