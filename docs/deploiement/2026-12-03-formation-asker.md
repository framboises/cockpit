# Déploiement du 03/12/2026 : module Formation de Cockpit et pont Cockpit ↔ Asker

Instructions pour Claude Code sur le serveur de production (VM Windows, PowerShell). Cockpit et
Asker tournent sur la même VM : Cockpit sur le port 4008 (Waitress, `TITAN_ENV=prod`), Asker sur
le port 4007 (Next.js), derrière IIS. Même fichier dans les deux dépôts :
`cockpit/docs/deploiement/2026-12-03-formation-asker.md` et
`askerv2/docs/exploitation/deploiement-2026-12-03-pont-cockpit.md`.

Contrat technique entre les deux applications : `cockpit/docs/integrations/asker-formation.md`
(identique à `askerv2/docs/refonte/specs/cockpit-selection-pcorg.md`).

**Règles** : ne rien supprimer en base ; ne jamais afficher, journaliser ni commiter un secret ;
s'arrêter et prévenir le responsable (Ludovic Arnault) à la première erreur inattendue.

## 0. Sauvegarde

Sauvegarder les bases MongoDB `titan` (Asker) et `cockpit_formation` (module Formation de Cockpit)
selon la procédure habituelle du serveur, avant toute autre action. Vérifier que la base
`cockpit_formation` fait bien partie des sauvegardes régulières (à ajouter sinon).

## 1. Secret partagé du pont

Générer UN secret aléatoire (48 caractères) et le garder pour les étapes 2 et 3 :

```powershell
$b = New-Object byte[] 36
[Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
[Convert]::ToBase64String($b)
```

Même valeur des deux côtés : `ASKER_PONT_SECRET_COCKPIT` (Asker) et `COCKPIT_PONT_SECRET_ASKER`
(Cockpit). La déclarer là où sont déjà déclarées les autres variables de chaque application (même
emplacement que leur `JWT_SECRET`), jamais dans un fichier versionné.

## 2. Asker (dépôt askerv2, branche main)

1. `git pull` sur `main`. Aucune nouvelle dépendance npm dans ce lot (`package.json` inchangé) :
   `npm ci` seulement si la procédure habituelle le prévoit.
2. Variables d'environnement :
   - `ASKER_PONT_SECRET_COCKPIT` = le secret de l'étape 1 (32 caractères min., sinon les routes du
     pont répondent 503).
   - Vérifier que `ASKER_URL_PUBLIQUE` (sinon `NEXT_PUBLIC_APP_URL`) est bien l'adresse publique
     d'Asker en https : sans elle, les liens de laissez-passer renvoyés à Cockpit sont vides.
3. Migration `20261203-index-pont-cockpit` (index uniques partiels, création seulement,
   idempotente ; runbook `docs/exploitation/migrations.md` § 4.32). D'abord à blanc, puis
   application :

   ```powershell
   npx tsx scripts/migrations/20261203-index-pont-cockpit.ts --base=titan --je-confirme-la-base
   npx tsx scripts/migrations/20261203-index-pont-cockpit.ts --base=titan --je-confirme-la-base --appliquer
   ```

   (ou par le déroulé standard `scripts/exploitation/derouler-migrations.ts`, qui la contient).
