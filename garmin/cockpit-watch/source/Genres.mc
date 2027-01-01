// Genere par tools/icones_alertes.py : ne pas modifier a la main.
// Genre d'une alerte (watch_alertes.GENRES) -> couleur et icone. Un genre
// inconnu, ou absent (serveur plus ancien), rend la cloche blanche.
(:background)
module Genres {

    function couleur(k) {
        if (k == null) { return 0xFFFFFF; }
        if (k.equals("sos")) { return 0xFF0000; }
        if (k.equals("int")) { return 0xFF0000; }
        if (k.equals("sec")) { return 0xFF0000; }
        if (k.equals("med")) { return 0xFF0000; }
        if (k.equals("tec")) { return 0xFFAA00; }
        if (k.equals("flx")) { return 0x00FFAA; }
        if (k.equals("plu")) { return 0x00AAFF; }
        if (k.equals("ven")) { return 0xFFAA00; }
        if (k.equals("trf")) { return 0xFF5500; }
        if (k.equals("prt")) { return 0xFFAA00; }
        if (k.equals("pat")) { return 0xFFAA00; }
        if (k.equals("fou")) { return 0xFF5500; }
        if (k.equals("bal")) { return 0x55AAFF; }
        if (k.equals("eqp")) { return 0xAAAAAA; }
        if (k.equals("cha")) { return 0xFF5500; }
        if (k.equals("gui")) { return 0x00FF00; }
        return 0xFFFFFF;
    }

    // Seules les grandes existent dans le service de fond.
    function icone(k) {
        if (k == null) { return Rez.Drawables.AlDefaut; }
        if (k.equals("sos")) { return Rez.Drawables.AlSos; }
        if (k.equals("int")) { return Rez.Drawables.AlInt; }
        if (k.equals("sec")) { return Rez.Drawables.AlSec; }
        if (k.equals("med")) { return Rez.Drawables.AlMed; }
        if (k.equals("tec")) { return Rez.Drawables.AlTec; }
        if (k.equals("flx")) { return Rez.Drawables.AlFlx; }
        if (k.equals("plu")) { return Rez.Drawables.AlPlu; }
        if (k.equals("ven")) { return Rez.Drawables.AlVen; }
        if (k.equals("trf")) { return Rez.Drawables.AlTrf; }
        if (k.equals("prt")) { return Rez.Drawables.AlPrt; }
        if (k.equals("pat")) { return Rez.Drawables.AlPat; }
        if (k.equals("fou")) { return Rez.Drawables.AlFou; }
        if (k.equals("bal")) { return Rez.Drawables.AlBal; }
        if (k.equals("eqp")) { return Rez.Drawables.AlEqp; }
        if (k.equals("cha")) { return Rez.Drawables.AlCha; }
        if (k.equals("gui")) { return Rez.Drawables.AlGui; }
        return Rez.Drawables.AlDefaut;
    }
}

module PetitesIcones {

    function icone(k) {
        if (k == null) { return Rez.Drawables.AlDefautP; }
        if (k.equals("sos")) { return Rez.Drawables.AlSosP; }
        if (k.equals("int")) { return Rez.Drawables.AlIntP; }
        if (k.equals("sec")) { return Rez.Drawables.AlSecP; }
        if (k.equals("med")) { return Rez.Drawables.AlMedP; }
        if (k.equals("tec")) { return Rez.Drawables.AlTecP; }
        if (k.equals("flx")) { return Rez.Drawables.AlFlxP; }
        if (k.equals("plu")) { return Rez.Drawables.AlPluP; }
        if (k.equals("ven")) { return Rez.Drawables.AlVenP; }
        if (k.equals("trf")) { return Rez.Drawables.AlTrfP; }
        if (k.equals("prt")) { return Rez.Drawables.AlPrtP; }
        if (k.equals("pat")) { return Rez.Drawables.AlPatP; }
        if (k.equals("fou")) { return Rez.Drawables.AlFouP; }
        if (k.equals("bal")) { return Rez.Drawables.AlBalP; }
        if (k.equals("eqp")) { return Rez.Drawables.AlEqpP; }
        if (k.equals("cha")) { return Rez.Drawables.AlChaP; }
        if (k.equals("gui")) { return Rez.Drawables.AlGuiP; }
        return Rez.Drawables.AlDefautP;
    }
}
