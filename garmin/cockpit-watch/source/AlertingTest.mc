using Toybox.Test;
using Toybox.Application;

(:test)
function testAlertsOnRise(logger) {
    Test.assertEqual(Alerting.shouldAlert(0, 1), true);
    Test.assertEqual(Alerting.shouldAlert(1, 3), true);
    return true;
}

(:test)
function testSilentOnFallOrPlateau(logger) {
    Test.assertEqual(Alerting.shouldAlert(2, 2), false);
    Test.assertEqual(Alerting.shouldAlert(3, 1), false);
    return true;
}

(:test)
function testFirstReadingDoesNotAlert(logger) {
    // Sans reference anterieure, on ne vibre pas : sinon la premiere synchro
    // apres installation reveille le porteur pour rien.
    Test.assertEqual(Alerting.shouldAlert(null, 2), false);
    return true;
}

(:test)
function testCheckMemorisesLevels(logger) {
    Alerting.reset();
    Alerting.check({"wl" => 1, "al" => []}, false);
    Test.assertEqual(Application.Storage.getValue(Alerting.KEY_WL), 1);
    Test.assertEqual(Application.Storage.getValue(Alerting.KEY_VUES).size(), 0);
    return true;
}

(:test)
function testCheckTriggersOnceOnly(logger) {
    Alerting.reset();
    Alerting.check({"wl" => 0, "al" => []}, false);
    var premier = Alerting.check({"wl" => 2, "al" => []}, false);
    var second = Alerting.check({"wl" => 2, "al" => []}, false);
    Test.assertEqual(premier, true);
    Test.assertEqual(second, false);
    return true;
}

(:test)
function testAlertLevelAlsoTriggers(logger) {
    Alerting.reset();
    Alerting.check({"wl" => 0, "al" => []}, false);
    var declenche = Alerting.check({"wl" => 0, "al" => [[3, "SOS"]]}, false);
    Test.assertEqual(declenche, true);
    return true;
}


// --- Vibration a l'arrivee d'un point de guidage ------------------------
//
// Le guidage se distingue des seuils WBGT et des alertes : il vibre sur tout
// CHANGEMENT de sequence, pas seulement a la hausse. Un guidage n'a pas de
// gravite -- il n'y a pas de sequence << moins grave >> qu'une autre.

(:test)
function testGuidageVibreSurNouvelEnvoi(logger) {
    Test.assertEqual(Alerting.guidageChange(3, 4), true);
    return true;
}

(:test)
function testGuidageVibreAussiSiLaSequenceRedescend(logger) {
    // LE cas que la regle << a la hausse >> raterait : effacer un guidage
    // puis en renvoyer un fait repartir la sequence a 1 cote serveur (le
    // document est supprime, pas vide). Un nouveau point serait alors
    // silencieux, et personne ne saurait qu'un ordre est arrive.
    Test.assertEqual(Alerting.guidageChange(7, 1), true);
    return true;
}

(:test)
function testGuidageMuetSurSequenceInchangee(logger) {
    // Le cas ECRASANTEMENT majoritaire : la montre interroge le serveur
    // toutes les minutes, et le point ne change pas entre deux releves.
    Test.assertEqual(Alerting.guidageChange(4, 4), false);
    return true;
}

(:test)
function testGuidageMuetSansReferenceAnterieure(logger) {
    // Premier releve apres installation ou apres vidage du cache : on ne
    // sait pas si ce point est nouveau. Vibrer ferait sonner la montre au
    // demarrage pour un ordre peut-etre vieux d'une heure -- meme prudence
    // que shouldAlert sur un niveau inconnu.
    Test.assertEqual(Alerting.guidageChange(null, 5), false);
    return true;
}

(:test)
function testEffacementDUnGuidageNeVibrePas(logger) {
    // Passer d'un point a AUCUN point est une ANNULATION, pas une consigne.
    // Faire vibrer la montre parce qu'on a retire un ordre serait absurde.
    Test.assertEqual(Alerting.guidageChange(5, null), false);
    Test.assertEqual(Alerting.guidageChange(null, null), false);
    return true;
}

(:test)
function testCheckVibreALArriveeDUnPoint(logger) {
    // Bout en bout du chemin reel : deux appels a check(), le second portant
    // une sequence differente. C'est ce chemin-la, et pas guidageChange
    // seule, que le service de fond emprunte.
    Alerting.reset();
    Test.assertEqual(Alerting.check({"wl" => 0, "al" => [], "gs" => 4}, false), false);
    Test.assertEqual(Alerting.check({"wl" => 0, "al" => [], "gs" => 5}, false), true);
    // Troisieme releve identique : silence.
    Test.assertEqual(Alerting.check({"wl" => 0, "al" => [], "gs" => 5}, false), false);
    Alerting.reset();
    return true;
}

