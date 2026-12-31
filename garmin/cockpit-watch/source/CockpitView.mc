using Toybox.WatchUi;
using Toybox.Graphics;
using Toybox.Application;
using Toybox.Timer;
using Toybox.Time;

class CockpitView extends WatchUi.View {

    hidden var mState = null;
    hidden var mTimer = null;
    hidden var mPage = 0;
    hidden var mPeriod = 0;

    // Les quatre pages annexes sont dessinees DANS cette vue (onUpdate
    // appelle directement leur onUpdate(dc), deja autonome -- chacune gere
    // deja son propre clear/couleurs et lit son bloc dans Cache/Pages) plutot
    // que poussees sur la pile : HAUT/BAS reste un simple changement de page,
    // sans empiler de vues. Creees une fois ici (le cout, notamment le
    // chargement des icones de MainCouranteView, ne doit pas se repeter a
    // chaque page suivante).
    hidden var mMainCourante;
    hidden var mTrafic;
    hidden var mMeteo;
    hidden var mFrequentation;
    hidden var mGuidage;
    hidden var mTimeline;
    hidden var mBalises;
    hidden var mPortes;

    function initialize() {
        View.initialize();
        mMainCourante = new MainCouranteView();
        mTrafic = new TraficView();
        mMeteo = new MeteoView();
        mFrequentation = new FrequentationView();
        mGuidage = new GuidageView();
        mTimeline = new TimelineView();
        mBalises = new ListeView("balises");
        mPortes = new ListeView("portes");
    }

    function onLayout(dc) {
    }

    function onShow() {
        Alerting.marquerEcran(true);
        refresh();
        // onHide a eteint le GPS : le rallumer au retour d'un menu.
        entrerPage();
        mPeriod = periodMs();
        mTimer = new Timer.Timer();
        mTimer.start(method(:onTick), mPeriod, true);
    }

    function onHide() {
        Alerting.marquerEcran(false);
        if (mTimer != null) {
            mTimer.stop();
            mTimer = null;
        }
        // Filet indispensable : quitter l'app depuis la page Guidage
        // laisserait sinon le GPS allume sur une montre qui tient trente
        // jours autrement. C'est le seul capteur continu de toute l'app.
        mGuidage.desactiver();
        mBalises.desactiver();
    }

    function onTick() as Void {
        Alerting.marquerEcran(true);
        refresh();
    }

    function periodMs() {
        var peak = Application.Properties.getValue("pollPeak");
        var normal = Application.Properties.getValue("pollNormal");
        if (peak == null) { peak = 60; }
        if (normal == null) { normal = 180; }
        // On resserre le rythme des que ca chauffe, sans reglage manuel.
        if (State.worstLevel(mState) >= 2) {
            return peak * 1000;
        }
        return normal * 1000;
    }

    function refresh() {
        Api.fetch(method(:onFetched));
    }

    function onFetched(ok, st) {
        if (ok && st != null) {
            Cache.save(st);
            // Les deux chemins (app et fond) ecrivent le meme cache, donc le
            // controle de transition vit dans Alerting, partage : le premier
            // qui ecrit deplace la reference, il n'y a pas de double
            // vibration. Sans cet appel ici, un franchissement de seuil
            // pendant que l'app est ouverte au poignet ne vibrait jamais --
            // il fallait attendre le prochain cycle de fond (jusqu'a 5 min),
            // et l'alerte etait perdue si le niveau redescendait entre-temps.
            Alerting.check(st, false);
        }
        // En cas d'echec on garde le cache : l'age affiche dira lui-meme
        // depuis combien de temps la donnee n'a pas bouge.
        mState = Cache.load();
        // Reajuste le rythme si le niveau d'alerte ou le WBGT a franchi le
        // seuil pendant que la vue est affichee : sans ca, le polling reste
        // bloque sur la valeur armee a l'ouverture de la vue.
        if (mTimer != null) {
            var p = periodMs();
            if (p != mPeriod) {
                mTimer.stop();
                mTimer.start(method(:onTick), p, true);
                mPeriod = p;
            }
        }
        // Une page a chargement paresseux ouverte pendant ce releve a vu sa
        // demande refusee (une seule requete a la fois) : le lien est libre,
        // on la relance. activer() ne redemande rien si la liste est fraiche.
        if (ok) { chargerPage(); }
        WatchUi.requestUpdate();
    }

