using Toybox.WatchUi;
using Toybox.Graphics;
using Toybox.Time;

// Une ligne en entier : qui, ou, depuis quand. HAUT / BAS defilent le texte,
// START propose ce qu'on peut faire (se faire guider, prendre en charge).
class DetailView extends WatchUi.View {

    hidden const NB_LIGNES = 7;
    hidden var mLigne;
    hidden var mHaut = 0;
    hidden var mNb = 0;
    hidden var mEtat = null;        // suite d'une prise en charge
    hidden var mEtatCouleur = Graphics.COLOR_LT_GRAY;

    function initialize(ligne) {
        View.initialize();
        mLigne = ligne;
    }

    function ligne() { return mLigne; }
    function situee() { return mLigne[Listes.LAT] != null; }
    function prenable() { return mLigne[Listes.PRENABLE] == 1; }
    function etat() { return mEtat; }

    function defiler(pas) {
        var h = mHaut + pas * (NB_LIGNES - 1);
        if (h > mNb - NB_LIGNES) { h = mNb - NB_LIGNES; }
        mHaut = h < 0 ? 0 : h;
        WatchUi.requestUpdate();
    }

    function envoyerPrise() {
        mEtat = "envoi...";
        mEtatCouleur = Graphics.COLOR_LT_GRAY;
        Api.prendre(mLigne[Listes.IDENT], method(:surPrise));
        WatchUi.requestUpdate();
    }

    // Jamais "pris" sans le 200 du serveur : un collegue compterait dessus.
    function surPrise(code, par) as Void {
        mEtatCouleur = Graphics.COLOR_RED;
        if (code == 200) {
            mEtat = "pris en charge";
            mEtatCouleur = Graphics.COLOR_GREEN;
        } else if (code == 409) {
            mEtat = par == null ? "deja pris" : "pris : " + par;
            mEtatCouleur = Graphics.COLOR_ORANGE;
        } else if (code == 403) {
            mEtat = "droit absent";
        } else {
            mEtat = "ECHEC " + (Api.motErreur(code) != null ? Api.motErreur(code) : "");
        }
        if (code == 200 || code == 409) {
            mLigne[Listes.PRENABLE] = 0;
            Listes.oublier("alertes");
        }
        WatchUi.requestUpdate();
    }

    // Coupe entre les mots, a la corde de chaque ligne.
    function mettreEnLignes(dc, texte) {
        var f = Graphics.FONT_XTINY;
        // La plus etroite des lignes affichees : le texte defile.
        var dispo = Pages.largeurUtile(dc, yLigne(0), 22);
        var bas = Pages.largeurUtile(dc, yLigne(NB_LIGNES - 1), 22);
        if (bas < dispo) { dispo = bas; }
        dispo -= 8;
        var lignes = [];
        var reste = texte;
        while (reste.length() > 0) {
            if (dc.getTextWidthInPixels(reste, f) <= dispo) {
                lignes.add(reste);
                break;
            }
            var n = Pages.couper(dc, reste, f, dispo).length();
            var pos = n;
            while (pos > 0 && !reste.substring(pos, pos + 1).equals(" ")) { pos -= 1; }
            if (pos == 0) { pos = n; }
            lignes.add(reste.substring(0, pos));
            while (pos < reste.length() && reste.substring(pos, pos + 1).equals(" ")) { pos += 1; }
            reste = reste.substring(pos, reste.length());
        }
        return lignes;
    }

    hidden function yLigne(i) { return 76 + 22 * i; }

    hidden function centre(dc, y, t, couleur) {
        var f = Graphics.FONT_XTINY;
        dc.setColor(couleur, Graphics.COLOR_TRANSPARENT);
        dc.drawText(dc.getWidth() / 2, y, f,
                    Pages.couper(dc, t, f, Pages.largeurUtile(dc, y, dc.getFontHeight(f)) - 4),
                    Graphics.TEXT_JUSTIFY_CENTER);
    }

