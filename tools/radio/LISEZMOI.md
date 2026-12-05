# Traitement radio d'une épreuve (Mac Studio)

Tout se calcule sur le Mac, en local et gratuitement. Cockpit ne fait qu'importer le lot produit.
Conception : `docs/superpowers/specs/2026-12-05-radio-retex-pipeline-design.md`.

## Avant de lancer

1. Restaurer la dernière sauvegarde de prod dans `titan_dev` : les fiches de main courante y sont lues.
2. Environnement (une seule fois) :
   ```
   python3 -m venv ~/venvs/radio
   ~/venvs/radio/bin/pip install mlx-whisper mlx-lm pymongo flask numpy pytest
   ```
   `ffmpeg` doit être installé (`brew install ffmpeg`).

## Lancer

Depuis la racine du dépôt cockpit :

```
~/venvs/radio/bin/python -m tools.radio.traiter ~/Downloads/Recordings.zip --epreuve "24H CAMIONS" --annee 2026
```

- Le nom d'épreuve est celui de Cockpit (champ `event` des fiches).
- La transcription peut prendre plusieurs heures. **Relancer la même commande reprend là où elle s'est arrêtée.**
- `--jusqua inventaire|transcription|lexique|rattachement` s'arrête après une étape.
- `--transcription-existante FICHIER.jsonl` reprend une transcription déjà faite.

## Ce qui est produit

Le dossier de travail est `~/RadioTraitements/<EPREUVE>_<ANNEE>/`. Il est hors Dropbox, parce que les WAV pèsent plusieurs Go.

| Fichier | Contenu |
|---|---|
| `inventaire.jsonl` | un enregistrement par ligne : canal, date, heure, émetteur, durée, niveau |
| `transcription.jsonl` | texte brut, statut `ok` / `douteux` / `silence` |
| `transcription_corrigee.jsonl` | texte corrigé par le lexique |
| `termes_nouveaux.json` | sigles inconnus à relire si vous le souhaitez : le traitement continue sans |
| `croisement_fiches.json` | pour chaque fiche, les messages proches et si elle est rattachée |
| `comptage_rattachement.json` | fiches rattachées / total, échanges, délai médian entre l'appel et la fiche |
| `lot_radio_<EPREUVE>_<ANNEE>.zip` | **le lot à importer dans Cockpit** |

## Règles

- **MED SPEC** n'entre jamais dans le lot : un contrôle bloquant arrête le traitement s'il en trouve. Seuls des agrégats MED SPEC sortiront, lors d'une étape ultérieure.
- Les voix sont conservées **3 ans** après l'épreuve. Le manifeste du lot porte la date d'échéance (`expire_le`).
- Le lexique (`tools/radio/lexique.json`) s'enrichit d'épreuve en épreuve. On écrit « PC Org », jamais « PC Orga ».