    // Index de la page trafic dans le cycle. Nomme plutot qu'ecrit en dur
    // aux trois endroits qui le testent : un decalage silencieux d'un rang
    // enverrait START feuilleter une page qui n'a pas de sous-pages.
    static const PAGE_TRAFIC = 3;

    // Index de la page meteo, second livret du cycle.
    static const PAGE_METEO = 4;

    // Index de la page Guidage. Nomme pour la meme raison que PAGE_TRAFIC :
    // c'est lui qui decide quand allumer et eteindre le GPS.
    static const PAGE_GUIDAGE = 6;

    // Index de la page Timeline. Elle ferme le cycle mais reste atteignable
    // en une entree du menu de saut.
    static const PAGE_TIMELINE = 7;

    static const PAGE_BALISES = 8;
    static const PAGE_PORTES = 9;

    static const NB_PAGES = 10;

    // Dix pages en cycle, dans l'ordre d'urgence operationnelle : tableau
    // de bord, alertes, main courante, trafic, meteo, frequentation,
    // guidage, timeline, balises, portes. Les quatre dernieres coutent un
    // capteur ou une requete. Le guidage et la timeline : le
    // premier consomme un capteur, la seconde une requete -- on ne les
    // traverse pas par accident en feuilletant, et le menu de saut (MENU)
    // reste le chemin court vers l'une comme vers l'autre.
    function nextPage() {
        quitterPage();
        mPage = (mPage + 1) % NB_PAGES;
        entrerPage();
        WatchUi.requestUpdate();
    }

    // Symetrique de nextPage : + 5 plutot que - 1 pour ne jamais produire de
    // modulo negatif (Monkey C, comme beaucoup de langages, ne garantit pas
    // qu'un modulo d'operande negatif reste positif).
    function previousPage() {
        quitterPage();
        mPage = (mPage + NB_PAGES - 1) % NB_PAGES;
        entrerPage();
        WatchUi.requestUpdate();
    }

    // Saut direct depuis le menu (SautMenuDelegate) : pose la page courante
    // sans passer par le cycle.
    function setPage(n) {
        quitterPage();
        mPage = n;
        entrerPage();
        WatchUi.requestUpdate();
    }

    // Le livret de la page trafic revient a son bilan quand on la quitte.
    // Sans ca, revenir sur la page apres en etre parti rouvrirait la
    // troisieme page d'axes -- et le verdict, la seule chose qui vaille un
    // coup d'oeil rapide, ne serait plus la ou on l'attend.
    hidden function quitterPage() {
        if (mPage == PAGE_TRAFIC) {
            mTrafic.remiseAZero();
        }
        if (mPage == PAGE_METEO) {
            mMeteo.remiseAZero();
        }
        if (mPage == PAGE_GUIDAGE) {
            mGuidage.desactiver();
        }
        if (mPage == PAGE_TIMELINE) {
            mTimeline.remiseAZero();
        }
        if (mPage == PAGE_BALISES) {
            mBalises.desactiver();
        }
    }

    // Le GPS ne s'allume QUE sur la page Guidage, et s'eteint des qu'on la
    // quitte. Symetrie stricte avec quitterPage : toute page qui allumerait
    // un capteur sans l'eteindre viderait la batterie en silence.
    hidden function entrerPage() {
        if (mPage == PAGE_GUIDAGE) {
            mGuidage.activer();
        }
        chargerPage();
    }

    // Requetes paresseuses : activer() ne redemande rien si la donnee est la
    // et encore fraiche.
    hidden function chargerPage() {
        if (mPage == PAGE_TIMELINE) {
            mTimeline.activer();
        }
        if (mPage == PAGE_METEO) {
            mMeteo.activer();
        }
        if (mPage == PAGE_BALISES) {
            mBalises.activer();
        }
        if (mPage == PAGE_PORTES) {
            mPortes.activer();
        }
    }

