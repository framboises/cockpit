using Toybox.WatchUi;
using Toybox.Time;
using Toybox.Lang;
using Toybox.Application;

// Listes demandees a l'ouverture (watch_listes.py). Une ligne :
// [titre, detail, niveau, lat, lon, id, epoch, texte, prenable].
//
// EN MEMOIRE SEULEMENT, jamais en Storage : elles portent des positions et des
// textes de main courante, qu'une montre perdue ne doit pas garder.
module Listes {

    const TITRE = 0;
    const DETAIL = 1;
    const NIVEAU = 2;
    const LAT = 3;
    const LON = 4;
    const IDENT = 5;
    const EPOCH = 6;
    const TEXTE = 7;
    const PRENABLE = 8;

    const RAFRAICHIR_S = 30;
    const AGE_NOTABLE_S = 120;

    var mDonnees = {};          // quoi => lignes
    var mRecues = {};           // quoi => instant de reception
    var mErreurs = {};          // quoi => code HTTP du dernier echec
    var mDemandees = {};        // quoi => instant de la derniere demande
    var mEcouteur = null;       // vue a prevenir, ou null

    function lignes(quoi) { return mDonnees[quoi]; }

    function poser(quoi, lignes, nowSec) {
        mDonnees.put(quoi, lignes);
        mRecues.put(quoi, nowSec);
        mErreurs.remove(quoi);
    }

    function oublier(quoi) {
        mDonnees.remove(quoi);
        mRecues.remove(quoi);
        mDemandees.remove(quoi);
        mErreurs.remove(quoi);
    }

    // Redemande si la liste a plus de RAFRAICHIR_S, sans marteler le serveur.
    function charger(quoi) {
        var now = Time.now().value();
        var demandee = mDemandees[quoi];
        if (demandee != null && now - demandee < RAFRAICHIR_S) { return; }
        mDemandees.put(quoi, now);
        Api.fetchListe(quoi, new Lang.Method(Listes, :surListe));
    }

    function surListe(quoi, code, recues) as Void {
        if (code == 200 && recues != null) {
            poser(quoi, recues, Time.now().value());
        } else {
            mErreurs.put(quoi, code);
            // Droit retire ou jeton revoque : ne rien garder a l'ecran.
            if (code == 401 || code == 403) { mDonnees.remove(quoi); }
        }
        if (mEcouteur != null) { mEcouteur.invoke(quoi); }
        WatchUi.requestUpdate();
    }

    // Pourquoi il n'y a rien a montrer, ou null si la liste est la.
    function motif(quoi) {
        var l = mDonnees[quoi];
        if (l != null && l.size() > 0) { return null; }
        var code = mErreurs[quoi];
        if (code != null) {
            return code == 403 ? "droit absent" : Api.motErreur(code);
        }
        return l == null ? "chargement..." : "rien a signaler";
    }

    // Les plus proches d'abord ; sans position, l'ordre du serveur.
    function parDistance(liste) {
        var tri = [];
        var dist = [];
        for (var i = 0; i < liste.size(); i += 1) {
            var d = Gps.distance(liste[i][LAT], liste[i][LON]);
            if (d == null) { return liste; }
            var j = tri.size();
            tri.add(null);
            dist.add(null);
            while (j > 0 && dist[j - 1] > d) {
                tri[j] = tri[j - 1];
                dist[j] = dist[j - 1];
                j -= 1;
            }
            tri[j] = liste[i];
            dist[j] = d;
        }
        return tri;
    }

    function parIdent(liste, ident) {
        if (liste == null || ident == null) { return null; }
        for (var i = 0; i < liste.size(); i += 1) {
            if (ident.equals(liste[i][IDENT])) { return liste[i]; }
        }
        return null;
    }

    // Distance en metres jusqu'a 9 999 m : c'est l'unite du terrain.
    function metres(d) {
        if (d == null) { return Fmt.DASH; }
        if (d < 10000) { return d.format("%d") + " m"; }
        return Geo.formatDistance(d);
    }

    // Une position ancienne se dit : la personne n'y est peut-etre plus.
    function ageNotable(ligne, nowSec) {
        if (ligne[EPOCH] == null || nowSec - ligne[EPOCH] < AGE_NOTABLE_S) {
            return null;
        }
        return Fmt.age(nowSec - ligne[EPOCH]);
    }

    // Seconde ligne d'un element de menu.
    function sousTitre(quoi, ligne, nowSec) {
        var t = ligne[DETAIL];
        if (quoi.equals("balises")) {
            t = metres(Gps.distance(ligne[LAT], ligne[LON])) + " . " + t;
        }
        var age = quoi.equals("portes") ? null : ageNotable(ligne, nowSec);
        return age == null ? t : t + " . " + age;
    }

    function nom(quoi) {
        if (quoi.equals("balises")) { return "Balises"; }
        if (quoi.equals("portes")) { return "Portes"; }
        if (quoi.equals("parkings")) { return "Terrains"; }
        if (quoi.equals("fiches")) { return "Fiches"; }
        if (quoi.equals("alertes")) { return "Alertes"; }
        return "Situation";
    }

    function ouvrir(quoi, vue) {
        var menu = new ListeMenu(quoi);
        WatchUi.pushView(menu, new ListeMenuDelegate(menu, vue), WatchUi.SLIDE_UP);
    }
}

// Cible choisie AU POIGNET (balise, SOS, fiche). La plus recente des deux
// intentions gagne : un point envoye ensuite depuis Cockpit la remplace.
module Cible {

    const CLE = "cb";
    const EXPIRATION_S = 43200;

    function definir(ligne, suivre) {
        Application.Storage.setValue(CLE, {
            "n" => ligne[Listes.TITRE], "lat" => ligne[Listes.LAT],
            "lon" => ligne[Listes.LON], "t" => ligne[Listes.EPOCH],
            "i" => suivre ? ligne[Listes.IDENT] : null,
            "gs" => State.guidageSeq(Cache.load()),
            "a" => Time.now().value(), "x" => false});
    }

    function lire() {
        var c = Application.Storage.getValue(CLE);
        if (!(c instanceof Lang.Dictionary)) { return null; }
        var gs = State.guidageSeq(Cache.load());
        if (Time.now().value() - c["a"] > EXPIRATION_S
            || (gs != null && !gs.equals(c["gs"]))) {
            effacer();
            return null;
        }
        return c;
    }

    function effacer() { Application.Storage.deleteValue(CLE); }

    // Une balise bouge : on recopie sa derniere position. Absente de la liste,
    // elle est muette ; la derniere position reste, et l'ecran le dit.
    function suivre() {
        var c = lire() as Lang.Dictionary or Null;
        var liste = Listes.lignes("balises");
        if (c == null || c["i"] == null || liste == null) { return; }
        var l = Listes.parIdent(liste, c["i"]);
        // Appele a chaque position : n'ecrire la memoire flash que si ca change.
        if (l == null ? c["x"] : (!c["x"] && l[Listes.EPOCH] == c["t"])) { return; }
        c["x"] = l == null;
        if (l != null) {
            c["lat"] = l[Listes.LAT];
            c["lon"] = l[Listes.LON];
            c["t"] = l[Listes.EPOCH];
        }
        Application.Storage.setValue(CLE, c);
    }
}
