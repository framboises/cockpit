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

test("compterUnites : par balise, et non par nom", () => {
  const vl1 = { ref: 1, nom: "VL", en_ligne: true, activite: "engagee" };
  assert.deepEqual(O.compterUnites([
    { unites: [vl1, { ref: 2, nom: "VL", en_ligne: false, activite: null }] },
    { unites: [vl1, { ref: 3, nom: "VL", en_ligne: true, activite: "libre" }] }
  ]), { total: 3, en_ligne: 2, engagees: 1, inconnues: 1 });
});

// ------------------------------------------------------------------
// Etats : jamais d'etat sain tire d'une valeur inconnue
// ------------------------------------------------------------------

const axe = (plus) => Object.assign({ terrain: "Nord", direction: "in", currentTime: 600,
  historicTime: 540, deltaSeconds: 60, severity: 0 }, plus);

test("etatAxe : sans reference ou sans temps, aucun etat", () => {
  assert.deepEqual(O.etatAxe(axe()), ["ok", "Fluide"]);
  assert.deepEqual(O.etatAxe(axe({ severity: 4 })), ["critique", "Bouchon"]);
  assert.deepEqual(O.etatAxe(axe({ historicTime: 0, deltaSeconds: null })), ["neutre", "Sans référence"]);
  // Waze sans temps : le serveur somme 0, qui n'est pas une mesure
  assert.deepEqual(O.etatAxe(axe({ currentTime: 0, deltaSeconds: 0 })), ["neutre", "Temps inconnu"]);
  assert.deepEqual(O.etatAxe(axe({ severity: null })), ["neutre", "Sans référence"]);
});

test("etatAxe : troncon sans mesure, jamais vert, un ralentissement reste", () => {
  assert.deepEqual(O.etatAxe(axe({ partiel: true })), ["neutre", "Mesure partielle"]);
  assert.deepEqual(O.etatAxe(axe({ partiel: true, severity: 4 })), ["critique", "Bouchon"]);
});

test("classerAxes : un axe sans etat ne passe pas en tete", () => {
  const sans = axe({ terrain: "Sans", deltaSeconds: null });
  assert.deepEqual(O.classerAxes([sans, axe()]).map((t) => t.terrain), ["Nord", "Sans"]);
  assert.deepEqual(O.classerAxes([sans]).map((t) => t.terrain), ["Sans"]);
});

test("retardAxe", () => {
  assert.equal(O.retardAxe(axe({ deltaSeconds: 1200 })), "+20");
  assert.equal(O.retardAxe(axe({ deltaSeconds: 0 })), "0");
  assert.equal(O.retardAxe(axe({ deltaSeconds: null })), "inconnu");
  assert.equal(O.retardAxe(axe({ currentTime: 0, deltaSeconds: 0 })), "inconnu");
});

test("etatPorte et bilanPortes : charge inconnue", () => {
  const p = (plus) => Object.assign({ niveau: "normal", charge: 0.3, fermee: false }, plus);
  assert.deepEqual(O.etatPorte(p()), ["ok", "Normal"]);
  assert.deepEqual(O.etatPorte(p({ charge: null })), ["neutre", "Charge inconnue"]);
  assert.deepEqual(O.etatPorte(p({ charge: null, niveau: "saturation_prevue" })), ["danger", "Saturation prévue"]);
  assert.deepEqual(O.etatPorte(p({ niveau: null })), ["neutre", "Niveau inconnu"]);
  assert.equal(O.bilanPortes(null, null), null);
  assert.deepEqual(O.bilanPortes([], [p()]), ["ok", "Rien à signaler"]);
  assert.deepEqual(O.bilanPortes([{ niveau: "info" }], [p(), p({ charge: null })]), ["neutre", "1 charge inconnue"]);
  assert.deepEqual(O.bilanPortes([], [p({ charge: null, fermee: true })]), ["neutre", "Aucune porte ouverte"]);
  assert.deepEqual(O.bilanPortes([{ niveau: "vigilance" }, { niveau: "critique" }], []), ["critique", "Critique"]);
});

test("etatRafale, etatRemplissage : null n'est pas sain", () => {
  const s = [40, 60, 80];
  assert.equal(O.etatRafale(null, s), null);
  assert.deepEqual([0, 40, 63, 80].map((r) => O.etatRafale(r, s)[0]), ["ok", "vigilance", "danger", "critique"]);
  assert.equal(O.etatRemplissage({ taux: null, niveau: null }), null);
  assert.equal(O.etatRemplissage({ taux: null, niveau: "normal" }), null);
  assert.deepEqual(O.etatRemplissage({ taux: 0, niveau: "normal" }), ["ok", "Normal"]);
});

