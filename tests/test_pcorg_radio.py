"""Echanges radio des fiches (pcorg_radio.py) : canaux exclus et chemins audio."""
import os

import pcorg_radio as R


def test_med_spec_toujours_exclu():
    for nom in ("MED SPEC", "Med Spec", "MEDSPEC", "med specs", "MED-SPEC"):
        assert R.channel_excluded(nom), nom
    for nom in ("SEC EVENTS", "FLUX", "TANGO", "", None):
        assert not R.channel_excluded(nom), nom


def test_chemin_audio_reste_sous_la_racine(tmp_path):
    root = os.path.realpath(str(tmp_path))
    ok = tmp_path / "24H_CAMIONS" / "2026" / "FLUX"
    ok.mkdir(parents=True)
    (ok / "rc26-abc.mp3").write_bytes(b"x")
    assert R.safe_audio_path(root, "24H_CAMIONS/2026/FLUX/rc26-abc.mp3") == str(ok / "rc26-abc.mp3")
    assert R.safe_audio_path(root, "24H_CAMIONS\\2026\\FLUX\\rc26-abc.mp3") == str(ok / "rc26-abc.mp3")


def test_chemin_audio_refuse_les_sorties(tmp_path):
    root = os.path.realpath(str(tmp_path))
    for rel in ("../secret.mp3", "/etc/passwd", "a/../../b.mp3", "x.exe", "x.html", "", None):
        assert R.safe_audio_path(root, rel) is None, rel
    assert R.safe_audio_path(None, "a.mp3") is None


def test_identifiants_d_echange():
    assert R.TX_ID_RE.match("rc26-0123456789abcdef")
    for bad in ("../x", "a b", "x" * 81, "abc"):
        assert not R.TX_ID_RE.match(bad), bad
