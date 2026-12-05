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


# ---------------------------------------------------------------------------
# can_read_tx : fiche liee lisible ou manager, jamais MED SPEC

class _Cur(list):
    def limit(self, n):
        return _Cur(self[:n])


class _Col:
    def __init__(self, docs):
        self.docs = docs

    def find_one(self, flt, proj=None):
        for d in self.docs:
            if d.get("_id") == flt.get("_id"):
                return d
        return None

    def find(self, flt, proj=None):
        return _Cur([d for d in self.docs
                     if any(l.get("tx_id") == flt["radio_links.tx_id"] for l in d.get("radio_links", []))])


class _FakeDb:
    def __init__(self, canal="FLUX", linked=True):
        self.cols = {
            "radio_transmissions": _Col([{"_id": "tx-aaaaaa", "canal": canal}]),
            "pcorg": _Col([{"_id": "f1", "category": "PCO.Securite",
                            "radio_links": [{"tx_id": "tx-aaaaaa"}]}] if linked else []),
        }

    def __getitem__(self, k):
        return self.cols[k]


def test_can_read_tx_linked_fiche_user(monkeypatch):
    monkeypatch.setattr(R, "_cat_allowed", lambda p, c: c == "PCO.Securite")
    assert R.can_read_tx(_FakeDb(), {"roles": ["user"]}, "tx-aaaaaa") is True


def test_can_read_tx_unlinked_requires_manager(monkeypatch):
    monkeypatch.setattr(R, "_cat_allowed", lambda p, c: True)
    db = _FakeDb(linked=False)
    assert R.can_read_tx(db, {"roles": ["user"]}, "tx-aaaaaa") is False
    monkeypatch.setattr(R, "_radio_page_allowed", lambda: True)
    assert R.can_read_tx(db, {"roles": ["user", "manager"]}, "tx-aaaaaa") is True
    monkeypatch.setattr(R, "_radio_page_allowed", lambda: False)
    assert R.can_read_tx(db, {"roles": ["user", "manager"]}, "tx-aaaaaa") is False


def test_can_read_tx_linked_forbidden_refused_even_for_manager(monkeypatch):
    monkeypatch.setattr(R, "_cat_allowed", lambda p, c: False)
    monkeypatch.setattr(R, "_radio_page_allowed", lambda: True)
    assert R.can_read_tx(_FakeDb(), {"roles": ["user", "manager"]}, "tx-aaaaaa") is False


def test_can_read_tx_medspec_always_false(monkeypatch):
    monkeypatch.setattr(R, "_cat_allowed", lambda p, c: True)
    assert R.can_read_tx(_FakeDb(canal="MED SPEC"), {"roles": ["user", "manager"]}, "tx-aaaaaa") is False
