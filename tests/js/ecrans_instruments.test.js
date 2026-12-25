// node --test tests/js/ : lecture des instruments du petit afficheur
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const I = require("../../static/js/ecrans_instruments.js");
const O = require("../../static/js/ecrans_blocs.js").outils;

const T0 = Date.parse("2026-07-15T12:00:00Z");
const net = (s) => s.replace(/[\u00a0\u202f]/g, " ");
const lire = (id, d, reponse) => I.lire[id](d, { maintenant: T0, options: {},
  reponse: Object.assign({ mention: null, limite_s: 600 }, reponse) });

test("angle : de -120 a +120 degres, borne", () => {
  assert.equal(I.angle(0, 0, 100), -120);
  assert.equal(I.angle(50, 0, 100), 0);
  assert.equal(I.angle(100, 0, 100), 120);
  assert.equal(I.angle(130, 0, 100), 120);
  assert.equal(I.angle(-5, 0, 100), -120);
  assert.equal(I.angle(75000, 0, 150000), 0);
});

test("formater : inconnu n'est jamais 0", () => {
  assert.equal(I.formater(null), "--");
  assert.equal(I.formater(undefined), "--");
  assert.equal(I.formater(0), "0");
  assert.equal(net(I.formater(142150)), "142 150");
});

test("un instrument par bloc, sauf le radar", () => {
  const ids = Object.keys(I.titres).filter((id) => id !== "radar");
  assert.equal(ids.length, 11);
  for (const id of ids) {
    assert.equal(typeof I[id], "function");
    assert.equal(typeof I.lire[id], "function");
  }
  assert.equal(I.radar, undefined);
});

const vigi = (plus) => Object.assign({ couleur_jour: "vert", couleur_max: "vert", phenomenes_jour: [],
  phenomenes_max: [], perime: false, retard_collecte: false }, plus);
const ciel = (plus) => Object.assign({ temperature_c: 14, picto: "clair", jour: true, date: "2026-07-15",
  heure: "14:00", vigilance: vigi() }, plus);

test("meteo : creneau, vigilance du jour et a venir", () => {
  let m = lire("meteo", ciel());
  assert.deepEqual([net(m.titre), m.valeur, m.unite, m.note, m.etat[0]],
    ["Météo 14 h", "14", "°C", "Vigilance verte", "ok"]);
  assert.equal(net(lire("meteo", ciel({ date: "2026-07-16", heure: "00:00" })).titre), "Météo demain 0 h");
  m = lire("meteo", ciel({ vigilance: vigi({ couleur_jour: "jaune", couleur_max: "orange", phenomenes_jour: ["Orages"] }) }));
  assert.deepEqual([m.note, m.etat[0]], ["Vigilance jaune puis orange", "vigilance"]);
  m = lire("meteo", ciel({ vigilance: vigi({ couleur_jour: null, couleur_max: "orange" }) }));
  assert.deepEqual([m.note, m.etat[0]], ["Vigilance du jour inconnue puis orange", "neutre"]);
});

test("meteo : bulletin perime ou inconnu, rien de vert", () => {
  let m = lire("meteo", ciel({ vigilance: vigi({ perime: true }) }));
  assert.deepEqual([m.note, m.etat[0]], ["Bulletin périmé", "neutre"]);
  m = lire("meteo", ciel({ vigilance: vigi({ perime: true, couleur_jour: "orange", couleur_max: "orange" }) }));
  assert.deepEqual([m.note, m.etat[0]], ["Vigilance orange, bulletin périmé", "danger"]);
  m = lire("meteo", ciel({ vigilance: vigi({ retard_collecte: true }) }));
  assert.deepEqual([m.note, m.etat[0]], ["Bulletin non rafraîchi", "neutre"]);
  m = lire("meteo", ciel({ temperature_c: null, picto: null, date: null, heure: null, vigilance: null }),
    { mention: "prévision indisponible" });
  assert.deepEqual([m.titre, m.valeur, m.note, m.etat[0], m.ciel], ["Météo", "--", "Vigilance inconnue", "neutre", null]);
});

const vent = (plus) => Object.assign({ date: "2026-07-15", heure: "14:00", rafale_kmh: 33, vent_kmh: 12,
  direction: "SO", direction_deg: 225, seuils: [40, 60, 80], prochaine_pluie: null }, plus);

