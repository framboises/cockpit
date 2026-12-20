"""Import d'un tableau AGREGE de faits constates (mois, secteur, type de fait,
nombre), meme controle que l'ecran (videoprotection/faits.analyser).

    python scripts/vp_faits.py <fichier.csv|xlsx> [--periode AAAA-MM:AAAA-MM] [--valider] [--apply]

  --periode : periode examinee affichee en annexe (sinon : premier et
              dernier mois du tableau)
  --valider : l'import compte aussitot (libelles relus par la personne qui
              lance la commande) ; sinon il reste "a valider" a l'ecran
Un import identique (meme empreinte) deja present n'est pas recree. Les
imports anterieurs encore actifs sont retires (gardes, ne comptent plus).
Aucune fiche n'est lue ni copiee : seulement des totaux. Sans --apply :
affiche seulement l'analyse. Base : voir videoprotection/store.nom_base.
"""
import argparse
import hashlib
import os
import re
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from videoprotection import faits as F  # noqa: E402
from videoprotection import store as S  # noqa: E402

QUI = "Import des faits (script)"


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("fichier")
    a.add_argument("--periode")
    a.add_argument("--valider", action="store_true")
    a.add_argument("--apply", action="store_true")
    o = a.parse_args()
    with open(o.fichier, "rb") as f:
        contenu = f.read()
    nom = os.path.basename(o.fichier)
    try:
        an = F.analyser(F.lire_tableau(nom, contenu))
    except F.Refus as e:
        sys.exit("Refus : %s" % e)
    periode = list(an["periode"])
    if o.periode:
        if not re.fullmatch(r"\d{4}-\d{2}:\d{4}-\d{2}", o.periode):
            sys.exit("--periode attendue AAAA-MM:AAAA-MM")
        periode = o.periode.split(":")
    print("Base :", S.nom_base())
    print("Lignes : %d, refusees : %d, total : %d, periode : %s a %s" % (
        len(an["lignes"]), len(an["refus"]), an["total"], periode[0], periode[1]))
    print("Secteurs :", ", ".join(an["secteurs"]))
    print("Types :", ", ".join(an["types"]))
    for n, m in an["refus"][:20]:
        print("  ligne %d refusee : %s" % (n, m))
    if not o.apply:
        print("A blanc : rien n'est ecrit (--apply).")
        return
    d = S.db()
    camp = S.campagne_courante(d)
    if not camp:
        sys.exit("Aucune campagne courante")
    emp = hashlib.sha256(contenu).hexdigest()
    deja = d["vp_faits_imports"].find_one({"campagne_id": camp["_id"], "sha256": emp, "etat": {"$ne": "retire"}})
    if deja:
        print("Import identique deja present (%s, %s) : rien n'est recree." % (deja["_id"], deja.get("etat")))
        return
    for i in d["vp_faits_imports"].find({"campagne_id": camp["_id"], "etat": {"$ne": "retire"}}):
        d["vp_faits_imports"].update_one({"_id": i["_id"]}, {"$set": {"etat": "retire", "decide_par": QUI,
                                                                     "decide_le": S.maintenant()}})
        S.audit(d, QUI, "faits_retirer", cible=i["_id"], detail={"remplace_par": nom})
        print(" - import anterieur retire :", i.get("fichier"))
    iid = str(uuid.uuid4())
    doc = {"_id": iid, "campagne_id": camp["_id"], "fichier": nom, "sha256": emp, "le": S.maintenant(), "par": QUI,
           "etat": "valide" if o.valider else "a_valider", "lignes": len(an["lignes"]),
           "refus": [{"ligne": n, "motif": m} for n, m in an["refus"]][:200], "periode": periode,
           "total": an["total"], "secteurs": an["secteurs"], "types": an["types"]}
    if o.valider:
        doc.update(decide_par=QUI, decide_le=S.maintenant())
    d["vp_faits_imports"].insert_one(doc)
    for x in an["lignes"]:
        d["vp_faits"].insert_one(dict(x, campagne_id=camp["_id"], import_id=iid))
    S.audit(d, QUI, "faits_importes", cible=iid, detail={"fichier": nom, "lignes": len(an["lignes"])})
    if o.valider:
        S.audit(d, QUI, "faits_valider", cible=iid)
    print("Importe (%s) : %s" % (doc["etat"], iid))


if __name__ == "__main__":
    main()
