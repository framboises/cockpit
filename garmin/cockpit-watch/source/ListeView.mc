using Toybox.WatchUi;
using Toybox.Graphics;
using Toybox.Time;

// Page du cycle qui montre les quatre premieres lignes d'une liste : Balises
// (les plus proches) et Portes (les plus tendues). START ouvre la liste
// entiere, ou l'on choisit.
class ListeView extends WatchUi.View {

    hidden const PAR_ECRAN = 4;
    hidden var mQuoi;

    function initialize(quoi) {
        View.initialize();
        mQuoi = quoi;
    }

    function quoi() { return mQuoi; }

    function activer() {
        if (mQuoi.equals("balises")) {
            Gps.demarrer("page", method(:surPosition));
        }
        Listes.charger(mQuoi);
    }

    function desactiver() { Gps.arreter("page"); }

    function surPosition(info) as Void { Listes.charger(mQuoi); }

    function lignes() {
        var l = Listes.lignes(mQuoi);
        if (l == null) { return []; }
        return mQuoi.equals("balises") ? Listes.parDistance(l) : l;
    }

    hidden function couleur(n) {
        if (n >= 3) { return Graphics.COLOR_RED; }
        if (n == 2) { return Graphics.COLOR_ORANGE; }
        if (n == 1) { return Graphics.COLOR_YELLOW; }
        return Graphics.COLOR_LT_GRAY;
    }

    function onUpdate(dc) {
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
        dc.clear();
        var w = dc.getWidth();
        var f = Graphics.FONT_XTINY;
        var hX = dc.getFontHeight(f);
        var balises = mQuoi.equals("balises");
        dc.setColor(Graphics.COLOR_LT_GRAY, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, 26, f, balises ? "BALISES" : "PORTES",
                    Graphics.TEXT_JUSTIFY_CENTER);

        var motif = Listes.motif(mQuoi);
        if (motif != null) {
            dc.setColor(Graphics.COLOR_DK_GRAY, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, 123, Graphics.FONT_SMALL, motif,
                        Graphics.TEXT_JUSTIFY_CENTER);
            if (motif.equals("droit absent")) {
                dc.drawText(w / 2, 163, f, "a cocher dans Cockpit",
                            Graphics.TEXT_JUSTIFY_CENTER);
            }
            Pages.dessinerPiedHorsLigne(dc);
            return;
        }

        var now = Time.now().value();
        var l = lignes();
        for (var i = 0; i < PAR_ECRAN && i < l.size(); i += 1) {
            var y = 58 + 47 * i;
            var demi = (Pages.largeurUtile(dc, y, hX) - 16) / 2;
            var droite = balises
                ? Listes.metres(Gps.distance(l[i][Listes.LAT], l[i][Listes.LON])) : "";
            var place = demi * 2 - 8 - dc.getTextWidthInPixels(droite, f);
            dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2 - demi, y, f, Pages.couper(dc, l[i][Listes.TITRE], f, place),
                        Graphics.TEXT_JUSTIFY_LEFT);
            dc.drawText(w / 2 + demi, y, f, droite, Graphics.TEXT_JUSTIFY_RIGHT);
            var detail = l[i][Listes.DETAIL];
            var age = balises ? Listes.ageNotable(l[i], now) : null;
            if (age != null) { detail += " . " + age; }
            demi = (Pages.largeurUtile(dc, y + 19, hX) - 16) / 2;
            dc.setColor(couleur(l[i][Listes.NIVEAU]), Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2 - demi, y + 19, f, Pages.couper(dc, detail, f, demi * 2),
                        Graphics.TEXT_JUSTIFY_LEFT);
        }

        if (Pages.dessinerPiedHorsLigne(dc)) { return; }
        Pages.ecrirePied(dc, balises && Gps.mPosition == null ? "recherche GPS"
                             : "START : les " + l.size(), Graphics.COLOR_DK_GRAY);
    }
}

// La liste entiere, en menu natif : HAUT / BAS defilent, START choisit.
class ListeMenu extends WatchUi.Menu2 {

