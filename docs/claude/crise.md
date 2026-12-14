<!-- Extrait de CLAUDE.md (racine du repo). Charge a la demande. -->

## Exercices de crise : deplaces vers Cerebro

Les exercices de crise ne sont plus dans Cockpit. Ils vivent dans **Cerebro** (module « Exercices de crise »,
`https://formation.lemans.org/crise`, depot `framboises/cerebro`, conception
`docs/superpowers/specs/2026-12-13-exercices-crise-design.md`, mise en service
`docs/exploitation/mise-en-service-crise.md`) : console d'animation, poste joueur, main courante, teles des afficheurs
du portail par role d'ecran, RETEX et exports. L'exercice GP Motos 2026 y a ete repris par
`scripts/exploitation/importer-crise-gpmotos.ts` (cote Cerebro), a partir de l'ancien dossier `crise/gpmotos2026`.

### Ce qui reste dans Cockpit

- `crise_redirection.py` (blueprint `crise_redirection_bp`, enregistre dans `app.py`) : `/crise`, `/crise/` et tout
  `/crise/<chemin>` repondent **302** vers la page `/crise` de Cerebro, sans reprendre le chemin ni la requete (les
  anciennes adresses `gpmotos2026/master.html`, `livefeed.html`... n'ont pas d'equivalent, et recopier la requete
  ferait une redirection ouverte). `Cache-Control: no-store`, aucune authentification, aucun cookie, aucune base.
- Variable `COCKPIT_CEREBRO_CRISE_URL` : adresse absolue http(s) de la page `/crise` de Cerebro (defaut
  `https://formation.lemans.org/crise`). Valeur invalide (autre schema, sans hote, identifiants, fragment, espace ou
  guillemet) = defaut, avec un avertissement au demarrage.
- Test : `tests/test_crise_redirection.py` (n'importe pas `app.py`, qui ecrit en base a l'import).
- `scripts/export_crise_collections.py` : export JSON en LECTURE SEULE des collections `crise_*` de l'ancien outil
  (`crise_config`, `crise_auth_attempts`, `crise_livefeed_state`, `crise_livefeed_audit`), a faire AVANT leur
  suppression (`--compter` : effectifs seuls, rien n'est ecrit ; `--dossier <vide ou absent>` : un fichier
  `<collection>.jsonl` en JSON etendu canonique par collection + `manifeste.json` avec effectifs et sha256).

### Ce qui a ete retire

`crise_auth.py` (PIN animateur, JWT `crise_session`, anti-bruteforce, live feed), `templates/crise_auth.html`,
`scripts/init_crise_pin.py`, le catch-all statique `crise_bp` d'`app.py`, les dossiers `crise/` et
`crise.backup-2026-04-29/`, et les variables `CRISE_JWT_SECRET`, `CRISE_JWT_TTL_HOURS`,
`CRISE_PIN_LOCKOUT_THRESHOLD`, `CRISE_PIN_LOCKOUT_WINDOW_MIN`, `CRISE_PIN_LOCKOUT_DURATION_MIN` (plus lues : les retirer
de l'environnement du compte du service APRES le deploiement de cette version, jamais avant, l'ancienne version
refusant de demarrer en production sans `CRISE_JWT_SECRET`). Les collections `crise_*` de `titan` ne sont plus lues
ni ecrites ; on les supprime apres l'export, sur accord du proprietaire. L'historique git garde l'ancien code.

### Pieges

- Ne pas recreer de route sous `/crise` dans Cockpit : tout le prefixe appartient a la redirection.
- L'import GP Motos de Cerebro lit `crise/gpmotos2026` sur le disque de Cockpit : il doit etre fait AVANT de
  deployer cette version (qui retire le dossier du depot, donc du disque au `git checkout`).
