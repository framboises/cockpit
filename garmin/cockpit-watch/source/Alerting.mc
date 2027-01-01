using Toybox.Application;
using Toybox.Attention;
using Toybox.Notifications;
using Toybox.System;
using Toybox.Time;

// Signaler une alerte au porteur, UNE fois, et seulement si c'est possible.
//
// Deux chemins, parce que la plateforme en impose deux :
//   - application OUVERTE : vibration et tonalite (Toybox.Attention) ;
//   - application FERMEE  : notification systeme (Toybox.Notifications).
//     Attention n'est pas disponible dans un service de fond. La premiere
//     version l'appelait quand meme : rien ne vibrait, et l'alerte etait
//     pourtant notee comme signalee, donc perdue pour l'ouverture suivante.
//
// REGLE : un etat n'est memorise que si le signal est vraiment parti.
(:background)
module Alerting {

    const KEY_WL = "lwl";
    const KEY_GS = "lgs";
    // Identifiants des alertes deja signalees (tableau, la plus recente en
    // tete). Remplace l'ancien << niveau maximal >> : avec lui, un second SOS
    // pendant le premier restait muet, le maximum ne bougeant pas.
    const KEY_VUES = "lid";
    const VUES_MAX = 20;

    // Garmin reveille le service de fond MEME application ouverte. Lisant
    // l'alerte en premier, il la notait signalee et l'app, elle, ne vibrait
    // plus (constate au poignet le 31/12/2026). Tant que l'ecran principal est
    // affiche, il lui laisse donc la main.
    // La marque est datee : apres un plantage, elle s'eteint d'elle-meme au
    // lieu de rendre les notifications muettes pour toujours.
    const KEY_ECRAN = "ecr";
    const ECRAN_TTL_S = 240;        // releve toutes les 180 s, plus une marge

    function marquerEcran(visible) {
        if (visible) {
            Application.Storage.setValue(KEY_ECRAN, Time.now().value());
        } else {
            Application.Storage.deleteValue(KEY_ECRAN);
        }
    }

    function ecranVisible(nowSec) {
        var t = Application.Storage.getValue(KEY_ECRAN);
        return t != null && nowSec >= t && nowSec - t < ECRAN_TTL_S;
    }

    function reset() {
        Application.Storage.deleteValue(KEY_WL);
        Application.Storage.deleteValue(KEY_GS);
        Application.Storage.deleteValue(KEY_VUES);
    }

    // Un point de guidage signale tout CHANGEMENT de sequence, meme a la
    // baisse : effacer puis renvoyer un point fait repartir la sequence a 1.
    // Une annulation (seq -> null) et un premier releve sont silencieux.
    function guidageChange(precedent, courant) {
        if (courant == null || precedent == null) {
            return false;
        }
        return courant != precedent;
    }

    // WBGT : seulement a la hausse. Une redescente ou un plateau reste
    // silencieux, sinon l'alerte devient un bruit de fond.
    function shouldAlert(previousLevel, newLevel) {
        if (previousLevel == null || newLevel == null) {
            return false;
        }
        return newLevel > previousLevel;
    }

    // Identifiant d'une alerte [niveau, libelle, id]. Un serveur anterieur
    // n'envoie pas d'id : le libelle le remplace.
    function identifiant(alerte) {
        if (alerte.size() > 2 && alerte[2] != null) {
            return alerte[2];
        }
        return alerte[1];
    }

    // Alertes de `al` absentes de `vues`. `vues` null = premier releve apres
    // installation : rien n'est nouveau, la montre ne sonne pas au demarrage.
    function nouvelles(al, vues) {
        var out = [];
        if (al == null || vues == null) {
            return out;
        }
        for (var i = 0; i < al.size(); i += 1) {
            if (vues.indexOf(identifiant(al[i])) < 0) {
                out.add(al[i]);
            }
        }
        return out;
    }

    // Les alertes en cours d'abord, puis les anciennes, bornees. Garder les
    // anciennes evite de resonner quand une alerte ressort du plafond de cinq
    // applique par le serveur.
    function memoire(al, vues) {
        var out = [];
        if (al != null) {
            for (var i = 0; i < al.size(); i += 1) {
                out.add(identifiant(al[i]));
            }
        }
        if (vues != null) {
            for (var i = 0; i < vues.size() && out.size() < VUES_MAX; i += 1) {
                if (out.indexOf(vues[i]) < 0) {
                    out.add(vues[i]);
                }
            }
        }
        return out;
    }

