// node --test tests/js/ : comparaisons de l'editeur des ecrans personnalises
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const { cle, comparer } = require("../../static/js/ecrans_editeur.js");

const b = (bloc, x, options = {}) => ({ bloc, x, y: 0, w: 3, h: 2, options });
const e = (plus) => Object.assign({ id: "a", nom: "PC", type: "tele", grille: "12x6", blocs: [b("meteo", 0), b("portes", 3)] }, plus);

test("cle : ni l'ordre des blocs ni les espaces du nom ne sont un changement", () => {
  assert.equal(cle(e()), cle(e({ nom: " PC ", blocs: [b("portes", 3), b("meteo", 0)] })));
  assert.notEqual(cle(e()), cle(e({ nom: "PC 2" })));
  assert.notEqual(cle(e()), cle(e({ grille: "12x8" })));
  assert.notEqual(cle(e()), cle(e({ blocs: [b("meteo", 1), b("portes", 4)] })));
  assert.notEqual(cle(e()), cle(e({ blocs: [b("meteo", 0, { zone: {} }), b("portes", 3)] })));
});

test("comparer : ce qu'est devenu l'ecran apres un refus de version", () => {
  const envoye = e({ nom: "Mien" });
  assert.equal(comparer(undefined, e(), envoye), "supprime");
  assert.equal(comparer(e(), e(), envoye), "intact");
  assert.equal(comparer(e({ nom: "Autre" }), e(), envoye), "modifie");
  assert.equal(comparer(e({ nom: "Mien" }), e(), envoye), "enregistre");
});