const ACTIVE = { actives: 2, total: 3 };

test("bilanIntrusions : en cours, inconnu, a traiter, puis rien", () => {
  const b = (c, a) => O.bilanIntrusions(c, a, ACTIVE);
  assert.deepEqual(b(1, 3), ["critique", "En cours"]);
  assert.deepEqual(b(1, null), ["critique", "En cours"]);
  assert.deepEqual(b(null, 12), ["neutre", "En cours : inconnu"]);
  assert.deepEqual(b(null, null), ["neutre", "En cours : inconnu"]);
  assert.deepEqual(b(0, null), ["neutre", "À traiter : inconnu"]);
  assert.deepEqual(b(0, 12), ["vigilance", "À traiter"]);
  assert.deepEqual(b(0, 0), ["ok", "Rien à signaler"]);
});

const SANS_SURVEILLANCE = [[{ actives: 0, total: 3 }, "Surveillance en pause"], [{ actives: 0, total: 0 }, "Aucune caméra surveillée"],
  [null, "Surveillance inconnue"], [undefined, "Surveillance inconnue"], [{}, "Surveillance inconnue"],
  [{ actives: null, total: 3 }, "Surveillance inconnue"], [{ actives: 2, total: null }, "Surveillance inconnue"]];

test("bilanIntrusions : jamais vert sans surveillance, une vraie intrusion reste", () => {
  SANS_SURVEILLANCE.forEach(([s, mot]) => {
    assert.deepEqual(O.bilanIntrusions(0, 0, s), ["neutre", mot]);
    assert.equal(O.texteSurveillance(s), mot);
    assert.deepEqual(O.bilanIntrusions(1, 0, s), ["critique", "En cours"]);
    assert.deepEqual(O.bilanIntrusions(0, 2, s), ["vigilance", "À traiter"]);
  });
});

test("texteSurveillance : combien de cameras sur combien", () => {
  assert.equal(net(O.texteSurveillance({ actives: 1, total: 3 })), "1 caméra sur 3 sous surveillance");
  assert.equal(net(O.texteSurveillance({ actives: 5, total: 5 })), "5 caméras sur 5 sous surveillance");
});

test("etatTrafic : ce que les comptes n'expliquent pas", () => {
  const t = (verdict, accidents, evalues, suivis) => O.etatTrafic({ verdict,
    comptes: { ACCIDENT: accidents, JAM: 0, HAZARD: 0 }, axes: { suivis: suivis || 4, evalues } });
  assert.deepEqual(t(0, 0, 4), { teinte: "ok", mot: "Fluide", note: "" });
  assert.deepEqual(t(3, 0, 4), { teinte: "critique", mot: "Critique", note: "retards sur les axes" });
  assert.deepEqual(t(3, 1, 4), { teinte: "critique", mot: "Critique", note: "" });
  assert.deepEqual(t(0, 0, 0), { teinte: "neutre", mot: "Sans référence", note: "aucun axe évaluable" });
  assert.deepEqual(t(0, 0, 3), { teinte: "ok", mot: "Fluide", note: "1 axe sur 4 sans référence" });
  assert.equal(t(null, 0, 4).teinte, "neutre");
});

test("vigilance : le niveau du jour inconnu n'est pas remplace par le maximum", () => {
  const v = (plus) => Object.assign({ couleur_jour: "vert", couleur_max: "vert", phenomenes_jour: [],
    phenomenes_max: [], perime: false, retard_collecte: false }, plus);
  assert.deepEqual(O.vigilance(null), { niveaux: [["neutre", "Vigilance", "inconnue"]], note: "" });
  assert.deepEqual(O.vigilance(v()), { niveaux: [["ok", "Vigilance", "verte"]], note: "" });
  assert.deepEqual(O.vigilance(v({ couleur_jour: null, couleur_max: "orange", phenomenes_max: ["Orages"] })).niveaux,
    [["neutre", "Vigilance du jour", "inconnue"], ["danger", "puis", "orange : Orages"]]);
  assert.deepEqual(O.vigilance(v({ couleur_jour: "jaune", couleur_max: "orange", phenomenes_jour: ["Orages"],
    phenomenes_max: ["Orages", "Vent violent"] })).niveaux,
    [["vigilance", "Vigilance", "jaune : Orages"], ["danger", "puis", "orange : Vent violent"]]);
  // Bulletin perime, ou d'age inconnu : pas de vert
  assert.deepEqual(O.vigilance(v({ perime: true })), { niveaux: [["neutre", "Vigilance", "verte"]], note: "bulletin périmé" });
  assert.equal(O.vigilance(v({ perime: null })).niveaux[0][0], "neutre");
  // Collecte en retard : une alerte a pu paraitre depuis. Pas de vert, mais une alerte reste
  assert.deepEqual(O.vigilance(v({ retard_collecte: true })),
    { niveaux: [["neutre", "Vigilance", "verte"]], note: "bulletin non rafraîchi" });
  ["jaune", "orange", "rouge"].forEach((couleur, i) => assert.deepEqual(
    O.vigilance(v({ retard_collecte: true, couleur_jour: couleur, couleur_max: couleur })),
    { niveaux: [[["vigilance", "danger", "critique"][i], "Vigilance", couleur]], note: "bulletin non rafraîchi" }));
  assert.equal(O.vigilance(v({ perime: true, couleur_jour: "rouge", couleur_max: "rouge" })).niveaux[0][0], "critique");
});

