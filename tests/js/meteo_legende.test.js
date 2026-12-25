"use strict";
// La legende du radar (accueil et ecrans personnalises) doit dire la meme chose :
// memes couleurs, memes bornes basses.
const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const lire = (f) => fs.readFileSync(path.join(__dirname, "../../static/js", f), "utf8");

test("legende du radar : accueil et ecrans personnalises identiques", () => {
  const accueil = [...lire("meteo_avance.js").matchAll(/\{ de: ([\d.]+),\s*rgb: "([\d,]+)" \}/g)];
  const bloc = lire("ecrans_radar.js").match(/var LEGENDE = \[([\s\S]*?)\n  \];/)[1];
  const ecrans = [...bloc.matchAll(/\[([\d.]+), "([\d,]+)"\]/g)];
  const simple = (l) => l.map((m) => [Number(m[1]), m[2]]);
  assert.equal(ecrans.length, 8);
  assert.deepEqual(simple(accueil), simple(ecrans));
});
