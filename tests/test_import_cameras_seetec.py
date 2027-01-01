"""Reimport SeeTec : les reglages de canal saisis dans Cockpit survivent."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.import_cameras_seetec import fusionner_canaux  # noqa: E402

VUE = {"az": 10.0, "fov": 90.0, "range": 20}


def _imp(no, nom, actif=True):
    return {"no": no, "name": nom, "enabled": actif, "roles": []}


def _vieux(no, nom, **k):
    return dict({"no": no, "name": nom, "enabled": True, "roles": []}, **k)


def test_reglages_conserves_nom_et_activation_de_seetec():
    r = fusionner_canaux([_imp(1, "Nouveau", False)], [_vieux(1, "Ancien", roles=[{"type": "intrusion"}], optics="fixe", optics_src="manuel", view=VUE)])
    assert r == [{"no": 1, "name": "Nouveau", "enabled": False, "roles": [{"type": "intrusion"}], "optics": "fixe", "optics_src": "manuel", "view": VUE}]


def test_ordre_de_l_export_change():
    r = fusionner_canaux([_imp(1, "B"), _imp(2, "A")], [_vieux(1, "A", view=VUE), _vieux(2, "B")])
    assert [(c["no"], c["name"], "view" in c) for c in r] == [(1, "A", True), (2, "B", False)]


def test_canal_insere_avant_les_autres():
    r = fusionner_canaux([_imp(1, "Neuf"), _imp(2, "A")], [_vieux(1, "A", view=VUE)])
    assert [(c["no"], c["name"], "view" in c) for c in r] == [(1, "A", True), (2, "Neuf", False)]


def test_noms_en_double_par_numero():
    r = fusionner_canaux([_imp(1, "X"), _imp(2, "X")], [_vieux(1, "X"), _vieux(2, "X", view=VUE)])
    assert ["view" in c for c in r] == [False, True]


def test_canal_absent_de_l_export_conserve():
    r = fusionner_canaux([_imp(1, "A")], [_vieux(1, "A"), _vieux(2, "B", view=VUE)])
    assert [c["no"] for c in r] == [1, 2] and r[1]["view"] == VUE


def test_appareil_sans_canaux():
    assert fusionner_canaux([_imp(1, "A")], None) == [_imp(1, "A")]