(:test)
function testCheckSansGuidageSeComporteCommeAvant(logger) {
    // Non-regression : un payload sans champ `gs` (cache ecrit par une
    // version anterieure) ne doit ni lever ni vibrer.
    Alerting.reset();
    Test.assertEqual(Alerting.check({"wl" => 0, "al" => []}, false), false);
    Test.assertEqual(Alerting.check({"wl" => 0, "al" => []}, false), false);
    Alerting.reset();
    return true;
}

// --- Une alerte = un signal ---------------------------------------------

(:test)
function testUnSecondSosPendantLePremierEstSignale(logger) {
    // Le defaut d'origine : memoriser le niveau MAXIMAL rendait muette toute
    // alerte de niveau egal ou inferieur a une alerte deja en cours.
    Alerting.reset();
    Alerting.check({"wl" => 0, "al" => []}, false);
    Test.assertEqual(Alerting.check(
        {"wl" => 0, "al" => [[3, "SOS tablette", "a"]]}, false), true);
    Test.assertEqual(Alerting.check(
        {"wl" => 0, "al" => [[3, "SOS tablette", "a"]]}, false), false);
    Test.assertEqual(Alerting.check(
        {"wl" => 0, "al" => [[3, "SOS tablette", "b"], [3, "SOS tablette", "a"]]},
        false), true);
    return true;
}

(:test)
function testUneAlerteQuiRessortDuPlafondNeResonnePas(logger) {
    Alerting.reset();
    Alerting.check({"wl" => 0, "al" => [[1, "x", "a"], [1, "y", "b"]]}, false);
    Alerting.check({"wl" => 0, "al" => [[1, "y", "b"]]}, false);
    Test.assertEqual(Alerting.check(
        {"wl" => 0, "al" => [[1, "x", "a"], [1, "y", "b"]]}, false), false);
    return true;
}

(:test)
function testMemoireDesAlertesEstBornee(logger) {
    var vues = [];
    for (var i = 0; i < 40; i += 1) { vues.add("v" + i.toString()); }
    var m = Alerting.memoire([[1, "x", "neuve"]], vues);
    Test.assertEqual(m.size(), Alerting.VUES_MAX);
    Test.assertEqual(m[0], "neuve");
    return true;
}

(:test)
function testAncienServeurSansIdentifiant(logger) {
    Test.assertEqual(Alerting.identifiant([3, "SOS"]), "SOS");
    Test.assertEqual(Alerting.identifiant([3, "SOS", null]), "SOS");
    Test.assertEqual(Alerting.identifiant([3, "SOS", "ab"]), "ab");
    return true;
}

(:test)
function testTextesDeLaNotification(logger) {
    // Forme d'un serveur plus ancien : trois elements, aucun detail.
    var t = Alerting.notification([[3, "SOS", "a"], [1, "Pluie", "b"]], true);
    Test.assertEqual(t[0], "SOS");
    Test.assertEqual(t[1], "Cockpit");
    Test.assertEqual(t[2], "Pluie\nNouveau guidage");
    Test.assert(t[3] == null);
    t = Alerting.notification([intrusion()], false);
    Test.assertEqual(t[0], "INTRUSION");
    Test.assertEqual(t[1], "Pieton");
    Test.assertEqual(t[2], "Camera Nord\nZone : parking");
    Test.assertEqual(t[3], "int");
    Test.assertEqual(Alerting.notification([], true)[3], "gui");
    return true;
}

// Defaut du 31/12/2026 : le service de fond consommait l'alerte pendant que
// l'app etait affichee, et personne ne vibrait.
(:test)
function testLeFondLaisseLaMainALEcranAffiche(logger) {
    Alerting.reset();
    Alerting.check({"wl" => 0, "al" => []}, false);
    var essai = {"wl" => 0, "al" => [[2, "Test", "x1"]]};
    Alerting.marquerEcran(true);
    Test.assertEqual(Alerting.check(essai, true), false);
    // L'app, elle, signale encore cette alerte.
    Test.assertEqual(Alerting.check(essai, false), true);
    Alerting.marquerEcran(false);
    Alerting.reset();
    return true;
}

(:test)
function testLaMarqueDEcranSEteintSeule(logger) {
    var now = Toybox.Time.now().value();
    Alerting.marquerEcran(false);
    Test.assertEqual(Alerting.ecranVisible(now), false);
    Alerting.marquerEcran(true);
    Test.assertEqual(Alerting.ecranVisible(now + 5), true);
    Test.assertEqual(Alerting.ecranVisible(now + 600), false);
    Alerting.marquerEcran(false);
    return true;
}
