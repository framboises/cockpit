"""Wiki : theme PC Securite, fiches S01 a S05 (brouillons) et complement de P34.

Revue du 12/12/2026 (docs/wiki-propositions-2026-12.md), fondee sur les fiches PCS
de la main courante depuis le 09/10/2026. Idempotent : un code ou un theme deja
present n'est pas recree ; P34 n'est complete qu'une fois (marqueur dans details).

Usage : python scripts/wiki_pcs_2026_12.py            (simulation, n'ecrit rien)
        python scripts/wiki_pcs_2026_12.py --ecrire   (ecrit dans titan)
"""
import os
import sys
from datetime import datetime, timezone

from pymongo import MongoClient

AUTEUR = "revue-pcs-2026-12-12"

THEME = {"key": "pcs", "label": "PC Sécurité", "color": "#475569", "order": 6}

FICHES = [
    {
        "code": "S01",
        "titre": "Ronde de sûreté et de vérification",
        "dom": "pcs",
        "situation": "Rondes de sûreté des bâtiments (Siège, Module Sportif, PEC, CIK, LE24, Technoparc, Maison Blanche, Musée), rondes de vérification intérieure et extérieure du circuit, ronde périmétrique, ronde de vérification incendie. C'est la fiche la plus fréquente du PC Sécurité : elle prouve que le site a été contrôlé.",
        "questions": [
            "Quel périmètre ou quel bâtiment ?",
            "À quelle heure de début et de fin ?",
            "Constat RAS ou anomalie ?",
            "L'anomalie relève-t-elle d'une autre procédure ?",
        ],
        "conduite": [
            "Une fiche par ronde, localisée sur le bâtiment ou le secteur.",
            "Écris l'heure de début et de fin, puis le résultat : « RAS » ou le constat précis.",
            "Une anomalie (porte ouverte, alarme, intrusion, fuite) ouvre sa propre fiche avec la procédure concernée (P34, P03, P13...) ; la fiche de ronde la cite.",
        ],
        "souscas": [
            "Ronde de sûreté des bâtiments",
            "Ronde intérieure circuit et Technoparc",
            "Ronde extérieure et périmétrique",
            "Ronde de vérification incendie",
        ],
        "details": [
            "Le titre de la fiche nomme le bâtiment ou le périmètre : « Ronde sûreté Siège », pas « Ronde sûreté Bt ».",
            "Une ronde qui s'étale (« ronde extérieure de 09h38 à 10h35 ») porte ses deux heures dans le texte.",
        ],
        "acteurs": "Agents du PC Sécurité, SSIAP pour la vérification incendie.",
        "consigner": "Périmètre, heures de début et de fin, résultat. Jamais seulement « ronde » sans résultat.",
        "pieges": "Une fiche « Ronde sûreté Bt » sans bâtiment ni résultat ne prouve rien au RETEX. Ne mélange pas la ronde et l'incident dans la même fiche : l'incident doit pouvoir être suivi et clos à part.",
        "flow": [
            {"k": "start", "t": "Début de ronde"},
            {"k": "watch", "t": "Parcours du périmètre ou du bâtiment"},
            {"k": "ask", "t": "Une anomalie est-elle constatée ?", "y": "Ouvrir une fiche dédiée (P34, P03, P13...)", "n": "Consigner RAS"},
            {"k": "end", "t": "Heures de début et de fin, résultat"},
        ],
    },
    {
        "code": "S02",
        "titre": "Entreprise extérieure sur site : accès, accompagnement, permis de feu",
        "dom": "pcs",
        "situation": "Une entreprise extérieure (nettoyage, maintenance SSI ou désenfumage, contrôle réglementaire, travaux, livraison) doit accéder à un bâtiment, à la piste ou à un local technique. Le PC Sécurité vérifie qu'elle est attendue, ouvre, accompagne si besoin, et trace l'entrée et la sortie.",
        "questions": [
            "L'entreprise figure-t-elle sur le listing du jour ?",
            "Quel bâtiment ou quel local ?",
            "Faut-il un accompagnement ?",
            "Des travaux par point chaud imposent-ils un permis de feu ?",
        ],
        "conduite": [
            "Vérifie l'entreprise sur le listing des entreprises (porte Sud).",
            "Ouvre l'accès ; si le bâtiment est sous alarme, applique P34 (mise hors alarme, puis remise).",
            "Accompagne quand l'intervention touche un système de sécurité (SSI, désenfumage, incendie) ou la piste.",
            "Travaux par point chaud : permis de feu signé avant le début, passage de contrôle pendant le chantier.",
            "Consigne le départ de l'entreprise et la refermeture.",
        ],
        "souscas": [
            "Prestation de nettoyage récurrente",
            "Maintenance ou essai d'un système de sécurité",
            "Contrôle réglementaire",
            "Travaux avec permis de feu",
            "Accès piste pour une entreprise",
        ],
        "details": [
            "Les prestations de nettoyage de nuit (PEC, Maison Blanche, LE24, Musée) sont récurrentes : une fiche par passage, avec le bâtiment et l'heure.",
            "Le listing des entreprises est mis à jour à la porte Sud : une entreprise absente du listing se fait confirmer par le demandeur ACO.",
        ],
        "acteurs": "PC Sécurité, entreprise intervenante, service technique ou SERI selon le local, demandeur ACO.",
        "consigner": "Entreprise, local, heure d'arrivée et de départ, alarme coupée puis remise, permis de feu.",
        "pieges": "Une entreprise absente du listing ne rentre pas sans validation. L'essai d'un SSI peut déclencher des alarmes ailleurs : préviens le PC avant l'essai.",
        "flow": [
            {"k": "start", "t": "Entreprise à l'accès"},
            {"k": "ask", "t": "Figure-t-elle sur le listing du jour ?", "y": "Ouvrir l'accès", "n": "Validation du demandeur ACO"},
            {"k": "ask", "t": "Bâtiment sous alarme ?", "y": "P34 : mise hors alarme tracée", "n": "Continuer"},
            {"k": "ask", "t": "Système de sécurité, piste ou point chaud ?", "y": "Accompagner, permis de feu si point chaud", "n": "Laisser intervenir"},
            {"k": "end", "t": "Départ, refermeture, remise sous alarme"},
        ],
    },
    {
        "code": "S03",
        "titre": "Cadenas et portails de piste",
        "dom": "pcs",
        "situation": "Pose, changement ou remplacement de cadenas sur les portails de piste (Bugatti, Hunaudières, Tertre Rouge, portails P), passage des cadenas « 90 » aux cadenas sécurisés et inversement selon l'activité. Un portail de piste mal fermé est une intrusion possible sur une piste en roulage.",
        "questions": [
            "Quel portail ?",
            "Quel cadenas est posé, lequel est retiré ?",
            "Pour quelle activité (roulage, match, travaux) ?",
            "Qui détient les clés ?",
        ],
        "conduite": [
            "Une fiche par opération, localisée sur le portail.",
            "Écris le cadenas retiré, le cadenas posé et la raison.",
            "Vérifie la fermeture effective (caméra ou passage) avant de clore.",
            "Si le changement est temporaire (match, travaux), prévois sa remise et passe-la à la vacation suivante.",
        ],
        "souscas": [
            "Remplacement d'un cadenas de piste",
            "Passage en cadenas sécurisés",
            "Cadenas temporaire pour un événement",
            "Barrières et cadenas au Tertre Rouge",
        ],
        "details": [
            "Les cadenas de la piste Bugatti sont remplacés régulièrement de nuit : la fiche cite le portail.",
            "Pour un match au stade, les cadenas des portails concernés changent avant le match et reviennent après (S04).",
        ],
        "acteurs": "PC Sécurité, PS Nord, service piste.",
        "consigner": "Portail, cadenas retiré et posé, raison, remise prévue.",
        "pieges": "Un cadenas temporaire oublié laisse la piste ouverte ou bloque une sortie de secours. Ne laisse jamais une clé de cadenas sécurisé à une entreprise sans la tracer (P21).",
        "flow": [
            {"k": "start", "t": "Changement de cadenas"},
            {"k": "act", "t": "Cadenas retiré, cadenas posé, raison"},
            {"k": "watch", "t": "Fermeture vérifiée (caméra ou passage)"},
            {"k": "ask", "t": "Changement temporaire ?", "y": "Prévoir la remise, passer la consigne", "n": "Clore"},
            {"k": "end", "t": "Portail fermé et tracé"},
        ],
    },
    {
        "code": "S04",
        "titre": "Jour de match au stade voisin (football, rugby)",
        "dom": "pcs",
        "situation": "Un match au stade (Le Mans FC, rugby) se tient alors que le circuit est en SAISON ou en épreuve. Le PC Sécurité met en place le cheminement piétons, change les cadenas des portails concernés (Hunaudières, M1 bis), puis remet tout en place après le match.",
        "questions": [
            "Quel match, à quelle heure ?",
            "Quels portails et cheminements sont concernés ?",
            "Une épreuve se déroule-t-elle en même temps sur le circuit ?",
        ],
        "conduite": [
            "Avant le match : cheminement piétons en place, cadenas des portails passés en mode match (S03).",
            "Pendant : surveille les parkings et les accès du circuit voisins du stade.",
            "Après : remise en place du cheminement et des cadenas, consignée dans la même fiche.",
        ],
        "souscas": [
            "Mise en place du cheminement piétons",
            "Cadenas des portails pour le match",
            "Remise en place après le match",
            "Match pendant une épreuve",
        ],
        "details": [
            "Le calendrier des matchs est dans les événements voisins de Cockpit (timeline SAISON).",
        ],
        "acteurs": "PC Sécurité, PS Nord, appui flux si une épreuve se déroule.",
        "consigner": "Heures de mise en place et de remise, portails concernés.",
        "pieges": "La remise après le match se fait tard le soir : c'est là qu'elle s'oublie.",
        "flow": [
            {"k": "start", "t": "Match prévu au stade"},
            {"k": "act", "t": "Cheminement piétons et cadenas de match (S03)"},
            {"k": "watch", "t": "Parkings et accès voisins du stade"},
            {"k": "act", "t": "Remise en place après le match"},
            {"k": "end", "t": "Heures consignées dans la même fiche"},
        ],
    },
    {
        "code": "S05",
        "titre": "Prise et fin de service des agents du PC Sécurité",
        "dom": "pcs",
        "situation": "Chaque poste du PC Sécurité (PS Nord, portes Nord et Sud, PEC, Campus 24, ADS, SSIAP) est tenu par un agent dont la prise et la fin de service sont tracées. Le PC doit savoir à tout moment quels postes sont tenus.",
        "questions": [
            "Quel poste ?",
            "Début ou fin de service ?",
            "Le poste suivant est-il tenu ?",
        ],
        "conduite": [
            "Une ligne par prise de service : poste et heure.",
            "À la fin de service, consigne la fermeture de l'accès si le poste ferme.",
            "Un poste non tenu à l'heure prévue : relance le prestataire (P46).",
        ],
        "souscas": [
            "Prise de service",
            "Fin de service et fermeture de l'accès",
            "Poste non tenu",
        ],
        "details": [
            "Le titre nomme le poste : « Prise de service PS Nord », « Fin de service ADS porte Sud + fermeture accès ».",
        ],
        "acteurs": "Agents des postes, PC Sécurité, prestataire de sûreté.",
        "consigner": "Poste et heure ; le nom de l'agent seulement si la consigne interne l'exige.",
        "pieges": "Une prise de service saisie en retard brouille la chronologie : corrige l'heure plutôt que de laisser l'heure de saisie.",
        "flow": [
            {"k": "start", "t": "Changement d'agent au poste"},
            {"k": "act", "t": "Poste et heure de prise ou de fin"},
            {"k": "ask", "t": "Le poste ferme-t-il ?", "y": "Consigner la fermeture de l'accès", "n": "Continuer"},
            {"k": "ask", "t": "Poste suivant tenu à l'heure ?", "y": "Rien à faire", "n": "Relancer le prestataire (P46)"},
            {"k": "end", "t": "Postes tenus connus du PC"},
        ],
    },
]

