"""
radio_lot.py - Lecture et verification du zip d'un lot radio (Mac -> Cockpit).

Contrat : TITAN/radio/CONTRAT_LOT.md (versions 1, 2 et 3). Ce module ne
depend pas de Flask : il ouvre le zip, verifie noms, tailles, empreintes,
canaux exclus (MED SPEC) et coherence, et rend le contenu en memoire. Il
n'ecrit rien en base ni sur disque.
"""
import hashlib
import json
import os
import posixpath
import re
import zipfile
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pcorg_radio
from pymongo import ASCENDING, UpdateOne

ANALYSIS_FILES = ("analyses.json", "formation.json", "anticipation.json",
                  "memoire.json", "medspec_agregats.json", "retex_radio.json")
SUPPORTED_VERSIONS = (1, 2, 3)
MAX_ANALYSIS_BYTES = 15 * 1024 * 1024
MAX_UNCOMPRESSED = 2 * 1024 ** 3
MAX_META_BYTES = 15 * 1024 * 1024            # manifest.json, liens.json
MAX_TRANSMISSIONS_BYTES = 512 * 1024 * 1024  # transmissions.jsonl (lu ligne a ligne)
MAX_LINE_BYTES = 1024 * 1024

_CHUNK = 1024 * 1024
_PARIS = ZoneInfo("Europe/Paris")
_REQUIRED_FILES = ("transmissions.jsonl", "liens.json")


class LotError(Exception):
    """Lot refuse : `code` stable (machine), `detail` lisible (operateur)."""

    def __init__(self, code, detail=""):
        super().__init__("%s: %s" % (code, detail))
        self.code = code
        self.detail = detail


def expire_at_from(expire_le):
    """Minuit Paris du lendemain de `expire_le` (AAAA-MM-JJ), en UTC aware."""
    try:
        jour = datetime.strptime(str(expire_le), "%Y-%m-%d").date()
    except ValueError:
        raise LotError("manifeste_invalide", "expire_le illisible : %r" % (expire_le,))
    local = datetime.combine(jour + timedelta(days=1), time(0, 0), tzinfo=_PARIS)
    return local.astimezone(timezone.utc)


def _expiry_bound(periode, version, annee):
    """Limite de politique : fin de periode + 3 ans + 7 jours, fin de journee Paris (UTC aware).

    Jamais None : un lot v1 sans periode est borne au 31 decembre de `annee` + 3 ans + 7 jours ;
    refus si periode.fin manque en v2/v3."""
    fin = periode.get("fin") if isinstance(periode, dict) else None
    if fin is None and version == 1 and not periode:
        fin = "%04d-12-31" % annee
    try:
        jour = datetime.strptime(str(fin), "%Y-%m-%d").date()
    except ValueError:
        raise LotError("manifeste_invalide", "periode.fin absente ou illisible : %r" % (fin,))
    try:
        jour = jour.replace(year=jour.year + 3)
    except ValueError:  # 29 fevrier
        jour = jour.replace(year=jour.year + 3, day=28)
    return expire_at_from((jour + timedelta(days=7)).isoformat())


def _name_is_dangerous(name):
    return (not name or name.startswith("/") or "\\" in name
            or ".." in name.split("/") or "\x00" in name)


def _audio_name_is_dangerous(name):
    """Chemin d'audio : en plus, forme canonique exigee ("./", "//", "/" final
    refuses) ; un fichier = un seul nom (la purge compare les chemins)."""
    return _name_is_dangerous(name) or posixpath.normpath(name) != name


def _audio_path_has_excluded_channel(path):
    """Vrai si un segment de dossier du chemin est un canal exclu (MED SPEC)."""
    return any(pcorg_radio.channel_excluded(seg.replace("_", " "))
               for seg in path.split("/")[:-1])


def _sha256_stream(fileobj):
    h = hashlib.sha256()
    while True:
        block = fileobj.read(_CHUNK)
        if not block:
            break
        h.update(block)
    return h.hexdigest()


