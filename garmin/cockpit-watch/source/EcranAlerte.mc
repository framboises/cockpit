using Toybox.Graphics;
using Toybox.WatchUi;
using Toybox.Time;

// Alertes du dernier releve AVEC leur detail, en memoire seulement : le cache
// n'en garde qu'une version expurgee (Alertes.pourStockage).
module Vives {

    var mListe = [];

    function completer(a) {
        var id = Alerting.identifiant(a);
        for (var i = 0; i < mListe.size(); i += 1) {
            if (Alerting.identifiant(mListe[i]).equals(id)) { return mListe[i]; }
        }
        return a;
    }

    // Ligne au format de Listes, pour reprendre l'ecran de detail et ses
    // actions (guidage, prise en charge) sans rien redemander au serveur.
    function ligne(a) {
        var d = Alertes.detail(a);
        var texte = "";
        for (var i = 0; i < d.size(); i += 1) {
            texte += (i > 0 ? ". " : "") + d[i];
        }
        var p = Alertes.champ(a, Alertes.POSITION);
        var libelle = a[Alertes.LIBELLE] == null ? "" : a[Alertes.LIBELLE];
        return [Alertes.titre(a), libelle, a[Alertes.NIVEAU],
                p == null ? null : p[0], p == null ? null : p[1],
                Alertes.champ(a, Alertes.OBJET), Alertes.champ(a, Alertes.EPOCH),
                texte.length() > 0 ? texte : libelle,
                Alertes.champ(a, Alertes.PRENABLE) == 1 ? 1 : 0];
    }
}

// Une alerte en plein ecran : anneau, icone, titre, detail. La COULEUR dit le
// type, l'EPAISSEUR de l'anneau dit le niveau (1 a 3).
module EcranAlerte {

    const LIGNES = 4;
    const Y_ICONE = 24;
    const Y_TITRE = 74;
    const Y_HEURE = 108;
    const Y_DETAIL = 132;
    const H_DETAIL = 88;
    const Y_PIED = 226;

    var mIcones = {};

    function bitmap(id) {
        var b = mIcones[id];
        if (b == null) {
            b = WatchUi.loadResource(id);
            mIcones.put(id, b);
        }
        return b;
    }

    function anneau(niveau) {
        return niveau >= 3 ? 16 : niveau == 2 ? 10 : 5;
    }

    function agissable(a) {
        return Alertes.champ(a, Alertes.POSITION) != null
            || Alertes.champ(a, Alertes.PRENABLE) == 1;
    }

    // "22h14 . 2 min . 1/3"
    function sousTitre(a, rang, total, nowSec) {
        var t = Alertes.champ(a, Alertes.EPOCH);
        var out = t == null ? "" : Fmt.hour(t) + " . " + Fmt.age(nowSec - t);
        if (total > 1) {
            out += (out.length() > 0 ? " . " : "") + (rang + 1) + "/" + total;
        }
        return out;
    }

    function centre(dc, y, t, f, couleur, marge) {
        dc.setColor(couleur, Graphics.COLOR_TRANSPARENT);
        dc.drawText(dc.getWidth() / 2, y, f,
                    Pages.couper(dc, t, f, Pages.largeurUtile(dc, y, dc.getFontHeight(f)) - marge),
                    Graphics.TEXT_JUSTIFY_CENTER);
    }

    function dessiner(dc, a, rang, total) {
        var w = dc.getWidth();
        var f = Graphics.FONT_XTINY;
        var niveau = a[Alertes.NIVEAU] == null ? 1 : a[Alertes.NIVEAU];
        var genre = Alertes.champ(a, Alertes.GENRE);
        var couleur = Genres.couleur(genre);
        var trait = anneau(niveau);
        // Un texte a 4 px de l'anneau reste lisible en mouvement.
        var marge = 2 * (trait + 6);

        dc.setColor(couleur, Graphics.COLOR_TRANSPARENT);
        dc.setPenWidth(trait);
        dc.drawCircle(w / 2, w / 2, (w - trait) / 2);
        dc.setPenWidth(1);

        dc.drawBitmap(w / 2 - 24, Y_ICONE, bitmap(Genres.icone(genre)));
        centre(dc, Y_TITRE, Alertes.titre(a), Graphics.FONT_SMALL, couleur, marge);
        centre(dc, Y_HEURE, sousTitre(a, rang, total, Time.now().value()), f,
               Graphics.COLOR_LT_GRAY, marge);

        var h = dc.getFontHeight(f);
        // La plus etroite des lignes : la coupe ne depend pas du centrage.
        var dispo = Pages.largeurUtile(dc, Y_DETAIL + H_DETAIL - h, h) - marge;
        var source = Alertes.detail(a);
        if (source.size() == 0 && Alertes.champ(a, Alertes.LIBELLE) != null
            && !a[Alertes.LIBELLE].equals(Alertes.titre(a))) {
            source = [a[Alertes.LIBELLE]];
        }
        var lignes = [];
        for (var i = 0; i < source.size(); i += 1) {
            lignes.addAll(Pages.enLignes(dc, source[i], f, dispo));
        }
        if (lignes.size() > LIGNES) { lignes = lignes.slice(0, LIGNES); }
        var y = Y_DETAIL + (H_DETAIL - lignes.size() * h) / 2;
        for (var i = 0; i < lignes.size(); i += 1) {
            centre(dc, y + i * h, lignes[i], f, Graphics.COLOR_WHITE, marge);
        }
        centre(dc, Y_PIED, agissable(a) ? "START : agir" : "START : detail", f,
               Graphics.COLOR_LT_GRAY, marge);
    }
}