    // START. Sur la page trafic il feuillette le livret (bilan, puis les
    // axes six par six) ; partout ailleurs il force un rafraichissement.
    // Publique pour rester testable en VALEUR : un cablage inverse ne leve
    // aucune exception, il rend juste le livret inaccessible.
    function onSelectPressed() {
        if (mPage == PAGE_TRAFIC) {
            mTrafic.sousPageSuivante();
            return;
        }
        if (mPage == PAGE_METEO) {
            mMeteo.sousPageSuivante();
            return;
        }
        if (mPage == PAGE_TIMELINE) {
            mTimeline.sousPageSuivante();
            return;
        }
        if (mPage == PAGE_GUIDAGE) {
            menuGuidage();
            return;
        }
        var liste = listeDe(mPage);
        if (liste != null) {
            Listes.ouvrir(liste, self);
            return;
        }
        refresh();
    }

    // La liste que START ouvre depuis une page, ou null. Publique pour rester
    // testable en VALEUR.
    function listeDe(page) {
        if (page == 1) { return "alertes"; }
        if (page == 2) { return "fiches"; }
        if (page == 5) { return "parkings"; }
        if (page == PAGE_BALISES) { return "balises"; }
        if (page == PAGE_PORTES) { return "portes"; }
        return null;
    }

    hidden function menuGuidage() {
        if (mGuidage.point() == null) {
            setPage(PAGE_BALISES);
            return;
        }
        var menu = new WatchUi.Menu2({:title => "Guidage"});
        menu.addItem(new WatchUi.MenuItem("Balises", "changer de cible", :balises, {}));
        menu.addItem(new WatchUi.MenuItem("Enregistrer", "dans mes lieux", :lieu, {}));
        if (Cible.lire() != null) {
            menu.addItem(new WatchUi.MenuItem("Arreter", null, :stop, {}));
        }
        WatchUi.pushView(menu, new GuidageDelegate(self), WatchUi.SLIDE_UP);
    }

    // Public pour rester testable en VALEUR (DessinTest.mc verifie que
    // nextPage boucle bien sur 6 et revient a 0), pas seulement en absence
    // d'exception.
    function currentPage() {
        return mPage;
    }

    // Table page -> vue annexe pour les pages 2..5, seule source de verite
    // pour l'aiguillage (onUpdate l'appelle, ne duplique pas le mapping).
    // Publique (comme FrequentationView.calculDeltaPct) pour rester
    // testable en VALEUR : un swap accidentel entre deux pages voisines
    // (ex: meteo/frequentation) ne leverait aucune exception -- seule une
    // verification par instanceof le detecte.
    function pageView(n) {
        if (n == 2) { return mMainCourante; }
        if (n == 3) { return mTrafic; }
        if (n == PAGE_METEO) { return mMeteo; }
        if (n == PAGE_GUIDAGE) { return mGuidage; }
        if (n == PAGE_TIMELINE) { return mTimeline; }
        if (n == PAGE_BALISES) { return mBalises; }
        if (n == PAGE_PORTES) { return mPortes; }
        return mFrequentation;
    }

