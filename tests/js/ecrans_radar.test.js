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

// --- Quelle image, quels mots ---------------------------------------------
// etats : un par image de IMAGES (c chargee, a en attente, m manquante)
const NOMS = { c: "chargee", a: "attente", m: "manquante" };
const etats = (texte, images = IMAGES) => (i) => NOMS[texte[images.indexOf(i)]];
const dit = (etat, image, pluie, min = 0, images = IMAGES) => {
  const l = R.annoncer(images, etats(etat, images), image, pluie, 1200, T0 + min * 60000);
  const net = (t) => t.replace(/\u00a0/g, " ");
  return { ligne: l.heure ? [l.heure, l.nature, net(l.ecart)].join(" ") : null,
    avis: l.avis.map((a) => net(a.texte)), courts: l.avis.map((a) => net(a.court)), perimee: l.perimee, pause: l.pause };
};

test("annoncer : la derniere observation de la source, chargee", () => {
  assert.deepEqual(dit("cccc", IMAGES[1], "sec"),
    { ligne: "13:55 observé il y a 5 min, dernière image", avis: ["Pas de pluie"], courts: ["Pas de pluie"], perimee: false, pause: true });
  assert.deepEqual(dit("cccc", IMAGES[1], "pluie").avis, []);
  assert.deepEqual(dit("cccc", IMAGES[1], "incomplet").avis, ["Mesure incomplète"]);
});

test("annoncer : image plus ancienne ou prevue, jamais Pas de pluie tout court", () => {
  assert.deepEqual(dit("cccc", IMAGES[0], "sec"),
    { ligne: "13:50 observé il y a 10 min", avis: ["Pas de pluie il y a 10 min"], courts: ["Pas de pluie il y a 10 min"], perimee: false, pause: false });
  assert.deepEqual(dit("cccc", IMAGES[3], "sec"),
    { ligne: "14:10 prévu dans 10 min", avis: ["Pas de pluie prévue"], courts: ["Pas de pluie prévue"], perimee: false, pause: false });
  assert.deepEqual(dit("cccc", IMAGES[3], "incomplet").avis, ["Prévision incomplète"]);
});

test("annoncer : la plus recente manque, l'avant-derniere n'est pas la derniere", () => {
  const l = dit("cmcc", IMAGES[0], "sec");
  assert.equal(l.ligne, "13:50 observé il y a 10 min");
  assert.deepEqual(l.avis, ["Pas de pluie il y a 10 min", "Image de 13:55 indisponible"]);
  assert.deepEqual(l.courts, ["Pas de pluie il y a 10 min", "13:55 absente"]);
  assert.equal(l.pause, true);                 // la plus recente que l'on puisse montrer
  // Dit aussi pendant les previsions
  assert.deepEqual(dit("cmcc", IMAGES[2], "pluie").avis, ["Image de 13:55 indisponible"]);
});

test("annoncer : la plus recente est attendue, rien n'est affirme sur la pluie", () => {
  for (const pluie of ["sec", "incomplet", "pluie"]) {
    const l = dit("cacc", IMAGES[0], pluie);
    assert.equal(l.ligne, "13:50 observé il y a 10 min");
    assert.deepEqual([l.avis, l.courts], [["Chargement"], ["Chargement"]]);
  }
  assert.deepEqual(dit("cacc", IMAGES[3], "sec").avis, ["Chargement"]);
  // Une autre image attendue n'empeche rien
  assert.deepEqual(dit("accc", IMAGES[1], "sec").avis, ["Pas de pluie"]);
});

test("annoncer : rien a montrer", () => {
  assert.deepEqual(dit("mmmm", null, "").avis, ["Images indisponibles"]);
  assert.deepEqual(dit("mamm", null, "").avis, ["Chargement"]);
  assert.deepEqual(dit("mmma", null, "").avis, ["Chargement"]);
  assert.equal(dit("mmmm", null, "").ligne, null);
});

test("annoncer : il ne reste que des previsions", () => {
  const p = IMAGES.slice(2);
  assert.deepEqual(dit("cc", p[0], "sec", 0, p),
    { ligne: "14:05 prévu dans 5 min", avis: ["Pas de pluie prévue"], courts: ["Pas de pluie prévue"], perimee: false, pause: false });
  assert.deepEqual(dit("mmcc", IMAGES[2], "pluie").avis, ["Image de 13:55 indisponible", "1 autre image manquante"]);
});

