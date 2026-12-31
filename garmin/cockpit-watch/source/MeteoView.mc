using Toybox.WatchUi;
using Toybox.Graphics;
using Toybox.Time;

// Meteo : un livret feuillete avec START, comme la page trafic.
//
//   sous-page 0   maintenant -- mesures de l'heure en cours, pluie, consigne
//   puis          les heures a venir, six par ecran (pluie, vent, rafales)
//   puis          les jours a venir, quatre par ecran
//
// La sous-page 0 vient du payload normal (Pages "me"), donc du cache. Les
// previsions sont demandees a /meteo a l'ouverture de la page et gardees en
// Storage : elles restent valables des heures, meme telephone hors de portee.
//
// Le mur decide, la montre repete : AUCUN SEUIL METEO n'est ecrit ici. Les
// niveaux (`cl`, `vg`, et ceux des previsions) viennent du serveur.
class MeteoView extends WatchUi.View {

    // Mesure sur l'ecran reel (280x280) : six lignes de 26 px a partir de 74
    // finissent a 226, au-dessus du pied (241). Quatre jours de deux lignes,
    // meme grille que les axes du trafic.
    hidden const HEURES_PAR_ECRAN = 6;
    hidden const JOURS_PAR_ECRAN = 4;

    // Au-dela, la page redemande les previsions quand elle est affichee.
    hidden const RAFRAICHIR_S = 900;

    hidden var mSousPage = 0;
    hidden var mPrevisions = null;    // {"rx", "h", "j"} ou null
    hidden var mLu = false;           // le Storage a-t-il ete consulte ?

    function initialize() {
        View.initialize();
    }

    // --- Chargement -----------------------------------------------------

    function activer() {
        var p = previsions();
        if (p == null || Time.now().value() - p["rx"] > RAFRAICHIR_S) {
            Api.fetchMeteo(method(:onRecues));
        }
    }

    function onRecues(ok, p) as Void {
        if (ok && p != null) {
            mPrevisions = p;
            mLu = true;
            Cache.saveMeteo(p);
        }
        WatchUi.requestUpdate();
    }

    hidden function previsions() {
        if (!mLu) {
            mPrevisions = Cache.loadMeteo();
            mLu = true;
        }
        return mPrevisions;
    }

    // Lignes de `cle` pas encore revolues. `duree` : validite d'une ligne
    // apres son epoch (une heure pour une heure, douze pour un jour date de
    // midi). Un cache ancien se raccourcit donc tout seul au lieu de montrer
    // des previsions deja passees.
    hidden function aVenir(cle, duree) {
        var p = previsions();
        var brut = (p != null) ? p[cle] : null;
        var out = [];
        if (brut == null) { return out; }
        var now = Time.now().value();
        for (var i = 0; i < brut.size(); i += 1) {
            if (brut[i][0] + duree > now) { out.add(brut[i]); }
        }
        return out;
    }

    function heures() { return aVenir("h", 3600); }
    function jours() { return aVenir("j", 43200); }

    // --- Etat du livret (public : testable en VALEUR) --------------------

    hidden function nbEcrans(n, parEcran) {
        return (n + parEcran - 1) / parEcran;
    }

    function nbSousPages() {
        return 1 + nbEcrans(heures().size(), HEURES_PAR_ECRAN)
                 + nbEcrans(jours().size(), JOURS_PAR_ECRAN);
    }

    // Borne a la lecture : la liste raccourcit au fil des heures.
    function sousPage() {
        var n = nbSousPages();
        return mSousPage >= n ? n - 1 : mSousPage;
    }

    function sousPageSuivante() {
        mSousPage = (sousPage() + 1) % nbSousPages();
        activer();
        WatchUi.requestUpdate();
    }

    function remiseAZero() {
        mSousPage = 0;
    }

    // --- Mise en forme ---------------------------------------------------

    // Echelle 0-3 partagee par `cl` (consigne) et `vg` (vigilance). Jamais la
    // couleur seule : chaque appel accompagne un texte.
    hidden function couleurNiveau(n) {
        if (n == null) { return Graphics.COLOR_DK_GRAY; }
        if (n >= 3) { return Graphics.COLOR_RED; }
        if (n == 2) { return Graphics.COLOR_ORANGE; }
        if (n == 1) { return Graphics.COLOR_YELLOW; }
        return Graphics.COLOR_GREEN;
    }

