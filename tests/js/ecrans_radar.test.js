// node --test tests/js/ : zone et animation du radar des ecrans personnalises
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const R = require("../../static/js/ecrans_radar.js");

const BBOX = { west: -0.315, south: 47.585, east: 0.765, north: 48.305 };       // 40 km, defaut
const CIRCUIT = { lat: 47.93827, lng: 0.22295 };
const T0 = Date.parse("2026-07-15T12:00:00Z");
const KM_LON = 111.32 * Math.cos(CIRCUIT.lat * Math.PI / 180);

const dedans = (z, b) => z.west >= b.west && z.east <= b.east && z.south >= b.south && z.north <= b.north
  && z.west < z.east && z.south < z.north;
const proche = (a, b, ecart = 1e-6) => assert.ok(Math.abs(a - b) <= ecart, a + " / " + b);
const km = (z) => [(z.east - z.west) * KM_LON, (z.north - z.south) * 111.32];

test("borner : une zone contenue reste telle quelle", () => {
  const z = { west: 0.1, south: 47.8, east: 0.4, north: 48.0 };
  assert.deepEqual(R.borner(z, BBOX), z);
});

test("borner : une zone debordante est ramenee dans l'emprise", () => {
  assert.deepEqual(R.borner({ west: -1, south: 47.8, east: 0.4, north: 49 }, BBOX),
    { west: BBOX.west, south: 47.8, east: 0.4, north: BBOX.north });
});

test("borner : zone absente, illisible ou entierement dehors, emprise complete", () => {
  for (const z of [null, undefined, {}, { west: 0.4, south: 47.8, east: 0.1, north: 48 },
    { west: 0.1, south: 47.8, east: null, north: 48 },
    { west: 2, south: 47.8, east: 3, north: 48 }, { west: 0.1, south: 48.305, east: 0.4, north: 49 }]) {
    assert.deepEqual(R.borner(z, BBOX), BBOX);
  }
});

test("borner : jamais moins de 5 km de cote, meme pour un bout de zone", () => {
  const minuscule = R.borner({ west: 0.2, south: 47.93, east: 0.2001, north: 47.9301 }, BBOX);
  proche(km(minuscule)[0], 5, 0.02);
  proche(km(minuscule)[1], 5, 0.02);
  proche((minuscule.west + minuscule.east) / 2, 0.20005);
  const bord = R.borner({ west: 0.764, south: 47.0, east: 2, north: 47.586 }, BBOX);
  assert.ok(dedans(bord, BBOX));
  proche(bord.east, BBOX.east);
  proche(bord.south, BBOX.south);
  proche(km(bord)[1], 5, 0.02);
});

test("borner : emprise plus petite que le minimum, ou inconnue", () => {
  const petite = { west: 0.2, south: 47.9, east: 0.22, north: 47.92 };
  assert.deepEqual(R.borner({ west: 0.1, south: 47.8, east: 0.4, north: 48 }, petite), petite);
  const z = { west: 0.1, south: 47.8, east: 0.4, north: 48.0 };
  assert.deepEqual(R.borner(z, null), z);
  assert.equal(R.borner(null, null), null);
});

test("zoneAutour : centree sur le circuit, contenue dans l'emprise", () => {
  const z = R.zoneAutour(10, BBOX);
  proche((z.west + z.east) / 2, CIRCUIT.lng);
  proche((z.south + z.north) / 2, CIRCUIT.lat);
  proche(km(z)[0], 20, 0.05);
  proche(km(z)[1], 20, 0.05);
  assert.ok(dedans(z, BBOX));
  assert.ok(dedans(R.zoneAutour(40, BBOX), BBOX));
  assert.ok(dedans(R.zoneAutour(20, { west: 0.1, south: 47.9, east: 0.3, north: 48 }), { west: 0.1, south: 47.9, east: 0.3, north: 48 }));
});

test("decrire : raccourci reconnu, sinon les dimensions", () => {
  const enceinte = { west: 0.188, south: 47.906, east: 0.357, north: 48.015 };
  assert.equal(R.decrire(null, BBOX, enceinte), "Toute la couverture du radar");
  assert.equal(R.decrire(enceinte, BBOX, enceinte), "Enceinte du circuit");
  assert.equal(R.decrire(R.zoneAutour(20, BBOX), BBOX, enceinte), "20 km autour du circuit");
  assert.equal(R.decrire(R.zoneAutour(20, BBOX), null, enceinte), "20 km autour du circuit");
  assert.equal(R.decrire({ west: 0.1, south: 47.8, east: 0.4, north: 48.0 }, BBOX, enceinte), "Zone de 22 x 22 km");
  assert.equal(R.decrire({ west: 2, south: 47.8, east: 3, north: 48 }, BBOX, enceinte),
    "Zone hors de la couverture du radar : toute la couverture est affichée");
});

const image = (flux, minutes, plus) => Object.assign({ flux, url: flux[0] + minutes + ".png", max_mmh: 1,
  valid_at: new Date(T0 + minutes * 60000).toISOString().replace(".000", "") }, plus);