    // Rend true si un signal est parti. `enFond` : appel du service de fond.
    function check(st, enFond) {
        // Rien n'est memorise : l'app signalera a son prochain releve.
        if (enFond && ecranVisible(Time.now().value())) {
            return false;
        }
        var wl = State.wbgtLevel(st);
        var al = (st != null) ? st["al"] : null;
        var gs = State.guidageSeq(st);

        var vues = Application.Storage.getValue(KEY_VUES);
        var neuves = nouvelles(al, vues);
        var chaleur = shouldAlert(Application.Storage.getValue(KEY_WL), wl);
        var guidage = guidageChange(Application.Storage.getValue(KEY_GS), gs);

        var aSignaler = neuves.size() > 0 || chaleur || guidage;
        if (aSignaler) {
            var niveau = chaleur ? wl : 0;
            for (var i = 0; i < neuves.size(); i += 1) {
                if (neuves[i][0] != null && neuves[i][0] > niveau) {
                    niveau = neuves[i][0];
                }
            }
            var lignes = textes(neuves, chaleur ? st["w"] : null, guidage);
            var parti = enFond ? notifier(lignes) : vibrer(niveau);
            if (!parti) {
                // Rien n'est memorise : le prochain releve reessaiera.
                return false;
            }
        }

        Application.Storage.setValue(KEY_WL, wl);
        Application.Storage.setValue(KEY_GS, gs);
        Application.Storage.setValue(KEY_VUES, memoire(al, vues));
        return aSignaler;
    }

    // Une ligne par motif, la plus grave en tete (le serveur trie `al`).
    function textes(neuves, wbgt, guidage) {
        var out = [];
        for (var i = 0; i < neuves.size(); i += 1) {
            out.add(neuves[i][1]);
        }
        if (wbgt != null) {
            out.add("Chaleur WBGT " + Fmt.wbgt(wbgt));
        }
        if (guidage) {
            out.add("Nouveau guidage");
        }
        if (out.size() == 0) {
            out.add("Alerte");
        }
        return out;
    }

    // Couper les vibrations dans les reglages coupe tout, notifications
    // comprises. C'est un choix du porteur, pas un echec : l'alerte est alors
    // consideree comme traitee.
    function silence() {
        var actif = Application.Properties.getValue("alertVibrate");
        return actif != null && !actif;
    }

    // Vibration ou non, c'est alors la montre qui decide, selon ses propres
    // reglages de notifications et son mode Ne pas deranger.
    function notifier(lignes) {
        if (silence()) {
            return true;
        }
        if (!(Toybox has :Notifications)) {
            return false;
        }
        var corps = "";
        for (var i = 1; i < lignes.size(); i += 1) {
            corps += (i > 1 ? "\n" : "") + lignes[i];
        }
        try {
            // dismissPrevious vaut true par defaut : une pluie imminente
            // effacerait alors un SOS pas encore lu.
            Notifications.showNotification(lignes[0], "Cockpit",
                {:body => corps, :dismissPrevious => false});
            return true;
        } catch (e) {
            return false;
        }
    }

    // Ce qui, dans la montre ou l'app, empeche de vibrer ; null si rien.
    function empechement() {
        if (silence()) {
            return "coupe dans Cockpit";
        }
        var r = System.getDeviceSettings();
        if (!r.vibrateOn) {
            return "vibrations coupees";
        }
        if (r has :doNotDisturb && r.doNotDisturb) {
            return "ne pas deranger";
        }
        return null;
    }

    // Niveau 0 = guidage seul : deux impulsions courtes, sans tonalite. C'est
    // une consigne de deplacement, pas un danger.
    function vibrer(niveau) {
        if (silence()) {
            return true;
        }
        if (Attention has :vibrate) {
            // Une impulsion unique de 400 ms passait inapercue en mouvement.
            var duree = niveau >= 3 ? 800 : 500;
            Attention.vibrate(niveau > 0
                ? [new Attention.VibeProfile(100, duree),
                   new Attention.VibeProfile(0, 200),
                   new Attention.VibeProfile(100, duree),
                   new Attention.VibeProfile(0, 200),
                   new Attention.VibeProfile(100, duree)]
                : [new Attention.VibeProfile(75, 220),
                   new Attention.VibeProfile(0, 120),
                   new Attention.VibeProfile(75, 220)]);
        }
        if (niveau > 0 && Attention has :playTone) {
            Attention.playTone(niveau >= 3 ? Attention.TONE_ALERT_HI
                                           : Attention.TONE_ALERT_LO);
        }
        return true;
    }
}
