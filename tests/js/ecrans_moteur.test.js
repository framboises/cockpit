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

test("reveil : l'echec d'avant la veille ne compte plus, un nouvel essai part aussitot", () => {
  const e = M.creerEtat(["meteo"]);
  M.noterEnvoi(e, 0);
  M.noterReveil(e, 3600 * S);                 // requete partie avant la veille
  M.noterEchec(e, 3601 * S);
  assert.equal(M.injoignable(e, 3602 * S), false);
  assert.equal(M.injoignable(e, 3661 * S), true);
  const f = M.creerEtat(["meteo"]);
  M.noterEnvoi(f, 0);
  M.noterEchec(f, 1 * S);                     // echec observe avant la veille
  M.noterReveil(f, 3600 * S);
  assert.equal(M.injoignable(f, 3600 * S), false);
  assert.deepEqual(M.sourcesDues(f, 3600 * S), ["meteo"]);
  assert.equal(f.echecs, 1);                  // la liaison reste annoncee interrompue
});

test("anomalie du navigateur : ni perte de connexion, ni rafale de requetes", () => {
  const e = M.creerEtat(["meteo"]);
  M.noterEnvoi(e, 0);
  M.noterAnomalie(e, 1 * S);
  assert.equal(e.echecs, 0);
  assert.equal(M.injoignable(e, 900 * S), false);
  assert.deepEqual(M.sourcesDues(e, 30 * S), []);
  assert.deepEqual(M.sourcesDues(e, 31 * S), ["meteo"]);
});

test("estPanne : codes connus et erreurs de fetch seulement", () => {
  const nommee = (nom) => Object.assign(new Error("x"), { name: nom });
  for (const e of ["session", "compte", "reseau", new TypeError("Failed to fetch"), nommee("AbortError"), new SyntaxError("json")]) {
    assert.equal(M.estPanne(e), true);
  }
  assert.equal(M.estPanne(new ReferenceError("bug")), false);
  assert.equal(M.estPanne(undefined), false);
});

test("cleDessin : change avec la minute, l'etat et la peremption d'un terrain", () => {
  const terrains = [{ nom: "A", taux: 5, perime: false, releve_a: "2026-12-25T09:50:20Z" }];
  const r = reponse({ limite_s: 600, releve_a: "2026-12-25T10:00:00Z", donnees: { direct: true, terrains } });
  const cle = (t) => M.cleDessin(r, "ok", t);
  assert.equal(cle(T0 + 1 * S), cle(T0 + 20 * S));
  assert.notEqual(cle(T0 + 20 * S), cle(T0 + 21 * S));
  assert.notEqual(cle(T0 + 30 * S), cle(T0 + 60 * S));
  assert.notEqual(cle(T0), M.cleDessin(r, "perime", T0));
  assert.equal(typeof M.cleDessin(undefined, "attente", T0), "string");
  assert.equal(typeof M.cleDessin(reponse({ donnees: { direct: false } }), "ok", T0), "string");
});

test("choisirVoile : priorites et contenu", () => {
  const v = (plus) => M.choisirVoile(Object.assign({ supprime: false, refus: null, coupee: false,
    connexion: "https://portail/login", injoignable: false, vide: false, succes: T0 }, plus));
  assert.equal(v(), null);
  assert.equal(v({ vide: true }).motif, "vide");
  assert.equal(v({ vide: true, injoignable: true }).motif, "injoignable");
  assert.match(v({ injoignable: true }).texte, /11:00/);
  assert.doesNotMatch(v({ injoignable: true, succes: null }).texte, /reçues/);
  assert.equal(v({ injoignable: true }).lien, undefined);
  assert.equal(v({ refus: "compte", injoignable: true }).motif, "compte");
  for (const s of [{ refus: "session" }, { coupee: true, injoignable: true }]) {
    assert.deepEqual([v(s).motif, v(s).lien], ["session", "https://portail/login"]);
  }
  assert.deepEqual([v({ supprime: true, coupee: true }).motif, v({ supprime: true }).lien], ["supprime", "/mes-ecrans"]);
  assert.doesNotMatch(v({ supprime: true }).texte, /Glissez/);
  assert.match(v({ supprime: true, autres: true }).texte, /Glissez/);
});

