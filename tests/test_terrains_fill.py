"""/api/terrains/fill apres extraction du calcul dans terrains_fill.py.

La route doit rendre STRICTEMENT le meme JSON qu'avant : `_reference` est une
copie figee du code de la route avant l'extraction (app.py, 11/12/2026), jouee
sur une base factice qui passe par tous les chemins (association manuelle,
automatique, volontairement vide, sans compteur, correction de compteur,
parcelles fusionnees, terrain sans billetterie ignore).
"""

import re
import unicodedata
from datetime import datetime

import pytest

import terrains_fill as TF
from conftest import FakeDb  # noqa: E402


# --- Copie figee de l'ancien code (ne pas modifier) ---------------------------

_STOP = {"PARKING", "PARK", "CAMPING", "AA", "AIRE", "ACCUEIL", "P", "PK", "CP"}


def _norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode('ascii').upper()
    s = re.sub(r'[^A-Z0-9]+', ' ', s)
    return ' '.join(t for t in s.split() if t and t not in _STOP)


def _base(name):
    s = (name or '').strip()
    s2 = re.sub(r'\s*\d+\s*$', '', s).strip()
    return s2 or s


def _auto(terrain_name, locations_norm):
    tn = _norm(terrain_name)
    if not tn:
        return None
    tset = set(tn.split())
    best, best_score = None, 0.0
    for loc, ln in locations_norm:
        if not ln:
            continue
        if ln == tn:
            return loc
        lset = set(ln.split())
        if not lset:
            continue
        inter = tset & lset
        union = tset | lset
        jacc = len(inter) / len(union) if union else 0.0
        contained = (tn in ln) or (ln in tn)
        score = jacc + (0.5 if contained else 0.0)
        if score > best_score:
            best_score, best = score, loc
    return best if best_score >= 0.5 else None


def _reference(db, global_doc, map_col, event, year):
    param = db['parametrages'].find_one({'event': event, 'year': year}, {'_id': 0}) or {}
    data = param.get('data', {}) or {}
    products = (param.get('tickets', {}) or {}).get('products', {}) or {}
    last_update = (param.get('tickets', {}) or {}).get('lastUpdate')
    locations = global_doc.get('locations_selectionnees', []) or []
    corrections = global_doc.get('corrections_compteurs', {}) or {}
    counters = {}
    for loc in locations:
        lid = str(loc.get('id'))
        c = db['data_access'].find_one(
            {'requested_location_id': lid, 'requested_location_type': loc.get('type')},
            sort=[('timestamp', -1)],
            projection={'_id': 0, 'current': 1, 'upper_limit': 1, 'timestamp': 1})
        counters[lid] = c
    locations_norm = [(loc, _norm(loc.get('name', ''))) for loc in locations]
    map_doc = map_col.find_one({'event': event, 'year': str(year)}) or {}
    mappings = map_doc.get('mappings', {}) or {}

    def _present_for_loc(loc):
        if not loc:
            return None, None, None
        c = counters.get(str(loc.get('id')))
        if not c:
            return None, None, None
        corr = int(corrections.get(str(loc.get('id')), 0) or 0)
        present = max(int(c.get('current', 0) or 0) - corr, 0)
        cts = c.get('timestamp')
        ts = (cts.isoformat() + 'Z') if hasattr(cts, 'isoformat') else None
        return present, c.get('upper_limit'), ts

    terrains_out = []
    groups = {}
    for kind, key in (("parking", "parkingsHoraires"), ("camping", "campingsHoraires")):
        for t in data.get(key, []):
            tk = t.get('ticketing', []) or []
            if not tk:
                continue
            tid = str(t.get('id') or t.get('name'))
            name = t.get('name', '?')
            prod_names = [x.get('product') for x in tk if x.get('product')]
            ventes = sum(products.get(p, {}).get('ventes', 0) for p in prod_names)
            capacite = t.get('capacite') or t.get('capacite_theorique') or 0
            loc = None
            source = None
            manual = mappings.get(tid)
            if manual and manual.get('location_id'):
                loc = next((l for l in locations if str(l.get('id')) == str(manual['location_id'])), None)
                if loc:
                    source = 'manual'
            if manual and manual.get('cleared'):
                source = 'none'
            elif loc is None:
                loc = _auto(name, locations_norm)
                if loc:
                    source = 'auto'
            present_t, _u, _ts = _present_for_loc(loc)
            terrains_out.append({
                'id': tid, 'name': name, 'type': kind,
                'capacite': capacite or None, 'products': prod_names, 'ventes': ventes,
                'location': ({'id': str(loc.get('id')), 'type': loc.get('type'),
                              'name': loc.get('name')} if loc else None),
                'match_source': source,
                'present': present_t,
            })
            if loc:
                gkey = 'loc::' + str(loc.get('id'))
                gname = loc.get('name')
            else:
                gkey = 'na::' + kind + '::' + _base(name).upper()
                gname = _base(name)
            g = groups.get(gkey)
            if not g:
                g = {'key': gkey, 'name': gname, 'type': kind,
                     'location': ({'id': str(loc.get('id')), 'type': loc.get('type'),
                                   'name': loc.get('name')} if loc else None),
                     'members': [], 'ventes': 0, 'capacite': 0, 'sources': set()}
                groups[gkey] = g
            g['members'].append({'name': name, 'products': prod_names, 'ventes': ventes})
            g['ventes'] += ventes
            g['capacite'] += (capacite or 0)
            if source:
                g['sources'].add(source)
    groups_out = []
    for g in groups.values():
        loc = g['location']
        present, upper, ts = _present_for_loc(loc) if loc else (None, None, None)
        cap = g['capacite'] or None
        if loc:
            gsrc = 'manual' if 'manual' in g['sources'] else 'auto'
        else:
            gsrc = 'none' if (g['sources'] and g['sources'] <= {'none'}) else None
        taux_vendus = round(present / g['ventes'] * 100) if (present is not None and g['ventes']) else None
        taux_cap = round(present / cap * 100) if (present is not None and cap) else None
        groups_out.append({
            'key': g['key'], 'name': g['name'], 'type': g['type'],
            'location': loc, 'match_source': gsrc,
            'members': g['members'], 'members_count': len(g['members']),
            'ventes': g['ventes'], 'capacite': cap,
            'present': present, 'upper_limit': upper,
            'taux_vendus': taux_vendus, 'taux_capacite': taux_cap,
            'timestamp': ts,
        })
    groups_out.sort(key=lambda x: (x['taux_vendus'] is None, -(x['taux_vendus'] or 0), x['name']))
    return {
        'event': event, 'year': year,
        'groups': groups_out,
        'terrains': terrains_out,
        'locations': [{'id': str(l.get('id')), 'type': l.get('type'),
                       'name': l.get('name')} for l in locations],
        'last_update_tickets': last_update,
    }