test("texteReste : exact, au moins, ou sans compte ; le nombre a part", () => {
  assert.deepEqual(O.texteReste(1), ["et ", "1", " autre"]);
  assert.deepEqual(O.texteReste(4), ["et ", "4", " autres"]);
  assert.deepEqual(O.texteReste(4, "minimum"), ["et au moins ", "4", " autres"]);
  assert.deepEqual(O.texteReste(4, "inconnu"), ["et d'autres"]);
});

test("intrusionsOmises : ce que la liste plafonnee ne montre pas", () => {
  assert.equal(O.intrusionsOmises({ en_cours: 1, a_traiter: 12, liste: Array(8) }), 5);
  assert.equal(O.intrusionsOmises({ en_cours: 1, a_traiter: 3, liste: Array(4) }), 0);
  assert.equal(O.intrusionsOmises({ en_cours: 0, a_traiter: null, liste: [] }), 0);
});

test("evenementsAVenir : la minute en cours compte encore", () => {
  const e = (debut) => ({ debut });
  const l = [e("2026-07-15T11:59:00Z"), e("2026-07-15T12:00:00Z"), e("2026-07-15T13:00:00Z")];
  assert.deepEqual(O.evenementsAVenir(l, T0 + 30000), l.slice(1));
});

// Juste assez de DOM pour lire les classes et le texte d'un rendu
function noeud(tag) {
  return { tag, className: "", style: {}, enfants: [], setAttribute() {},
    append(...n) { this.enfants.push(...n); }, replaceChildren(...n) { this.enfants = n; } };
}
function parcourir(n) { return typeof n === "string" ? [] : [n].concat(...n.enfants.map(parcourir)); }

function texte(n) { return typeof n === "string" ? n : n.enfants.map(texte).join(""); }
function avecDom(t) {
  global.document = { createElement: noeud };
  t.after(() => { delete global.document; });
  return require("../../static/js/ecrans_blocs.js");
}

test("bloc intrusions : meme etat que l'instrument", (t) => {
  const Blocs = avecDom(t);
  const dessiner = (en_cours, a_traiter, surveillance) => {
    const n = noeud("div");
    Blocs.intrusions(n, { en_cours, a_traiter, surveillance, liste: [], totaux: { intrusions: 0, human: 0, vehicle: 0 } }, { detail: true });
    const cote = parcourir(n).filter((x) => x.className === "ecb-cote")[0];
    return { teinte: cote.enfants[0].className.match(/ecb-t-(\w+)/)[1], texte: net(texte(n)) };
  };
  [ACTIVE].concat(SANS_SURVEILLANCE.map((x) => x[0])).forEach((s) => {
    [[0, 0], [0, 12], [0, null], [null, 12], [2, 0]].forEach(([c, a]) => {
      const lu = dessiner(c, a, s);
      assert.equal(lu.teinte, O.bilanIntrusions(c, a, s)[0]);
      assert.ok(lu.texte.includes(net(O.texteSurveillance(s))), lu.texte);
    });
  });
  assert.equal(dessiner(0, 0, ACTIVE).teinte, "ok");
  assert.equal(dessiner(0, 12, ACTIVE).teinte, "vigilance");
  assert.equal(dessiner(0, 0, { actives: 0, total: 1 }).teinte, "neutre");
});

test("pied d'une liste coupee : le nombre est une mesure, barree si elle est perimee", (t) => {
  const Blocs = avecDom(t);
  const n = noeud("div");
  Blocs.fiches(n, { total: 14, urgences: {}, plus_anciennes: null, fiches: [{ id: "a", texte: "x" }] },
    { detail: true, maintenant: T0 });
  const reste = parcourir(n).filter((x) => x.className === "ecb-reste")[0];
  assert.equal(texte(reste), "et 13 autres");
  assert.deepEqual(parcourir(reste).filter((x) => x.className === "ecb-v").map(texte), ["13"]);
});