test("agePeremption : l'age seul, pour un instrument", () => {
  const t = (r, m) => M.agePeremption(r, m).replace(/\u00a0/g, " ");
  assert.equal(t(reponse({ releve_a: "2026-12-25T09:48:00Z", limite_s: 600 }), T0), "il y a 12 min");
  assert.equal(t(reponse(), T0 + 180 * S), "il y a 3 min");
  assert.equal(t(reponse({ perime: true }), T0), "aucune mesure à jour");
});

test("geste : toucher, glisser a l'horizontale, ou rien", () => {
  assert.equal(M.geste(0, 0), "toucher");
  assert.equal(M.geste(-8, 9), "toucher");
  assert.equal(M.geste(-60, 0), null);
  assert.equal(M.geste(-61, 10), "suivant");
  assert.equal(M.geste(61, -10), "precedent");
  assert.equal(M.geste(0, 200), null);
  assert.equal(M.geste(80, 90), null);
});

test("ecranVoisin : en boucle, rien s'il est seul", () => {
  const l = [{ id: "a" }, { id: "b" }, { id: "c" }];
  assert.equal(M.ecranVoisin(l, "a", 1).id, "b");
  assert.equal(M.ecranVoisin(l, "c", 1).id, "a");
  assert.equal(M.ecranVoisin(l, "a", -1).id, "c");
  assert.equal(M.ecranVoisin([{ id: "a" }], "a", 1), null);
  assert.equal(M.ecranVoisin([], "a", 1), null);
  // Ecran supprime : les autres restent accessibles
  assert.equal(M.ecranVoisin(l, "disparu", 1).id, "a");
  assert.equal(M.ecranVoisin(l, "disparu", -1).id, "c");
  assert.equal(M.ecranVoisin([{ id: "a" }], "disparu", 1).id, "a");
});

// ---------------------------------------------------------------------------
// Apercu de l'editeur : assez de DOM pour suivre ses requetes
// ---------------------------------------------------------------------------

function noeud() {
  return { style: { setProperty() {} }, dataset: {}, setAttribute() {}, append() {}, replaceChildren() {}, remove() {} };
}

const attendre = () => new Promise((r) => setImmediate(r));

test("apercu : rythme des sources garde au retrait et a la fermeture, plus rien une fois ferme", async (t) => {
  let t0 = 0;
  const demandes = [];
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  t.mock.method(performance, "now", () => t0);
  const rendu = () => {};
  global.window = { EcransBlocs: { meteo: rendu, balises: rendu } };
  global.document = { createElement: noeud };
  global.fetch = (url) => {
    const ids = url.split("sources=")[1].split(",");
    demandes.push(ids.join());
    const sources = {};
    ids.forEach((id) => { sources[id] = reponse({ rythme_s: id === "meteo" ? 60 : 10, lu_a: new Date().toISOString() }); });
    return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ maintenant: new Date().toISOString(), sources }) });
  };
  t.after(() => { delete global.window; delete global.document; delete global.fetch; });
  async function passer(secondes) {
    for (let i = 0; i < secondes; i++) { t0 += S; t.mock.timers.tick(S); await attendre(); }
    return demandes.splice(0);
  }
  const info = { label: "x", icone: "x", min_w: 3, min_h: 2 };
  const pose = (bloc) => ({ bloc, x: 0, y: 0, w: 3, h: 2, options: {} });
  const ecran = (...ids) => ({ type: "tele", grille: "12x6", blocs: ids.map(pose) });
  const a = M.creerApercu(noeud(), { meteo: info, balises: info, radar: info }, () => {});

  a.montrer(ecran("meteo", "radar"));              // radar : pas encore de rendu, jamais demande
  a.demarrer();
  await attendre();
  assert.deepEqual(await passer(5), ["meteo"]);
  a.montrer(ecran("meteo", "balises"));            // ajout : lui seul est demande
  assert.deepEqual(await passer(1), ["balises"]);
  a.montrer(ecran("meteo"));                       // retire puis remis avant l'heure : rien
  a.montrer(ecran("meteo", "balises"));
  assert.deepEqual(await passer(5), []);
  a.montrer(ecran("meteo"));                       // retire : plus demande
  assert.deepEqual(await passer(30), []);
  a.arreter();
  assert.deepEqual(await passer(300), []);
  a.demarrer();
  await attendre();
  assert.deepEqual(await passer(1), ["meteo"]);
  a.arreter();
  a.demarrer();                                    // rouvert aussitot : rien avant l'heure
  assert.deepEqual(await passer(5), []);
});