    hidden var mQuoi;
    hidden var mLignes = null;      // figees a l'ouverture : l'ordre ne bouge
                                    // pas sous le doigt, seules les valeurs
    hidden var mNb = 0;
    hidden var mAvecPosition = false;

    function initialize(quoi) {
        Menu2.initialize({:title => Listes.nom(quoi)});
        mQuoi = quoi;
        remplir();
    }

    function quoi() { return mQuoi; }
    function ligne(i) { return (mLignes == null || i < 0) ? null : mLignes[i]; }
    function nombre() { return mNb; }

    function onShow() {
        Menu2.onShow();
        Listes.mEcouteur = method(:surListe);
        if (mQuoi.equals("balises")) { Gps.demarrer("menu", method(:surPosition)); }
        Listes.charger(mQuoi);
    }

    function onHide() {
        Menu2.onHide();
        Gps.arreter("menu");
        Listes.mEcouteur = null;
    }

    function surPosition(info) as Void {
        Listes.charger(mQuoi);
        // Premier fix apres l'ouverture : c'est le seul moment ou l'on retrie.
        if (!mAvecPosition && Gps.mPosition != null) { remplir(); } else { majValeurs(); }
    }

    function surListe(quoi) as Void {
        if (!quoi.equals(mQuoi)) { return; }
        if (mLignes == null || !quoi.equals("balises")) { remplir(); return; }
        var fraiches = Listes.lignes(quoi);
        if (fraiches == null) { remplir(); return; }
        for (var i = 0; i < mLignes.size(); i += 1) {
            var l = Listes.parIdent(fraiches, mLignes[i][Listes.IDENT]);
            if (l != null) { mLignes[i] = l; }
        }
        majValeurs();
    }

    function remplir() {
        while (mNb > 0) {
            mNb -= 1;
            deleteItem(mNb);
        }
        var motif = Listes.motif(mQuoi);
        if (motif != null) {
            mLignes = null;
            addItem(new WatchUi.MenuItem(motif, motif.equals("droit absent")
                                         ? "a cocher dans Cockpit" : null, -1, {}));
            mNb = 1;
            return;
        }
        mAvecPosition = Gps.mPosition != null;
        var source = Listes.lignes(mQuoi);
        if (mQuoi.equals("balises")) { source = Listes.parDistance(source); }
        mLignes = source.slice(0, null);
        var now = Time.now().value();
        for (var i = 0; i < mLignes.size(); i += 1) {
            addItem(new WatchUi.MenuItem(mLignes[i][Listes.TITRE],
                                         Listes.sousTitre(mQuoi, mLignes[i], now), i, {}));
        }
        mNb = mLignes.size();
    }

    hidden function majValeurs() {
        if (mLignes == null) { return; }
        var now = Time.now().value();
        for (var i = 0; i < mLignes.size(); i += 1) {
            getItem(i).setSubLabel(Listes.sousTitre(mQuoi, mLignes[i], now));
        }
        WatchUi.requestUpdate();
    }
}

class ListeMenuDelegate extends WatchUi.Menu2InputDelegate {

    hidden var mMenu;
    hidden var mVue;

    function initialize(menu, vue) {
        Menu2InputDelegate.initialize();
        mMenu = menu;
        mVue = vue;
    }

    function onSelect(item) {
        var l = mMenu.ligne(item.getId());
        if (l == null) { return; }
        if (mMenu.quoi().equals("balises")) {
            // Une balise ne sert qu'a s'y rendre : le choix lance le guidage.
            Cible.definir(l, true);
            WatchUi.popView(WatchUi.SLIDE_IMMEDIATE);
            mVue.setPage(CockpitView.PAGE_GUIDAGE);
            return;
        }
        var detail = new DetailView(l);
        WatchUi.pushView(detail, new DetailDelegate(detail, mVue, true), WatchUi.SLIDE_LEFT);
    }

    function onBack() { WatchUi.popView(WatchUi.SLIDE_DOWN); }
}