test("pluie_vent : cadran 0 a 100, chiffre reel au-dela, aiguille absente si inconnu", () => {
  let m = lire("pluie_vent", vent());
  assert.deepEqual([net(m.titre), m.valeur, m.unite, m.etat[0]], ["Rafale 14 h", "33", "km/h", "ok"]);
  assert.deepEqual([m.cadran.valeur, m.cadran.max, m.cadran.seuils], [33, 100, [40, 60, 80]]);
  assert.equal(m.note, "Prévision de pluie indisponible");
  m = lire("pluie_vent", vent({ rafale_kmh: 130 }));
  assert.deepEqual([m.valeur, m.cadran.valeur, m.etat[0]], ["130", 130, "critique"]);
  m = lire("pluie_vent", vent({ rafale_kmh: 0 }));
  assert.deepEqual([m.valeur, m.cadran.valeur], ["0", 0]);
  m = lire("pluie_vent", vent({ rafale_kmh: null, direction_deg: null }));
  assert.deepEqual([m.valeur, m.cadran.valeur, m.etat[0], m.vent], ["--", null, "neutre", null]);
});

const porte = (plus) => Object.assign({ porte: "NORD", mode: "entree", niveau: "normal", charge: 0.2,
  debit: { entree: 1, sortie: 0 }, fermee: false }, plus);

test("portes : alertes, bilan et voyants du pire au meilleur", () => {
  const totaux = { debit_entree: 1 };
  let m = lire("portes", { direct: true, totaux, alertes: [{ niveau: "critique" }, { niveau: "info" }],
    portes: [porte(), porte({ fermee: true }), porte({ niveau: "saturation" }), porte({ charge: null })] });
  assert.deepEqual([m.valeur, m.sous, m.note, m.etat[0]], ["1", "alerte", "Critique, 1 charge inconnue", "critique"]);
  assert.deepEqual(m.voyants, ["critique", "neutre", "ok", "fermee"]);
  m = lire("portes", { direct: true, totaux, alertes: [], portes: [porte({ charge: null })] });
  assert.deepEqual([m.valeur, m.note, m.etat[0]], ["0", "1 charge inconnue", "neutre"]);
  m = lire("portes", { direct: true, totaux, alertes: null, portes: null });
  assert.deepEqual([m.valeur, m.etat[0], m.voyants], ["--", "neutre", []]);
  m = lire("portes", { direct: false }, { mention: "pas de contrôle d'accès en cours" });
  assert.equal(m.message, "pas de contrôle d'accès en cours");
  m = lire("portes", { direct: true, totaux: null, alertes: null, portes: null }, { mention: "données des portes indisponibles" });
  assert.equal(m.message, "données des portes indisponibles");
});

test("presents : cadran seulement avec un maximum", () => {
  let m = lire("presents", { direct: true, valeur: 142150, maximum: 150000 });
  assert.deepEqual([net(m.valeur), m.cadran.valeur, m.cadran.max, net(m.note), m.etat],
    ["142 150", 142150, 150000, "sur 150 000", null]);
  m = lire("presents", { direct: true, valeur: 0, maximum: null });
  assert.deepEqual([m.valeur, m.cadran, m.note], ["0", null, "sur site"]);
  m = lire("presents", { direct: true, valeur: null, maximum: 150000 }, { mention: "aucun relevé du compteur" });
  assert.deepEqual([m.valeur, m.cadran.valeur, m.note], ["--", null, "aucun relevé du compteur"]);
  assert.ok(lire("presents", { direct: false }, { mention: "pas de contrôle d'accès en cours" }).message);
});

const terrain = (plus) => Object.assign({ nom: "ROUGE", type: "camping", occupe: 95, capacite: 100, taux: 95,
  niveau: "critique", releve_a: "2026-07-15T11:57:00Z", perime: false }, plus);

test("parkings : le plus rempli des terrains a jour", () => {
  let m = lire("parkings", { direct: true, terrains: [terrain({ nom: "VIEUX", taux: 99, perime: true }), terrain()] });
  assert.deepEqual([m.titre, m.valeur, m.unite, m.libelle, m.etat[0], m.cadran.valeur],
    ["Camping", "95", "%", "ROUGE", "critique", 95]);
  m = lire("parkings", { direct: true, terrains: [terrain({ taux: 112 })] });
  assert.deepEqual([m.valeur, m.cadran.max], ["112", 100]);
  m = lire("parkings", { direct: true, terrains: [terrain({ taux: null, niveau: null })] });
  assert.deepEqual([m.titre, m.valeur, m.cadran.valeur, m.libelle, m.etat[0]],
    ["Parkings", "--", null, "Aucun taux à jour", "neutre"]);
  assert.equal(lire("parkings", { direct: true, terrains: [] }, { mention: "aucun parking suivi" }).message, "aucun parking suivi");
});