    function onUpdate(dc) {
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
        dc.clear();
        var n = mLigne[Listes.NIVEAU];
        centre(dc, 24, mLigne[Listes.TITRE],
               n >= 3 ? Graphics.COLOR_RED : n == 2 ? Graphics.COLOR_ORANGE
               : n == 1 ? Graphics.COLOR_YELLOW : Graphics.COLOR_WHITE);
        var sous = mLigne[Listes.DETAIL];
        if (mLigne[Listes.EPOCH] != null) {
            sous = Fmt.age(Time.now().value() - mLigne[Listes.EPOCH]) + " . " + sous;
        }
        centre(dc, 47, sous, Graphics.COLOR_LT_GRAY);

        var lignes = mettreEnLignes(dc, mLigne[Listes.TEXTE]);
        mNb = lignes.size();
        for (var i = 0; i < NB_LIGNES && mHaut + i < mNb; i += 1) {
            centre(dc, yLigne(i), lignes[mHaut + i], Graphics.COLOR_WHITE);
        }
        if (mEtat != null) {
            Pages.ecrirePied(dc, mEtat, mEtatCouleur);
        } else if (situee() || prenable()) {
            Pages.ecrirePied(dc, "START : agir", Graphics.COLOR_DK_GRAY);
        } else if (mHaut + NB_LIGNES < mNb) {
            Pages.ecrirePied(dc, "BAS : suite", Graphics.COLOR_DK_GRAY);
        }
    }
}

class DetailDelegate extends WatchUi.BehaviorDelegate {

    hidden var mDetail;
    hidden var mVue;

    function initialize(detail, vue) {
        BehaviorDelegate.initialize();
        mDetail = detail;
        mVue = vue;
    }

    function onNextPage() { mDetail.defiler(1); return true; }
    function onPreviousPage() { mDetail.defiler(-1); return true; }

    function onSelect() {
        if (!mDetail.situee() && !mDetail.prenable()) { return true; }
        var menu = new WatchUi.Menu2({:title => "Agir"});
        if (mDetail.prenable()) {
            menu.addItem(new WatchUi.MenuItem("Je prends", "vu par tout le PC", :prendre, {}));
        }
        if (mDetail.situee()) {
            menu.addItem(new WatchUi.MenuItem("M'y guider", null, :guider, {}));
        }
        WatchUi.pushView(menu, new AgirDelegate(mDetail, mVue), WatchUi.SLIDE_UP);
        return true;
    }

    function onBack() { WatchUi.popView(WatchUi.SLIDE_RIGHT); return true; }
}

class AgirDelegate extends WatchUi.Menu2InputDelegate {

    hidden var mDetail;
    hidden var mVue;

    function initialize(detail, vue) {
        Menu2InputDelegate.initialize();
        mDetail = detail;
        mVue = vue;
    }

    function onSelect(item) {
        WatchUi.popView(WatchUi.SLIDE_IMMEDIATE);
        if (item.getId() == :prendre) {
            // Un appui de trop dans une poche ne doit engager personne.
            WatchUi.pushView(new WatchUi.Confirmation("Prendre en charge ?"),
                             new PriseDelegate(mDetail), WatchUi.SLIDE_UP);
            return;
        }
        Cible.definir(mDetail.ligne(), false);
        WatchUi.popView(WatchUi.SLIDE_IMMEDIATE);   // le detail
        WatchUi.popView(WatchUi.SLIDE_IMMEDIATE);   // la liste
        mVue.setPage(CockpitView.PAGE_GUIDAGE);
    }

    function onBack() { WatchUi.popView(WatchUi.SLIDE_DOWN); }
}

class PriseDelegate extends WatchUi.ConfirmationDelegate {

    hidden var mDetail;

    function initialize(detail) {
        ConfirmationDelegate.initialize();
        mDetail = detail;
    }

    function onResponse(reponse) {
        if (reponse == WatchUi.CONFIRM_YES) { mDetail.envoyerPrise(); }
        return true;
    }
}

// START sur la page Guidage.
class GuidageDelegate extends WatchUi.Menu2InputDelegate {

    hidden var mVue;

    function initialize(vue) {
        Menu2InputDelegate.initialize();
        mVue = vue;
    }

    function onSelect(item) {
        WatchUi.popView(WatchUi.SLIDE_IMMEDIATE);
        if (item.getId() == :lieu) { mVue.pageView(CockpitView.PAGE_GUIDAGE).enregistrerWaypoint(); }
        if (item.getId() == :stop) { Cible.effacer(); }
        if (item.getId() == :balises) { mVue.setPage(CockpitView.PAGE_BALISES); }
    }

    function onBack() { WatchUi.popView(WatchUi.SLIDE_DOWN); }
}
