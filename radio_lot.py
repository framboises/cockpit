"""
radio_lot.py - Lecture et verification du zip d'un lot radio (Mac -> Cockpit).

Contrat : TITAN/radio/CONTRAT_LOT.md (versions 1, 2 et 3). Ce module ne
depend pas de Flask : il ouvre le zip, verifie noms, tailles, empreintes,
canaux exclus (MED SPEC) et coherence, et rend le contenu en memoire. Il
n'ecrit rien en base ni sur disque.
"""
import hashlib
import json
import re
import zipfile
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pcorg_radio

ANALYSIS_FILES = ("analyses.json", "formation.json", "anticipation.json",
                  "memoire.json", "medspec_agregats.json", "retex_radio.json")
SUPPORTED_VERSIONS = (1, 2, 3)
MAX_ANALYSIS_BYTES = 15 * 1024 * 1024
MAX_UNCOMPRESSED = 2 * 1024 ** 3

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


def _name_is_dangerous(name):
    return (not name or name.startswith("/") or "\\" in name
            or ".." in name.split("/") or "\x00" in name)


def _channel_of_audio_member(name):
    """Segment canal de audio/<EPREUVE>/<ANNEE>/<CANAL>/<fichier>, ou None."""
    parts = name.split("/")
    if len(parts) >= 5 and parts[0] == "audio":
        return parts[3].replace("_", " ")
    return None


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

        # Fichiers de donnees : presence, taille des analyses, empreintes.
        for name, digest in fichiers.items():
            if _name_is_dangerous(name):
                raise LotError("chemin_dangereux", name)
            if name not in sizes:
                raise LotError("fichier_absent", name)
            if name in ANALYSIS_FILES and sizes[name] > MAX_ANALYSIS_BYTES:
                raise LotError("analyse_trop_grosse", "%s : %d octets" % (name, sizes[name]))
            with z.open(name) as f:
                if _sha256_stream(f) != digest:
                    raise LotError("empreinte_fausse", name)

        # Aucun membre hors manifeste, fichiers listes et audio/.
        audio = {}
        for name in sizes:
            if name == "manifest.json" or name in fichiers:
                continue
            if name.startswith("audio/") and name != "audio/":
                canal = _channel_of_audio_member(name)
                if canal is not None and pcorg_radio.channel_excluded(canal):
                    raise LotError("medspec_refuse", name)
                audio[name[len("audio/"):]] = name
                continue
            raise LotError("fichier_non_liste", name)

        transmissions = _read_transmissions(z, event, year, audio)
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
        for n, raw in enumerate(f, 1):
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
            if not isinstance(rel, str) or _name_is_dangerous(rel):
                raise LotError("chemin_dangereux", "audio de %s : %r" % (tx_id, rel))
            canal_seg = rel.split("/")[2].replace("_", " ") if rel.count("/") >= 3 else None
            if canal_seg is not None and pcorg_radio.channel_excluded(canal_seg):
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
            if tx_id not in transmissions:
                raise LotError("identifiant_invalide",
                               "lien de la fiche %s vers un echange absent : %s" % (fiche_id, tx_id))
    return liens
