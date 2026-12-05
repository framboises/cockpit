"""Traitement radio sur le Mac (tools/radio) : fonctions pures, sans Whisper ni Mongo."""
import json
import os
import wave

import pytest

from tools.radio import commun, extraction, lexique, lot, rattachement, transcription

NOM = "SUD EST/2026-09-26 10_32_05 From 24058(24058) to Grp 117(117) .wav"


def test_lecture_du_nom():
    info = commun.lire_nom(NOM)
    assert info == {"canal": "SUD EST", "date": "2026-09-26", "heure": "10:32:05", "radio_id": "24058",
                    "destinataire": "Grp 117(117)"}
    assert commun.lire_nom("x.wav") is None
    assert commun.lire_nom("CANAL/notes.wav") is None


def test_identifiant_compatible_avec_le_lot_deja_importe():
    import hashlib
    base = os.path.basename(NOM)
    assert commun.tx_id(NOM, 2026) == "rc26-" + hashlib.sha1(base.encode()).hexdigest()[:16]
    assert commun.TX_ID_RE.match(commun.tx_id(NOM, 2026))


def test_conservation_trois_ans():
    assert commun.echeance_conservation("2026-09-27").isoformat() == "2029-09-27"
    assert commun.echeance_conservation("2028-02-29").isoformat() == "2031-02-28"


def test_lexique_corrige_et_ecrit_pc_org():
    corr = lexique.correcteur({"corrections": {"PCRU": "PC Org", "Orgo": "PC Org", "moto cinq": "Moto 5"}})
    assert corr("PCRU de moto cinq") == "PC Org de Moto 5"
    assert corr("PC PC Org parlez") == "PC Org parlez"
    assert corr("PCRUS reste") == "PCRUS reste"  # frontiere de mot


def test_termes_nouveaux_ignore_le_connu():
    lex = {"corrections": {"PCRU": "PC Org"}, "termes_valides": ["P7"], "glossaire": {}}
    msgs = [{"statut": "ok", "canal": "FLUX", "date": "2026-09-26", "heure": "10:00:00", "fichier": "f",
             "texte_corrige": "ZX9 et P7 vers PC Org"}] * 3
    termes = [t["terme"] for t in lexique.termes_nouveaux(msgs, lex)]
    assert termes == ["ZX9"]


def test_filtres_de_transcription():
    segs = [{"text": " Bonjour ", "no_speech_prob": 0.1, "avg_logprob": -0.3, "compression_ratio": 1.2},
            {"text": "Sous-titres", "no_speech_prob": 0.9, "avg_logprob": -0.3, "compression_ratio": 1.2}]
    assert transcription.filtrer_segments(segs) == "Bonjour"
    assert transcription.statut_texte("") == "douteux"
    assert transcription.statut_texte("字幕字幕字幕") == "douteux"


def test_mesure_wav(tmp_path):
    import numpy as np
    p = tmp_path / "a.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes((np.ones(8000) * 1000).astype("<i2").tobytes())
    assert extraction.mesurer(str(p)) == (1.0, 1000)


def _msg(canal, heure, texte, fichier):
    return {"canal": canal, "date": "2026-09-26", "heure": heure, "texte": texte, "texte_corrige": texte,
            "statut": "ok", "fichier": fichier, "radio_id": "1", "duree": 2.0}


def test_rattachement_exclut_med_spec_et_amene_la_conversation():
    msgs = [
        _msg("SUD EST", "10:20:00", "twingo grise stationnement interdit portail", "SUD EST/a.wav"),
        _msg("SUD EST", "10:21:00", "bien recu je regarde", "SUD EST/b.wav"),
        _msg("SUD EST", "10:40:00", "autre sujet", "SUD EST/c.wav"),
        _msg("MED SPEC", "10:20:30", "twingo grise stationnement interdit portail", "MED SPEC/d.wav"),
    ] + [_msg("FLUX", "08:00:00", f"bruit {i}", f"FLUX/{i}.wav") for i in range(5)]
    fiches = [{"_id": "f1", "date_local": "2026-09-26", "time_local": "10:30:00", "category": "PCO.Info",
               "text_full": "Twingo grise stationnement interdit", "content_category": {}}]
    cr = rattachement.croiser(msgs, fiches)
    liens, utilises = rattachement.choisir_liens(cr, msgs, 2026)
    assert set(liens) == {"f1"}
    canaux = {m["canal"] for m in utilises.values()}
    assert canaux == {"SUD EST"}
    fichiers = {m["fichier"] for m in utilises.values()}
    assert fichiers == {"SUD EST/a.wav", "SUD EST/b.wav"}
    c = rattachement.comptage(cr, liens, utilises)
    assert c["fiches_rattachees"] == 1 and c["fiches_sans_radio"] == 0 and c["echanges_rattaches"] == 2


def test_lot_refuse_med_spec(tmp_path):
    m = _msg("MED SPEC", "10:00:00", "x", "MED SPEC/a.wav")
    with pytest.raises(lot.LotRefuse):
        lot.construire(str(tmp_path / "lot"), "24H CAMIONS", 2026, {"rc26-0123456789abcdef": m}, {}, {},
                       str(tmp_path), ["2026-09-26"])


def test_chemin_audio_du_lot():
    assert lot.chemin_audio("24H CAMIONS", 2026, "SEC EVENTS", "rc26-ab") == "24H_CAMIONS/2026/SEC_EVENTS/rc26-ab.mp3"
