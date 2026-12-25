// node --test tests/js/ : placement des blocs dans l'editeur des ecrans personnalises
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const G = require("../../static/js/ecrans_grille.js");

const b = (bloc, x, y, w = 1, h = 1) => ({ bloc, x, y, w, h, options: {} });
const MIN = { min_w: 3, min_h: 2 };
const place = (blocs, id) => {
  const p = blocs.filter((x) => x.bloc === id)[0];
  return [p.x, p.y, p.w, p.h];
};

// Toute fonction rend un nouveau tableau et ne touche pas a celui qu'elle recoit
function intact(blocs, action) {
  const avant = JSON.stringify(blocs);
  blocs.forEach(Object.freeze);
  const apres = action(Object.freeze(blocs));
  assert.equal(JSON.stringify(blocs), avant);
  return apres;
}

test("placeLibre : premiere place, ligne par ligne", () => {
  assert.deepEqual(G.placeLibre([], "12x6", 3, 2), { x: 0, y: 0 });
  assert.deepEqual(G.placeLibre([b("meteo", 0, 0, 3, 2)], "12x6", 3, 2), { x: 3, y: 0 });
  assert.deepEqual(G.placeLibre([b("meteo", 0, 0, 10, 2)], "12x6", 3, 2), { x: 0, y: 2 });
  assert.deepEqual(G.placeLibre([b("meteo", 0, 0), b("radar", 1, 0)], "2x2", 1, 1), { x: 0, y: 1 });
});

test("placeLibre : null si rien ne convient", () => {
  assert.equal(G.placeLibre([b("meteo", 0, 0, 12, 6)], "12x6", 3, 2), null);
  assert.equal(G.placeLibre([b("meteo", 0, 0)], "1x1", 1, 1), null);
  // Des cases libres, mais pas assez cote a cote
  assert.equal(G.placeLibre([b("meteo", 0, 0, 12, 5)], "12x6", 3, 2), null);
});

test("deplacer : place libre, chevauchement et sortie refuses", () => {
  const blocs = [b("meteo", 0, 0, 3, 2), b("portes", 3, 0, 3, 2)];
  assert.deepEqual(place(intact(blocs, (l) => G.deplacer(l, "meteo", 9, 4, "12x6")), "meteo"), [9, 4, 3, 2]);
  // Sur sa propre place : ne se gene pas lui-meme
  assert.deepEqual(place(G.deplacer(blocs, "meteo", 0, 1, "12x6"), "meteo"), [0, 1, 3, 2]);
  for (const [x, y] of [[1, 0], [5, 1], [-1, 0], [0, -1], [10, 0], [0, 5]]) {
    assert.equal(G.deplacer(blocs, "meteo", x, y, "12x6"), blocs, x + "," + y);
  }
  assert.equal(G.deplacer(blocs, "absent", 6, 0, "12x6"), blocs);
});

test("deplacer : les options restent telles quelles", () => {
  const zone = { zone: { west: 0.1, south: 47.8, east: 0.4, north: 48 } };
  const blocs = [Object.assign(b("radar", 0, 0, 4, 3), { options: zone })];
  assert.deepEqual(G.deplacer(blocs, "radar", 2, 2, "12x6")[0].options, zone);
  assert.deepEqual(G.redimensionner(blocs, "radar", 5, 4, "12x6", { min_w: 4, min_h: 3 })[0].options, zone);
});

test("redimensionner : minimum, bord et voisins respectes", () => {
  const blocs = [b("meteo", 0, 0, 3, 2), b("portes", 5, 0, 3, 2)];
  const taille = (w, h) => G.redimensionner(blocs, "meteo", w, h, "12x6", MIN);
  assert.deepEqual(place(intact(blocs, () => taille(5, 6)), "meteo"), [0, 0, 5, 6]);
  assert.equal(taille(2, 2), blocs);
  assert.equal(taille(3, 1), blocs);
  assert.equal(taille(6, 2), blocs);
  assert.equal(taille(3, 7), blocs);
});

test("echanger : deux cases, et vers une case vide", () => {
  const blocs = [b("meteo", 0, 0), b("portes", 1, 0)];
  const deux = intact(blocs, (l) => G.echanger(l, "meteo", 1, 0));
  assert.deepEqual([place(deux, "meteo"), place(deux, "portes")], [[1, 0, 1, 1], [0, 0, 1, 1]]);
  const vide = intact(blocs, (l) => G.echanger(l, "meteo", 1, 1));
  assert.deepEqual([place(vide, "meteo"), place(vide, "portes")], [[1, 1, 1, 1], [1, 0, 1, 1]]);
  assert.equal(G.echanger(blocs, "meteo", 0, 0), blocs);
  assert.equal(G.echanger(blocs, "absent", 0, 0), blocs);
});

test("pousser : une case, ou par-dessus un voisin s'il gene", () => {
  const blocs = [b("meteo", 0, 0, 3, 2), b("portes", 3, 0, 3, 2)];
  assert.deepEqual(place(G.pousser(blocs, "portes", 1, 0, "12x6"), "portes"), [4, 0, 3, 2]);
  assert.deepEqual(place(G.pousser(blocs, "meteo", 1, 0, "12x6"), "meteo"), [6, 0, 3, 2]);
  assert.equal(G.pousser(blocs, "meteo", -1, 0, "12x6"), blocs);
  assert.equal(G.pousser(blocs, "portes", -1, 0, "12x6"), blocs);
});

test("genants : les blocs qui occupent la place voulue, sans le bloc lui-meme", () => {
  const blocs = [b("meteo", 0, 0, 3, 2), b("portes", 3, 0, 3, 2), b("fiches", 0, 2, 3, 2)];
  assert.deepEqual(G.genants(blocs, "meteo", { x: 1, y: 1, w: 3, h: 2 }), ["portes", "fiches"]);
  assert.deepEqual(G.genants(blocs, "meteo", { x: 0, y: 0, w: 3, h: 2 }), []);
});

test("changerGrille : aucun instrument perdu, les autres gardent leur case", () => {
  const blocs = [b("meteo", 0, 0), b("portes", 3, 1), b("fiches", 1, 0)];
  const petit = intact(blocs, (l) => G.changerGrille(l, "2x2"));
  assert.deepEqual(["meteo", "portes", "fiches"].map((id) => place(petit, id).slice(0, 2)), [[0, 0], [0, 1], [1, 0]]);
  assert.deepEqual(G.changerGrille(blocs, "4x2"), blocs);
  assert.equal(G.changerGrille(blocs, "2x1"), null);
  assert.deepEqual(G.changerGrille([b("meteo", 1, 1)], "1x1"), [b("meteo", 0, 0)]);
});
