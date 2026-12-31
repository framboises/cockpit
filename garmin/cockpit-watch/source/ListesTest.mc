using Toybox.Test;
using Toybox.Application;
using Toybox.Time;
using Toybox.Lang;

function listesPropres() {
    Listes.mDonnees = {};
    Listes.mErreurs = {};
    Listes.mDemandees = {};
    Gps.mPosition = null;
    Cible.effacer();
    Cache.clear();
}

(:test)
function testBalisesTrieesParDistance(logger) {
    listesPropres();
    var l = Mock.liste("balises", 1000);
    Test.assertEqual(Listes.parDistance(l)[0][0], "CAP 1");     // sans fix
    Gps.mPosition = [47.9503, 0.2214];
    var tri = Listes.parDistance(l);
    Test.assertEqual(tri[0][0], "VPSP 2");
    Test.assertEqual(tri[tri.size() - 1][0], "VRI 7");
    Test.assertEqual(tri.size(), l.size());
    Gps.mPosition = null;
    return true;
}

(:test)
function testDistanceEnMetres(logger) {
    Test.assertEqual(Listes.metres(null), "--");
    Test.assertEqual(Listes.metres(340.7), "340 m");
    Test.assertEqual(Listes.metres(4250.0), "4250 m");
    Test.assertEqual(Listes.metres(12500.0), "12.5 km");
    return true;
}

(:test)
function testSousTitreDitLAgeSeulementSiAncien(logger) {
    listesPropres();
    var l = Mock.liste("balises", 1000);
    Test.assertEqual(Listes.sousTitre("balises", l[0], 1000), "-- . libre");
    Test.assertEqual(Listes.sousTitre("balises", l[1], 1000),
                     "-- . engagee, sans GPS . 15 min");
    return true;
}

(:test)
function testMotifDistingueDroitVideEtAttente(logger) {
    listesPropres();
    Test.assertEqual(Listes.motif("portes"), "chargement...");
    Listes.surListe("portes", 200, []);
    Test.assertEqual(Listes.motif("portes"), "rien a signaler");
    Listes.surListe("portes", 200, Mock.liste("portes", 1000));
    Test.assert(Listes.motif("portes") == null);
    // Droit retire : les donnees deja recues disparaissent de l'ecran.
    Listes.surListe("portes", 403, null);
    Test.assertEqual(Listes.motif("portes"), "droit absent");
    Test.assert(Listes.lignes("portes") == null);
    listesPropres();
    return true;
}

(:test)
function testCibleSuitLaBaliseEtDitQuandElleSeTait(logger) {
    listesPropres();
    var now = Time.now().value();
    var l = Mock.liste("balises", now);
    Cible.definir(l[0], true);
    var vue = new GuidageView();
    Test.assertEqual(vue.point()["n"], "CAP 1");
    var bouge = Mock.liste("balises", now + 30);
    bouge[0][Listes.LAT] = 47.96;
    Listes.poser("balises", bouge, now);
    Cible.suivre();
    Test.assertEqual(vue.point()["lat"], 47.96);
    Listes.poser("balises", bouge.slice(1, null), now);
    Cible.suivre();
    Test.assertEqual(vue.point()["x"], true);
    Test.assertEqual(vue.point()["lat"], 47.96);        // derniere position
    listesPropres();
    return true;
}

(:test)
function testPointEnvoyeDepuisCockpitRemplaceLaCible(logger) {
    listesPropres();
    Cache.save({"gs" => 3, "al" => []});
    Cible.definir(Mock.liste("balises", 1000)[0], true);
    Test.assert(Cible.lire() != null);
    Cache.save({"gs" => 4, "al" => []});
    Test.assert(Cible.lire() == null);
    listesPropres();
    return true;
}

(:test)
function testStartOuvreLaBonneListe(logger) {
    var vue = new CockpitView();
    Test.assertEqual(vue.listeDe(1), "alertes");
    Test.assertEqual(vue.listeDe(2), "fiches");
    Test.assertEqual(vue.listeDe(5), "parkings");
    Test.assertEqual(vue.listeDe(CockpitView.PAGE_BALISES), "balises");
    Test.assertEqual(vue.listeDe(CockpitView.PAGE_PORTES), "portes");
    Test.assert(vue.listeDe(0) == null);
    Test.assertEqual(vue.pageView(CockpitView.PAGE_BALISES).quoi(), "balises");
    Test.assertEqual(vue.pageView(CockpitView.PAGE_PORTES).quoi(), "portes");
    return true;
}

(:test)
function testMenuDeListeRempliPuisVide(logger) {
    listesPropres();
    Listes.poser("balises", Mock.liste("balises", 1000), 1000);
    var menu = new ListeMenu("balises");
    Test.assertEqual(menu.nombre(), 5);
    Test.assertEqual(menu.ligne(0)[0], "CAP 1");
    Listes.surListe("balises", 403, null);
    menu.surListe("balises");
    Test.assertEqual(menu.nombre(), 1);
    Test.assert(menu.ligne(-1) == null);
    listesPropres();
    return true;
}

(:test)
function testPriseJamaisAffirmeeSansAccord(logger) {
    var l = Mock.liste("alertes", 1000)[0];
    var vue = new DetailView(l);
    Test.assert(vue.prenable());
    vue.surPrise(-104, null);
    Test.assertEqual(vue.etat(), "ECHEC tel. absent");
    Test.assert(vue.prenable());                        // on peut reessayer
    vue.surPrise(400, null);
    Test.assert(!vue.etat().equals("pris en charge"));
    vue.surPrise(409, "Dupont");
    Test.assertEqual(vue.etat(), "pris : Dupont");
    Test.assert(!vue.prenable());
    return true;
}

(:test)
function testGpsEteintQuandPlusPersonneNEcoute(logger) {
    var vue = new GuidageView();
    var page = new ListeView("balises");
    vue.activer();
    page.activer();
    vue.desactiver();
    Test.assert(Gps.allume());
    page.desactiver();
    page.desactiver();
    Test.assert(!Gps.allume());
    return true;
}

(:test)
function testListesEtDetailDansLeVerreRond(logger) {
    listesPropres();
    Gps.mPosition = [47.9, 0.1];
    var now = Time.now().value();
    Cache.save({"rx" => now, "t" => now, "al" => []});
    var quois = ["balises", "portes"];
    for (var i = 0; i < 2; i += 1) {
        Listes.poser(quois[i], Mock.liste(quois[i], now), now);
        verifierVerre(logger, new ListeView(quois[i]), quois[i]);
        Listes.surListe(quois[i], 403, null);
        verifierVerre(logger, new ListeView(quois[i]), quois[i] + " droit");
    }
    var mots = "Une main courante longue avec des mots interminablement longs ";
    var ligne = ["WWWWWWWWWWWWWWWWWWWWWWWWWW", "UA Porte Nord pietons bis cote tribune 12", 3,
                 47.9, 0.2, "x", now - 5000, mots + mots + mots, 1];
    var detail = new DetailView(ligne);
    verifierVerre(logger, detail, "detail");
    detail.defiler(1);
    detail.surPrise(409, "Un nom de poste vraiment tres long");
    verifierVerre(logger, detail, "detail pris");
    Cible.definir(ligne, false);
    listesPropres();
    return true;
}

function verifierVerre(logger, vue, nom) {
    var dc = dcEnregistrement();
    vue.onUpdate(dc);
    logger.debug(nom);
    verifierNeDebordePas(logger, dc, piedStandard(dc));
}
