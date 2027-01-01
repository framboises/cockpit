"""Passe le seuil de l'alerte "pluie imminente" de 0,1 a 0,5 mm en base.

Le seuil est enregistre dans la definition : le nouveau defaut du code ne le
remplace pas. Simulation par defaut, --appliquer pour ecrire. Un seuil deja
regle autrement par un admin n'est pas touche.
"""
import os
import sys

from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from alert_engine import DB_NAME, MONGO_URI, RAIN_THRESHOLD_MM  # noqa: E402

col = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)[DB_NAME]["cockpit_alert_definitions"]
q = {"detection_type": "meteo_rain_onset", "params.rain_threshold": 0.1}
print("Base %s, definitions concernees : %s" % (DB_NAME, [d["slug"] for d in col.find(q, {"slug": 1})]))
if "--appliquer" in sys.argv:
    r = col.update_many(q, {"$set": {"params.rain_threshold": RAIN_THRESHOLD_MM}})
    print("Modifiees : %d" % r.modified_count)
else:
    print("Simulation : relancer avec --appliquer")