    // Dans un tableau, une valeur sans alerte reste blanche : une colonne
    // entiere en vert noierait la seule case qui compte.
    hidden function couleurValeur(n) {
        return (n == null || n < 1) ? Graphics.COLOR_WHITE : couleurNiveau(n);
    }

    hidden function formatTemp(tc) {
        if (tc == null) { return Fmt.DASH; }
        return tc.format("%.1f") + " C";
    }

    hidden function entier(n) {
        if (n == null) { return Fmt.DASH; }
        return n.format("%.0f");
    }

    // "-" et non "0.0" : la colonne se lit d'un coup d'oeil, seules les
    // heures de pluie ressortent. Une valeur INCONNUE reste "--".
    function formatPluie(mm) {
        if (mm == null) { return Fmt.DASH; }
        if (mm < 0.05) { return "-"; }
        return mm.format("%.1f");
    }

    hidden function formatMmh(n) {
        if (n == null) { return Fmt.DASH; }
        return n.format("%.1f") + " mm/h";
    }

    // Vent de l'HEURE EN COURS, nomme comme tel : sans le mot, il paraissait
    // contredire la consigne coloree dessous, qui porte sur les heures a venir.
    function ligneVent(v, rf) {
        return "actuel : vent " + entier(v) + ", rafales " + entier(rf) + " km/h";
    }

    // Position de la derniere espace avant laquelle `texte` tient dans
    // `dispo`, la longueur entiere s'il tient, ou -1.
    hidden function coupure(dc, texte, font, dispo) {
        if (dc.getTextWidthInPixels(texte, font) <= dispo) {
            return texte.length();
        }
        var pos = -1;
        for (var i = 0; i < texte.length(); i += 1) {
            if (texte.substring(i, i + 1).equals(" ")) {
                if (dc.getTextWidthInPixels(texte.substring(0, i), font) > dispo) {
                    break;
                }
                pos = i;
            }
        }
        return pos;
    }

    hidden function ajusterTexte(dc, texte, font, dispo) {
        var t = texte;
        while (t.length() > 1 && dc.getTextWidthInPixels(t, font) > dispo) {
            t = t.substring(0, t.length() - 1);
        }
        return t;
    }

    // Repartit la consigne sur au plus `dispos.size()` lignes (une corde par
    // ligne). << Chiffres — action >> : les chiffres prennent la premiere
    // ligne s'ils y tiennent, l'action les suivantes. Coupe toujours au mot.
    // Publique pour rester testable en VALEUR : une troncature ne leve rien.
    function couperConsigne(dc, texte, font, dispos) {
        var lignes = [];
        var reste = texte;
        var sep = texte.find(" — ");
        if (sep != null
            && dc.getTextWidthInPixels(texte.substring(0, sep), font) <= dispos[0]) {
            lignes.add(texte.substring(0, sep));
            reste = texte.substring(sep + 3, texte.length());
        }
        while (reste.length() > 0 && lignes.size() < dispos.size()) {
            var dispo = dispos[lignes.size()];
            var pos = coupure(dc, reste, font, dispo);
            if (pos <= 0) {
                lignes.add(ajusterTexte(dc, reste, font, dispo));
                break;
            }
            lignes.add(reste.substring(0, pos));
            reste = (pos < reste.length())
                    ? reste.substring(pos + 1, reste.length()) : "";
        }
        return lignes;
    }

    // --- Rendu -----------------------------------------------------------

    function onUpdate(dc) {
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
        dc.clear();
        var page = sousPage();
        var total = nbSousPages();
        var ecransHeures = nbEcrans(heures().size(), HEURES_PAR_ECRAN);
        if (page == 0) {
            var meteo = Pages.bloc(Cache.loadPages(), "me");
            dessinerMaintenant(dc, meteo);
            Pages.dessinerPied(dc, meteo, null);
        } else {
            if (page <= ecransHeures) {
                dessinerHeures(dc, page - 1);
            } else {
                dessinerJours(dc, page - 1 - ecransHeures);
            }
            Pages.dessinerPied(dc, {"t" => previsions()["rx"]}, null);
        }
        Pages.dessinerPagination(dc, page, total);
    }

