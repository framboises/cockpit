"""Bloc radio du RETEX : filtre, chiffres, textes expurges seuls, rendu."""
import json
from datetime import datetime, timezone

import pytest

import edition_retex as er
import radio_retex as R
from conftest import FakeDb
from situation_briefing import _run_source

EV, YR = "24H CAMIONS", 2026
LOT = "lot-1"


def _analyses(v3):
    tf = {"debut": "2026-09-26 08:30", "fin": "2026-09-26 09:30", "score": 70.4,
          "titre": "Urgence Jean Dupont", "resume": "Jean Dupont a la porte nord",
          "episodes": [{"episode_id": "ep-1", "resume": "Jean Dupont", "tx_ids": ["rc26-1"]}]}
    sf_grave = {"episode_id": "ep-2", "canal": "SUD EST", "debut": "2026-09-26 07:31",
                "fin": "2026-09-26 07:35", "nature": "secours", "gravite": 3,
                "lieux": ["porte nord"], "resume": "Jean Dupont a la porte nord",
                "tx_ids": ["rc26-2"]}
    sf_leger = {"episode_id": "ep-3", "canal": "FLUX", "debut": "2026-09-26 10:00",
                "fin": "2026-09-26 10:01", "nature": "flux_saturation", "gravite": 1,
                "lieux": [], "resume": "Jean Dupont signale du monde", "tx_ids": []}
    if v3:
        tf["titre_expurge"] = "Urgence [nom]"
        tf["resume_expurge"] = "[nom] a la porte nord, rappeler 06 12 34 56 78"
        sf_grave["resume_expurge"] = "[nom] a la porte nord"
        # sf_leger : resume_expurge absent -> rien de ce champ ne part
    return {
        "version": 2, "epreuve": EV, "annee": YR, "episodes": 10,
        "charge": {"pas_min": 15, "canaux": {
            "NORD OUEST": {"piste": False, "messages": 2410, "parole_h": 3.0,
                           "serie": [{"t": "2026-09-26 10:30", "messages": 42}]},
            "SEC EVENTS": {"piste": True, "messages": 3149, "parole_h": 3.7, "serie": []}},
            "pics_operationnels": [{"canal": "NORD OUEST", "t": "2026-09-26 10:30",
                                    "messages": 42, "parole_s": 310, "occupation": 0.34,
                                    "piste": False}],
            "pics_piste": [{"canal": "SEC EVENTS", "t": "2026-09-26 15:00", "messages": 99,
                            "parole_s": 800, "occupation": 0.9, "piste": True}]},
        "sans_fiche": {"episodes_incident": 300, "couverts": 120,
                       "liste": [sf_leger, sf_grave]},
        "saturations": {"scans_disponibles": False, "signaux": [
            {"episode_id": "ep-4", "lieu": "porte nord", "niveau": "sature",
             "resume": "Jean Dupont dit que c'est plein", "consignes": ["clapet"]}],
            "par_lieu": [{"lieu": "porte nord", "signaux": 4, "premier": "2026-09-26 09:15",
                          "dernier": "2026-09-27 20:46", "niveau_max": "sature", "scans": None}]},
        "delais": {"par_etape": {"signalement->sur_place": {"n": 12, "median_s": 240,
                                                            "p90_s": 900}},
                   "plus_longs": [{"resume": "Jean Dupont attend"}], "note": "note"},
        "procedures": {"par_procedure": [{"wiki": {"code": "P11", "titre": "Renfort de filtrage"},
                                          "episodes": 25,
                                          "exemples": [{"resume": "Jean Dupont"}]}],
                       "hors_procedure": {"episodes": 40, "consignes_observees": []}},
        "temps_forts": [tf],
    }


def _retex_radio(v3):
    d = {"section": "radio_et_communications", "synthese": "Jean Dupont a tout gere.",
         "points_forts": ["Reactivite de Jean Dupont"], "points_amelioration": ["<b>trace</b>"],
         "recommandations": ["Former Jean Dupont"], "secours": "57 interventions",
         "redige_par": "modele local qwen"}
    if v3:
        d.update(synthese_expurge="[nom] a tout gere.",
                 points_forts_expurge=["Reactivite de [nom]"],
                 recommandations_expurge=["Former [nom]"], secours_expurge="57 interventions")
        # points_amelioration_expurge absent : rien de ce champ ne part
    return d