# --- Jeu factice ---------------------------------------------------------------

def _tk(*produits):
    return [{"days": "all", "product": p} for p in produits]


GLOBAL = {"_id": "___GLOBAL___", "live_controle_actif": True, "evenement": "24H AUTOS",
          "activation_timestamp": datetime(2026, 6, 10, 8, 0),
          "locations_selectionnees": [
              {"id": 101, "type": "Area", "name": "PRAIRIE"},
              {"id": 102, "type": "Area", "name": "Parking EXPO"},
              {"id": 103, "type": "Area", "name": "HOUX"},
              {"id": 104, "type": "Area", "name": "SANS COMPTEUR"},
              {"id": 105, "type": "Area", "name": "ARNAGE"}],
          "corrections_compteurs": {"101": 30}}

COMPTEURS = [
    {"requested_location_id": "101", "requested_location_type": "Area", "current": "400",
     "upper_limit": "N/A", "timestamp": datetime(2026, 6, 13, 12, 0)},
    {"requested_location_id": "101", "requested_location_type": "Area", "current": "530",
     "upper_limit": "N/A", "timestamp": datetime(2026, 6, 13, 12, 5)},
    {"requested_location_id": "102", "requested_location_type": "Area", "current": 2000,
     "upper_limit": 3500, "timestamp": datetime(2026, 6, 13, 12, 4)},
    {"requested_location_id": "103", "requested_location_type": "Area", "current": "5",
     "upper_limit": None, "timestamp": datetime(2026, 6, 13, 12, 3)},
    {"requested_location_id": "105", "requested_location_type": "Area", "current": "10",
     "upper_limit": None, "timestamp": datetime(2026, 6, 13, 12, 2)},
    # Meme id, autre type : jamais lu
    {"requested_location_id": "102", "requested_location_type": "Gate", "current": "9999",
     "upper_limit": None, "timestamp": datetime(2026, 6, 13, 12, 9)},
]

