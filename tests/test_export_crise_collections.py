"""Export LECTURE SEULE des collections crise_* (scripts/export_crise_collections.py),
sur un double minimal : aucune base reelle n'est ouverte."""
import json
import os
import sys
from datetime import datetime, timezone

import pytest
from bson import ObjectId, json_util

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import export_crise_collections as E  # noqa: E402


class _Col:
    """Collection en lecture seule : toute ecriture leve."""

    def __init__(self, docs):
        self.docs = docs

    def find(self, filtre, sort=None):
        assert filtre == {} and sort == [("_id", 1)]
        return iter(sorted(self.docs, key=lambda d: d["_id"]))

    def __getattr__(self, nom):
        raise AssertionError("ecriture ou appel inattendu : %s" % nom)


class _Db:
    def __init__(self, noms):
        self.noms = noms

    def list_collection_names(self, filter=None):
        assert filter == {"name": {"$regex": "^crise_"}}
        return [n for n in self.noms if n.startswith("crise_")] + ["crise"]


def test_collections_crise_triees_et_prefixees():
    assert E.collections_crise(_Db(["crise_livefeed_state", "crise_config"])) == ["crise_config", "crise_livefeed_state"]


def test_export_jsonl_canonique_relisible(tmp_path):
    a, b = ObjectId(), ObjectId()
    quand = datetime(2026, 5, 10, 12, 45, tzinfo=timezone.utc)
    col = _Col([{"_id": b, "exercise_id": "gpmotos2026", "version": 7}, {"_id": a, "ts": quand}])
    chemin = tmp_path / "crise_livefeed_state.jsonl"
    documents, octets, sha = E.exporter_collection(col, str(chemin))
    lignes = chemin.read_bytes().splitlines()
    assert documents == 2 and octets == chemin.stat().st_size and len(sha) == 64
    relus = [json_util.loads(l) for l in lignes]
    assert [d["_id"] for d in relus] == [a, b]
    assert relus[0]["ts"].replace(tzinfo=timezone.utc) == quand
    assert json.loads(lignes[1])["version"] == {"$numberInt": "7"}


def test_export_n_ecrase_jamais(tmp_path):
    chemin = tmp_path / "crise_config.jsonl"
    chemin.write_text("deja la")
    with pytest.raises(FileExistsError):
        E.exporter_collection(_Col([]), str(chemin))


def test_dossier_refuse(tmp_path):
    assert E.dossier_refuse(str(tmp_path / "neuf")) is None
    assert E.dossier_refuse(str(tmp_path)) is None
    (tmp_path / "x").write_text("x")
    assert "non vide" in E.dossier_refuse(str(tmp_path))
    assert "pas un dossier" in E.dossier_refuse(str(tmp_path / "x"))
    assert "depot" in E.dossier_refuse(os.path.join(E.DEPOT, "exports"))


def test_dossier_refuse_avant_toute_connexion(tmp_path, monkeypatch):
    (tmp_path / "x").write_text("x")
    monkeypatch.setattr(E, "MongoClient", lambda *a, **k: pytest.fail("connexion ouverte"))
    assert E.principal(["--dossier", str(tmp_path)]) == 2