test("annoncer : images manquantes, en plus de la plus recente", () => {
  assert.deepEqual(dit("mccc", IMAGES[1], "pluie").avis, ["1 image manquante"]);
  assert.deepEqual(dit("mccc", IMAGES[1], "pluie").courts, ["1 absente"]);
  assert.deepEqual(dit("cmmm", IMAGES[0], "pluie").avis, ["Image de 13:55 indisponible", "2 autres images manquantes"]);
  assert.deepEqual(dit("cmmm", IMAGES[0], "pluie").courts, ["13:55 absente", "2 autres absentes"]);
});

test("annoncer : la derniere observation vieillit sans nouvelle reponse", () => {
  assert.deepEqual([14, 16].map((m) => dit("cccc", IMAGES[1], "pluie", m).perimee), [false, true]);
  assert.match(dit("cccc", IMAGES[1], "pluie", 16).ligne, /il y a 21 min, périmé$/);
  assert.deepEqual(dit("cccc", IMAGES[1], "sec", 16).avis, ["Pas de pluie il y a 21 min"]);
  // L'heure passee est normale : seule la plus recente montrable est jugee
  assert.equal(dit("cccc", IMAGES[0], "pluie", 11).perimee, false);
  assert.equal(dit("cmcc", IMAGES[0], "pluie", 11).perimee, true);
});

test("choisir : au depart, l'instant present ; puis l'animation, sauf refus ou arret", () => {
  const choisir = (courante, o) => R.choisir(IMAGES, courante, o);
  assert.equal(choisir(IMAGES[3], { depart: true }), IMAGES[1]);
  assert.equal(choisir(IMAGES[1], {}), IMAGES[1]);
  assert.equal(choisir(IMAGES[1], { echue: true }), IMAGES[2]);
  assert.equal(choisir(IMAGES[1], { echue: true, figee: true }), IMAGES[1]);
  assert.equal(choisir(IMAGES[1], { echue: true, masquee: true }), IMAGES[1]);
  assert.equal(choisir(IMAGES[3], { echue: true, reduit: true }), IMAGES[1]);
  assert.equal(choisir(IMAGES[3], { reduit: true, figee: true }), IMAGES[3]);   // choisie au curseur
  // L'image montree n'existe plus, meme figee ou masquee
  assert.equal(R.choisir(IMAGES.slice(0, 2), IMAGES[2], { figee: true, masquee: true }), IMAGES[1]);
});

test("fusionner : garde ce qui est charge, redemande les manquantes sans hate", () => {
  const e = (image, etat, depuis = 0) => ({ image, etat, depuis });
  const avant = [e(IMAGES[0], "chargee"), e(IMAGES[1], "manquante"), e(IMAGES[2], "attente")];
  const copie = (i) => Object.assign({}, i);
  const recues = [IMAGES[1], IMAGES[2], IMAGES[3]].map(copie);
  const tot = R.fusionner(avant, recues, 29000);
  assert.deepEqual(tot.entrees.slice(0, 2), [avant[1], avant[2]]);
  assert.equal(tot.entrees[1].image, IMAGES[2]);                // meme objet : l'image montree reste reconnue
  assert.deepEqual(tot.aCharger.map((x) => x.image), [recues[2]]);
  assert.deepEqual(tot.retirees, [avant[0]]);
  assert.deepEqual(R.fusionner(avant, recues, 30000).aCharger[0], avant[1]);
  // Couverture corrigee par une nouvelle collecte : une autre image
  assert.equal(R.fusionner(avant, [Object.assign({}, IMAGES[0], { couverture_pct: 60 })], 0).aCharger.length, 1);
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
  assert.equal(R.etatPluie({ flux: "prevision", couverture_pct: 100 }, vide), "sec");
  assert.equal(R.etatPluie({ flux: "prevision", couverture_pct: null }, vide), "incomplet");
  assert.equal(R.etatPluie(obs(100), null), "incomplet");       // rien de lu dans la zone
});