    // Le bloc est date par le run du radar, renouvele toutes les cinq a quinze
    // minutes. Passe une heure, << pas de pluie >> ne veut plus rien dire.
    function pluiePerimee(meteo) {
        return meteo["t"] == null || Time.now().value() - meteo["t"] > 3600;
    }

    hidden function centre(dc, y, texte, couleur) {
        dc.setColor(couleur, Graphics.COLOR_TRANSPARENT);
        var h = dc.getFontHeight(Graphics.FONT_XTINY);
        dc.drawText(dc.getWidth() / 2, y, Graphics.FONT_XTINY,
                    ajusterTexte(dc, texte, Graphics.FONT_XTINY,
                                 Pages.largeurUtile(dc, y, h)),
                    Graphics.TEXT_JUSTIFY_CENTER);
    }

    hidden function dessinerMaintenant(dc, meteo) {
        var hX = dc.getFontHeight(Graphics.FONT_XTINY);
        var hM = dc.getFontHeight(Graphics.FONT_MEDIUM);
        var pas = hX + 2;

        var y = 24;
        centre(dc, y, "METEO", Graphics.COLOR_LT_GRAY);
        y += pas;

        // Vigilance Meteo-France, distincte de la consigne du mur. Muette
        // quand elle est verte ou inconnue.
        var vg = (meteo != null) ? meteo["vg"] : null;
        var motVigilance = Pages.vigilanceMot(vg);
        if (motVigilance != null) {
            centre(dc, y, motVigilance, couleurNiveau(vg));
            y += pas;
        }

        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_TRANSPARENT);
        dc.drawText(dc.getWidth() / 2, y, Graphics.FONT_MEDIUM,
                    formatTemp(meteo != null ? meteo["tc"] : null),
                    Graphics.TEXT_JUSTIFY_CENTER);
        y += hM + 2;

        centre(dc, y, ligneVent(meteo != null ? meteo["v"] : null,
                                meteo != null ? meteo["rf"] : null),
               Graphics.COLOR_LT_GRAY);
        y += pas;

        // Pluie : inconnue, aucune attendue, en cours (pl == 0), a venir.
        if (meteo == null) {
            centre(dc, y, "pluie --", Graphics.COLOR_DK_GRAY);
        } else if (meteo["pl"] == null && pluiePerimee(meteo)) {
            // Un radar muet n'est pas un ciel sec.
            centre(dc, y, "pluie : radar muet", Graphics.COLOR_DK_GRAY);
        } else if (meteo["pl"] == null) {
            centre(dc, y, "pas de pluie attendue", Graphics.COLOR_DK_GRAY);
        } else if (meteo["pl"] == 0) {
            centre(dc, y, "pluie en cours (" + formatMmh(meteo["pm"]) + ")",
                   Graphics.COLOR_WHITE);
        } else {
            centre(dc, y, "pluie dans " + meteo["pl"].toString() + " min ("
                          + formatMmh(meteo["pm"]) + ")", Graphics.COLOR_WHITE);
        }
        y += pas;