def _read_json(z, name, what):
    try:
        with z.open(name) as f:
            return json.loads(f.read().decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise LotError("manifeste_invalide", "%s illisible (%s)" % (what, exc))


def open_lot(zip_path, now=None):
    """Verifie le zip et rend son contenu (voir CONTRAT_LOT.md)."""
    now = now or datetime.now(timezone.utc)
    try:
        with open(zip_path, "rb") as f:
            lot_id = _sha256_stream(f)
        z = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise LotError("manifeste_absent", "archive illisible (%s)" % exc)
    with z:
        infos = [i for i in z.infolist() if not i.filename.endswith("/")]
        for i in infos:
            if _name_is_dangerous(i.filename):
                raise LotError("chemin_dangereux", i.filename)
        if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
            raise LotError("archive_trop_grosse",
                           "taille decompressee au-dela de %d octets" % MAX_UNCOMPRESSED)
        sizes = {i.filename: i.file_size for i in infos}

        if "manifest.json" not in sizes:
            raise LotError("manifeste_absent", "manifest.json introuvable")
        if sizes["manifest.json"] > MAX_META_BYTES:
            raise LotError("fichier_trop_gros", "manifest.json : %d octets" % sizes["manifest.json"])
        manifest = _read_json(z, "manifest.json", "manifest.json")
        if not isinstance(manifest, dict) or manifest.get("type") != "lot_radio":
            raise LotError("manifeste_invalide", "type different de lot_radio")
        version = manifest.get("version")
        if isinstance(version, bool) or version not in SUPPORTED_VERSIONS:
            raise LotError("version_non_supportee", "version %r" % (version,))
        event = manifest.get("epreuve")
        year = manifest.get("annee")
        fichiers = manifest.get("fichiers")
        if (not isinstance(event, str) or not event or isinstance(year, bool)
                or not isinstance(year, int) or not isinstance(fichiers, dict)):
            raise LotError("manifeste_invalide", "epreuve, annee ou fichiers invalides")
        for req in _REQUIRED_FILES:
            if req not in fichiers:
                raise LotError("manifeste_invalide", "%s absent de fichiers" % req)
        expire_at = expire_at_from(manifest.get("expire_le"))
        if expire_at <= now:
            raise LotError("lot_expire", "expire_le %s" % manifest.get("expire_le"))
        bound = _expiry_bound(manifest.get("periode"), version, year)
        if expire_at > bound:
            raise LotError("expiration_hors_politique",
                           "expire_le %s au-dela de periode.fin + 3 ans + 7 jours" % manifest.get("expire_le"))

        # Fichiers de donnees : presence, taille des analyses, empreintes.
        for name, digest in fichiers.items():
            if _name_is_dangerous(name):
                raise LotError("chemin_dangereux", name)
            if name not in sizes:
                raise LotError("fichier_absent", name)
            if name in ANALYSIS_FILES and sizes[name] > MAX_ANALYSIS_BYTES:
                raise LotError("analyse_trop_grosse", "%s : %d octets" % (name, sizes[name]))
            if name == "liens.json" and sizes[name] > MAX_META_BYTES:
                raise LotError("fichier_trop_gros", "liens.json : %d octets" % sizes[name])
            if name == "transmissions.jsonl" and sizes[name] > MAX_TRANSMISSIONS_BYTES:
                raise LotError("fichier_trop_gros", "transmissions.jsonl : %d octets" % sizes[name])
            with z.open(name) as f:
                if _sha256_stream(f) != digest:
                    raise LotError("empreinte_fausse", name)

        # Aucun membre hors manifeste, fichiers listes et audio/.
        audio = {}
        for name in sizes:
            if name == "manifest.json" or name in fichiers:
                continue
            if name.startswith("audio/") and name != "audio/":
                if _audio_path_has_excluded_channel(name):
                    raise LotError("medspec_refuse", name)
                if name.endswith("/"):
                    continue  # entree de dossier du zip
                if _audio_name_is_dangerous(name):
                    raise LotError("chemin_dangereux", name)
                audio[name[len("audio/"):]] = name
                continue
            raise LotError("fichier_non_liste", name)

        transmissions = _read_transmissions(z, event, year, audio)
        # Une voix citee par aucun echange resterait orpheline sur le disque.
        cites = {t["audio"] for t in transmissions.values()}
        for rel in sorted(audio):
            if rel not in cites:
                raise LotError("audio_non_reference", audio[rel])
        liens = _read_liens(z, transmissions)
        analyses = {}
        for name in ANALYSIS_FILES:
            if name in fichiers:
                with z.open(name) as f:
                    try:
                        analyses[name] = json.loads(f.read().decode("utf-8"))
                    except (ValueError, UnicodeDecodeError) as exc:
                        raise LotError("manifeste_invalide", "%s illisible (%s)" % (name, exc))
    raw_exp = manifest.get("expurge") if version >= 3 else None
    raw_exp = raw_exp if isinstance(raw_exp, dict) else {}
    expurge = {name: raw_exp.get(name) is True for name in analyses}
    return {"lot_id": lot_id, "manifest": manifest, "version": version, "event": event,
            "year": year, "expire_at": expire_at, "transmissions": transmissions,
            "liens": liens, "analyses": analyses, "expurge": expurge, "audio": audio,
            "zip_path": zip_path}


def _read_transmissions(z, event, year, audio):
    out = {}
    with z.open("transmissions.jsonl") as f:
        n = 0
        while True:
            raw = f.readline(MAX_LINE_BYTES + 1)
            if not raw:
                break
            n += 1
            if len(raw) > MAX_LINE_BYTES:
                raise LotError("fichier_trop_gros", "transmissions.jsonl ligne %d trop longue" % n)
            raw = raw.strip()
            if not raw:
                continue
            try:
                doc = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise LotError("manifeste_invalide", "transmissions.jsonl ligne %d illisible" % n)
            if not isinstance(doc, dict):
                raise LotError("manifeste_invalide", "transmissions.jsonl ligne %d" % n)
            tx_id = doc.get("id")
            if not isinstance(tx_id, str) or not pcorg_radio.TX_ID_RE.match(tx_id):
                raise LotError("identifiant_invalide", "ligne %d : %r" % (n, tx_id))
            if pcorg_radio.channel_excluded(doc.get("canal")):
                raise LotError("medspec_refuse", "echange %s (canal %s)" % (tx_id, doc.get("canal")))
            if doc.get("event") != event or doc.get("year") != year:
                raise LotError("epreuve_incoherente",
                               "echange %s : %r %r, lot %r %r"
                               % (tx_id, doc.get("event"), doc.get("year"), event, year))
            rel = doc.get("audio")
            if not isinstance(rel, str) or _audio_name_is_dangerous(rel):
                raise LotError("chemin_dangereux", "audio de %s : %r" % (tx_id, rel))
            if _audio_path_has_excluded_channel(rel):
                raise LotError("medspec_refuse", rel)
            if rel not in audio:
                raise LotError("audio_manquant", "%s : %s" % (tx_id, rel))
            out[tx_id] = {
                "canal": doc.get("canal"), "date": doc.get("date"), "heure": doc.get("heure"),
                "radio_id": doc.get("radio_id"), "duree": doc.get("duree"),
                "texte": doc.get("texte"), "texte_corrige": doc.get("texte_corrige"),
                "audio": rel, "event": doc.get("event"), "year": doc.get("year"),
                "rattache_fiche": doc.get("rattache_fiche", True) is not False,
            }
    return out


def _read_liens(z, transmissions):
    # Un lien vers un echange absent est conserve : la simulation le compte en ecarte.
    liens = _read_json(z, "liens.json", "liens.json")
    if not isinstance(liens, dict):
        raise LotError("manifeste_invalide", "liens.json doit etre un objet")
    for fiche_id, links in liens.items():
        if not isinstance(links, list) or len(links) > pcorg_radio.MAX_LINKS:
            raise LotError("manifeste_invalide", "liens de la fiche %s invalides" % fiche_id)
        for link in links:
            tx_id = link.get("tx_id") if isinstance(link, dict) else None
            if not isinstance(tx_id, str) or not pcorg_radio.TX_ID_RE.match(tx_id):
                raise LotError("identifiant_invalide", "lien de la fiche %s : %r" % (fiche_id, tx_id))
    return liens


# ---------------------------------------------------------------------------
# Simulation et application
# ---------------------------------------------------------------------------
def _valid_links(lot):
    """(liens valides par fiche, nombre de liens ecartes : echange absent du lot)."""
    txs = lot["transmissions"]
    valid, dropped = {}, 0
    for fiche_id, links in lot["liens"].items():
        keep = []
        for link in links:
            if link["tx_id"] in txs:
                keep.append(link)
            else:
                dropped += 1
        valid[fiche_id] = keep
    return valid, dropped


def _eligible_fiches(db, lot, fiche_ids, fields=None):
    """(eligibles {id: doc}, ids hors epreuve) parmi les fiches du lot presentes en base."""
    proj = dict(fields or {}, event=1, year=1)
    ok_years = (lot["year"], str(lot["year"]))
    eligibles, hors = {}, []
    for d in db["pcorg"].find({"_id": {"$in": list(fiche_ids)}}, proj):
        if d.get("event") == lot["event"] and d.get("year") in ok_years:
            eligibles[d["_id"]] = d
        else:
            hors.append(d["_id"])
    return eligibles, hors


def _audio_sizes(lot):
    with zipfile.ZipFile(lot["zip_path"]) as z:
        sizes = {i.filename: i.file_size for i in z.infolist()}
    return {rel: sizes.get(member) for rel, member in lot["audio"].items()}


def _audio_present(audio_root, rel, size):
    path = pcorg_radio.safe_audio_path(audio_root, rel) if audio_root else None
    return bool(path and os.path.isfile(path) and os.path.getsize(path) == size)


def _auto_destroyed(db, lot, valid, trouvees):
    """(liens auto existants retires, fiches dont les liens auto deviennent vides).

    Meme calcul des liens auto que `_write_fiche_links` : ceux des fiches
    eligibles sont remplaces par ceux du lot."""
    if not trouvees:
        return 0, 0
    docs, _ = _eligible_fiches(db, lot, list(trouvees), {"radio_links": 1})
    retires, videes = 0, 0
    for fiche_id, doc in docs.items():
        links = doc.get("radio_links") or []
        anciens = {l.get("tx_id") for l in links if l.get("source") == "auto"}
        if not anciens:
            continue
        manuels = {l.get("tx_id") for l in links if l.get("source") != "auto"}
        nouveaux = {l["tx_id"] for l in valid.get(fiche_id, []) if l["tx_id"] not in manuels}
        retires += len(anciens - nouveaux)
        if not nouveaux:
            videes += 1
    return retires, videes


def simulate(db, lot, audio_root):
    """Compte ce que `apply` ecrirait, sans rien ecrire."""
    txs = lot["transmissions"]
    ids = list(txs)
    connus = set()
    for i in range(0, len(ids), 1000):
        connus.update(d["_id"] for d in db["radio_transmissions"].find(
            {"_id": {"$in": ids[i:i + 1000]}}, {"_id": 1}))
    valid, dropped = _valid_links(lot)
    fiche_ids = list(lot["liens"])
    trouvees, hors = _eligible_fiches(db, lot, fiche_ids)
    introuvables = [f for f in fiche_ids if f not in trouvees and f not in set(hors)]
    a_ecrire = sum(len(v) for f, v in valid.items() if f in trouvees)
    auto_retires, videes = _auto_destroyed(db, lot, valid, trouvees)
    sizes = _audio_sizes(lot)
    deja = sum(1 for rel, size in sizes.items() if _audio_present(audio_root, rel, size))
    analyses = {name: ("presente" if name in lot["analyses"] else "indisponible")
                for name in ANALYSIS_FILES}
    medspec = lot["analyses"].get("medspec_agregats.json")
    verifiee = None
    if isinstance(medspec, dict) and isinstance(medspec.get("precision"), dict):
        verifiee = medspec["precision"].get("verifiee") is True
    manifest = lot["manifest"]
    return {
        "event": lot["event"], "year": lot["year"], "version": lot["version"],
        "periode": manifest.get("periode"), "expire_at": lot["expire_at"],
        "echanges": {"total": len(txs),
                     "rattaches": sum(1 for t in txs.values() if t["rattache_fiche"]),
                     "cites_seulement": sum(1 for t in txs.values() if not t["rattache_fiche"]),
                     "nouveaux": sum(1 for i in ids if i not in connus)},
        "fiches": {"dans_lot": len(fiche_ids), "trouvees": len(trouvees), "videes": videes,
                   "introuvables": introuvables[:20], "nb_introuvables": len(introuvables),
                   "hors_epreuve": len(hors), "hors_epreuve_ids": hors[:20]},
        "liens": {"a_ecrire": a_ecrire, "ecartes": dropped, "auto_retires": auto_retires},
        "audio": {"total": len(sizes), "nouveaux": len(sizes) - deja, "deja_presents": deja},
        "analyses": analyses, "expurge": dict(lot["expurge"]),
        "medspec_verifiee": verifiee,
        "sans_echeance": db["radio_transmissions"].count_documents({"expire_at": None}),
        "comptage": manifest.get("comptage"),
    }


def _before_fiche_write(db, fiche_id):
    """Point d'accroche (tests) : appele juste avant l'ecriture de chaque fiche."""


def _copy_audio(lot, audio_root):
    copies = 0
    with zipfile.ZipFile(lot["zip_path"]) as z:
        for rel, member in lot["audio"].items():
            dest = pcorg_radio.safe_audio_path(audio_root, rel)
            if dest is None:
                raise LotError("chemin_dangereux", "audio %r" % rel)
            size = z.getinfo(member).file_size
            if os.path.isfile(dest) and os.path.getsize(dest) == size:
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest + ".part"
            with z.open(member) as src, open(tmp, "wb") as out:
                while True:
                    block = src.read(_CHUNK)
                    if not block:
                        break
                    out.write(block)
            os.replace(tmp, dest)
            copies += 1
    return copies


def _write_fiche_links(db, lot, valid, now):
    ecrites, non_ecrites = 0, []
    fiche_ids = list(valid)
    docs, _ = _eligible_fiches(db, lot, fiche_ids, {"cockpit_rev": 1, "radio_links": 1})
    for fiche_id in fiche_ids:
        doc = docs.get(fiche_id)
        if not doc:
            continue
        autres = [l for l in (doc.get("radio_links") or []) if l.get("source") != "auto"]
        manuels = {l.get("tx_id") for l in autres}
        autos, vus = [], set()
        for l in valid[fiche_id]:
            if l["tx_id"] in manuels or l["tx_id"] in vus:
                continue
            vus.add(l["tx_id"])
            autos.append({"tx_id": l["tx_id"], "score": l.get("score"),
                          "ecart_min": l.get("ecart_min"), "source": "auto"})
        autos.sort(key=lambda l: (not isinstance(l["ecart_min"], (int, float)),
                                  l["ecart_min"] if isinstance(l["ecart_min"], (int, float)) else 0))
        new = (autres + autos)[:pcorg_radio.MAX_LINKS]
        if new == (doc.get("radio_links") or []):
            continue
        _before_fiche_write(db, fiche_id)
        res = db["pcorg"].update_one(
            {"_id": fiche_id, "cockpit_rev": doc.get("cockpit_rev")},
            {"$set": {"radio_links": new, "radio_links_at": now}, "$inc": {"bounce_rev": 1}})
        if res.matched_count:
            ecrites += 1
        else:
            non_ecrites.append(fiche_id)
    return ecrites, non_ecrites


def _write_analyses(db, lot, now):
    inserees = 0
    col = db["radio_analyses"]
    key = {"event": lot["event"], "year": lot["year"]}
    for fichier, data in lot["analyses"].items():
        existing = col.find_one(dict(key, fichier=fichier, lot_id=lot["lot_id"]))
        if existing and existing.get("courant"):
            continue
        col.update_many(dict(key, fichier=fichier, courant=True), {"$set": {"courant": False}})
        if existing:
            col.update_one({"_id": existing["_id"]}, {"$set": {"courant": True}})
            continue
        col.insert_one(dict(key, fichier=fichier, version_lot=lot["version"], lot_id=lot["lot_id"],
                            data=data, expurge=lot["expurge"].get(fichier, False),
                            imported_at=now, expire_at=lot["expire_at"], courant=True))
        inserees += 1
    return inserees


def apply(db, lot, audio_root, by, now=None):
    """Ecrit le lot : audio, echanges, liens des fiches, analyses, journal du lot."""
    if not audio_root:
        raise LotError("audio_non_configure", "RADIO_AUDIO_ROOT non defini")
    audio_root = os.path.realpath(audio_root)
    now = now or datetime.now(timezone.utc)
    simulation = simulate(db, lot, audio_root)
    valid, _ = _valid_links(lot)

    audio_copies = _copy_audio(lot, audio_root)

    txs = lot["transmissions"]
    ops = [UpdateOne({"_id": tx_id},
                     {"$set": dict(doc, expire_at=lot["expire_at"], lot_id=lot["lot_id"],
                                   imported_at=now)}, upsert=True)
           for tx_id, doc in txs.items()]
    for i in range(0, len(ops), 1000):
        db["radio_transmissions"].bulk_write(ops[i:i + 1000], ordered=False)
    db["radio_transmissions"].create_index([("expire_at", ASCENDING)])
    db["radio_transmissions"].create_index(
        [("event", ASCENDING), ("year", ASCENDING), ("date", ASCENDING), ("heure", ASCENDING)])
    db["radio_analyses"].create_index(
        [("event", ASCENDING), ("year", ASCENDING), ("fichier", ASCENDING), ("courant", ASCENDING)])
    db["pcorg"].create_index([("radio_links.tx_id", ASCENDING)], sparse=True)

    fiches_ecrites, fiches_non_ecrites = _write_fiche_links(db, lot, valid, now)
    analyses_inserees = _write_analyses(db, lot, now)

    key = {"event": lot["event"], "year": lot["year"]}
    rattrapee = db["radio_transmissions"].count_documents(dict(key, expire_at=None))
    db["radio_transmissions"].update_many(key, {"$set": {"expire_at": lot["expire_at"]}})
    db["radio_analyses"].update_many(key, {"$set": {"expire_at": lot["expire_at"]}})

    db["radio_lots"].replace_one({"_id": lot["lot_id"]}, {
        "_id": lot["lot_id"], "event": lot["event"], "year": lot["year"],
        "version": lot["version"], "manifest": lot["manifest"], "simulation": simulation,
        "imported_at": now, "imported_by": by, "expire_at": lot["expire_at"]}, upsert=True)
    return {"audio_copies": audio_copies, "echanges_ecrits": len(txs),
            "fiches_ecrites": fiches_ecrites, "fiches_non_ecrites": fiches_non_ecrites,
            "analyses_inserees": analyses_inserees, "echeance_rattrapee": rattrapee,
            "fiches_hors_epreuve": simulation["fiches"]["hors_epreuve"]}
