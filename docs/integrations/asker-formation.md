# Contrat Cockpit ↔ Asker : laissez-passer des convoqués à la sélection PC Organisation

Version 1, 03/12/2026. Même document dans les deux dépôts (cockpit/docs/integrations/asker-formation.md,
askerv2/docs/refonte/specs/cockpit-selection-pcorg.md). Toute évolution se fait des deux côtés.

## But

Les candidats convoqués à la sélection physique (module Formation de Cockpit, `decision: "convoque"`,
`creneau` attribué) reçoivent un laissez-passer Asker : page visiteur `/v` (préparation selon la
politique du site, QR code, plan et guidage vers le parking et le lieu de rendez-vous), scannée par
les tablettes Asker au poste d'entrée. Cockpit envoie son propre e-mail de convocation avec le lien
`/v` ; **Asker n'envoie ni e-mail ni SMS** pour ces visites. Cockpit suit l'état de chaque
laissez-passer (préparé = confirmé, désisté, arrivé) en le lisant chez Asker.

## Déploiement

Cockpit (port 4008) et Asker (port 4007) tournent sur la même VM : tous les appels se font en local,
Cockpit → `COCKPIT_PONT_URL_ASKER` (défaut `http://127.0.0.1:4007`). Asker n'accepte ces routes que
depuis la boucle locale (127.0.0.1, ::1). **Aucun appel d'Asker vers Cockpit** (pas de webhook :
Cockpit n'exempte jamais une route de CSRF).

## Authentification (double)

1. `Authorization: Bearer <jeton portail>` : le jeton `access_token` du portail TITAN de
   l'utilisateur connecté à Cockpit, relayé tel quel. Asker en construit la session avec les mêmes
   vérifications que pour sa session cookie (signature, expiration, révocation partagée). Toute
   création se fait au nom de cet utilisateur : il est l'hôte des visites ; ses droits Asker
   s'appliquent (accès visiteurs, sites permis). Sans droit : 403 `INTERDIT`.
2. `X-Cockpit-Cle: <secret>` : secret partagé, 32 caractères min., comparé en temps constant.
   Asker `ASKER_PONT_SECRET_COCKPIT`, Cockpit `COCKPIT_PONT_SECRET_ASKER` (même valeur). Absent
   ou trop court côté Asker : 503 `INDISPONIBLE` ; faux : 401 `NON_AUTHENTIFIE`.

Exception : la route de lecture d'état (3) accepte le secret **seul** (sans jeton portail), pour
l'actualisation automatique de Cockpit, et ne renvoie que des visites créées par Cockpit.

Ni le secret ni le jeton ne sont jamais journalisés. Pas de CSRF sur ces routes côté Asker (appel
serveur à serveur authentifié par le secret, déclaré dans `routesPubliques.ts` avec justification).

## Routes Asker (préfixe `/api/v2/visiteurs/cockpit`)

Erreurs au format Asker `{ "erreur": { "code", "message", "details"? } }` (401, 403, 404, 409, 422, 429, 503).

### 1. `GET /referentiel`

Ce que l'utilisateur peut choisir pour configurer les créneaux dans Cockpit (ses sites permis,
actifs seulement) :

```json
{ "sites": [{ "id": "…", "nom": "…" }],
  "postes": [{ "id": "…", "siteId": "…", "nom": "…", "parDefaut": true }],
  "lieux": [{ "id": "…", "siteId": "…", "nom": "…",
              "parkings": [{ "cle": "…", "nom": "…" }], "parkingParDefaut": "…" | null }] }
```

### 2. `PUT /visites/{reference}`

`reference` : `[a-z0-9:_-]{1,80}`, fournie par Cockpit (`<campagne>:<id du créneau>`, ex.
`pcorg-2026-12:c1a2b3c`). Synchronisation idempotente d'une visite (un créneau = une visite) :

```json
{ "siteId": "…", "posteIds": ["…"], "lieuId": "…" | null, "parkingCle": "…" | null,
  "du": "2026-12-12", "de": "08:30", "a": "12:30", "motAccueil": "…" | null,
  "visiteurs": [{ "reference": "<id candidat Cockpit>", "prenom": "…", "nom": "…",
                  "email": "…", "telephone": "…" | null }] }
```

- Pas de visite pour cette `reference` : création (`creerVisite`, hôte = utilisateur du jeton),
  type ponctuelle, **sans aucun e-mail ni SMS Asker**, au-delà de 20 visiteurs par ajout.
- Visite existante : mise à jour des paramètres modifiables (site, postes, lieu, parking, horaires,
  mot d'accueil) selon les règles d'Asker ; ajout des visiteurs absents (sans e-mail) ; retrait
  (`retirerParticipant`) de ceux qui ne sont plus dans la liste ; un visiteur déjà présent garde son
  lien et son QR (ses nom / e-mail / téléphone sont mis à jour s'ils changent).
- `visiteurs` peut être vide (tous retirés). 200 visiteurs max par visite.
- Le lien `/v` est reconstruit à chaque appel (`lienVisiteur`, `ASKER_URL_PUBLIQUE`).

Réponse 200 :

```json
{ "visiteId": "…", "statut": "planifiee" | "a_valider" | "…",
  "visiteurs": [{ "reference": "…", "participationId": "…", "lien": "https://…/v#…",
                  "etat": "invitee" | "prete" | "sur_site" | "sortie" | "desistee" | "retiree" | "…" }] }
```

`statut: "a_valider"` (période de validation ou liste noire d'Asker) : les liens sont rendus mais
le QR n'est pas utilisable tant que la visite n'est pas validée dans Asker ; Cockpit l'affiche.

### 3. `GET /visites/{reference}`

État courant, même forme que la réponse de 2, sans modifier quoi que ce soit. 404 si aucune
visite Cockpit pour cette référence.

### 4. `GET /etats?references=r1,r2,…` (50 références max)

État de plusieurs visites en un appel (actualisation automatique de Cockpit, toutes les 3 min) :
`{ "visites": { "<reference>": { "visiteId", "statut", "visiteurs": [{ "reference", "etat", "maj" }] } } }`
(sans les liens). Références inconnues : absentes de la réponse.

## Correspondance d'états (Cockpit)

| Asker `etat` | Cockpit (`candidats.asker.etat`, affiché) |
|---|---|
| `invitee` | Laissez-passer envoyé (pas encore préparé) |
| `prete` | Confirmé (préparation faite, QR débloqué) |
| `sur_site` / `sortie` | Arrivé |
| `desistee` | Désisté (alerte : premier complémentaire de réserve du créneau) |
| `retiree` | Retiré par Cockpit |
| `refoulee` / `absente` | Refoulé / Absent |

## Données stockées

- Asker : `referenceExterne` (+ `sourceExterne: "cockpit"`) sur la visite et sur chaque participation,
  index unique (source, référence).
- Cockpit : sur le candidat, `asker: { reference_visite, participation_id, lien, etat, statut_visite, maj }` ;
  sur le créneau, `asker: { site_id, poste_ids, lieu_id, parking_cle }` et ses horaires `du`, `de`, `a`.
