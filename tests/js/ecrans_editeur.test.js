// node --test tests/js/ : decisions de l'editeur des ecrans personnalises
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const E = require("../../static/js/ecrans_editeur.js");
const { cle, comparer } = E;

const b = (bloc, x, options = {}) => ({ bloc, x, y: 0, w: 3, h: 2, options });
const e = (plus) => Object.assign({ id: "a", nom: "PC", type: "tele", grille: "12x6", blocs: [b("meteo", 0), b("portes", 3)] }, plus);
const nomme = (nom) => e({ nom });

test("cle : ni l'ordre des blocs ni les espaces du nom ne sont un changement", () => {
  assert.equal(cle(e()), cle(e({ nom: " PC ", blocs: [b("portes", 3), b("meteo", 0)] })));
  assert.notEqual(cle(e()), cle(nomme("PC 2")));
  assert.notEqual(cle(e()), cle(e({ grille: "12x8" })));
  assert.notEqual(cle(e()), cle(e({ blocs: [b("meteo", 1), b("portes", 4)] })));
  assert.notEqual(cle(e()), cle(e({ blocs: [b("meteo", 0, { zone: {} }), b("portes", 3)] })));
});

test("cle : l'ordre des champs des options ne compte pas, a aucun niveau", () => {
  const avec = (options) => cle(e({ blocs: [b("radar", 0, options)] }));
  assert.equal(avec({ zone: { west: 0.1, east: 0.4 }, z: [1, { a: 1, b: 2 }] }),
    avec({ z: [1, { b: 2, a: 1 }], zone: { east: 0.4, west: 0.1 } }));
  assert.notEqual(avec({ zone: { west: 0.1, east: 0.4 } }), avec({ zone: { west: 0.4, east: 0.1 } }));
  assert.notEqual(avec({ z: [1, 2] }), avec({ z: [2, 1] }));
});

test("comparer : supprime, intact, ou modifie par un autre", () => {
  const travail = nomme("Mien");
  assert.equal(comparer(undefined, e(), [travail], travail), "supprime");
  assert.equal(comparer(e(), e(), [travail], travail), "intact");
  assert.equal(comparer(nomme("Autre"), e(), [travail], travail), "modifie");
});

test("comparer : un envoi non confirme retrouve sur le serveur est le notre", () => {
  // Rien change depuis : c'est enregistre
  assert.equal(comparer(nomme("A"), e(), [nomme("A")], nomme("A")), "enregistre");
  // Change depuis : a renvoyer par-dessus, sans rien demander
  assert.equal(comparer(nomme("A"), e(), [nomme("A"), nomme("B")], nomme("B")), "renvoyer");
  // Deux envois de suite sans reponse, puis un troisieme : l'un ou l'autre est arrive
  const envois = [nomme("A"), nomme("B"), nomme("C")];
  assert.equal(comparer(nomme("A"), e(), envois, nomme("C")), "renvoyer");
  assert.equal(comparer(nomme("B"), e(), envois, nomme("C")), "renvoyer");
  assert.equal(comparer(nomme("C"), e(), envois, nomme("C")), "enregistre");
  // Quelqu'un d'autre a ecrit par-dessus : vrai conflit
  assert.equal(comparer(nomme("Autre"), e(), envois, nomme("C")), "modifie");
  // Travail revenu au contenu de depart, mais un envoi est arrive entre-temps
  assert.equal(comparer(nomme("A"), e(), [nomme("A"), e()], e()), "renvoyer");
});

test("apresEchec : ce qu'un refus dit de l'enregistrement", () => {
  // Reponse perdue ou erreur du serveur : l'ecriture a pu avoir lieu
  assert.equal(E.apresEchec("reseau"), "incertain");
  assert.equal(E.apresEchec("inconnue"), "incertain");
  for (const c of ["version_perimee", "ecran_inconnu", "bloc_non_autorise"]) assert.equal(E.apresEchec(c), "relire");
  assert.equal(E.apresEchec("nom_invalide"), "nom");
  assert.equal(E.apresEchec("session"), "session");
  assert.equal(E.apresEchec("bloc_inconnu"), "refus");
});

const MIN = { min_w: 3, min_h: 2 };
const poses = [b("meteo", 0), b("portes", 5)];

test("viserDeplacement : place libre, voisin, et arret au bord", () => {
  const libre = E.viserDeplacement(poses, "meteo", 1, 3, "12x6", false);
  assert.deepEqual(libre.place, { x: 1, y: 3, w: 3, h: 2 });
  assert.deepEqual(libre.genants, []);
  assert.equal(libre.blocs[0].x, 1);
  const pris = E.viserDeplacement(poses, "meteo", 4, 0, "12x6", false);
  assert.deepEqual(pris.genants, ["portes"]);
  assert.equal(pris.blocs, poses);
  assert.deepEqual(E.viserDeplacement(poses, "meteo", 99, -99, "12x6", false).place, { x: 9, y: 0, w: 3, h: 2 });
});

test("viserDeplacement : sur un petit afficheur, une case prise s'echange", () => {
  const cases = [{ bloc: "meteo", x: 0, y: 0, w: 1, h: 1 }, { bloc: "portes", x: 1, y: 0, w: 1, h: 1 }];
  const v = E.viserDeplacement(cases, "meteo", 1, 0, "2x1", true);
  assert.deepEqual(v.genants, []);
  assert.deepEqual(v.blocs.map((p) => p.x), [1, 0]);
});

test("viserTaille : la derniere taille possible reste visee", () => {
  const large = E.viserTaille(poses, "meteo", 2, 1, "12x6", MIN, poses);
  assert.deepEqual([large.place.w, large.place.h, large.refus], [5, 3, null]);
  const trop = E.viserTaille(poses, "meteo", 4, 1, "12x6", MIN, large.blocs);
  assert.deepEqual([trop.place.w, trop.place.h, trop.refus], [5, 3, ["portes"]]);
  assert.equal(trop.blocs, large.blocs);
  // Jamais sous le minimum ni hors de l'ecran
  assert.deepEqual([E.viserTaille(poses, "meteo", -9, -9, "12x6", MIN, poses).place.w], [3]);
  assert.equal(E.viserTaille(poses, "portes", 9, 9, "12x6", MIN, poses).place.w, 7);
});

test("refusTaille : minimum, bord, voisins, ou rien", () => {
  const r = (w, h) => E.refusTaille(poses, "meteo", w, h, "12x6", MIN);
  assert.equal(r(2, 2), "minimum");
  assert.equal(r(3, 7), "bord");
  assert.deepEqual(r(6, 2), ["portes"]);
  assert.equal(r(5, 2), null);
});

test("occupent : accord avec le nombre de blocs", () => {
  assert.equal(E.occupent(["« A »"]), "« A » occupe");
  assert.equal(E.occupent(["« A »", "« B »"]), "« A » et « B » occupent");
  assert.equal(E.occupent(["« A »", "« B »", "« C »"]), "« A », « B » et « C » occupent");
});

test("situationBloc : rester, ou devoir partir pour enregistrer", () => {
  const catalogue = { meteo: {} }, infos = { meteo: {}, portes: {} };
  const s = (id, reference) => E.situationBloc(id, reference, catalogue, infos);
  assert.equal(s("meteo", []), "autorise");
  assert.equal(s("portes", [b("portes", 0)]), "sans_droit");       // deja enregistre : le serveur l'accepte
  assert.equal(s("portes", []), "a_retirer");
  assert.equal(s("ancien", [b("ancien", 0)]), "inconnu");
});