def _medspec(v3):
    d = {"canal": "MED SPEC", "episodes": 133, "interventions": 57,
         "interventions_avec_evacuation": 6, "unites_engagees": 26,
         "interventions_par_unite_max": 5,
         "delais": {"alerte->sur_place": {"n": 3, "median_s": None, "p90_s": None,
                                          "note": "moins de 5 cas : non publie"}},
         "problemes": {"acces_difficile": 2},
         "methode": "interventions reconstituees par unite",
         "precision": {"verifiee": False, "note": "a verifier avec Jean Dupont"}}
    if v3:
        d["precision"]["note_expurge"] = "a verifier avec [nom], poste 24058"
    return d


def _db(v3):
    data = {"analyses.json": _analyses(v3), "retex_radio.json": _retex_radio(v3),
            "medspec_agregats.json": _medspec(v3)}
    docs = [{"_id": f, "event": EV, "year": YR, "fichier": f, "version_lot": 3 if v3 else 2,
             "lot_id": LOT, "data": d, "expurge": v3, "courant": True,
             "imported_at": datetime(2026, 12, 5, 9, 0)} for f, d in data.items()]
    docs.append({"_id": "old", "event": EV, "year": YR, "fichier": "analyses.json",
                 "version_lot": 1, "lot_id": "lot-0", "data": {"x": "Jean Dupont"},
                 "expurge": True, "courant": False})
    lot = {"_id": LOT, "event": EV, "year": YR, "version": 3 if v3 else 2,
           "manifest": {"comptage": {"fiches_total": 169, "echanges_rattaches": 657,
                                     "echanges_par_canal": {"NORD OUEST": 173}}}}
    return FakeDb(radio_analyses=docs, radio_lots=[lot])


@pytest.fixture
def db_with_v2_analyses():
    return _db(False)


@pytest.fixture
def db_with_v3_analyses():
    return _db(True)


def _payload_of(user):
    return json.loads(user.split("```json\n")[1].split("\n```")[0])


def test_scrub_masks_personal_tokens():
    s = R.scrub("Appeler 06 12 34 56 78 ou jean.dupont@aco.fr, vehicule AB-123-CD, radio 24058, porte 3")
    assert s == "Appeler [tel] ou [email], vehicule [plaque], radio [num], porte 3"


def test_scrub_more_formats_and_keeps_times():
    s = R.scrub("+33 6 12 34 56 78 / 0612345678 / 1234 AB 72 / ab-123-cd a 10 h 30 le 2026-09-26")
    assert s == "[tel] / [tel] / [plaque] / [plaque] a 10 h 30 le 2026-09-26"
    assert R.scrub(None) == ""


def test_block_radio_v2_sends_numbers_only(db_with_v2_analyses):
    b = R.block_radio(db_with_v2_analyses, EV, YR)
    assert b["textes"] == {} and b["chiffres"]["charge"]
    assert b["version_lot"] == 2
    assert b["expurge"] == {"analyses.json": False, "retex_radio.json": False,
                            "medspec_agregats.json": False}
    _, user = er.build_prompts({"edition": {}, "blocs": {"radio": {"statut": "ok", "data": b}}})
    assert "synthese" not in user and "affichage" not in user and "texte" not in user
    assert "Jean Dupont" not in user and "note_expurge" not in user


def test_block_radio_chiffres_shape(db_with_v2_analyses):
    c = R.block_radio(db_with_v2_analyses, EV, YR)["chiffres"]
    assert c["charge"]["operationnels"] == {"NORD OUEST": {"messages": 2410, "parole_h": 3.0}}
    assert c["charge"]["piste"] == {"SEC EVENTS": {"messages": 3149, "parole_h": 3.7}}
    assert all(not p.get("piste") for p in c["charge"]["pics_operationnels"])
    assert c["sans_fiche"] == {"episodes_incident": 300, "couverts": 120,
                               "par_nature": {"flux_saturation": 1, "secours": 1},
                               "par_gravite": {"1": 1, "3": 1}}
    assert c["saturations"]["par_lieu"] == [{"lieu": "porte nord", "signaux": 4,
                                             "niveau_max": "sature",
                                             "premier": "2026-09-26 09:15",
                                             "dernier": "2026-09-27 20:46"}]
    assert c["delais"]["par_etape"]["signalement->sur_place"]["median_s"] == 240
    assert c["procedures"]["par_procedure"] == [{"code": "P11", "titre": "Renfort de filtrage",
                                                 "episodes": 25}]
    assert c["comptage"]["fiches_total"] == 169


