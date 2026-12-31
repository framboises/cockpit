using Toybox.Position;
using Toybox.WatchUi;
using Toybox.Lang;

// Seul endroit qui allume et eteint le GPS. Plusieurs ecrans s'en servent, et
// l'ordre onHide / onShow entre deux vues n'est pas garanti : chacun s'inscrit
// sous son nom, et le GPS ne s'eteint que quand plus personne n'ecoute.
//
// LA POSITION NE QUITTE JAMAIS LA MONTRE : elle sert a mesurer ici des
// distances vers des points recus, jamais a etre envoyee au serveur.
module Gps {

    var mEcouteurs = {};
    var mPosition = null;       // [lat, lon] en degres, ou null

    function demarrer(qui, ecouteur) {
        var eteint = mEcouteurs.size() == 0;
        mEcouteurs.put(qui, ecouteur);
        if (eteint) {
            Position.enableLocationEvents(Position.LOCATION_CONTINUOUS,
                                          new Lang.Method(Gps, :surPosition));
        }
        surPosition(Position.getInfo());
    }

    function arreter(qui) {
        if (!mEcouteurs.hasKey(qui)) { return; }
        mEcouteurs.remove(qui);
        if (mEcouteurs.size() == 0) {
            Position.enableLocationEvents(Position.LOCATION_DISABLE,
                                          new Lang.Method(Gps, :surPosition));
            // Oubliee en sortant : au retour, elle serait plausible et fausse.
            mPosition = null;
        }
    }

    function allume() { return mEcouteurs.size() > 0; }

    function surPosition(info as Position.Info) as Void {
        if (info == null) { return; }
        // Sans fix, Garmin rend parfois 180/180 ou une position tres ancienne.
        if (info.position != null && info.accuracy != null
            && info.accuracy != Position.QUALITY_NOT_AVAILABLE) {
            var deg = info.position.toDegrees();
            mPosition = [deg[0], deg[1]];
        }
        var cles = mEcouteurs.keys();
        for (var i = 0; i < cles.size(); i += 1) {
            mEcouteurs[cles[i]].invoke(info);
        }
        WatchUi.requestUpdate();
    }

    function distance(lat, lon) {
        if (mPosition == null || lat == null || lon == null) { return null; }
        return Geo.distanceM(mPosition[0], mPosition[1], lat, lon);
    }
}