P34_MARQUEUR = "La remise sous alarme se consigne dans la même fiche"
P34_SOUSCAS = "Vérification SSI, désenfumage ou veille restreinte (maintenance)"
P34_DETAILS = [
    P34_MARQUEUR + " que la mise hors alarme, pas dans une nouvelle : deux fiches séparées empêchent de voir un bâtiment resté hors alarme.",
    "Vérification SSI, essai de désenfumage ou mise en veille restreinte par une entreprise de maintenance : accompagne-la (S02) et note l'heure de retour en veille normale.",
]
P34_PIEGE = " Une alarme feu en dehors de toute prestation se lève sur place, jamais par téléphone seul."


def main():
    ecrire = "--ecrire" in sys.argv
    db = MongoClient(os.environ.get("MONGO_URI", "mongodb://localhost:27017/"))["titan"]
    now = datetime.now(timezone.utc)
    cat, proc = db["cockpit_wiki_categories"], db["cockpit_wiki_procedures"]

    if cat.find_one({"key": THEME["key"]}):
        print("theme pcs : deja present")
    else:
        print("theme pcs : a creer")
        if ecrire:
            cat.insert_one(dict(THEME))

    for f in FICHES:
        if proc.find_one({"code": f["code"]}):
            print(f["code"], ": deja present")
            continue
        print(f["code"], ": a creer (brouillon)")
        if ecrire:
            doc = dict(f, status="draft", version=1, created_at=now, updated_at=now,
                       created_by=AUTEUR, updated_by=AUTEUR)
            proc.insert_one(doc)

    p34 = proc.find_one({"code": "P34"})
    if not p34:
        print("P34 : introuvable")
    elif any(P34_MARQUEUR in d for d in p34.get("details") or []):
        print("P34 : deja complete")
    else:
        print("P34 : a completer (version %s -> %s)" % (p34.get("version", 1), int(p34.get("version", 1)) + 1))
        if ecrire:
            proc.update_one({"_id": p34["_id"], "version": p34.get("version")}, {"$set": {
                "souscas": (p34.get("souscas") or []) + [P34_SOUSCAS],
                "details": (p34.get("details") or []) + P34_DETAILS,
                "pieges": (p34.get("pieges") or "") + P34_PIEGE,
                "version": int(p34.get("version", 1)) + 1,
                "updated_at": now,
                "updated_by": AUTEUR,
            }})
    print("ecrit" if ecrire else "simulation : rien n'a ete ecrit")


if __name__ == "__main__":
    main()
