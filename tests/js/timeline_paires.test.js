"use strict";
// Les cas de timeline_paires.json joues sur la vraie fonction de l'accueil :
// tests/test_ecrans_sources.py verifie que la source « timeline » rend la meme chose.
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { types, cas } = require("./timeline_paires.json");

const source = fs.readFileSync(path.join(__dirname, "../../static/js/timeline.js"), "utf8");
const debut = source.indexOf("// --- Helpers clustering");
const fin = source.indexOf("// Heures invalides -> Infinity");

test("removeRedundantOpenClosePairs : cas communs avec la source timeline", async (t) => {
  assert.ok(debut > 0 && fin > debut, "reperes de timeline.js introuvables");
  assert.ok(source.includes("removeRedundantOpenClosePairs(data.data, { mode: 'all' })"), "l'accueil a change de mode");
  const nettoyer = await vm.runInNewContext("(async () => {" + source.slice(debut, fin)
    + "\nawait _clusterConfigReady; return removeRedundantOpenClosePairs; })()",
  { console, fetch: async () => ({ ok: true, json: async () => types }) });
  for (const c of cas) {
    await t.test(c.nom, () => {
      const jours = structuredClone(c.jours);
      nettoyer(jours, { mode: "all" });
      assert.deepEqual(Object.values(jours).flat().map((v) => v.activity).sort(), c.restent.slice().sort());
    });
  }
});
