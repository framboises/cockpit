"""Import radio (radio_admin.py) : reassemblage des morceaux et balayage."""
import hashlib
import os
import time

import pytest

import radio_admin as A
from radio_lot import LotError


def _put(d, index, data):
    with open(os.path.join(str(d), "%05d.part" % index), "wb") as f:
        f.write(data)


def test_assemble_in_index_order(tmp_path):
    _put(tmp_path, 1, b"b")
    _put(tmp_path, 0, b"a")
    path = A.assemble(str(tmp_path), hashlib.sha256(b"ab").hexdigest(), 2)
    with open(path, "rb") as f:
        assert f.read() == b"ab"


def test_assemble_rejects_missing_chunk(tmp_path):
    _put(tmp_path, 0, b"a")
    with pytest.raises(LotError) as e:
        A.assemble(str(tmp_path), "", 2)
    assert e.value.code == "envoi_incomplet"


def test_assemble_rejects_wrong_sha(tmp_path):
    _put(tmp_path, 0, b"a")
    with pytest.raises(LotError) as e:
        A.assemble(str(tmp_path), "0" * 64, 1)
    assert e.value.code == "empreinte_envoi"


def test_assemble_skips_sha_when_empty(tmp_path):
    _put(tmp_path, 0, b"a")
    assert os.path.isfile(A.assemble(str(tmp_path), "", 1))


def test_sweep_removes_older_than_24h(tmp_path):
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    now = time.time()
    os.utime(str(old), (now - 25 * 3600, now - 25 * 3600))
    os.utime(str(new), (now - 3600, now - 3600))
    assert A.sweep(str(tmp_path), now=now) == 1
    assert not old.exists() and new.exists()
