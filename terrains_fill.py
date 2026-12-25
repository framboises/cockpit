"""Remplissage des terrains (parkings / campings) : presents live vs ventes et capacite.

Calcul extrait de la route /api/terrains/fill (app.py) pour etre partage avec
Alfred (cockpit_lieux). La route appelle `calculer` et rend son resultat TEL
QUEL : meme JSON qu'avant l'extraction (tests/test_terrains_fill.py compare
avec une copie figee de l'ancien code).

Association terrain (parametrages) <-> compteur live-access
(locations_selectionnees du document global de data_access) : override manuel
persiste dans terrain_location_mapping, sinon auto-match par nom normalise.
Seuls les terrains qui portent une billetterie (`ticketing`) sont suivis,
comme sur l'ecran Terrains.

Module pur : `db` en argument, aucun import Flask ni app, lecture seule.
"""

import re
import unicodedata

HSH_GLOBAL_ID = "___GLOBAL___"

_TERRAIN_STOPWORDS = {"PARKING", "PARK", "CAMPING", "AA", "AIRE", "ACCUEIL", "P", "PK", "CP"}


def norm_terrain_name(s):
    """Normalise un nom de terrain/location pour le matching (sans accents/casse/bruit)."""
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode('ascii').upper()
    s = re.sub(r'[^A-Z0-9]+', ' ', s)
    toks = [t for t in s.split() if t and t not in _TERRAIN_STOPWORDS]
    return ' '.join(toks)


def terrain_base_name(name):
    """Nom de base d'un terrain en retirant le numero de parcelle final.
    'PRAIRIE 1' -> 'PRAIRIE', 'MULSANNE 12' -> 'MULSANNE', 'EXPO AUTOS' inchange."""
    s = (name or '').strip()
    s2 = re.sub(r'\s*\d+\s*$', '', s).strip()
    return s2 or s


def auto_match_location(terrain_name, locations_norm):
    """locations_norm: liste de (loc, normname). Retourne la meilleure loc ou None."""
    tn = norm_terrain_name(terrain_name)
    if not tn:
        return None
    tset = set(tn.split())
    best, best_score = None, 0.0
    for loc, ln in locations_norm:
        if not ln:
            continue
        if ln == tn:
            return loc  # match exact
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


def lire_global(db):
    """Document global du live-controle, en LECTURE seule ({} s'il manque).
    La route passe le sien (_hsh_read_global, qui le cree s'il manque)."""
    return db['data_access'].find_one({'_id': HSH_GLOBAL_ID}) or {}


def calculer(db, event, year, global_doc=None, illisible_inconnu=False):
    """Dict rendu par /api/terrains/fill : groups (agregats par compteur),
    terrains (par parcelle), locations, last_update_tickets.

    illisible_inconnu : un `current` absent ou non entier donne present = None ;
    par defaut il vaut 0 s'il est vide et leve sinon."""
    param = db['parametrages'].find_one({'event': event, 'year': year}, {'_id': 0}) or {}
    data = param.get('data', {}) or {}
    products = (param.get('tickets', {}) or {}).get('products', {}) or {}
    last_update = (param.get('tickets', {}) or {}).get('lastUpdate')

    if global_doc is None:
        global_doc = lire_global(db)
    locations = global_doc.get('locations_selectionnees', []) or []
    corrections = global_doc.get('corrections_compteurs', {}) or {}

    # Dernier compteur live par location activee
    counters = {}
    for loc in locations:
        lid = str(loc.get('id'))
        c = db['data_access'].find_one(
            {'requested_location_id': lid, 'requested_location_type': loc.get('type')},
            sort=[('timestamp', -1)],
            projection={'_id': 0, 'current': 1, 'upper_limit': 1, 'timestamp': 1}
        )
        counters[lid] = c

    locations_norm = [(loc, norm_terrain_name(loc.get('name', ''))) for loc in locations]
    map_doc = db['terrain_location_mapping'].find_one({'event': event, 'year': str(year)}) or {}
    mappings = map_doc.get('mappings', {}) or {}

    def _present_for_loc(loc):
        """(present, upper_limit, ts) du compteur d'une location, ou (None,None,None)."""
        if not loc:
            return None, None, None
        c = counters.get(str(loc.get('id')))
        if not c:
            return None, None, None
        corr = int(corrections.get(str(loc.get('id')), 0) or 0)
        if illisible_inconnu:
            try:
                present = max(int(c.get('current')) - corr, 0)
            except (TypeError, ValueError):
                present = None
        else:
            present = max(int(c.get('current', 0) or 0) - corr, 0)
        cts = c.get('timestamp')
        ts = (cts.isoformat() + 'Z') if hasattr(cts, 'isoformat') else None
        return present, c.get('upper_limit'), ts

    terrains_out = []   # par parcelle -> alimente la modale d'association
    groups = {}         # cle compteur (ou nom de base) -> agregat -> alimente le board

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

            # Association : manuel d'abord, sinon auto (sauf si explicitement vide)
            loc = None
            source = None
            manual = mappings.get(tid)
            if manual and manual.get('location_id'):
                loc = next((l for l in locations if str(l.get('id')) == str(manual['location_id'])), None)
                if loc:
                    source = 'manual'
            if manual and manual.get('cleared'):
                source = 'none'                              # association volontairement vide
            elif loc is None:
                loc = auto_match_location(name, locations_norm)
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

            # Agregation : par compteur si associe (fusionne PRAIRIE 1/2/3 -> compteur
            # PRAIRIE), sinon par nom de base (numero de parcelle retire).
            if loc:
                gkey = 'loc::' + str(loc.get('id'))
                gname = loc.get('name')
            else:
                gkey = 'na::' + kind + '::' + terrain_base_name(name).upper()
                gname = terrain_base_name(name)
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
    # associes (avec taux) en premier, du plus rempli au moins, puis non associes
    groups_out.sort(key=lambda x: (x['taux_vendus'] is None, -(x['taux_vendus'] or 0), x['name']))

    return {
        'event': event, 'year': year,
        'groups': groups_out,
        'terrains': terrains_out,
        'locations': [{'id': str(l.get('id')), 'type': l.get('type'),
                       'name': l.get('name')} for l in locations],
        'last_update_tickets': last_update,
    }


def remplissage(db, event, year, global_doc=None, illisible_inconnu=False):
    """Vue reduite pour Alfred, par compteur : {nom, type, membres, occupe,
    capacite, taux, releve, associe}. AUCUNE vente ni produit : occupe /
    capacite / taux (occupe / capacite) seulement. `releve` = datetime naif
    UTC du dernier compteur (None si aucun)."""
    from datetime import datetime
    out = []
    for g in calculer(db, event, year, global_doc, illisible_inconnu)['groups']:
        ts = g.get('timestamp')
        releve = None
        if ts:
            try:
                releve = datetime.fromisoformat(ts.rstrip('Z'))
            except ValueError:
                releve = None
        out.append({
            'nom': g['name'], 'type': g['type'],
            'membres': [m['name'] for m in g['members']],
            'occupe': g['present'], 'capacite': g['capacite'], 'taux': g['taux_capacite'],
            'releve': releve, 'associe': g['location'] is not None,
        })
    return out