def test_block_radio_v3_uses_expurge_fields_only(db_with_v3_analyses):
    b = R.block_radio(db_with_v3_analyses, EV, YR)
    dump = json.dumps({k: v for k, v in b.items() if k != "affichage"}, ensure_ascii=False)
    assert "Jean Dupont" not in dump and "[nom]" in dump
    t = b["textes"]
    assert t["retex_radio"]["synthese_expurge"] == "[nom] a tout gere."
    assert "points_amelioration_expurge" not in t["retex_radio"]
    assert t["temps_forts"][0]["resume_expurge"] == "[nom] a la porte nord, rappeler [tel]"
    assert t["sans_fiche"][0]["gravite"] == 3                 # le plus grave d'abord
    assert t["sans_fiche"][0]["lieux"] == ["porte nord"]
    assert "resume_expurge" not in t["sans_fiche"][1]         # pas de repli sur resume
    assert b["medspec"]["verifiee"] is False
    assert b["medspec"]["note_expurge"] == "a verifier avec [nom], poste [num]"
    # affichage garde l'original pour la section HTML
    assert b["affichage"]["retex_radio"]["synthese"] == "Jean Dupont a tout gere."
    _, user = er.build_prompts({"edition": {}, "blocs": {"radio": {"statut": "ok", "data": b}}})
    assert "Jean Dupont" not in user and "affichage" not in user
    assert "[nom] a tout gere." in user


def test_block_radio_v2_medspec_without_note(db_with_v2_analyses):
    m = R.block_radio(db_with_v2_analyses, EV, YR)["medspec"]
    assert m["verifiee"] is False and "note_expurge" not in m
    assert m["interventions"] == 57
    assert m["delais"]["alerte->sur_place"] == {"n": 3, "median_s": None, "p90_s": None}


def test_block_radio_missing_file_is_unavailable_not_zero():
    db = _db(False)
    db["radio_analyses"].docs = [d for d in db["radio_analyses"].docs
                                 if d["fichier"] != "analyses.json"]
    b = R.block_radio(db, EV, YR)
    assert b["chiffres"]["charge"] is None and b["chiffres"]["sans_fiche"] is None
    assert "analyses.json" in b["fichiers_absents"]


def test_block_radio_unavailable_without_analyses():
    out = _run_source("radio", R.block_radio, FakeDb(), EV, YR)
    assert out["statut"] == "indisponible"


def test_build_adds_radio_block_except_saison(monkeypatch):
    monkeypatch.setattr(er, "edition_info", lambda db, e, y, now=None: {
        "event": e, "year": y, "race_date": "2026-09-26", "public_days": [],
        "window_start": None, "window_end": None, "has_param": True})
    db = _db(False)
    ds = er.build(db, EV, YR)
    assert ds["blocs"]["radio"]["statut"] == "ok"
    ds2 = er.build(FakeDb(), "SAISON", YR)
    assert "radio" not in ds2["blocs"]


def test_build_prompts_keeps_affichage_key_of_other_blocks():
    _, user = er.build_prompts({"edition": {}, "blocs": {
        "field": {"statut": "ok", "data": {"affichage": 1}},
        "radio": {"statut": "ok", "data": {"chiffres": {}, "textes": {}, "affichage": {"x": 1}}}}})
    p = _payload_of(user)
    assert p["blocs"]["field"]["donnees"] == {"affichage": 1}
    assert "affichage" not in p["blocs"]["radio"]["donnees"]


def test_generate_stores_section_radio(monkeypatch):
    monkeypatch.setattr(er, "llm_call", lambda *a, **k: ({"synthese": "ok"}, "", {}, {"model": "m"}))
    monkeypatch.setattr(er, "record_usage", lambda *a, **k: None)
    b = R.block_radio(_db(False), EV, YR)
    ds = {"edition": {}, "avertissements": [], "blocs": {"radio": {"statut": "ok", "data": b}}}
    from test_situation_briefing import MemDb
    doc = er.generate(MemDb(), EV, YR, dataset=ds)
    assert doc["section_radio"]["synthese"] == "Jean Dupont a tout gere."
    doc2 = er.generate(MemDb(), EV, YR, dataset={"edition": {}, "avertissements": [], "blocs": {
        "radio": {"statut": "indisponible", "erreur": "x"}}})
    assert doc2["section_radio"] is None


def _doc(radio_bloc, section):
    blocs = {"radio": radio_bloc} if radio_bloc else {}
    return {"event": "E", "year": 2026, "dataset": {"blocs": blocs},
            "sections": {"synthese": "s"}, "section_radio": section}


