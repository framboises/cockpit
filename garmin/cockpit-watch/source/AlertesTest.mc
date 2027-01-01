using Toybox.Test;
using Toybox.Application;
using Toybox.Graphics;
using Toybox.System;
using Toybox.Time;

function intrusionBrute() {
    return {"l" => 3, "m" => "Campus intrusion", "i" => "ab12cd", "k" => "int",
            "h" => "INTRUSION", "d" => ["Pieton", "Camera Nord", "Zone : parking"],
            "t" => Time.now().value() - 130, "s" => 1, "p" => [47.95, 0.22],
            "o" => "0123456789abcdef01234567", "r" => 1};
}

function intrusion() { return Alertes.depuis(intrusionBrute()); }

function alertesPropres() {
    Alerting.reset();
    Vives.mListe = [];
    Cache.clear();
    Application.Storage.deleteValue(Cache.KEY_PAGES);
}

// Une montre perdue ne doit garder ni texte de main courante ni position.
(:test)
function testDetailSensibleJamaisEcrit(logger) {
    alertesPropres();
    var st = Api.toCacheDict({"t" => 1, "al" => [intrusionBrute(),
        {"l" => 1, "m" => "Pluie", "i" => "b", "k" => "plu", "h" => "PLUIE", "d" => ["Debut 19:00"]}]}, 2);
    Cache.save(st);
    var garde = Cache.load()["al"];
    Test.assert(garde[0][Alertes.DETAIL] == null);
    Test.assert(garde[0][Alertes.POSITION] == null);
    Test.assertEqual(Alertes.titre(garde[0]), "INTRUSION");
    Test.assertEqual(garde[1][Alertes.DETAIL][0], "Debut 19:00");
    // L'appelant (notification en fond) garde le detail.
    Test.assertEqual(Alertes.detail(st["al"][0]).size(), 3);
    alertesPropres();
    return true;
}

(:test)
function testAncienFormatSansDetail(logger) {
    var a = [2, "Vent fort", "x"];
    Test.assertEqual(Alertes.titre(a), "Vent fort");
    Test.assertEqual(Alertes.detail(a).size(), 0);
    Test.assert(!EcranAlerte.agissable(a));
    Test.assertEqual(Genres.couleur(null), 0xFFFFFF);
    Test.assertEqual(Genres.couleur("genre de demain"), 0xFFFFFF);
    return true;
}

(:test)
function testPleinEcranPuisBoutons(logger) {
    alertesPropres();
    var vue = new CockpitView();
    var deleg = new CockpitDelegate(vue);
    var now = Time.now().value();
    vue.onFetched(true, {"rx" => now, "wl" => 0, "al" => []});
    Test.assert(vue.alerteOuverte() == null);
    Test.assert(!deleg.onBack());               // BACK quitte l'app
    var autre = [1, "Pluie", "b", "plu", "PLUIE", ["Debut 19:00"], now];
    vue.onFetched(true, {"rx" => now, "wl" => 0, "al" => [intrusion(), autre]});
    Test.assertEqual(Alertes.titre(vue.alerteOuverte()), "INTRUSION");
    Test.assertEqual(Alertes.detail(vue.alerteOuverte()).size(), 3);
    deleg.onNextPage();
    Test.assertEqual(Alertes.titre(vue.alerteOuverte()), "PLUIE");
    Test.assertEqual(vue.currentPage(), 0);
    deleg.onPreviousPage();
    Test.assertEqual(Alertes.titre(vue.alerteOuverte()), "INTRUSION");
    Test.assert(deleg.onBack());
    Test.assert(vue.alerteOuverte() == null);
    // Le meme releve ne rouvre rien.
    vue.onFetched(true, {"rx" => now, "wl" => 0, "al" => [intrusion(), autre]});
    Test.assert(vue.alerteOuverte() == null);
    alertesPropres();
    return true;
}

(:test)
function testNotifieeEnFondMontreeALOuverture(logger) {
    alertesPropres();
    var now = Time.now().value();
    Alerting.noterAttente([intrusion()], now - 60);
    Test.assertEqual(Alerting.enAttente([intrusion()], now).size(), 1);
    Test.assertEqual(Alerting.enAttente([intrusion()], now).size(), 0);     // une seule fois
    Alerting.noterAttente([intrusion()], now - 2000);
    Test.assertEqual(Alerting.enAttente([intrusion()], now).size(), 0);     // trop ancienne
    alertesPropres();
    return true;
}

(:test)
function testChaleurPrendSaPlace(logger) {
    var n = Alerting.avecChaleur([intrusion(), [1, "x", "y"]], 2, 29.4);
    Test.assertEqual(n.size(), 3);
    Test.assertEqual(Alertes.titre(n[1]), "CHALEUR");
    Test.assertEqual(Alertes.detail(n[1])[0], "WBGT 29.4");
    return true;
}

(:test)
function testLigneDeDetailDepuisLAlerte(logger) {
    var l = Vives.ligne(intrusion());
    Test.assertEqual(l[Listes.TEXTE], "Pieton. Camera Nord. Zone : parking");
    Test.assertEqual(l[Listes.PRENABLE], 1);
    Test.assertEqual(l[Listes.IDENT], "0123456789abcdef01234567");
    Test.assertEqual(Vives.ligne([1, "Pluie", "b"])[Listes.TEXTE], "Pluie");
    return true;
}

// Pire cas : textes pleins, anneau epais. Rien sous l'anneau, rien dehors,
// et aucune ligne sur une autre.
(:test)
function testPleinEcranDansLAnneau(logger) {
    var long = "Une ligne de detail qui occupe toute sa place au poignet 12345 W";
    for (var niveau = 1; niveau <= 3; niveau += 1) {
        var dc = dcEnregistrement();
        EcranAlerte.dessiner(dc, [niveau, "x", "i", "int", "PERSONNE AU SOL W",
            [long, long, long], Time.now().value() - 3000, 1, [1, 1], "o", 1], 0, 5);
        var r = dc.rects();
        var libre = 140.0 - EcranAlerte.anneau(niveau);
        for (var i = 0; i < r.size(); i += 1) {
            var d = depassementCadran(r[i], 140.0, 140.0, libre);
            if (d > 0) { logger.debug(niveau + " " + r[i]["label"] + " " + d); }
            Test.assert(d <= 0);
            Test.assert(i == 0 || r[i]["y0"] >= r[i - 1]["y1"] - 9);
        }
    }
    return true;
}

// Les vraies ressources existent pour tous les genres, aux deux tailles.
(:test)
function testIconesChargeables(logger) {
    var g = ["sos", "int", "sec", "med", "tec", "flx", "plu", "ven", "trf", "prt",
             "pat", "fou", "bal", "eqp", "cha", "gui", "tst", null];
    for (var i = 0; i < g.size(); i += 1) {
        Test.assertEqual(Toybox.WatchUi.loadResource(Genres.icone(g[i])).getWidth(), 48);
        Test.assertEqual(Toybox.WatchUi.loadResource(PetitesIcones.icone(g[i])).getWidth(), 26);
    }
    return true;
}
