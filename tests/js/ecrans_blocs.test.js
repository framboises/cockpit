"use strict";
const test = require("node:test");
const assert = require("node:assert");
const O = require("../../static/js/ecrans_blocs.js").outils;

const T0 = Date.parse("2026-07-15T12:00:00Z");
const net = (s) => s.replace(/[\u00a0\u202f]/g, " ");

test("heure : toujours celle de Paris, ete comme hiver", () => {
  assert.equal(O.heure("2026-07-15T12:05:00Z"), "14:05");
  assert.equal(O.heure("2026-12-25T23:30:00Z"), "00:30");
  assert.equal(O.heure(null), null);
});

test("nombre : zero et inconnu restent distincts", () => {
  assert.equal(O.nombre(0), "0");
  assert.equal(O.nombre(-0.3), "0");
  assert.equal(O.nombre(null), "inconnu");
  assert.equal(O.nombre(undefined), "inconnu");
  assert.equal(net(O.nombre(42150)), "42 150");
});

test("duree et compte a rebours", () => {
  assert.equal(net(O.duree(0)), "0 min");
  assert.equal(net(O.duree(59)), "59 min");
  assert.equal(net(O.duree(125)), "2 h 05");
  assert.equal(net(O.duree(3000)), "2 j 2 h");
  assert.equal(O.dansCombien("2026-07-15T12:00:30Z", T0), "maintenant");
  assert.equal(net(O.dansCombien("2026-07-15T12:25:00Z", T0)), "dans 25 min");
});

test("jourRelatif : a Paris, et non dans le fuseau de la machine", () => {
  const soir = Date.parse("2026-12-24T23:30:00Z");         // 25/12, 0 h 30 a Paris
  assert.equal(O.jourRelatif("2026-12-25", soir), "");
  assert.equal(O.jourRelatif("2026-12-26", soir), "demain");
  assert.equal(O.jourRelatif("2026-12-28", soir), "28/12");
});

test("classerTerrains : le plus rempli parmi les terrains a jour, perimes a la fin", () => {
  const t = (nom, taux, plus) => Object.assign({ nom, taux, perime: false,
    releve_a: "2026-07-15T11:59:00Z" }, plus);
  const terrains = [t("ARRETE", 99, { perime: true }),
    t("VIEILLI", 97, { releve_a: "2026-07-15T11:49:59Z" }), t("VERT", 60), t("BLEU", null)];
  const c = O.classerTerrains(terrains, 600, T0);
  assert.equal(c.rempli.nom, "VERT");
  assert.deepEqual(c.terrains.map((x) => [x.nom, x.perime]),
    [["VERT", false], ["BLEU", false], ["ARRETE", true], ["VIEILLI", true]]);
  assert.equal(O.classerTerrains(terrains.slice(0, 2), 600, T0).rempli, null);
  assert.equal(O.classerTerrains([t("ZERO", 0)], 600, T0).rempli.nom, "ZERO");
});

test("horaire : l'heure d'une fermeture est une heure de fin", () => {
  assert.equal(net(O.horaire({ heure: "15:30", fermeture: true })), "fin 15:30");
  assert.equal(O.horaire({ heure: "15:30", fermeture: false }), "15:30");
});

test("aTraiter : une borne basse, sauf rien", () => {
  assert.equal(net(O.aTraiter(8)), "au moins 8");
  assert.equal(O.aTraiter(0), "0");
  assert.equal(O.aTraiter(null), "inconnu");
});

test("textePluie : en cours, attendue, absente, inconnue", () => {
  const p = (plus) => Object.assign({ en_cours: false, attendue: false, dans_min: null, a: null,
    fin_dans_min: null, fin_a: null, intensite_mmh: null, horizon_min: 180 }, plus);
  const lire = (x) => net(O.textePluie(x, T0));
  assert.equal(lire(null), "Prévision de pluie indisponible");
  assert.equal(lire(p()), "Pas de pluie d'ici 3 h");
  assert.equal(lire(p({ attendue: true, dans_min: 30, a: "2026-07-15T12:30:00Z" })),
    "Pluie dans 30 min (14:30)");
  // Le compte a rebours suit l'horloge, pas la reponse
  assert.equal(net(O.textePluie(p({ attendue: true, dans_min: 30, a: "2026-07-15T12:30:00Z" }),
    T0 + 10 * 60000)), "Pluie dans 20 min (14:30)");
  assert.equal(lire(p({ en_cours: true, attendue: true, fin_a: "2026-07-15T12:15:00Z" })),
    "Pluie en cours, fin vers 14:15");
  assert.equal(lire(p({ en_cours: true, attendue: true })), "Pluie en cours, fin inconnue");
});

test("compterUnites : une balise de deux groupes compte une fois", () => {
  const vl1 = { nom: "VL 1", en_ligne: true, activite: "engagee" };
  assert.deepEqual(O.compterUnites([
    { unites: [vl1, { nom: "VL 2", en_ligne: false, activite: null }] },
    { unites: [vl1, { nom: "VL 3", en_ligne: true, activite: "libre" }] }
  ]), { total: 3, en_ligne: 2, engagees: 1 });
});
