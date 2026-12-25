// node --test tests/js/ : fonctions pures de l'affichage des ecrans personnalises
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const M = require("../../static/js/ecrans_moteur.js");

const T0 = Date.parse("2026-12-25T10:00:00Z");
const S = 1000;

function reponse(plus) {
  return Object.assign({ ok: true, releve_a: null, lu_a: "2026-12-25T10:00:00Z", limite_s: null,
    perime: false, mention: null, rythme_s: 30, donnees: {} }, plus);
}

test("sourcesDues : tout au depart, puis chaque source a son rythme", () => {
  const e = M.creerEtat(["meteo", "balises"]);
  assert.deepEqual(M.sourcesDues(e, 0), ["meteo", "balises"]);
  M.noterEnvoi(e, 0);
  M.noterReponse(e, { meteo: reponse({ rythme_s: 60 }), balises: reponse({ rythme_s: 10 }) }, 1 * S);
  assert.deepEqual(M.sourcesDues(e, 10.9 * S), []);
  assert.deepEqual(M.sourcesDues(e, 11 * S), ["balises"]);
  assert.deepEqual(M.sourcesDues(e, 61 * S), ["meteo", "balises"]);
});

test("sourcesDues : une source en echec garde son rythme, une inconnue attend 60 s", () => {
  const e = M.creerEtat(["fiches", "vieux"]);
  M.noterEnvoi(e, 0);
  M.noterReponse(e, { fiches: { ok: false, erreur: "indisponible", rythme_s: 15 },
    vieux: { ok: false, erreur: "source_inconnue", rythme_s: null } }, 0);
  assert.deepEqual(M.sourcesDues(e, 14 * S), []);
  assert.deepEqual(M.sourcesDues(e, 15 * S), ["fiches"]);
  assert.deepEqual(M.sourcesDues(e, 60 * S), ["fiches", "vieux"]);
});

test("une seule requete en vol", () => {
  const e = M.creerEtat(["meteo"]);
  M.noterEnvoi(e, 0);
  assert.deepEqual(M.sourcesDues(e, 500 * S), []);
});

test("reprise apres echec : 5, 10 puis 30 s, et remise a zero au succes", () => {
  const e = M.creerEtat(["meteo"]);
  let t = 0;
  for (const delai of [5, 10, 30, 30]) {
    M.noterEnvoi(e, t);
    M.noterEchec(e, t);
    assert.deepEqual(M.sourcesDues(e, t + delai * S - 1), []);
    assert.deepEqual(M.sourcesDues(e, t + delai * S), ["meteo"]);
    t += delai * S;
  }
  M.noterEnvoi(e, t);
  M.noterReponse(e, { meteo: reponse({ rythme_s: 60 }) }, t);
  assert.equal(M.injoignable(e, t), false);
  M.noterEnvoi(e, t + 60 * S);
  M.noterEchec(e, t + 60 * S);
  assert.deepEqual(M.sourcesDues(e, t + 65 * S), ["meteo"]);
});

test("injoignable : 60 s apres l'envoi de la premiere requete perdue", () => {
  const e = M.creerEtat(["meteo"]);
  assert.equal(M.injoignable(e, 900 * S), false);
  M.noterEnvoi(e, 0);
  M.noterEchec(e, 15 * S);
  M.noterEnvoi(e, 20 * S);
  M.noterEchec(e, 35 * S);
  assert.equal(M.injoignable(e, 59 * S), false);
  assert.equal(M.injoignable(e, 60 * S), true);
});

test("etatBloc : les quatre etats", () => {
  assert.equal(M.etatBloc(reponse(), T0), "ok");
  assert.equal(M.etatBloc(reponse({ perime: true }), T0), "perime");
  assert.equal(M.etatBloc({ ok: false, erreur: "non_autorise", rythme_s: 30 }, T0), "refuse");
  assert.equal(M.etatBloc({ ok: false, erreur: "indisponible", rythme_s: 30 }, T0), "panne");
  assert.equal(M.etatBloc({ ok: false, erreur: "source_inconnue", rythme_s: null }, T0), "panne");
  assert.equal(M.etatBloc(undefined, T0), "panne");
});

test("etatBloc : une reponse ok devient perimee sans nouvelle reponse", () => {
  const lue = reponse();                                    // 3 x 30 s + 15 s de delai
  assert.equal(M.etatBloc(lue, T0 + 105 * S), "ok");
  assert.equal(M.etatBloc(lue, T0 + 106 * S), "perime");
  // La limite de la mesure tombe entre deux lectures
  const mesure = reponse({ releve_a: "2026-12-25T09:55:10Z", limite_s: 300 });
  assert.equal(M.etatBloc(mesure, T0 + 10 * S), "ok");
  assert.equal(M.etatBloc(mesure, T0 + 11 * S), "perime");
});

test("raisonPeremption : l'heure de la mesure en cause", () => {
  const t = (r, m) => M.raisonPeremption(r, m).replace(/\u00a0/g, " ");
  assert.equal(t(reponse({ releve_a: "2026-12-25T09:48:00Z", limite_s: 600 }), T0),
    "Périmé : relevé de 10:48, il y a 12 min");
  assert.equal(t(reponse(), T0 + 180 * S), "Non rafraîchi : lu à 11:00, il y a 3 min");
  assert.equal(t(reponse({ perime: true }), T0), "Mesure absente ou trop ancienne, lu à 11:00");
});
