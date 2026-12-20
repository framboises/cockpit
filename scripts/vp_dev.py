"""Instance de recette du module videoprotection, isolee.

    python scripts/vp_dev.py [--port 5019]

  - base du module : titan_vp_test (copie sans identifiants, voir
    scripts/vp_copie_test.py) ; le reste de Cockpit en lecture sur titan_dev ;
  - AUCUNE tache de fond : app.py est importe sans son bloc __main__
    (schedulers Alfred, dispatch, PMV, integrations, captures... non lances),
    verification affichee au demarrage ;
  - AUCUNE camera joignable : toute connexion sortante hors de cette
    machine (127.0.0.1 / ::1) est refusee dans le processus ;
  - ecoute sur 127.0.0.1 seulement, authentification simulee (CODING).
"""
import argparse
import os
import socket
import sys
import threading

os.environ["TITAN_ENV"] = "dev"
os.environ["CODING"] = "true"
os.environ["COCKPIT_VP_DB"] = "titan_vp_test"

LOCAL = {"127.0.0.1", "::1", "localhost"}


class ConnexionRefusee(OSError):
    pass


def _hote(adresse):
    return adresse[0] if isinstance(adresse, tuple) else str(adresse)


def _garde(orig):
    def connect(self, adresse, *a, **k):
        if self.family in (socket.AF_INET, socket.AF_INET6) and _hote(adresse) not in LOCAL:
            raise ConnexionRefusee("Instance de recette : connexion sortante refusee vers %s" % (_hote(adresse),))
        return orig(self, adresse, *a, **k)
    return connect


socket.socket.connect = _garde(socket.socket.connect)
socket.socket.connect_ex = _garde(socket.socket.connect_ex)
_create = socket.create_connection


def _create_connection(adresse, *a, **k):
    if _hote(adresse) not in LOCAL:
        raise ConnexionRefusee("Instance de recette : connexion sortante refusee vers %s" % (_hote(adresse),))
    return _create(adresse, *a, **k)


socket.create_connection = _create_connection

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--port", type=int, default=5019)
    o = a.parse_args()
    avant = {t.name for t in threading.enumerate()}
    import app as cockpit  # noqa: E402  (sans __main__ : aucun scheduler)
    from videoprotection import store
    apres = sorted({t.name for t in threading.enumerate()} - avant)
    print("Base du module :", store.nom_base())
    print("Fils demarres par l'import :", apres or "aucun")
    cockpit.app.run(host="127.0.0.1", port=o.port, debug=False, use_reloader=False, threaded=True)


if __name__ == "__main__":
    main()