test("parkings : les taux perimes ou inconnus sont annonces et otent le vert", () => {
  const p = (...terrains) => lire("parkings", { direct: true, terrains });
  const vieux = terrain({ nom: "VIEUX", taux: 99, perime: true });
  const sans = terrain({ nom: "SANS", taux: null, niveau: null });
  const calme = terrain({ nom: "BLEU", taux: 20, niveau: "normal" });
  let m = p(vieux, calme, sans);
  assert.deepEqual([m.libelle, m.valeur, m.note, m.etat], ["BLEU", "20", "2 sans taux à jour", ["neutre", "2 sans taux à jour"]]);
  assert.deepEqual([p(calme).note, p(calme).etat[0]], [undefined, "ok"]);
  m = p(terrain(), vieux);                                  // un vrai niveau reste
  assert.deepEqual([m.note, m.etat[0]], ["1 sans taux à jour", "critique"]);
});

test("parkings : tous perimes, la derniere valeur connue avec son age", () => {
  const m = lire("parkings", { direct: true, terrains: [
    terrain({ nom: "VIEUX", taux: 99, perime: true, releve_a: "2026-07-15T11:40:00Z" }),
    terrain({ nom: "AUTRE", taux: 50, perime: true }), terrain({ taux: null, niveau: null })] });
  assert.deepEqual([m.titre, m.valeur, m.libelle, m.cadran.valeur, net(m.age), m.etat[0]],
    ["Camping", "99", "VIEUX", 99, "il y a 20 min", "neutre"]);
  assert.equal(lire("parkings", { direct: true, terrains: [terrain({ perime: true, releve_a: null })] }).age, "aucune mesure à jour");
});

const axe = (plus) => Object.assign({ terrain: "Nord", direction: "in", currentTime: 1500, historicTime: 300,
  deltaSeconds: 1200, severity: 4 }, plus);

test("temps_acces : retard du pire axe", () => {
  const sans = axe({ terrain: "Sans", deltaSeconds: null, severity: 0 });
  const fluide = axe({ deltaSeconds: 0, severity: 0 });
  let m = lire("temps_acces", { terrains: [sans, axe()] });
  assert.deepEqual([m.valeur, m.unite, m.libelle, m.note, m.etat[0]],
    ["+20", "min", "Nord, entrée", "Bouchon, 1 axe non évalué", "critique"]);
  m = lire("temps_acces", { terrains: [sans, fluide, sans] });
  assert.deepEqual([m.note, m.etat[0]], ["Fluide, 2 axes non évalués", "neutre"]);
  m = lire("temps_acces", { terrains: [fluide] });
  assert.deepEqual([m.note, m.etat[0]], ["Fluide", "ok"]);
  assert.equal(lire("temps_acces", { terrains: [sans, sans] }).note, "2 axes non évalués");
  m = lire("temps_acces", { terrains: [axe({ deltaSeconds: null, severity: 0 })] });
  assert.deepEqual([m.valeur, m.note, m.etat[0]], ["--", "Sans référence", "neutre"]);
  assert.ok(lire("temps_acces", { terrains: [] }).message);
});

test("trafic : le verdict du bloc", () => {
  const t = (verdict, accidents, evalues) => lire("trafic", { verdict, comptes: { ACCIDENT: accidents, JAM: 2, HAZARD: 0 },
    axes: { suivis: 4, evalues }, accidents: [] });
  assert.deepEqual([t(3, 2, 4).valeur, t(3, 2, 4).note, t(3, 2, 4).etat[0]], ["Critique", "2 accidents", "critique"]);
  assert.deepEqual([t(0, 0, 4).valeur, t(0, 0, 4).note], ["Fluide", "0 accident"]);
  assert.deepEqual([t(0, 0, 0).valeur, t(0, 0, 0).note, t(0, 0, 0).etat[0]], ["Sans référence", "aucun axe évaluable", "neutre"]);
  assert.equal(t(2, 0, 4).note, "retards sur les axes");
  assert.equal(t(3, 2, 3).note, "2 accidents, 1 axe sans référence");
  assert.equal(t(2, 0, 2).note, "retards, 2 axes sans référence");
  assert.equal(t(0, 0, 3).note, "1 axe sur 4 sans référence");
});

test("fiches : total et urgences", () => {
  const f = (total, urgences) => lire("fiches", { total, urgences, fiches: [], plus_anciennes: null }, { mention: "aucune donnée pour cet événement" });
  let m = f(13, { EU: 2, UA: 1, UR: 0, IMP: 0, aucune: 10 });
  assert.deepEqual([m.valeur, m.sous, m.note, m.etat], ["13", "ouvertes", [["critique", "2 EU"], ["danger", "1 UA"]], ["critique", "EU"]]);
  m = f(0, { EU: 0, UA: 0, UR: 0, IMP: 0, aucune: 0 });
  assert.deepEqual([m.valeur, m.sous, m.note, m.etat], ["0", "ouverte", "Aucune urgence", null]);
  assert.equal(f(null, null).message, "aucune donnée pour cet événement");
});