PARAM = {"event": "24H AUTOS", "year": "2026",
         "tickets": {"lastUpdate": "2026-06-13T10:00:00", "products": {
             "P Prairie": {"ventes": 900}, "P Expo": {"ventes": 2500}, "P Expo 3j": {"ventes": 300},
             "AA Houx": {"ventes": 0}, "P Mulsanne": {"ventes": 120}, "P Arnage": {"ventes": 50}}},
         "data": {
             "parkingsHoraires": [
                 {"id": "pr1", "name": "PRAIRIE 1", "capacite": 600, "ticketing": _tk("P Prairie")},
                 {"id": "pr2", "name": "PRAIRIE 2", "capacite": 400, "ticketing": _tk("P Prairie", "")},
                 {"id": "ex", "name": "EXPO AUTOS", "capacite": 3303, "ticketing": _tk("P Expo", "P Expo 3j")},
                 {"id": "ch", "name": "CHINETTI", "capacite": 144, "ticketing": []},
                 {"id": "mu", "name": "MULSANNE 12", "capacite": 0, "capacite_theorique": 250,
                  "ticketing": _tk("P Mulsanne", "Inconnu")},
                 {"name": "BLEU 3", "ticketing": _tk("P Bleu")},
                 {"id": "ar", "name": "ARNAGE NORD", "capacite": 200, "ticketing": _tk("P Arnage")},
             ],
             "campingsHoraires": [
                 {"id": "hx", "name": "HOUX", "capacite": 1523, "ticketing": _tk("AA Houx")},
             ]}}

MAPPING = {"event": "24H AUTOS", "year": "2026", "mappings": {
    "mu": {"cleared": True},
    "ar": {"location_id": "105", "location_type": "Area"},
    "pr2": {"location_id": "999"},   # location disparue : retombe sur l'auto
}}


def _db(**extra):
    cols = dict(parametrages=[PARAM], data_access=[GLOBAL] + COMPTEURS,
                terrain_location_mapping=[MAPPING])
    cols.update(extra)
    return FakeDb(**cols)


# --- Tests ---------------------------------------------------------------------

def test_module_identique_a_l_ancien_code():
    db = _db()
    attendu = _reference(db, GLOBAL, db['terrain_location_mapping'], "24H AUTOS", "2026")
    assert TF.calculer(db, "24H AUTOS", "2026", global_doc=GLOBAL) == attendu
    # Sans document global fourni : lu en base (lecture seule)
    assert TF.calculer(db, "24H AUTOS", "2026") == attendu
    # Le jeu passe bien par tous les chemins
    src = {t["name"]: t["match_source"] for t in attendu["terrains"]}
    assert src == {"PRAIRIE 1": "auto", "PRAIRIE 2": "auto", "EXPO AUTOS": "auto",
                   "MULSANNE 12": "none", "BLEU 3": None, "ARNAGE NORD": "manual", "HOUX": "auto"}
    prairie = next(g for g in attendu["groups"] if g["name"] == "PRAIRIE")
    assert prairie["present"] == 500 and prairie["capacite"] == 1000 and prairie["members_count"] == 2


@pytest.fixture
def route(monkeypatch):
    import app as A
    db = _db()
    monkeypatch.setattr(A, "db", db)
    monkeypatch.setattr(A, "COL_TERRAIN_MAP", db["terrain_location_mapping"])
    monkeypatch.setattr(A, "_hsh_read_global", lambda: GLOBAL)

    def appeler(qs):
        with A.app.test_request_context("/api/terrains/fill" + qs):
            rep = A.api_terrains_fill.__wrapped__()
            if isinstance(rep, tuple):
                return rep[0].get_json(), rep[1]
            return rep.get_json(), rep.status_code
    return A, db, appeler


def test_route_rend_le_meme_json_qu_avant(route):
    A, db, appeler = route
    attendu = _reference(db, GLOBAL, db['terrain_location_mapping'], "24H AUTOS", "2026")
    with A.app.app_context():
        from flask import json
        attendu_json = json.loads(json.dumps(attendu))
    corps, code = appeler("?event=24H%20AUTOS&year=2026")
    assert code == 200
    assert corps == attendu_json
    assert [g["name"] for g in corps["groups"]][:2] == ["Parking EXPO", "PRAIRIE"]


def test_route_parametres_manquants_400(route):
    _, _, appeler = route
    corps, code = appeler("?event=24H%20AUTOS")
    assert code == 400 and corps == {"error": "Missing event or year"}


def test_route_evenement_inconnu_listes_vides(route):
    A, db, appeler = route
    corps, code = appeler("?event=INCONNU&year=2026")
    assert code == 200 and corps["groups"] == [] and corps["terrains"] == []
    assert len(corps["locations"]) == 5 and corps["last_update_tickets"] is None


def test_vue_alfred_sans_ventes_ni_produits():
    r = TF.remplissage(_db(), "24H AUTOS", "2026")
    prairie = next(x for x in r if x["nom"] == "PRAIRIE")
    assert prairie == {"nom": "PRAIRIE", "type": "parking", "membres": ["PRAIRIE 1", "PRAIRIE 2"],
                       "occupe": 500, "capacite": 1000, "taux": 50,
                       "releve": datetime(2026, 6, 13, 12, 5), "associe": True}
    for x in r:
        assert not {"ventes", "products", "taux_vendus"} & set(x)