    function onUpdate(dc) {
        if (mPage == 0) {
            dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
            dc.clear();
            drawMain(dc);
        } else if (mPage == 1) {
            dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_BLACK);
            dc.clear();
            drawAlerts(dc);
        } else {
            pageView(mPage).onUpdate(dc);
        }
    }

    // Premier element d'une paire [en_cours, terminees], ou null si la
    // paire elle-meme est absente ou vide -- jamais un deref nu, qui
    // leverait sur une forme de bloc inattendue. Meme esprit defensif que
    // MainCouranteView.formatPaire, sur la page qui ne doit jamais tomber.
    hidden function premierElement(paire) {
        if (paire == null || paire.size() == 0) { return null; }
        return paire[0];
    }

    hidden function levelColor(level) {
        if (level >= 3) { return Graphics.COLOR_RED; }
        if (level >= 2) { return Graphics.COLOR_ORANGE; }
        if (level >= 1) { return Graphics.COLOR_YELLOW; }
        return Graphics.COLOR_GREEN;
    }

    hidden function drawMain(dc) {
        var w = dc.getWidth();
        var st = mState;
        var now = Time.now().value();

        // drawText ancre par le haut (pas de TEXT_JUSTIFY_VCENTER) : un bloc
        // pose a y occupe y -> y + hauteur police. Les positions sont donc
        // calculees a partir des hauteurs reelles du device, pas figees en
        // dur, pour survivre a un changement de police ou de device.
        var hX = dc.getFontHeight(Graphics.FONT_XTINY);
        var hM = dc.getFontHeight(Graphics.FONT_MEDIUM);
        var hN = dc.getFontHeight(Graphics.FONT_NUMBER_MEDIUM);

        var al = (st != null && st["al"] != null) ? st["al"] : [];

        // Evenement rapporte, en haut : sans lui, une configuration epinglee
        // sur le mauvais evenement serait invisible. Le compte d'alertes y
        // est accroche pour rester visible malgre la troncature a deux
        // lignes plus bas.
        var sa = State.saison(st);
        var label = (st != null && st["n"] != null) ? st["n"] : "--";
        if (sa != null && sa["n"] != null) { label = sa["n"]; }
        var y = 24;
        var n = (st != null && st["al"] != null) ? st["al"].size() : 0;
        if (n > 0) {
            var longue = label + " . " + n.toString() + (n > 1 ? " alertes" : " alerte");
            var courte = label + " . " + n.toString();
            var dispo = Pages.largeurUtile(dc, y, hX);
            if (dc.getTextWidthInPixels(longue, Graphics.FONT_XTINY) <= dispo) {
                label = longue;
            } else if (dc.getTextWidthInPixels(courte, Graphics.FONT_XTINY) <= dispo) {
                label = courte;
            }
            // Si meme la forme courte ne tient pas, on garde le libelle seul :
            // mieux vaut perdre le compte que rendre le nom de l'evenement
            // illisible, c'est lui qui revele une configuration epinglee sur
            // le mauvais evenement.
        }
        dc.setColor(Graphics.COLOR_LT_GRAY, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, y, Graphics.FONT_XTINY, label,
                    Graphics.TEXT_JUSTIFY_CENTER);

        // Le chiffre principal change de nature selon le mode, et sa
        // sous-ligne le nomme. En direct, ce sont les PRESENTS qui montent
        // au sommet -- pas le cumul d'entrees, qui ne redescend jamais et
        // annoncerait encore 130 000 a 23 h quand il ne reste que 40 000
        // personnes. Le cumul et son debit ne disparaissent pas : ils
        // descendent en sous-ligne. Hors evenement, c'est le pic de
        // l'edition rapportee et son instant qui prennent leur place.
        var passe = State.isPast(st);
        var chiffre = passe ? (st != null ? st["pk"] : null)
                            : State.presents(st);
        var sousLigne;
        if (passe) {
            var quand = (st != null) ? st["pkt"] : null;
            sousLigne = (quand != null)
                        ? ("pic " + Fmt.day(quand) + " " + Fmt.hour(quand))
                        : "pic";
        } else {
            sousLigne = Fmt.count(st != null ? st["e"] : null) + " entrees - "
                        + Fmt.rate(st != null ? st["er"] : null) + " pers/h";
        }

        y = y + hX + 4;
        if (sa != null) {
            // Meme hauteur que le chiffre d'epreuve et sa sous-ligne : tout ce
            // qui suit garde sa place.
            dessinerSaison(dc, sa, y);
            y = y + hN + 2;
        } else {
            dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, y, Graphics.FONT_NUMBER_MEDIUM, Fmt.count(chiffre),
                        Graphics.TEXT_JUSTIFY_CENTER);

            y = y + hN + 2;
            dc.setColor(Graphics.COLOR_LT_GRAY, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, y, Graphics.FONT_XTINY, sousLigne,
                        Graphics.TEXT_JUSTIFY_CENTER);
        }

        // WBGT, colore par son niveau.
        y = y + hX + 5;
        var wl = State.wbgtLevel(st);
        // Gris sans mesure : le vert affirmerait une absence de risque.
        dc.setColor((st != null && st["w"] != null) ? levelColor(wl)
                                                    : Graphics.COLOR_DK_GRAY,
                    Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, y, Graphics.FONT_MEDIUM,
                    "WBGT " + Fmt.wbgt(st != null ? st["w"] : null),
                    Graphics.TEXT_JUSTIFY_CENTER);

        y = y + hM + 4;

        // Bande de voyants : uniquement s'il y a quelque chose a signaler
        // (fiches PC org en instance, ou trafic sorti du vert). L'absence
        // dit "rien a signaler" mieux qu'une ligne de zeros, et une page qui
        // doit se lire en deux secondes ne doit pas en etre encombree --
        // elle ne consomme donc AUCUNE hauteur quand tout est calme.
        var pg = Cache.loadPages();
        var mc = Pages.bloc(pg, "mc");
        var tr = Pages.bloc(pg, "tr");
        var meteoBloc = Pages.bloc(pg, "me");
        var vd = (tr != null) ? tr["vd"] : null;
        var vg = (meteoBloc != null) ? meteoBloc["vg"] : null;
        var bouts = [];
        // Cinq deref gardes individuellement, PAS un deref direct de mc["s"]
        // [0] etc : cette page (page 0) doit TOUJOURS se dessiner, elle se
        // lit en deux secondes. Si la forme du bloc mc change sans bump de
        // Cache.SCHEMA_PAGES, MainCouranteView.formatPaire degrade deja
        // proprement sa propre page (page 2) -- ici, un deref nu ferait
        // lever onUpdate et effacerait la page la plus critique de l'app.
        // Une paire manquante ou vide saute simplement le voyant MC, le
        // reste de la page (trafic, WBGT, alertes) continue de se dessiner.
        var s = premierElement(mc != null ? mc["s"] : null);
        var sc = premierElement(mc != null ? mc["sc"] : null);
        var tq = premierElement(mc != null ? mc["tq"] : null);
        var f = premierElement(mc != null ? mc["f"] : null);
        var o = premierElement(mc != null ? mc["o"] : null);
        if (s != null && sc != null && tq != null && f != null && o != null) {
            var enCours = s + sc + tq + f + o;
            if (enCours > 0) { bouts.add("MC " + enCours.toString()); }
        }
        if (vd != null && vd >= 1) {
            bouts.add(Pages.verdictMot(vd));
        }
        // Vigilance Meteo-France, forme compacte (partage la ligne avec MC
        // et le verdict trafic) -- seulement quand vg >= 1, meme regle
        // "absente quand tout est calme" que le reste de la bande.
        // vigilanceMotCourt rend deja null pour vert/inconnu.
        var motVigCourt = Pages.vigilanceMotCourt(vg);
        if (motVigCourt != null) {
            bouts.add(motVigCourt);
        }
        var nBouts = bouts.size();
        var bandeAffichee = false;
        if (nBouts > 0) {
            var texteVoyants = "";
            for (var iv = 0; iv < nBouts; iv += 1) {
                if (iv > 0) { texteVoyants += "   "; }
                texteVoyants += bouts[iv];
            }
            // Coloree par le pire des trois axes (MC ne porte aucun niveau,
            // seule sa presence compte). Un trafic ou une vigilance degrades
            // sont des signaux de gravite connue (echelle 0-3 partagee) ;
            // des fiches en instance seules n'en portent aucune -- gris
            // neutre plutot que le vert de "fluide", qui laisserait croire a
            // un satisfecit.
            var pireNiveau = 0;
            if (vd != null && vd > pireNiveau) { pireNiveau = vd; }
            if (vg != null && vg > pireNiveau) { pireNiveau = vg; }
            var couleurVoyants = (pireNiveau >= 1) ? levelColor(pireNiveau)
                                                    : Graphics.COLOR_LT_GRAY;
            // Filet de securite : "MC N   TENSION   VIG ORANGE" (jusqu'a
            // trois elements) n'a jamais ete borne en largeur -- trouve a
            // la relecture, avec une fixture de test qui ne jouait pas non
            // plus le pire cas reel (compteurs a deux chiffres, vigilance
            // rouge). Tronque plutot que de deborder du verre rond, meme
            // filet que TraficView/FrequentationView.
            var dispoVoyants = Pages.largeurUtile(dc, y, hX);
            texteVoyants = ajusterTexte(dc, texteVoyants, Graphics.FONT_XTINY,
                                        dispoVoyants);
            dc.setColor(couleurVoyants, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, y, Graphics.FONT_XTINY, texteVoyants,
                        Graphics.TEXT_JUSTIFY_CENTER);
            y = y + hX + 2;
            bandeAffichee = true;
        }

        // Alertes : le reste (au-dela de ce qui tient) reste consultable sur
        // la seconde page, ET le compte total est deja porte par le libelle
        // d'evenement en tete de page -- rien n'est perdu, juste replie.
        // Le budget vertical restant jusqu'au pied ne permet qu'UNE seule
        // ligne d'alerte quand la bande de voyants est deja affichee
        // (mesure au device, fenix8solar51mm 280x280) : deux lignes pleines
        // dans ce cas chevauchaient le pied. Sans bande, les deux lignes
        // tiennent.
        if (al.size() == 0) {
            dc.setColor(Graphics.COLOR_DK_GRAY, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, y, Graphics.FONT_XTINY, "RAS",
                        Graphics.TEXT_JUSTIFY_CENTER);
        } else {
            var maxAlertes = bandeAffichee ? 1 : 2;
            var nShow = al.size() > maxAlertes ? maxAlertes : al.size();
            for (var i = 0; i < nShow; i += 1) {
                dc.setColor(levelColor(al[i][0]), Graphics.COLOR_TRANSPARENT);
                dc.drawText(w / 2, y, Graphics.FONT_XTINY, al[i][1],
                            Graphics.TEXT_JUSTIFY_CENTER);
                y += hX + 2;
            }
        }

        // Pied de page, positionne depuis le bas de l'ecran (rond : la corde
        // disponible se retrecit pres du bord, d'ou des textes courts).
        var staleAfter = Application.Properties.getValue("peremption");
        if (staleAfter == null) { staleAfter = 660; }
        var age = State.worstAgeSec(st, now);

        // Hors ligne, la cause prime sur tout le reste, evenement ou pas.
        if (Pages.dessinerPiedHorsLigne(dc)) { return; }

        if (sa != null) {
            var rouge = State.saisonPerimee(sa) || State.isStale(st, now, staleAfter);
            var releve = (sa["t"] != null) ? now - sa["t"] : null;
            var pied = "releve " + Fmt.age(releve);
            if (!rouge && sa["d"] != null) { pied = "depuis " + sa["d"]; }
            Pages.ecrirePied(dc, pied, rouge ? Graphics.COLOR_RED : Graphics.COLOR_DK_GRAY);
            return;
        }

        if (passe) {
            // Le pied nomme la CAUSE du mode passe, pas seulement l'etat :
            // "inactif" (live-controle arrete sur le cockpit, l'etat normal
            // 350 jours par an) et "sans_releve" (le drapeau dit actif mais
            // plus aucun releve n'arrive -- le collecteur est en panne) se
            // confondaient jusqu'ici sous un seul "edition terminee". Les
            // peindre pareil perdrait l'information la plus utile : celle
            // qui dit si une intervention est necessaire.
            var mr = State.motif(st);
            var texte = "hors evenement";
            var couleur = Graphics.COLOR_DK_GRAY;
            if (mr != null && mr.equals("inactif")) {
                texte = "live inactif";
            } else if (mr != null && mr.equals("sans_releve")) {
                texte = "aucun releve";
                couleur = Graphics.COLOR_RED;
            }
            dc.setColor(couleur, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, dc.getHeight() - hX - 17, Graphics.FONT_XTINY,
                        texte, Graphics.TEXT_JUSTIFY_CENTER);
            return;
        }
        // "compteur" et pas "perime" : le payload ne porte qu'un horodatage, `t`,
        // celui du releve Skidata. Le WBGT du creneau courant peut etre frais
        // alors que le compteur date de plusieurs mois — et l'inverse est plus
        // grave : pendant un evenement le compteur se met a jour en permanence,
        // donc rien n'afficherait "perime" meme si le flux meteo s'etait fige.
        // Nommer ce qui vieillit vaut mieux qu'un "perime" qui parait tout couvrir.
        var stale = State.isStale(st, now, staleAfter);
        dc.setColor(stale ? Graphics.COLOR_RED : Graphics.COLOR_DK_GRAY,
                    Graphics.COLOR_TRANSPARENT);
        var foot = "compteur " + Fmt.age(age);
        dc.drawText(w / 2, dc.getHeight() - hX - 17, Graphics.FONT_XTINY, foot,
                    Graphics.TEXT_JUSTIFY_CENTER);
    }

    // SAISON : visites libres a gauche (presents, puis entrees du jour),
    // entrees du musee a droite. Sans visite libre ce jour, le musee seul.
    hidden function dessinerSaison(dc, sa, y) {
        var c = dc.getWidth() / 2;
        if (sa["s"] == 1) {
            colonneSaison(dc, c - 58, y, sa["p"], sa["pp"] == 1, "libres sur site",
                          Fmt.count(sa["e"]) + " entrees");
            colonneSaison(dc, c + 58, y, sa["v"], sa["vp"] == 1, "musee", "entrees");
        } else {
            colonneSaison(dc, c, y, sa["v"], sa["vp"] == 1, "musee", "entrees");
        }
    }

    hidden function colonneSaison(dc, x, y, n, perime, ligne1, ligne2) {
        var hX = dc.getFontHeight(Graphics.FONT_XTINY);
        // Police moyenne : la premiere police de chiffres est trop haute pour
        // laisser deux sous-lignes.
        var police = Graphics.FONT_MEDIUM;
        var place = dc.getFontHeight(Graphics.FONT_NUMBER_MEDIUM) + hX + 4 - 2 * hX;
        dc.setColor(perime ? Graphics.COLOR_DK_GRAY : Graphics.COLOR_WHITE,
                    Graphics.COLOR_TRANSPARENT);
        dc.drawText(x, y + (place - dc.getFontHeight(police)) / 2, police, Fmt.count(n),
                    Graphics.TEXT_JUSTIFY_CENTER);
        dc.setColor(Graphics.COLOR_LT_GRAY, Graphics.COLOR_TRANSPARENT);
        dc.drawText(x, y + place, Graphics.FONT_XTINY, ligne1, Graphics.TEXT_JUSTIFY_CENTER);
        dc.drawText(x, y + place + hX - 2, Graphics.FONT_XTINY, ligne2, Graphics.TEXT_JUSTIFY_CENTER);
    }

    // Troncature caractere par caractere jusqu'a rentrer dans `dispo` --
    // meme filet de securite que MeteoView.ajusterTexte/TraficView.
    // ajusterNom. Les libelles d'alerte sont bornes a 24 caracteres cote
    // serveur (watch_state.LABEL_MAX), mais la config qui les produit reste
    // modifiable sans que cette vue en soit avertie : mieux vaut tronquer
    // que deborder si la borne serveur change un jour.
    hidden function ajusterTexte(dc, texte, font, dispo) {
        if (dc.getTextWidthInPixels(texte, font) <= dispo) {
            return texte;
        }
        var t = texte;
        while (t.length() > 1 &&
               dc.getTextWidthInPixels(t, font) > dispo) {
            t = t.substring(0, t.length() - 1);
        }
        return t;
    }

    hidden function drawAlerts(dc) {
        var w = dc.getWidth();
        var hX = dc.getFontHeight(Graphics.FONT_XTINY);
        dc.setColor(Graphics.COLOR_WHITE, Graphics.COLOR_TRANSPARENT);
        dc.drawText(w / 2, 30, Graphics.FONT_XTINY, "ALERTES",
                    Graphics.TEXT_JUSTIFY_CENTER);
        var horsLigne = Pages.dessinerPiedHorsLigne(dc);
        var al = (mState != null && mState["al"] != null) ? mState["al"] : [];
        if (al.size() == 0) {
            dc.setColor(Graphics.COLOR_DK_GRAY, Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, 130, Graphics.FONT_SMALL, "RAS",
                        Graphics.TEXT_JUSTIFY_CENTER);
            return;
        }
        if (!horsLigne) {
            Pages.ecrirePied(dc, "START : detail", Graphics.COLOR_DK_GRAY);
        }
        // Le serveur borne deja a 5 alertes (watch_state.MAX_ALERTS), qui
        // tiennent toutes entre y=66 et y=186 (mesure au device, ecran
        // 280x280) : rien n'est jete ici, seule la largeur de chaque ligne
        // est defendue.
        var y = 66;
        for (var i = 0; i < al.size(); i += 1) {
            var dispo = Pages.largeurUtile(dc, y, hX);
            var texte = ajusterTexte(dc, al[i][1], Graphics.FONT_XTINY, dispo);
            dc.setColor(levelColor(al[i][0]), Graphics.COLOR_TRANSPARENT);
            dc.drawText(w / 2, y, Graphics.FONT_XTINY, texte,
                        Graphics.TEXT_JUSTIFY_CENTER);
            y += 30;
        }
    }
}
