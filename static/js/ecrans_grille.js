// ecrans_grille.js - Placement des blocs dans l'editeur des ecrans personnalises.
//
// Fonctions pures. blocs : [{bloc, x, y, w, h, options}], comme ecrans_perso.py ;
// `id` est le champ `bloc` ; grille = "colonnes x lignes" ("12x6"). Le tableau recu
// n'est jamais modifie. Changement impossible : le meme tableau est rendu, ce qui
// se teste par ===.
(function () {
  "use strict";

  function dimensions(grille) {
    var d = grille.split("x").map(Number);
    return { colonnes: d[0], lignes: d[1] };
  }

  function trouver(blocs, id) { return blocs.filter(function (b) { return b.bloc === id; })[0]; }

  function remplacer(blocs, id, champs) {
    return blocs.map(function (b) { return b.bloc === id ? Object.assign({}, b, champs) : b; });
  }

  // Blocs qui occupent deja cette place, `id` mis a part
  function genants(blocs, id, p) {
    return blocs.filter(function (b) {
      return b.bloc !== id && b.x < p.x + p.w && p.x < b.x + b.w && b.y < p.y + p.h && p.y < b.y + b.h;
    }).map(function (b) { return b.bloc; });
  }

  function dedans(p, grille) {
    var d = dimensions(grille);
    return p.x >= 0 && p.y >= 0 && p.x + p.w <= d.colonnes && p.y + p.h <= d.lignes;
  }

  function placeLibre(blocs, grille, w, h) {
    var d = dimensions(grille);
    for (var y = 0; y + h <= d.lignes; y++) {
      for (var x = 0; x + w <= d.colonnes; x++) {
        if (!genants(blocs, null, { x: x, y: y, w: w, h: h }).length) return { x: x, y: y };
      }
    }
    return null;
  }

  function changer(blocs, id, champs, grille) {
    var b = trouver(blocs, id);
    if (!b) return blocs;
    var p = Object.assign({}, b, champs);
    return dedans(p, grille) && !genants(blocs, id, p).length ? remplacer(blocs, id, champs) : blocs;
  }

  function deplacer(blocs, id, x, y, grille) { return changer(blocs, id, { x: x, y: y }, grille); }

  // min : { min_w, min_h }, une entree du catalogue
  function redimensionner(blocs, id, w, h, grille, min) {
    return w < min.min_w || h < min.min_h ? blocs : changer(blocs, id, { w: w, h: h }, grille);
  }

  // Une case dans une direction, ou la premiere place libre au-dela d'un voisin
  function pousser(blocs, id, dx, dy, grille) {
    var b = trouver(blocs, id);
    if (!b) return blocs;
    for (var x = b.x + dx, y = b.y + dy; dedans({ x: x, y: y, w: b.w, h: b.h }, grille); x += dx, y += dy) {
      var apres = deplacer(blocs, id, x, y, grille);
      if (apres !== blocs) return apres;
    }
    return blocs;
  }

  // Petit afficheur : la case (x, y), vide ou non, doit exister dans la grille
  function echanger(blocs, idA, x, y) {
    var a = trouver(blocs, idA);
    if (!a || (a.x === x && a.y === y)) return blocs;
    var occupant = blocs.filter(function (b) { return b.x === x && b.y === y; })[0];
    var apres = remplacer(blocs, idA, { x: x, y: y });
    return occupant ? remplacer(apres, occupant.bloc, { x: a.x, y: a.y }) : apres;
  }

  // Petit afficheur : ceux qui sortent de la nouvelle grille vont dans ses cases
  // libres. null si elle a moins de cases que d'instruments.
  function changerGrille(blocs, grille) {
    var d = dimensions(grille);
    if (blocs.length > d.colonnes * d.lignes) return null;
    var poses = blocs.filter(function (b) { return dedans(b, grille); });
    return blocs.map(function (b) {
      if (dedans(b, grille)) return b;
      var deplace = Object.assign({}, b, placeLibre(poses, grille, 1, 1));
      poses.push(deplace);
      return deplace;
    });
  }

  var EcransGrille = {
    dimensions: dimensions, trouver: trouver, genants: genants, placeLibre: placeLibre, deplacer: deplacer,
    redimensionner: redimensionner, pousser: pousser, echanger: echanger, changerGrille: changerGrille
  };

  if (typeof module === "object" && module.exports) module.exports = EcransGrille;
  else window.EcransGrille = EcransGrille;
})();
