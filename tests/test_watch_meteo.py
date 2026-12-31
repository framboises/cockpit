"""Previsions de la montre : dates, seuils et jours incomplets."""

from datetime import datetime, timezone

import watch_meteo
from conftest import FakeDb


def _bloc(heure, rafale=10.0, pluie=0.0):
    return {"heure": heure, "temperature_c": 12, "pluie_mm": pluie,
            "vent_moyen_kmh": 8, "vent_rafale_kmh": rafale}


class TestHeures:
    def test_la_frise_franchit_minuit(self, monkeypatch):
        monkeypatch.setattr(watch_meteo.meteo_etat, "etat_mur", lambda d, n: {
            "prochaines": [_bloc("22:00"), _bloc("23:00"), _bloc("00:00"), _bloc("01:00")]})
        epochs = [h[0] for h in watch_meteo.heures(FakeDb(), datetime(2026, 8, 14, 22, 10))]
        assert [b - a for a, b in zip(epochs, epochs[1:])] == [3600] * 3
        # 22h a Paris l'ete = 20h UTC.
        assert datetime.fromtimestamp(epochs[0], timezone.utc).hour == 20

    def test_niveaux_du_mur_et_flottants(self, monkeypatch):
        monkeypatch.setattr(watch_meteo.meteo_etat, "etat_mur", lambda d, n: {
            "prochaines": [_bloc("12:00", 39, 4), _bloc("13:00", 40, 5), _bloc("14:00", 80, 15)]})
        h = watch_meteo.heures(FakeDb(), datetime(2026, 8, 14, 12, 0))
        assert [x[5] for x in h] == [0, 1, 3]
        assert [x[6] for x in h] == [0, 1, 2]
        # .format() n'existe que sur Float en Monkey C.
        assert all(isinstance(v, float) for v in h[0][1:5])


class TestJours:
    def _jour(self, date, nb):
        return {"Date": date, "Heures": [
            {"Heure": "%02d:00" % i, "Température (°C)": 10 + i % 5, "Pluviométrie (mm)": 0.5,
             "Vent rafale (km/h)": 45, "Vent moyen (km/h)": 20} for i in range(nb)]}

    def test_demain_seulement_et_jour_incomplet_ecarte(self):
        db = FakeDb(meteo_previsions=[self._jour("2026-08-14", 24), self._jour("2026-08-15", 24),
                                      self._jour("2026-08-16", 5)])
        j = watch_meteo.jours(db, datetime(2026, 8, 14, 12, 0))
        assert len(j) == 1
        assert datetime.fromtimestamp(j[0][0], timezone.utc).day == 15
        assert j[0][1:6] == [10, 14, 12.0, 45.0, 1]

    def test_une_moitie_en_panne_laisse_l_autre(self, monkeypatch):
        def casse(d, n):
            raise RuntimeError("piaf")
        monkeypatch.setattr(watch_meteo.meteo_etat, "etat_mur", casse)
        db = FakeDb(meteo_previsions=[self._jour("2026-08-15", 24)])
        r = watch_meteo.previsions(db, datetime(2026, 8, 14, 12, 0))
        assert r["h"] is None and len(r["j"]) == 1
