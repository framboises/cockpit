"""Dossier de videoprotection complet, genere hors du processus de Cockpit.

    python scripts/vp_dossier.py --job <id>       (lance par la route, detache)
    python scripts/vp_dossier.py --campagne       (a la main : campagne courante)

Pas de tache ni de fil dans Cockpit (regle du projet) : la route cree un
document vp_jobs puis lance ce script en processus detache ; l'avancement
(etape, i / n) est ecrit dans vp_jobs et lu par la page. Base : celle du
module (store.nom_base : COCKPIT_VP_DB en dev, titan en prod).

Aucune connexion hors de cette machine : toute connexion sortante autre que
locale est refusee dans le processus (aucune camera, aucun service externe).
"""
import argparse
import os
import socket
import sys
import traceback

LOCAL = {"127.0.0.1", "::1", "localhost"}


def _garde(orig):
    def connect(self, adresse, *a, **k):
        hote = adresse[0] if isinstance(adresse, tuple) else str(adresse)
        if self.family in (socket.AF_INET, socket.AF_INET6) and hote not in LOCAL:
            raise OSError("vp_dossier : connexion sortante refusee")
        return orig(self, adresse, *a, **k)
    return connect


socket.socket.connect = _garde(socket.socket.connect)
socket.socket.connect_ex = _garde(socket.socket.connect_ex)

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RACINE)

from videoprotection import production as PR  # noqa: E402
from videoprotection import store as S  # noqa: E402


def executer(d, job_id, racine=RACINE):
    job = d["vp_jobs"].find_one({"_id": job_id})
    if not job or job.get("etat") != "en_attente":
        return 1
    d["vp_jobs"].update_one({"_id": job_id}, {"$set": {"etat": "en_cours", "debut": S.maintenant(),
                                                      "pid": os.getpid(), "n": len(PR.ETAPES)}})
    camp = d["vp_campagnes"].find_one({"_id": job["campagne_id"]})

    def progression(i, msg):
        d["vp_jobs"].update_one({"_id": job_id}, {"$set": {"i": i, "etape": msg, "maj": S.maintenant()}})
    try:
        if not camp:
            raise PR.Refus("Campagne introuvable")
        prod = PR.assembler(d, racine, camp, job.get("cree_par") or "tache", progression)
        d["vp_jobs"].update_one({"_id": job_id}, {"$set": {
            "etat": "termine", "fin": S.maintenant(), "i": len(PR.ETAPES), "etape": "Termine",
            "production_id": prod["_id"], "sha256": prod["sha256"], "projet": prod["projet"],
            "pages": (prod.get("info") or {}).get("pages")}})
        return 0
    except PR.Refus as e:
        d["vp_jobs"].update_one({"_id": job_id}, {"$set": {"etat": "erreur", "fin": S.maintenant(), "erreur": str(e)}})
        return 2
    except Exception as e:      # noqa: BLE001  (l'erreur est rendue a la page, la trace reste ici)
        traceback.print_exc()
        d["vp_jobs"].update_one({"_id": job_id}, {"$set": {"etat": "erreur", "fin": S.maintenant(),
                                                          "erreur": "Erreur interne : %s" % type(e).__name__}})
        return 3


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--job")
    a.add_argument("--campagne", action="store_true")
    o = a.parse_args()
    d = S.db()
    print("Base :", S.nom_base())
    if o.job:
        return executer(d, o.job)
    if o.campagne:
        camp = S.campagne_courante(d)
        prod = PR.assembler(d, RACINE, camp, "script", lambda i, m: print("[%d/%d] %s" % (i, len(PR.ETAPES), m)))
        print("Production", prod["_id"], "sha256", prod["sha256"], "projet" if prod["projet"] else "deposee",
              (prod.get("info") or {}).get("pages"), "pages")
        return 0
    a.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
