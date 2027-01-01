using Toybox.Lang;

// Une alerte en memoire : tableau compact, lu par l'app et le service de fond.
// Un cache ou un serveur plus ancien n'a que les trois premiers elements :
// toujours passer par champ().
(:glance :background)
module Alertes {

    const NIVEAU = 0;
    const LIBELLE = 1;
    const IDENT = 2;
    const GENRE = 3;        // icone et couleur (Genres)
    const TITRE = 4;        // "INTRUSION"
    const DETAIL = 5;       // lignes, [] si le serveur n'en donne pas
    const EPOCH = 6;
    const SENSIBLE = 7;     // 1 : ne JAMAIS ecrire le detail en Storage
    const POSITION = 8;     // [lat, lon] ou null
    const OBJET = 9;        // identifiant complet, pour << Je prends >>
    const PRENABLE = 10;

    function champ(a, i) {
        return a != null && a.size() > i ? a[i] : null;
    }

    function depuis(d) {
        return [d["l"], d["m"], d["i"], d["k"], d["h"], d["d"], d["t"],
                d["s"], d["p"], d["o"], d["r"]];
    }

    function titre(a) {
        var t = champ(a, TITRE);
        if (t == null) { t = champ(a, LIBELLE); }
        return t == null ? "ALERTE" : t;
    }

    function detail(a) {
        var d = champ(a, DETAIL);
        return d instanceof Lang.Array ? d : [];
    }

    // Copie a ecrire en Storage. Meme regle que Listes : une montre perdue ne
    // garde ni textes de main courante ni positions.
    function pourStockage(al) {
        var out = [];
        for (var i = 0; al != null && i < al.size(); i += 1) {
            var a = al[i];
            if (champ(a, SENSIBLE) == 1) {
                a = a.slice(0, null);
                a[DETAIL] = null;
                a[POSITION] = null;
            }
            out.add(a);
        }
        return out;
    }
}
