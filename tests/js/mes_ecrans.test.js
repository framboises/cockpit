// node --test tests/js/ : appels a l'API et messages de la page "Mes ecrans"
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const M = require("../../static/js/mes_ecrans.js");

const reponse = (status, corps) => ({ ok: status < 400, status, json: () => Promise.resolve(corps) });

function simuler(t, fetch) {
  global.document = { querySelector: () => ({ content: "jeton" }) };
  global.window = { CockpitCsrf: { refresh: () => new Promise(() => {}) } };
  global.fetch = fetch;
  t.after(() => { delete global.document; delete global.window; delete global.fetch; });
}

// fetch qui ne repond jamais, sauf si on l'interrompt
const muet = (url, o) => new Promise((_, non) => {
  o.signal.addEventListener("abort", () => non(Object.assign(new Error("coupe"), { name: "AbortError" })));
});

const attendre = () => new Promise((r) => setImmediate(r));

test("appeler : sans reponse au bout de 15 s, code reseau", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  simuler(t, muet);
  let code = null;
  M.appeler("POST", "/api/ecrans", { nom: "x" }).catch((c) => { code = c; });
  t.mock.timers.tick(14999);
  await attendre();
  assert.equal(code, null);
  t.mock.timers.tick(1);
  await attendre();
  assert.equal(code, "reseau");
});

test("appeler : le delai couvre aussi le corps de la reponse", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  simuler(t, (url, o) => Promise.resolve({ ok: true, status: 200, json: () => muet(url, o) }));
  let code = null;
  M.appeler("GET", "/api/ecrans").catch((c) => { code = c; });
  await attendre();
  t.mock.timers.tick(15000);
  await attendre();
  assert.equal(code, "reseau");
});

test("appeler : jeton CSRF qui ne revient pas, code reseau", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  simuler(t, () => Promise.resolve(reponse(400, { code: "csrf" })));
  let code = null;
  M.appeler("PUT", "/api/ecrans/a", {}).catch((c) => { code = c; });
  await attendre();
  t.mock.timers.tick(15000);
  await attendre();
  assert.equal(code, "reseau");
});

test("appeler : donnees, codes du serveur et session", async (t) => {
  simuler(t, () => Promise.resolve(reponse(200, { version: 3 })));
  assert.deepEqual(await M.appeler("GET", "/api/ecrans"), { version: 3 });
  global.fetch = () => Promise.resolve(reponse(409, { ok: false, erreur: "version_perimee" }));
  await assert.rejects(M.appeler("PUT", "/x", {}), (c) => c === "version_perimee");
  global.fetch = () => Promise.resolve(reponse(401, {}));
  await assert.rejects(M.appeler("GET", "/x"), (c) => c === "session");
  global.fetch = () => Promise.reject(new TypeError("coupure"));
  await assert.rejects(M.appeler("GET", "/x"), (c) => c === "reseau");
});

test("message : la liste n'est dite rechargee que si elle l'a ete", () => {
  for (const code of ["version_perimee", "ecran_inconnu"]) {
    assert.match(M.message(code, true), /La liste a été rechargée/);
    assert.doesNotMatch(M.message(code, false), /La liste a été rechargée/);
    assert.match(M.message(code, false), /n'a pas pu être rechargée/);
  }
  assert.match(M.message("reseau", false), /^Cockpit ne répond pas/);
  assert.equal(M.message("toString"), M.message("inconnue"));
});
