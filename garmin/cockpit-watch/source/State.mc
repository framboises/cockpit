(:glance :background)
module State {

    function alertMax(st) {
        if (st == null) {
            return 0;
        }
        var al = st["al"];
        if (al == null || al.size() == 0) {
            return 0;
        }
        var max = 0;
        for (var i = 0; i < al.size(); i += 1) {
            var lvl = al[i][0];
            if (lvl != null && lvl > max) {
                max = lvl;
            }
        }
        return max;
    }

    function wbgtLevel(st) {
        if (st == null || st["wl"] == null) {
            return 0;
        }
        return st["wl"];
    }

    // La gravite affichee est toujours le pire des deux axes : une chaleur
    // dangereuse et une alerte critique ne se compensent pas. Centralise ici
    // pour que la bande d'indicateur, la glance et la vue principale ne
    // puissent pas diverger.
    function worstLevel(st) {
        var wl = wbgtLevel(st);
        var al = alertMax(st);
        return wl > al ? wl : al;
    }

    function dataAgeSec(st, nowSec) {
        if (st == null || st["t"] == null) {
            return null;
        }
        return nowSec - st["t"];
    }

    function responseAgeSec(st, nowSec) {
        if (st == null || st["rx"] == null) {
            return null;
        }
        return nowSec - st["rx"];
    }

    // Le pire des deux ages. Une donnee fraiche recue il y a longtemps et une
    // donnee vieille recue a l'instant sont deux pannes differentes : on
    // affiche la plus grave des deux.
    function worstAgeSec(st, nowSec) {
        var a = dataAgeSec(st, nowSec);
        var b = responseAgeSec(st, nowSec);
        if (a == null) {
            return b;
        }
        if (b == null) {
            return a;
        }
        return a > b ? a : b;
    }

    // Hors evenement, le serveur repond "past" : il n'y a pas de releve en
    // cours, `t`, `e` et `er` sont nuls par construction et le payload porte
    // le pic d'une edition close.
    function isPast(st) {
        if (st == null || st["m"] == null) {
            return false;
        }
        return st["m"].equals("past");
    }

    // La CAUSE du mode passe, jamais exposee hors de ce mode : "inactif"
    // (arret volontaire du live-controle, l'etat normal 350 jours par an) et
    // "sans_releve" (le drapeau dit actif mais plus aucun releve n'arrive --
    // le collecteur est en panne) ne doivent surtout pas se peindre pareil,
    // c'est le pied de la vue principale qui en decide. `null` en mode live
    // et pour un cache anterieur a ce champ.
    function motif(st) {
        if (st == null || !isPast(st)) {
            return null;
        }
        return st["mr"];
    }

    // Les personnes presentes. Jamais un chiffre perime : le serveur ne
    // remplit `p` qu'en mode live (voir isPast), donc un accesseur simple
    // suffit ici -- pas de garde supplementaire a dupliquer.
    function presents(st) {
        if (st == null) {
            return null;
        }
        return st["p"];
    }

    // Compteur de sequence du guidage, ou null. Il ne dit RIEN du contenu
    // du point : il dit seulement qu'un envoi a eu lieu. C'est tout ce que
    // le service de fond a besoin de savoir pour vibrer, et c'est pourquoi
    // le point complet n'entre pas dans le noyau.
    function guidageSeq(st) {
        if (st == null) {
            return null;
        }
        return st["gs"];
    }

    // Chiffres de la SAISON : {n, v, vp, s, p, e, pp, d, t}, ou null hors
    // SAISON. Present, il remplace presents et pic d'epreuve.
    function saison(st) {
        if (st == null || !(st["sa"] instanceof Toybox.Lang.Dictionary)) {
            return null;
        }
        return st["sa"];
    }

    // Un chiffre au moins ne vit plus : la borne ne repond plus au serveur.
    function saisonPerimee(sa) {
        return sa["vp"] == 1 || sa["pp"] == 1;
    }

    // La prochaine vignette de timeline : [epoch, activite, lieu, compte],
    // ou null. Le compte a rebours est calcule au POIGNET a partir de
    // l'epoch -- une heure formatee cote serveur serait juste a l'emission
    // et fausse trois minutes plus tard, ce qui est precisement l'age que
    // peut avoir un releve.
    function prochaine(st) {
        if (st == null) {
            return null;
        }
        return st["nx"];
    }

    function isStale(st, nowSec, staleAfter) {
        // `staleAfter` vaut 660 s par defaut (Properties.peremption) : le
        // releve arrive toutes les 3 min application ouverte, toutes les 5 min
        // en fond, et le compteur lui-meme a jusqu'a 3 min de retard. A 90 s,
        // la montre se disait perimee en marche normale.
        //
        // Hors evenement, `t` est nul par construction et le pic est definitif :
        // seul compte l'age de la REPONSE. Meteo, trafic et alertes, eux,
        // continuent de vivre ; rendre "jamais perime" les laissait figes
        // sans que rien ne le dise.
        var age = worstAgeSec(st, nowSec);
        if (age == null) {
            return true;
        }
        return age > staleAfter;
    }
}