test("intrusions : en cours, et borne basse a traiter", () => {
  const i = (en_cours, a_traiter, surveillance = { actives: 2, total: 3 }) =>
    lire("intrusions", { en_cours, a_traiter, surveillance, totaux: {}, liste: [] });
  assert.deepEqual([i(1, 3).valeur, net(i(1, 3).note), i(1, 3).etat[0]], ["1", "À traiter : au moins 3", "critique"]);
  // Le vert dit combien de cameras surveillent
  assert.deepEqual([i(0, 0).valeur, net(i(0, 0).note), i(0, 0).etat[0]], ["0", "2 caméras sur 3", "ok"]);
  // Des intrusions en attente ne sont pas un etat sain, un compte inconnu non plus
  assert.deepEqual([i(0, 12).etat, net(i(0, 12).note)], [["vigilance", "À traiter"], "À traiter : au moins 12"]);
  assert.deepEqual([i(0, null).etat[0], i(0, null).note], ["neutre", "À traiter : inconnu"]);
  assert.deepEqual([i(null, 12).valeur, i(null, 12).etat[0], net(i(null, 12).note)], ["--", "neutre", "À traiter : au moins 12"]);
  assert.deepEqual([i(2, null).valeur, i(2, null).etat[0], i(2, null).note], ["2", "critique", "À traiter : inconnu"]);
  assert.deepEqual([i(null, null).valeur, i(null, null).note, i(null, null).etat[0]], ["--", "À traiter : inconnu", "neutre"]);
  // Rien ne surveille : dit, et jamais vert ; une vraie intrusion reste montree
  const pause = { actives: 0, total: 3 };
  assert.deepEqual([i(0, 0, pause).etat, i(0, 0, pause).note], [["neutre", "Surveillance en pause"], "Surveillance en pause"]);
  assert.equal(i(0, 0, { actives: 0, total: 0 }).note, "Aucune caméra surveillée");
  assert.deepEqual([i(0, 0, null).etat[0], i(0, 0, null).note], ["neutre", "Surveillance inconnue"]);
  assert.deepEqual([i(1, 0, pause).valeur, i(1, 0, pause).etat[0], i(1, 0, pause).note], ["1", "critique", "Surveillance en pause"]);
  assert.deepEqual([i(0, 2, pause).etat[0], net(i(0, 2, pause).note)], ["vigilance", "À traiter : au moins 2"]);
});

const evt = (plus) => Object.assign({ date: "2026-07-15", heure: "14:25", debut: "2026-07-15T12:25:00Z", fin: null,
  titre: "Ouverture Porte Nord", lieu: "", categorie: "", fermeture: false }, plus);

test("timeline : compte a rebours du prochain", () => {
  let m = lire("timeline", { elements: [evt({ debut: "2026-07-15T11:59:00Z", titre: "Passé" }), evt()] });
  assert.deepEqual([net(m.valeur), m.quand, m.libelle], ["25 min", "14:25", "Ouverture Porte Nord"]);
  assert.equal(net(lire("timeline", { elements: [evt({ fermeture: true })] }).quand), "fin 14:25");
  assert.equal(lire("timeline", { elements: [evt({ debut: "2026-07-15T12:00:00Z" })] }).valeur, "maintenant");
  assert.equal(lire("timeline", { elements: [] }).message, "Rien à venir");
  assert.equal(lire("timeline", { elements: null }, { mention: "aucune donnée pour cet événement" }).message, "aucune donnée pour cet événement");
});

test("balises : en ligne sur total, une balise comptee une fois", () => {
  const u = { ref: 1, nom: "VL 1", en_ligne: true, activite: "engagee" };
  const m = lire("balises", { groupes: [{ unites: [u, { ref: 2, en_ligne: false, activite: null }] }, { unites: [u] }] });
  assert.deepEqual([m.valeur, net(m.unite), m.sous, m.note], ["1", "/ 2", "en ligne", "1 engagée, 1 inconnue"]);
  assert.equal(lire("balises", { groupes: null }, { mention: "balises GPS désactivées" }).message, "balises GPS désactivées");
});

test("les etats sont ceux des blocs", () => {
  for (const r of [0, 40, 60, 80, 130]) {
    assert.deepEqual(lire("pluie_vent", vent({ rafale_kmh: r })).etat, O.etatRafale(r, [40, 60, 80]));
  }
  for (const severity of [0, 1, 2, 3, 4]) {
    assert.deepEqual(lire("temps_acces", { terrains: [axe({ severity })] }).etat, O.etatAxe(axe({ severity })));
  }
});