def test_render_includes_mac_section_verbatim():
    out = er.render_html(_doc({"statut": "ok", "data": {}}, _retex_radio(False)))
    assert "<h2>Radio et communications</h2>" in out
    assert "Jean Dupont a tout gere." in out and "Former Jean Dupont" in out
    assert "57 interventions" in out
    assert "&lt;b&gt;trace&lt;/b&gt;" in out and "<b>trace</b>" not in out
    assert "redigee par le modele local" in out.lower()
    # apres les sections Claude, avant les annexes
    assert out.index("Synthese") < out.index("Radio et communications") < out.index("Annexes")


def test_render_purged_radio_section():
    html = er.render_html({"event": "E", "year": 2026, "dataset": {"blocs": {"radio": {"statut": "purge", "purge_le": datetime(2029, 9, 28, tzinfo=timezone.utc)}}}, "sections": {}, "section_radio": None})
    assert "donnees radio purgees le" in html.lower()
    assert "28/09/2029" in html


def test_render_nothing_radio_when_unavailable_or_absent():
    for d in (_doc({"statut": "indisponible", "erreur": "x"}, None), _doc(None, None)):
        out = er.render_html(d)
        assert "Radio et communications" not in out and "purgees" not in out


def test_timestamps_must_look_like_timestamps():
    db = _db(True)
    an = [d for d in db["radio_analyses"].docs if d["_id"] == "analyses.json"][0]["data"]
    an["temps_forts"][0]["debut"] = "Jean Dupont"
    an["saturations"]["par_lieu"][0]["premier"] = "appeler Jean Dupont"
    b = R.block_radio(db, EV, YR)
    assert b["textes"]["temps_forts"][0]["debut"] is None
    assert b["chiffres"]["saturations"]["par_lieu"][0]["premier"] is None
    assert b["textes"]["temps_forts"][0]["fin"] == "2026-09-26 09:30"


def test_analysis_files_list_matches_radio_lot():
    import radio_lot
    assert tuple(R.ANALYSIS_FILES) == tuple(radio_lot.ANALYSIS_FILES)


@pytest.mark.parametrize("raw", ["0612 345 678", "06 123 456 78", "06.12.34.56.78",
                                 "+33 6 12 34 56 78", "+336 12345678", "0033 6 12 34 56 78",
                                 "06-12-34-56-78", "0612345678", "+33 (0)6 12 34 56 78"])
def test_scrub_phone_groupings(raw):
    assert R.scrub("tel %s fin" % raw) == "tel [tel] fin"


@pytest.mark.parametrize("raw", ["a 14:30", "le 2026-09-26 07:31", "2026-09-26 07:31:02",
                                 "porte 3", "P11 a 07 h 30"])
def test_scrub_keeps_times_and_dates(raw):
    assert R.scrub(raw) == raw


@pytest.mark.parametrize("sep", ["\u00a0", "\u202f", "\u2009", "\t", "\u3000"])
def test_scrub_phone_unicode_spaces(sep):
    raw = sep.join(["06", "12", "34", "56", "78"])
    assert R.scrub("tel " + raw + " fin") == "tel [tel] fin"
    assert R.scrub("+33" + sep + "6" + sep + "12345678") == "[tel]"


def test_scrub_unicode_spaces_keeps_other_masks_and_newlines():
    s = R.scrub("mail\u00a0jean.dupont@aco.fr\nplaque\u202fAB-123-CD\tradio\u200924058")
    assert s == "mail [email]\nplaque [plaque] radio [num]"


@pytest.mark.parametrize("inv", ["​", "­", "﻿", "⁠", "‍"])
def test_scrub_phone_with_invisible_characters(inv):
    raw = inv.join(["06", "12", "34", "56", "78"])
    assert R.scrub("tel " + raw + " fin") == "tel [tel] fin"
    assert R.scrub("radio 2" + inv + "4058") == "radio [num]"


def test_scrub_nfkc_fullwidth_digits():
    assert R.scrub("tel ０６ 12 34 56 78") == "tel [tel] fin"[:-4]


def test_render_radio_section_tolerates_non_string_fields():
    sec = {"synthese": ["ligne un", "ligne deux"], "points_forts": {"a": 1},
           "points_amelioration": 42, "recommandations": ["r1", {"x": 1}, "r2"],
           "secours": {"y": 2}, "redige_par": "alfred"}
    out = er.render_html(_doc({"statut": "ok", "data": {}}, sec))
    assert "ligne un" in out and "ligne deux" in out
    assert "r1" in out and "r2" in out
    assert "{" not in out.split("Radio et communications", 1)[1].split("Annexes", 1)[0]
    assert "42" not in out.split("Radio et communications", 1)[1].split("Annexes", 1)[0]