const IMAGES = [image("observation", -10), image("observation", -5), image("prevision", 5), image("prevision", 10)];
const toutes = () => true;
const minutes = (l) => l.map((i) => (Date.parse(i.valid_at) - T0) / 60000);

test("jouables : une prevision dont l'heure est passee est retiree", () => {
  assert.deepEqual(minutes(R.jouables(IMAGES, toutes, T0)), [-10, -5, 5, 10]);
  assert.deepEqual(minutes(R.jouables(IMAGES, toutes, T0 + 5 * 60000)), [-10, -5, 10]);
  assert.deepEqual(minutes(R.jouables(IMAGES, toutes, T0 + 60 * 60000)), [-10, -5]);
});

test("jouables : une image manquante est sautee", () => {
  assert.deepEqual(minutes(R.jouables(IMAGES, (i) => i !== IMAGES[1], T0)), [-10, 5, 10]);
});

test("derniereObservation : la derniere chargee, null sans observation", () => {
  assert.equal(R.derniereObservation(IMAGES), IMAGES[1]);
  assert.equal(R.derniereObservation(IMAGES.slice(2)), null);
  assert.equal(R.derniereObservation([]), null);
});

test("suivante : en boucle ; image courante disparue, derniere observation", () => {
  assert.equal(R.suivante(IMAGES, IMAGES[1]), IMAGES[2]);
  assert.equal(R.suivante(IMAGES, IMAGES[3]), IMAGES[0]);
  assert.equal(R.suivante(IMAGES.slice(0, 2), IMAGES[3]), IMAGES[1]);
  assert.equal(R.suivante(IMAGES.slice(2), IMAGES[0]), IMAGES[2]);
  assert.equal(R.suivante([], IMAGES[0]), null);
});

test("duree : 550 ms, 3 s sur la derniere observation", () => {
  assert.deepEqual(IMAGES.map((i) => R.duree(IMAGES, i)), [550, 3000, 550, 550]);
});

const net = (l) => Object.assign({}, l, { ecart: l.ecart.replace(/\u00a0/g, " ") });

test("lireImage : observe ou prevu, toujours avec l'ecart", () => {
  assert.deepEqual(net(R.lireImage(IMAGES, IMAGES[0], 1200, T0)),
    { heure: "13:50", nature: "observé", ecart: "il y a 10 min", derniere: false, perimee: false });
  assert.deepEqual(net(R.lireImage(IMAGES, IMAGES[1], 1200, T0)),
    { heure: "13:55", nature: "observé", ecart: "il y a 5 min", derniere: true, perimee: false });
  assert.deepEqual(net(R.lireImage(IMAGES, IMAGES[3], 1200, T0)),
    { heure: "14:10", nature: "prévu", ecart: "dans 10 min", derniere: false, perimee: false });
});

test("lireImage : la derniere observation vieillit sans nouvelle reponse", () => {
  const l = (min) => R.lireImage(IMAGES, IMAGES[1], 1200, T0 + min * 60000).perimee;
  assert.deepEqual([l(14), l(16)], [false, true]);
  // L'heure passee est normale : seule la derniere observation est jugee
  assert.equal(R.lireImage(IMAGES, IMAGES[0], 1200, T0 + 11 * 60000).perimee, false);
});

test("cadrePixels : la zone en pixels de l'image, arrondie vers l'exterieur", () => {
  const b = { west: 0, south: 47, east: 1, north: 48 };
  assert.deepEqual(R.cadrePixels(b, b, 100, 50), { x: 0, y: 0, l: 100, h: 50 });
  assert.deepEqual(R.cadrePixels({ west: 0.255, south: 47.5, east: 0.5, north: 47.99 }, b, 100, 50), { x: 25, y: 0, l: 25, h: 25 });
  assert.deepEqual(R.cadrePixels({ west: 0.5, south: 46, east: 3, north: 47.1 }, b, 100, 50), { x: 50, y: 45, l: 50, h: 5 });
  assert.equal(R.cadrePixels({ west: 2, south: 47, east: 3, north: 48 }, b, 100, 50), null);
});

test("etatPluie : sec seulement si l'image couvre la zone et n'y montre rien", () => {
  const vide = new Uint8ClampedArray(8);
  const pluie = new Uint8ClampedArray([0, 0, 0, 0, 100, 170, 255, 180]);
  const obs = (couverture_pct) => ({ flux: "observation", couverture_pct });
  assert.equal(R.etatPluie(obs(100), vide), "sec");
  assert.equal(R.etatPluie(obs(100), pluie), "pluie");
  assert.equal(R.etatPluie(obs(60), vide), "incomplet");
  assert.equal(R.etatPluie(obs(null), vide), "incomplet");
  assert.equal(R.etatPluie(obs(60), pluie), "incomplet");
  assert.equal(R.etatPluie({ flux: "prevision" }, vide), "sec");
  assert.equal(R.etatPluie(obs(100), null), "incomplet");       // rien de lu dans la zone
});