        // La consigne du mur : une heure, des chiffres, une action.
        if (meteo == null) {
            centre(dc, y, Fmt.DASH, Graphics.COLOR_DK_GRAY);
        } else if (meteo["cn"] == null) {
            centre(dc, y, "aucune consigne", Graphics.COLOR_DK_GRAY);
        } else {
            var dispos = [];
            for (var i = 0; i < 3; i += 1) {
                dispos.add(Pages.largeurUtile(dc, y + i * (hX - 2), hX));
            }
            var lignes = couperConsigne(dc, meteo["cn"], Graphics.FONT_XTINY,
                                        dispos);
            for (var i = 0; i < lignes.size(); i += 1) {
                centre(dc, y + i * (hX - 2), lignes[i],
                       couleurNiveau(meteo["cl"]));
            }
        }
    }

    hidden function texte(dc, x, y, t, couleur, justif) {
        dc.setColor(couleur, Graphics.COLOR_TRANSPARENT);
        dc.drawText(x, y, Graphics.FONT_XTINY, t, justif);
    }

    hidden function dessinerHeures(dc, ecran) {
        var w = dc.getWidth();
        var droite = Graphics.TEXT_JUSTIFY_RIGHT;
        var gauche = Graphics.TEXT_JUSTIFY_LEFT;
        // Colonnes relatives au centre, dans la corde de l'en-tete (la plus
        // courte des sept lignes).
        var xH = w / 2 - 100;
        var xT = w / 2 - 32;
        var xP = w / 2 + 24;
        var xV = w / 2 + 102;

        centre(dc, 26, "PAR HEURE", Graphics.COLOR_LT_GRAY);
        var gris = Graphics.COLOR_DK_GRAY;
        texte(dc, xT, 50, "temp", gris, droite);
        texte(dc, xP, 50, "mm", gris, droite);
        texte(dc, xV, 50, "vent/raf", gris, droite);

        var liste = heures();
        var debut = ecran * HEURES_PAR_ECRAN;
        for (var i = 0; i < HEURES_PAR_ECRAN && debut + i < liste.size(); i += 1) {
            var h = liste[debut + i];
            var y = 74 + 26 * i;
            texte(dc, xH, y, Fmt.hour(h[0]).substring(0, 3),
                  Graphics.COLOR_LT_GRAY, gauche);
            texte(dc, xT, y, entier(h[1]), Graphics.COLOR_WHITE, droite);
            var sec = (h[2] != null && h[2] < 0.05);
            texte(dc, xP, y, formatPluie(h[2]),
                  sec ? gris : couleurValeur(h[6]), droite);
            // Le vent moyen en gris, la rafale coloree : c'est elle qui
            // commande les consignes du mur.
            var raf = entier(h[4]);
            texte(dc, xV, y, raf, couleurValeur(h[5]), droite);
            texte(dc, xV - dc.getTextWidthInPixels(raf, Graphics.FONT_XTINY), y,
                  entier(h[3]) + "/", Graphics.COLOR_LT_GRAY, droite);
        }
    }

    hidden function dessinerJours(dc, ecran) {
        var w = dc.getWidth();
        var hX = dc.getFontHeight(Graphics.FONT_XTINY);
        var droite = Graphics.TEXT_JUSTIFY_RIGHT;
        var gauche = Graphics.TEXT_JUSTIFY_LEFT;
        var liste = jours();
        var debut = ecran * JOURS_PAR_ECRAN;

        // Au-dela de l'horizon de Meteo-France, ce n'est plus une prevision
        // mais une tendance : le titre le dit.
        centre(dc, 26, liste[debut][7] == 1 ? "TENDANCE" : "PAR JOUR",
               Graphics.COLOR_LT_GRAY);

        for (var i = 0; i < JOURS_PAR_ECRAN && debut + i < liste.size(); i += 1) {
            var j = liste[debut + i];
            var y = 54 + 46 * i;
            var demi = Pages.largeurUtile(dc, y, hX) / 2.0 - 8;
            texte(dc, w / 2 - demi, y, Fmt.day(j[0]), Graphics.COLOR_WHITE, gauche);
            texte(dc, w / 2 + demi, y,
                  (j[1] != null ? j[1].toString() : Fmt.DASH) + " / "
                  + (j[2] != null ? j[2].toString() : Fmt.DASH) + " C",
                  Graphics.COLOR_WHITE, droite);

            var y2 = y + hX - 3;
            demi = Pages.largeurUtile(dc, y2, hX) / 2.0 - 8;
            var raf = "raf. " + entier(j[4]);
            texte(dc, w / 2 + demi, y2, raf, couleurValeur(j[5]), droite);
            var sec = (j[3] != null && j[3] < 0.05);
            var pluie = sec ? "sec" : formatPluie(j[3]) + " mm";
            texte(dc, w / 2 + 34, y2, pluie,
                  sec ? Graphics.COLOR_DK_GRAY : Graphics.COLOR_WHITE, droite);
            // Le ciel est le seul element elastique de la ligne.
            var place = 34 + demi - 6
                        - dc.getTextWidthInPixels(pluie, Graphics.FONT_XTINY);
            texte(dc, w / 2 - demi, y2,
                  ajusterTexte(dc, j[6] != null ? j[6] : "", Graphics.FONT_XTINY, place),
                  Graphics.COLOR_LT_GRAY, gauche);
        }
    }
}