4. `npm run build`, puis redémarrer Asker comme d'habitude (service ou site IIS de l'application).
5. Sécurité réseau : les routes du pont n'acceptent que la machine elle-même, mais vérifier que le
   port 4007 n'est pas joignable depuis le réseau (seulement par IIS et en local) :
   `netstat -ano | findstr :4007` et les règles du pare-feu Windows (aucune règle entrante ouverte
   sur 4007 depuis l'extérieur). Le signaler au responsable si ce n'est pas le cas.
6. Contrôle (sur le serveur) :

   ```powershell
   $cle = "<le secret>"
   Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:4007/api/v2/visiteurs/cockpit/etats?references=essai" `
     -Headers @{ "X-Cockpit-Cle" = $cle; "X-Real-IP" = "127.0.0.1" }
   ```

   Attendu : 200 et `{"visites":{}}`. Avec une mauvaise clé : 401. Sans secret configuré : 503.
   Ne pas laisser le secret dans l'historique PowerShell (`Clear-History` après le test).

## 3. Cockpit (dépôt cockpit, branche main)

1. `git pull` sur `main`. Aucune nouvelle dépendance de production (`requirements.txt`
   inchangé ; `elevenlabs` n'est que dans `requirements-dev.txt`, inutile en production : les voix
   du test sont des fichiers déjà générés dans `static/audio/formation/`).
2. Variables d'environnement du compte de service de Cockpit :
   - `COCKPIT_PONT_SECRET_ASKER` = le secret de l'étape 1.
   - `COCKPIT_PONT_URL_ASKER` : inutile si Asker écoute sur `http://127.0.0.1:4007` (valeur par
     défaut).
   - Déjà requises par le module Formation (vérifier qu'elles existent) : `FORMATION_JWT_SECRET`
     (32 caractères min., sinon Cockpit refuse de démarrer en prod) et, si l'adresse publique n'est
     pas `https://cockpit.lemans.org`, `FORMATION_PUBLIC_URL`.
3. Redémarrer Cockpit (`TITAN_ENV=prod python app.py`, service habituel). Au démarrage, le fil
   d'actualisation des laissez-passer (toutes les 3 min) ne se lance que si le secret est présent.
4. Contrôles :
   - `https://cockpit.lemans.org/test-pc-organisation` répond depuis Internet (page du test,
     favicon ACO, charte claire).
   - Dans `https://cockpit.lemans.org/admin/formation` (compte admin), le bloc « Laissez-passer
     Asker » apparaît (onglet Candidats) et l'onglet Réglages propose, pour chaque créneau, les
     listes Site / Poste / Lieu / Parking lues dans Asker (vides tant que le responsable ne les a
     pas créés dans Asker : c'est normal).
   - Journal de Cockpit : aucune erreur « Echec demarrage actualisation laissez-passer Asker ».

## 4. Retour arrière

Les deux lots sont additifs : revenir au commit précédent de chaque dépôt suffit (les index et
champs ajoutés sont ignorés). Pour désactiver seulement le pont sans revenir en arrière : retirer
`COCKPIT_PONT_SECRET_ASKER` côté Cockpit (l'interface Asker est alors masquée) et redémarrer.

## 5. Ensuite, pour le responsable (pas pour Claude Code)

1. Asker, gestion des visiteurs : créer le site de la sélection (politique : marges avant et après
   à 60 minutes, pièce d'identité / photo / plaque selon la politique voulue), le poste d'entrée, le
   lieu de rendez-vous et son parking. L'hôte des visites sera le compte qui clique sur
   « Synchroniser » dans Cockpit (Ludovic Arnault) : il doit avoir l'accès visiteurs sur ce site.
2. Cockpit, onglet Candidats : réimporter
   `Candidature _ opérateur du PC Organisation (3) - score dossier.xlsx` (vœux de créneau, score de
   dossier, nouveaux candidats).
3. Cockpit, onglet Réglages : pour chaque créneau, date, heure de début et de fin (8 h 30 - 12 h 30,
   14 h - 18 h), réserve, puis Site / Poste / Lieu / Parking (bouton « Appliquer ces lieux à tous
   les créneaux »).
4. Onglet Candidats : valider d'office (liste des anciens), vérifier les décisions, puis « Répartir
   les convoqués sur les créneaux » (aperçu, puis appliquer), puis « Synchroniser avec Asker ».
5. Onglet Campagne, type Convocation : compléter « Lieu et accès » et « Durée », ajouter
   `{lien_convocation}` si le gabarit avait déjà été enregistré avant ce déploiement, aperçu, envoi
   d'essai à soi-même (ouvrir le lien : page Asker), compter, lancer. Puis Liste complémentaire et
   Refus.
