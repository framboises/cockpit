# Radio dans Cockpit : import, purge, droits, page Radio, RETEX - Plan de réalisation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** importer le lot radio du Mac (zip v1/v2/v3), le conserver 3 ans puis le purger, l'afficher dans une page Radio par épreuve et enrichir le RETEX de fin d'édition avec des textes expurgés.

**Architecture:** un module pur `radio_lot.py` lit et vérifie le zip, simule et applique l'import (partagé par la page admin et le script CLI). `radio_admin.py` porte la page d'import (envoi par morceaux, job de fond). `radio_page.py` porte la page Radio manager et ses API. `radio_retex.py` construit le bloc RETEX (expurgé) et purge la section radio des RETEX enregistrés ; `scripts/radio_purge.py` purge à échéance.

**Tech Stack:** Flask (blueprints), pymongo, zipfile/hashlib (stdlib), Jinja2, JS vanilla, Chart.js, pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-radio-cockpit-import-page-retex-design.md` ; format : `../radio/CONTRAT_LOT.md`.

## Global Constraints

- Jamais de guillemets typographiques dans le code (Python, JS, CSS, HTML).
- Aucun échange, texte ou audio MED SPEC dans Cockpit : lot **refusé** à l'import, refus au service (`pcorg_radio.channel_excluded`).
- Jamais de `texte` / `texte_corrige` vers Claude ; seuls les champs `*_expurge` des fichiers marqués `manifest.expurge[fichier] == true`, puis `scrub()`.
- Donnée absente du lot = « indisponible », jamais zéro. SEC EVENTS (`piste: true`) jamais présenté comme saturation. Textes du modèle local = « proposition du modèle local ».
- Rien n'est supprimé à l'import (sauf remplacement des liens `source == "auto"` des fiches présentes dans le lot) ; seule la purge supprime.
- `expire_at` = minuit Paris du lendemain de `expire_le`, en UTC aware (`"2029-09-27"` -> `2029-09-27T22:00:00+00:00`).
- Versions de lot acceptées : 1, 2, 3. Fichiers d'analyse : `analyses.json`, `formation.json`, `anticipation.json`, `memoire.json`, `medspec_agregats.json`, `retex_radio.json`. Un fichier d'analyse > 15 Mo : lot refusé. Taille décompressée totale > 2 Go : lot refusé.
- Envoi par morceaux de 8 Mo ; zip déposé sous `uploads/radio_lots/` (gitignoré), supprimé après application ou abandon, balayé au-delà de 24 h.
- Droits : `/admin/radio` admin ; `/radio` + `/api/radio/*` manager (entrée `PAGE_REGISTRY`) ; audio/texte d'un échange rattaché : user + catégorie d'une fiche liée ; sans fiche : manager (`"manager" in request.user_payload["roles"]`).
- Écritures fiches : garde `cockpit_rev`, `$inc bounce_rev`.
- Commits directement sur `main`, message terminé par les lignes `Co-Authored-By` / `Claude-Session` de la session.
- Après modification de code : `graphify update .` (depuis `TITAN/`).

## Review Focus

1. Lot réimporté identique : aucune nouvelle écriture visible (compteurs à 0 nouveaux), pas de doublon d'analyse `courant` -> test `test_apply_twice_is_idempotent` (Task 3).
2. Envoi interrompu puis repris / morceau dans le désordre : le zip réassemblé doit être refusé si son sha256 diffère de celui annoncé -> test `test_assemble_rejects_wrong_sha` (Task 4).
3. Fiche modifiée par un opérateur pendant l'application : lien non écrit, signalé dans le rapport (pas d'écrasement) -> test `test_apply_skips_fiche_changed_meanwhile` (Task 3).
4. RETEX généré avant la purge puis purgé : la page HTML s'affiche sans erreur avec « données radio purgées le ... » -> test `test_render_purged_radio_section` (Task 8).
5. Lot v2 (non expurgé) : le prompt RETEX ne contient aucun texte radio, seulement des chiffres -> test `test_block_radio_v2_sends_numbers_only` (Task 8).

---

### Task 0: Nettoyage et environnement de tests

**Files:**
- Delete: `tools/` (tout), `tests/test_radio_traitement.py`
- Modify: `.gitignore` (ajouter `uploads/radio_lots/`)

- [ ] **Step 1:** `git rm -r tools tests/test_radio_traitement.py` puis supprimer les `__pycache__` restants de `tools/`.
- [ ] **Step 2:** Créer le venv de tests : `python3 -m venv ~/venvs/cockpit-tests && ~/venvs/cockpit-tests/bin/pip install -r requirements.txt pytest`. Si une dépendance échoue sous Python 3.14 (numpy/pandas/firebase), installer au minimum `pytest pymongo flask flask-wtf flask-cors pyjwt cryptography` et noter les suites non lançables.
- [ ] **Step 3:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_pcorg_radio.py tests/test_edition_retex.py -q`. Expected: PASS (référence avant changements ; noter tout échec préexistant).
- [ ] **Step 4:** Mettre à jour la mémoire `reference_tests_venv.md` avec la commande réelle.
- [ ] **Step 5:** Commit `chore(radio): retire la copie du traitement radio (vit dans TITAN/radio)`.

### Task 1: Contrat v3 (dépôt radio) et prévenance

**Files:**
- Modify: `../radio/CONTRAT_LOT.md` (nouvelle section « Version 3 : textes expurgés »)

- [ ] **Step 1:** Ajouter la section v3 en reprenant mot pour mot la section « Évolution du contrat (version 3) » de la spec : `"version": 3`, `manifest.expurge = {fichier: bool}`, frères `X_expurge` pour la liste de champs donnée, `lieux` en clair, Cockpit accepte 1/2/3, rien vers Claude sans marque.
- [ ] **Step 2:** Ne **pas** commiter dans le dépôt radio (il appartient à l'autre session) ; laisser le fichier modifié.
- [ ] **Step 3:** Prévenir la session radio : `ListAgents`, puis `SendMessage` à la session du dépôt `TITAN/radio` (résumé : contrat v3 ajouté, champs `_expurge`, Cockpit accepte v2 sans envoi à Claude). Si aucune session n'est joignable, le dire à l'utilisateur avec le texte du message à transmettre.

### Task 2: `radio_lot.py` - lecture et vérification du zip

**Files:**
- Create: `radio_lot.py`
- Test: `tests/test_radio_lot.py` (fabrique de zips de test `make_lot(tmp_path, **overrides)` dans le fichier)

**Interfaces:**
- Consumes: `pcorg_radio.channel_excluded(name)`, `pcorg_radio.TX_ID_RE`, `pcorg_radio.MAX_LINKS`.
- Produces:
  - `ANALYSIS_FILES: tuple[str, ...]` (les 6 noms), `SUPPORTED_VERSIONS = (1, 2, 3)`, `MAX_ANALYSIS_BYTES = 15 * 1024 * 1024`, `MAX_UNCOMPRESSED = 2 * 1024 ** 3`.
  - `class LotError(Exception)` avec `.code: str`, `.detail: str`.
  - `expire_at_from(expire_le: str) -> datetime` (UTC aware).
  - `open_lot(zip_path: str, now: datetime | None = None) -> dict` qui renvoie `{"lot_id": sha256_zip, "manifest": dict, "version": int, "event": str, "year": int, "expire_at": datetime, "transmissions": {tx_id: doc}, "liens": {fiche_id: [link]}, "analyses": {fichier: data}, "expurge": {fichier: bool}, "audio": {rel_path: zip_member_name}, "zip_path": str}`. Chaque doc de transmission : champs `canal, date, heure, radio_id, duree, texte, texte_corrige, audio, event, year, rattache_fiche` (défaut `True`).
  - Codes `LotError` : `manifeste_absent`, `manifeste_invalide`, `version_non_supportee`, `fichier_absent`, `empreinte_fausse`, `fichier_non_liste`, `chemin_dangereux`, `archive_trop_grosse`, `analyse_trop_grosse`, `medspec_refuse`, `audio_manquant`, `epreuve_incoherente`, `identifiant_invalide`, `lot_expire`.

- [ ] **Step 1: Write the failing tests**

```python
def test_expire_at_is_next_paris_midnight_in_utc():
    assert L.expire_at_from("2029-09-27") == datetime(2029, 9, 27, 22, 0, tzinfo=timezone.utc)
    assert L.expire_at_from("2029-01-15") == datetime(2029, 1, 15, 23, 0, tzinfo=timezone.utc)

def test_open_valid_v2_lot(tmp_path):
    lot = L.open_lot(make_lot(tmp_path))
    assert lot["version"] == 2 and lot["event"] == "24H CAMIONS" and lot["year"] == 2026
    assert set(lot["analyses"]) == {"analyses.json", "retex_radio.json"}
    assert lot["transmissions"]["rc26-0123456789abcdef"]["rattache_fiche"] is True
    assert lot["expurge"] == {"analyses.json": False, "retex_radio.json": False}

@pytest.mark.parametrize("override,code", [
    ({"drop": "manifest.json"}, "manifeste_absent"),
    ({"manifest": {"version": 9}}, "version_non_supportee"),
    ({"corrupt": "liens.json"}, "empreinte_fausse"),
    ({"extra": {"notes.txt": b"x"}}, "fichier_non_liste"),
    ({"extra": {"../evil.mp3": b"x"}}, "chemin_dangereux"),
    ({"tx": [{"canal": "MED SPEC"}]}, "medspec_refuse"),
    ({"extra": {"audio/24H_CAMIONS/2026/MED_SPEC/rc26-aaaaaaaaaaaaaaaa.mp3": b"x"}}, "medspec_refuse"),
    ({"drop_audio": True}, "audio_manquant"),
    ({"tx": [{"event": "24H MOTOS"}]}, "epreuve_incoherente"),
    ({"manifest": {"expire_le": "2020-01-01"}}, "lot_expire"),
])
def test_open_rejects(tmp_path, override, code):
    with pytest.raises(L.LotError) as e:
        L.open_lot(make_lot(tmp_path, **override))
    assert e.value.code == code

def test_v3_expurge_flags(tmp_path):
    lot = L.open_lot(make_lot(tmp_path, manifest={"version": 3, "expurge": {"retex_radio.json": True}}))
    assert lot["expurge"]["retex_radio.json"] is True and lot["expurge"]["analyses.json"] is False
```

`make_lot` écrit un zip v2 minimal : manifeste (`epreuve "24H CAMIONS"`, `annee 2026`, `expire_le "2029-09-27"`, `fichiers` avec les sha256 réels), 2 échanges `rc26-0123456789abcdef` (SUD EST) et `rc26-fedcba9876543210` (FLUX, `rattache_fiche: false`), `liens.json` `{"f1": [{"tx_id": "rc26-0123456789abcdef", "score": 1.4, "ecart_min": -3.0}]}`, les 2 mp3 factices, `analyses.json` et `retex_radio.json` minimaux. Les overrides `tx` fusionnent dans le premier échange.

- [ ] **Step 2:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_radio_lot.py -q`. Expected: FAIL (`ModuleNotFoundError: radio_lot`).
- [ ] **Step 3:** Implémenter dans `radio_lot.py`. sha256 en flux par blocs de 1 Mo ; contrôle des noms (pas de `/` initial, pas de `..`, pas de `\`) **avant** toute lecture ; somme des `file_size` comparée à `MAX_UNCOMPRESSED` ; fichiers de données autorisés = `manifest.json` + clés de `fichiers` + `audio/**` ; segment de canal d'un chemin audio testé par `channel_excluded` (en remplaçant `_` par espace) ; `expurge` = `manifest.get("expurge", {})` restreint aux analyses présentes, `False` par défaut et toujours `False` si version < 3.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat(radio): lecture et verification du lot radio (radio_lot.open_lot)`.

### Task 3: `radio_lot.py` - simulation, application, script CLI

**Files:**
- Modify: `radio_lot.py`
- Modify: `scripts/import_radio_transmissions.py` (devient une enveloppe : argument zip, `--apply`, `--db`, `--mongo`)
- Test: `tests/test_radio_lot_apply.py` (MongoDB local, base `titan_test_radio`, fixture qui la vide ; `pytest.skip` si Mongo injoignable en 1 s)

**Interfaces:**
- Consumes: `open_lot`, `LotError` (Task 2) ; `pcorg_radio.safe_audio_path`.
- Produces:
  - `simulate(db, lot: dict, audio_root: str | None) -> dict` : `{"event", "year", "version", "periode", "expire_at", "echanges": {"total", "rattaches", "cites_seulement", "nouveaux"}, "fiches": {"dans_lot", "trouvees", "introuvables": [ids<=20], "nb_introuvables"}, "liens": {"a_ecrire", "ecartes"}, "audio": {"total", "nouveaux", "deja_presents"}, "analyses": {fichier: "presente"|"indisponible"}, "expurge": {fichier: bool}, "medspec_verifiee": bool|None, "sans_echeance": int, "comptage": manifest["comptage"]}`. `sans_echeance` = nombre d'échanges `radio_transmissions` sans `expire_at`, toutes épreuves.
  - `apply(db, lot: dict, audio_root: str, by: str, now: datetime | None = None) -> dict` : rapport `{"audio_copies", "echanges_ecrits", "fiches_ecrites", "fiches_non_ecrites": [ids], "analyses_inserees", "echeance_rattrapee"}`. Lève `LotError("audio_non_configure")` si `audio_root` est vide.
  - Collections : `radio_transmissions` (+ `rattache_fiche`, `expire_at`, `lot_id`, `imported_at`), `radio_analyses` (`{event, year, fichier, version_lot, lot_id, data, expurge, imported_at, expire_at, courant}`), `radio_lots` (`_id = lot_id`, `event, year, version, manifest, simulation, imported_at, imported_by, expire_at`).

- [ ] **Step 1: Write the failing tests**

```python
def test_apply_writes_everything(db, lot, audio_root):
    rep = L.apply(db, lot, audio_root, by="admin@test")
    assert rep["echanges_ecrits"] == 2 and rep["fiches_ecrites"] == 1 and rep["analyses_inserees"] == 2
    tx = db.radio_transmissions.find_one({"_id": "rc26-0123456789abcdef"})
    assert tx["expire_at"] == datetime(2029, 9, 27, 22, 0)  # pymongo rend naif UTC
    assert tx["lot_id"] == lot["lot_id"]
    assert os.path.isfile(os.path.join(audio_root, tx["audio"]))
    f1 = db.pcorg.find_one({"_id": "f1"})
    assert f1["radio_links"][0]["source"] == "auto" and f1["bounce_rev"] == 1
    assert db.radio_analyses.count_documents({"courant": True}) == 2
    assert db.radio_lots.count_documents({}) == 1

def test_apply_twice_is_idempotent(db, lot, audio_root):
    L.apply(db, lot, audio_root, by="a"); rep = L.apply(db, lot, audio_root, by="a")
    assert rep["audio_copies"] == 0
    assert db.radio_transmissions.count_documents({}) == 2
    assert db.radio_analyses.count_documents({"courant": True}) == 2

def test_new_lot_replaces_auto_links_keeps_others(db, lot, audio_root):
    db.pcorg.update_one({"_id": "f1"}, {"$set": {"radio_links": [{"tx_id": "rc26-x", "source": "manuel"}]}})
    L.apply(db, lot, audio_root, by="a")
    sources = [l["source"] for l in db.pcorg.find_one({"_id": "f1"})["radio_links"]]
    assert sorted(sources) == ["auto", "manuel"]

def test_apply_skips_fiche_changed_meanwhile(db, lot, audio_root, monkeypatch):
    # cockpit_rev change entre la lecture et l'ecriture
    ...  # monkeypatch d'un hook L._before_fiche_write pour incrementer cockpit_rev
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["fiches_non_ecrites"] == ["f1"]

def test_apply_backfills_expire_at_of_same_event(db, lot, audio_root):
    db.radio_transmissions.insert_one({"_id": "rc26-old0000000000000", "event": "24H CAMIONS", "year": 2026})
    rep = L.apply(db, lot, audio_root, by="a")
    assert rep["echeance_rattrapee"] == 1

def test_simulate_counts_without_writing(db, lot, audio_root):
    sim = L.simulate(db, lot, audio_root)
    assert sim["fiches"]["trouvees"] == 1 and sim["analyses"]["memoire.json"] == "indisponible"
    assert db.radio_transmissions.count_documents({}) == 0
```

La fixture `db` insère la fiche `{"_id": "f1", "category": "PCO.Securite", "cockpit_rev": 3}`.

- [ ] **Step 2:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_radio_lot_apply.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implémenter `simulate` et `apply` (ordre : audio -> échanges -> liens fiches -> analyses -> `radio_lots`). Audio : copie depuis le zip vers `safe_audio_path(audio_root, rel)` (dossiers créés), gardé si même taille. Liens : nouvelle liste = liens non `auto` existants + nouveaux `auto` (tri par `ecart_min`, borne `MAX_LINKS`), `UpdateOne({"_id", "cockpit_rev": lu}, {"$set": {"radio_links", "radio_links_at"}, "$inc": {"bounce_rev": 1}})` ; une fiche non modifiée par la garde va dans `fiches_non_ecrites`. Hook `_before_fiche_write(db, fiche_id)` vide (pour le test). Échéance : `update_many({"event", "year"}, {"$set": {"expire_at"}})` sur `radio_transmissions` et `radio_analyses` de l'épreuve, `echeance_rattrapee` = nombre d'échanges qui n'en avaient pas. Analyses : `update_many({"event","year","fichier", "courant": True}, {"$set": {"courant": False}})` seulement si le `lot_id` diffère, puis insertion. Index : `expire_at` sur `radio_transmissions`, `(event, year, fichier, courant)` sur `radio_analyses`.
- [ ] **Step 4:** Réécrire `scripts/import_radio_transmissions.py` sur `open_lot` / `simulate` / `apply` (affichage lisible du dict de simulation ; `LotError` -> message + code de sortie 2).
- [ ] **Step 5:** Run the tests. Expected: PASS.
- [ ] **Step 6:** Commit `feat(radio): simulation et application du lot (liens auto, echeance, analyses versionnees), script CLI sur zip`.

### Task 4: Page d'import `/admin/radio`

**Files:**
- Create: `radio_admin.py` (blueprint `radio_admin_bp`), `templates/admin_radio.html`, `static/js/admin_radio.js`
- Modify: `app.py` (import + `register_blueprint`, entrée `ADMIN_PAGE_REGISTRY` `{"id": "radio_import", "label": "Import radio", "icon": "graphic_eq", "paths": ["/admin/radio", "/api/admin/radio"]}`)
- Test: `tests/test_radio_admin.py`

**Interfaces:**
- Consumes: `radio_lot.open_lot / simulate / apply / LotError`, `pcorg_radio.audio_root()`.
- Produces (routes admin, CSRF actif sur les POST) :
  - `GET /admin/radio` : page.
  - `POST /api/admin/radio/upload/start` `{taille: int, sha256: str, nom: str}` -> `{token}` (refus si `taille` > 4 Go ou nom non `.zip`).
  - `POST /api/admin/radio/upload/<token>/chunk?index=N` corps binaire <= 8 Mo -> `{recus: int}`.
  - `POST /api/admin/radio/upload/<token>/finish` -> lance le job (réassemblage, sha256, `open_lot`, `simulate`) -> `{job}`.
  - `GET /api/admin/radio/job/<job>` -> `{statut: "en_cours"|"pret"|"erreur"|"applique", simulation?, erreur?: {code, detail}, rapport?}`.
  - `POST /api/admin/radio/job/<job>/apply` et `POST /api/admin/radio/job/<job>/abandon` (supprime le zip).
  - `GET /api/admin/radio/lots` -> liste `radio_lots` (sans `manifest.comptage` détaillé) + `sans_echeance`.
  - Fonctions pures testables : `assemble(token_dir: str, expected_sha: str, nb_chunks: int) -> str` (chemin du zip, `LotError("envoi_incomplet"|"empreinte_envoi")`), `sweep(dir: str, max_age_s: int = 86400, now: float | None = None) -> int`.

- [ ] **Step 1: Write the failing tests**

```python
def test_assemble_in_index_order(tmp_path): ...  # chunks 1 puis 0 ecrits -> zip = b"ab"
def test_assemble_rejects_missing_chunk(tmp_path): ...  # code "envoi_incomplet"
def test_assemble_rejects_wrong_sha(tmp_path): ...  # code "empreinte_envoi"
def test_sweep_removes_older_than_24h(tmp_path): ...  # os.utime a -25 h -> supprime, -1 h -> garde
```

- [ ] **Step 2:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_radio_admin.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implémenter `radio_admin.py`. Morceaux écrits `uploads/radio_lots/<token>/<index:05d>.part` ; jobs en mémoire (dict + verrou, TTL 24 h, 3 jobs max) ; job dans un thread (`open_lot` lit un zip de 160 Mo en plusieurs secondes) ; `apply` aussi en thread, `imported_by` = e-mail du jeton ; zip supprimé après `apply` / `abandon` / erreur ; `sweep` appelé à chaque `start`. Décorateurs via import tardif d'`app.role_required("admin")` comme `pcorg_radio._role_required`.
- [ ] **Step 4:** Page : dépôt (sha256 du fichier calculé côté navigateur avec `crypto.subtle.digest` par tranches n'est pas possible en flux : calculer sur le fichier entier via `arrayBuffer()` ; au-delà de 1 Go, envoyer `sha256: ""` et le serveur saute la comparaison d'envoi, `open_lot` vérifiant de toute façon les empreintes internes), barre de progression, tableau de simulation (analyses absentes en « indisponible », expurgation par fichier, MED SPEC « non vérifiés »), boutons Appliquer / Abandonner, liste des lots importés, encart « N échanges sans échéance » s'il y en a. Charte : pages admin existantes (`style.css`).
- [ ] **Step 5:** Run the tests. Expected: PASS. Puis `python -m py_compile app.py radio_admin.py`.
- [ ] **Step 6:** Commit `feat(radio): page d'import /admin/radio (envoi par morceaux, simulation, application)`.

### Task 5: Droits audio et API de la page Radio

**Files:**
- Modify: `pcorg_radio.py` (route audio : fiche lisible **ou** manager)
- Create: `radio_page.py` (blueprint `radio_page_bp`)
- Modify: `app.py` (register, entrée `PAGE_REGISTRY` `{"id": "radio", "label": "Radio", "icon": "graphic_eq", "role": "manager", "paths": ["/radio", "/api/radio"]}`)
- Test: `tests/test_pcorg_radio.py` (étendre), `tests/test_radio_page.py`

**Interfaces:**
- Produces:
  - `pcorg_radio.can_read_tx(db, payload: dict, tx_id: str) -> bool` : vrai si une fiche liée est lisible (`_cat_allowed`) ou si `"manager" in payload.get("roles", [])` ; toujours faux pour un canal MED SPEC.
  - `GET /radio` (manager) : page.
  - `GET /api/radio/editions` -> `[{event, year, importe_le, expire_at}]` (couples ayant des `radio_analyses` courantes).
  - `GET /api/radio/edition?event=&year=` -> `{lot: {...manifest comptage, imported_at, expire_at}, analyses: {fichier: data | null}}` (null = indisponible).
  - `GET /api/radio/echanges?ids=a,b,...` (<= 50 ids) -> `[{id, canal, date, heure, radio_id, duree, texte, audio: bool, rattache_fiche}]`, MED SPEC filtré.
  - Fonction pure `edition_view(analyses_docs: list[dict], lot_doc: dict | None) -> dict` (réponse de `/api/radio/edition`).

- [ ] **Step 1: Write the failing tests**

```python
def test_can_read_tx_linked_fiche_user(): ...      # user + categorie lisible -> True
def test_can_read_tx_unlinked_requires_manager(): ...  # user -> False, roles ["user","manager"] -> True
def test_can_read_tx_medspec_always_false(): ...   # manager + canal "MED SPEC" -> False
def test_edition_view_missing_file_is_null():
    v = RP.edition_view([{"fichier": "analyses.json", "data": {"x": 1}}], None)
    assert v["analyses"]["analyses.json"] == {"x": 1}
    assert v["analyses"]["medspec_agregats.json"] is None and v["lot"] is None
```

(MemDb des tests existants, `tests/test_situation_briefing.py`, étendue si `find(...).limit` manque.)

- [ ] **Step 2:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_pcorg_radio.py tests/test_radio_page.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implémenter `can_read_tx` et l'utiliser dans `radio_audio` ; implémenter `radio_page.py`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat(radio): audio des echanges sans fiche reserve aux managers, API de la page Radio`.

### Task 6: Page Radio (front)

**Files:**
- Create: `templates/radio.html`, `static/js/radio.js`, `static/css/radio.css`

**Interfaces:**
- Consumes: les 3 API de Task 5, route audio `/api/pcorg/radio/audio/<tx_id>`.

- [ ] **Step 1:** Template : sélecteur d'épreuve, bandeau (fiches couvertes / total, échanges, délai médian radio -> fiche, import, échéance), frise Chart.js (`frise.serie` : messages, messages piste en série distincte, signaux de saturation, fiches, sans fiche ; retard Waze si `waze_disponible`), charge par canal (groupe « Piste » séparé pour `piste: true`, couleur neutre), onglets Sans fiche (filtres nature / gravité) / Saturations / Délais / Procédures (écarts + statut, lecture seule) / Temps forts, bloc Secours (chiffres `medspec_agregats`, badge « non vérifiés » si `precision.verifiee` faux).
- [ ] **Step 2:** Comportements : un fichier `null` affiche « indisponible » dans son bloc ; tout texte `resume` / `titre` / `synthese` / `proposition` porte le libellé « proposition du modèle local » ; clic sur une ligne qui a des `tx_ids` -> panneau d'extraits (`/api/radio/echanges`, lecteur `<audio preload="none">`). Durées en `min s`. Pas de guillemets typographiques.
- [ ] **Step 3:** Vérifier en local : `CODING=true python app.py`, ouvrir `/radio?event=24H%20CAMIONS&year=2026` sur `titan_dev` après l'import de Task 9 (ou un import du lot réel via le script) ; aucun message d'erreur en console ; SEC EVENTS dans le groupe piste.
- [ ] **Step 4:** Commit `feat(radio): page Radio par epreuve`.

### Task 7: Purge à échéance

**Files:**
- Create: `scripts/radio_purge.py`
- Create: `radio_retex.py` (partie purge ; la partie bloc vient en Task 8)
- Test: `tests/test_radio_purge.py` (Mongo local `titan_test_radio`, skip si absent)

**Interfaces:**
- Produces:
  - `radio_retex.purge_retex_radio(db, event: str, year: int, now: datetime) -> int` : pour chaque document `edition_retex` de l'épreuve, remplace `dataset.blocs.radio` par `{"statut": "purge", "purge_le": now}` et `section_radio` par `None` ; renvoie le nombre de documents touchés.
  - `scripts/radio_purge.py` : `purge(db, audio_root: str | None, now: datetime, apply: bool) -> dict` `{"echanges", "audio_supprimes", "fiches_nettoyees", "analyses", "lots", "retex"}` ; CLI `--apply`, `--db`, `--mongo`.

- [ ] **Step 1: Write the failing tests**

```python
def test_purge_nothing_before_expiry(db, imported, audio_root): ...  # now = 2029-09-27 21:59Z -> tout a 0
def test_purge_after_expiry_removes_all(db, imported, audio_root):
    rep = P.purge(db, audio_root, datetime(2029, 9, 27, 22, 1, tzinfo=timezone.utc), apply=True)
    assert rep["echanges"] == 2 and rep["audio_supprimes"] == 2 and rep["fiches_nettoyees"] == 1
    assert db.pcorg.find_one({"_id": "f1"})["radio_links"] == []
    assert db.radio_analyses.count_documents({}) == 0 and db.radio_lots.count_documents({}) == 0
def test_purge_dry_run_writes_nothing(db, imported, audio_root): ...
def test_purge_clears_retex_radio_section(db, imported, audio_root): ...  # edition_retex.dataset.blocs.radio.statut == "purge"
```

(`imported` = lot de test de Task 3 appliqué ; un document `edition_retex` `{event, year, dataset: {blocs: {radio: {"statut": "ok", ...}}}, section_radio: {...}}` inséré.)

- [ ] **Step 2:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_radio_purge.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implémenter : échanges `expire_at <= now` -> suppression du fichier (`safe_audio_path`), `$pull` des `radio_links.tx_id` concernés (+ `$inc bounce_rev`), suppression des échanges ; `radio_analyses` et `radio_lots` échus supprimés ; `purge_retex_radio` pour chaque (event, year) dont un lot est purgé. Journal `logging` + sortie console du rapport.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `feat(radio): purge a echeance (audio, echanges, liens, analyses, section radio des RETEX)`.

### Task 8: Bloc radio du RETEX

**Files:**
- Modify: `radio_retex.py` (bloc + filtre)
- Modify: `edition_retex.py` (`build` : bloc `radio` ; `build_prompts` : n'envoie pas `affichage` ; `generate` : stocke `section_radio` ; `render_html` : section « Radio et communications » ; `SYSTEM_PROMPT` : consignes radio)
- Test: `tests/test_radio_retex.py`, `tests/test_edition_retex.py` (étendre)

**Interfaces:**
- Consumes: collection `radio_analyses` (`courant: True`), `radio_lots`.
- Produces:
  - `radio_retex.scrub(text: str) -> str` : remplace téléphones FR (`0[1-9]` + 8 chiffres avec séparateurs optionnels, `+33`), e-mails, plaques (`AA-123-AA`, `1234 AB 72`), suites de 5 chiffres ou plus, par `[tel]`, `[email]`, `[plaque]`, `[num]`.
  - `radio_retex.block_radio(db, event: str, year: int) -> dict` : `{"version_lot", "expurge": {fichier: bool}, "chiffres": {...}, "textes": {...}, "medspec": {...} | None, "affichage": {"retex_radio": data_original | None}}` ; lève si aucune analyse courante (=> `_run_source` marque indisponible).
    - `chiffres` : charge par canal (`messages`, `parole_h`, `piste`), sans fiche par nature et par gravité + `episodes_incident` / `couverts`, saturations `par_lieu` (lieu, signaux, niveau_max, premier, dernier), délais `par_etape`, procédures (code, titre, épisodes), comptages du manifeste.
    - `textes` : uniquement si `expurge[fichier]` ; `retex_radio` : `synthese_expurge`, `points_forts_expurge`, `points_amelioration_expurge`, `recommandations_expurge`, `secours_expurge` ; `temps_forts` (10 max, `titre_expurge`, `resume_expurge`, `debut`, `fin`) ; `sans_fiche` (15 plus graves, `resume_expurge`, `nature`, `gravite`, `debut`, `lieux`). Chaque texte passé par `scrub`.
    - `medspec` : agrégats + `verifiee`, `note_expurge` scrubbée si présente.
  - `edition_retex.build_prompts` envoie le bloc `radio` **sans** la clé `affichage`.

- [ ] **Step 1: Write the failing tests**

```python
def test_scrub_masks_personal_tokens():
    s = R.scrub("Appeler 06 12 34 56 78 ou jean.dupont@aco.fr, vehicule AB-123-CD, radio 24058, porte 3")
    assert s == "Appeler [tel] ou [email], vehicule [plaque], radio [num], porte 3"

def test_block_radio_v2_sends_numbers_only(db_with_v2_analyses):
    b = R.block_radio(db_with_v2_analyses, "24H CAMIONS", 2026)
    assert b["textes"] == {} and b["chiffres"]["charge"]
    _, user = er.build_prompts({"edition": {}, "blocs": {"radio": {"statut": "ok", "data": b}}})
    assert "synthese" not in user and "affichage" not in user and "texte" not in user

def test_block_radio_v3_uses_expurge_fields_only(db_with_v3_analyses):
    b = R.block_radio(db_with_v3_analyses, "24H CAMIONS", 2026)
    dump = json.dumps({k: v for k, v in b.items() if k != "affichage"}, ensure_ascii=False)
    assert "Jean Dupont" not in dump and "[nom]" in dump

def test_block_radio_unavailable_without_analyses(): ...  # _run_source -> statut "indisponible"

def test_render_includes_mac_section_verbatim(): ...  # section_radio.synthese d'origine dans le HTML, mention "redigee par le modele local"

def test_render_purged_radio_section():
    html = er.render_html({"event": "E", "year": 2026, "dataset": {"blocs": {"radio": {"statut": "purge", "purge_le": datetime(2029, 9, 28, tzinfo=timezone.utc)}}}, "sections": {}, "section_radio": None})
    assert "donnees radio purgees le" in html.lower()
```

Fixtures : `analyses.json` réduit contenant un `resume` « Jean Dupont à la porte nord » et (v3) `resume_expurge` « [nom] à la porte nord ».

- [ ] **Step 2:** Run `~/venvs/cockpit-tests/bin/python -m pytest tests/test_radio_retex.py tests/test_edition_retex.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implémenter `scrub`, `block_radio` ; dans `edition_retex.build` ajouter `"radio": _run_source("radio", radio_retex.block_radio, db, event, year)` (pas en saison) ; `build_prompts` retire `affichage` du bloc radio ; `generate` copie `blocs.radio.data.affichage.retex_radio` dans `section_radio` du document ; `render_html` ajoute après les sections Claude un `<h2>Radio et communications</h2>` (synthèse, points forts, points d'amélioration, recommandations, secours, mention « rédigée par le modèle local, à relire »), ou « Données radio purgées le JJ/MM/AAAA » si `blocs.radio.statut == "purge"`, rien si le bloc est indisponible. `SYSTEM_PROMPT` : 3 lignes (bloc radio à utiliser dans chronologie, secours, flux et accès, alertes et réactivité, recommandations ; MED SPEC non vérifié cité comme tel ; canal piste jamais une saturation).
- [ ] **Step 4:** Run the tests. Expected: PASS (y compris les tests RETEX existants).
- [ ] **Step 5:** Commit `feat(radio): bloc radio du RETEX (chiffres + textes expurges, section du Mac telle quelle)`.

### Task 9: Documentation et essai réel

**Files:**
- Create: `docs/claude/radio.md`
- Modify: `CLAUDE.md` (ligne dans « Documentation par domaine »), `docs/claude/main-courante.md` (renvoi), `docs/deploiement/2026-12-04-radio-main-courante.md` (tâche planifiée de purge, page d'import)

- [ ] **Step 1:** Écrire `docs/claude/radio.md` : contrat (renvoi + v3), collections et champs, `expire_at`, import (page, morceaux, job, script), purge (tâche planifiée Windows quotidienne « Cockpit - Purge radio » : `python scripts\radio_purge.py --apply`), droits, page Radio, bloc RETEX et règle d'expurgation, pièges (MED SPEC, piste, indisponible ≠ zéro).
- [ ] **Step 2:** Essai réel sur `titan_dev` : `RADIO_AUDIO_ROOT=~/radio_audio_dev python scripts/import_radio_transmissions.py ~/RadioTraitements/24H_CAMIONS_2026/lot_radio_24H_CAMIONS_2026.zip` (simulation), puis `--apply`. Expected : version 2, 8 canaux, aucun refus, fiches trouvées cohérentes avec `fiches_rattachees: 60`, toutes les analyses présentes. Puis import par la page `/admin/radio` du même zip : rapport « 0 nouveaux ». Puis `/radio` affiché, puis `edition_retex.dry_run(db, "24H CAMIONS", 2026)` : bloc radio `ok`, `textes` vide (lot v2).
- [ ] **Step 3:** `cd .. && graphify update .`
- [ ] **Step 4:** Commit `docs(radio): domaine radio (import, purge, droits, page, RETEX)` et `git push origin main`.
