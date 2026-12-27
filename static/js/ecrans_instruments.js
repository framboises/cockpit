// ecrans_instruments.js - Instruments du petit afficheur (ecrans personnalises).
//
//   EcransInstruments[id](noeud, donnees, contexte)   meme contrat qu'EcransBlocs[id]
//   EcransInstruments.lire[id](donnees, contexte)     ce que l'instrument montre (pur, teste) :
//     { titre, valeur, unite, sous, quand, libelle, note, age, etat, cadran, ciel, vent, voyants }
//       etat    [teinte, mot] des blocs, ou null sans etat a dire
//       cadran  { valeur (null : aiguille absente), max, seuils } depuis 0
//       age     valeur perimee d'elle-meme, montree barree : son age
//       note    ligne secondaire, remplacee par l'age quand la mesure est perimee
//     ou { titre, message } sans donnee a montrer
//
// Un coup d'oeil doit suffire : un chiffre ou un etat, son nom, une ligne au plus.
// Etats, mots et choix viennent d'EcransBlocs.outils : un instrument ne peut pas
// contredire son bloc. Un resume dit combien d'elements il ne connait pas, et n'est
// alors jamais vert. Donnees posees par textContent seulement.
(function () {
  "use strict";

  var enNode = typeof module === "object" && module.exports;
  var O = (enNode ? require("./ecrans_blocs.js") : window.EcransBlocs).outils;
  var el = O.el;

  var INCONNU = "--";
  var RAFALE_MAX = 100;      // km/h, bout du cadran (spec, partie 6)
  var VOYANTS_MAX = 12;

  function connu(v) { return v !== null && v !== undefined; }

  // Espace entiere entre les milliers : la fine se perd en gros caracteres
  function formater(n) { return connu(n) ? O.nombre(n).replace(/\u202f/g, "\u00a0") : INCONNU; }

  // Degres depuis la verticale, bute aux deux bouts de l'echelle
  function angle(valeur, min, max) {
    return Math.max(0, Math.min(1, (valeur - min) / (max - min))) * 240 - 120;
  }

  function compte(n, mot) { return n + " " + O.pluriel(n, mot); }

  // Etat d'un resume : sain seulement si rien ne manque
  function saufInconnus(etat, manque) { return etat[0] === "ok" && manque ? ["neutre", manque] : etat; }

  function majuscule(texte) { return texte.charAt(0).toUpperCase() + texte.slice(1); }

  // ------------------------------------------------------------------
  // Lecture (fonctions pures)
  // ------------------------------------------------------------------

  var TITRES = {
    meteo: "Météo", pluie_vent: "Rafale", radar: "Radar", portes: "Portes", presents: "Présents",
    parkings: "Parkings", temps_acces: "Accès", trafic: "Trafic", fiches: "Fiches",
    intrusions: "Intrusions", timeline: "Prochain", balises: "Balises"
  };

  // Une prevision n'est pas une mesure : son creneau fait partie du titre
  function titrePrevision(titre, d, c) {
    if (!d.heure) return titre;
    return [titre, d.date ? O.jourRelatif(d.date, c.maintenant) : "", d.heure.replace(/^0?(\d+):00$/, "$1\u00a0h")]
      .filter(Boolean).join(" ");
  }

  function sansDonnees(id, c) { return { titre: TITRES[id], message: c.reponse.mention || "aucune donnée" }; }

  // Sans les phenomenes, donnes par le detail
  function noteVigilance(lue) {
    var texte = lue.niveaux.map(function (n) { return n[1] + " " + n[2].split(" : ")[0]; }).join(" ");
    if (!lue.note) return texte;
    // Vigilance verte d'un bulletin douteux : dire le doute, pas le vert
    return lue.niveaux.length === 1 && lue.niveaux[0][0] === "neutre" ? majuscule(lue.note) : texte + ", " + lue.note;
  }

  var lire = {
    meteo: function (d, c) {
      var lue = O.vigilance(d.vigilance);
      return { titre: titrePrevision(TITRES.meteo, d, c), valeur: formater(d.temperature_c), unite: "°C",
        ciel: O.ciel(d.picto, d.jour), note: noteVigilance(lue), etat: [lue.niveaux[0][0], lue.niveaux[0][2]] };
    },

    pluie_vent: function (d, c) {
      return { titre: titrePrevision(TITRES.pluie_vent, d, c), valeur: formater(d.rafale_kmh), unite: "km/h",
        cadran: { valeur: d.rafale_kmh, max: RAFALE_MAX, seuils: d.seuils },
        vent: connu(d.direction_deg) ? { deg: d.direction_deg, nom: d.direction } : null,
        note: O.textePluie(d.prochaine_pluie, c.maintenant),
        etat: O.etatRafale(d.rafale_kmh, d.seuils) || ["neutre", "Rafale inconnue"] };
    },

    portes: function (d, c) {
      if (!d.direct || !d.totaux) return sansDonnees("portes", c);
      var n = d.alertes ? d.alertes.filter(function (a) { return a.niveau !== "info"; }).length : null;
      var bilan = O.bilanPortes(d.alertes, d.portes) || ["neutre", "Alertes inconnues"];
      var inconnues = (d.portes || []).filter(function (p) { return !p.fermee && O.etatPorte(p)[0] === "neutre"; }).length;
      var ordre = ["critique", "danger", "vigilance", "neutre", "ok", "fermee"];
      return { titre: TITRES.portes, valeur: formater(n), sous: O.pluriel(n, "alerte"), etat: bilan,
        // Sans alerte, le bilan compte deja les charges inconnues
        note: bilan[1] + (inconnues && bilan[0] !== "neutre" ? ", " + compte(inconnues, "charge") + " " + O.pluriel(inconnues, "inconnue") : ""),
        voyants: (d.portes || []).map(function (p) { return p.fermee ? "fermee" : O.etatPorte(p)[0]; })
          .sort(function (a, b) { return ordre.indexOf(a) - ordre.indexOf(b); }) };
    },

    // Aucun seuil dans Cockpit : pas d'etat
    presents: function (d, c) {
      if (!d.direct) return sansDonnees("presents", c);
      var echelle = d.maximum > 0;
      return { titre: TITRES.presents, valeur: formater(d.valeur), etat: null,
        cadran: echelle ? { valeur: d.valeur, max: d.maximum } : null,
        note: !connu(d.valeur) ? c.reponse.mention || "nombre inconnu" : echelle ? "sur " + formater(d.maximum) : "sur site" };
    },

    parkings: function (d, c) {
      if (!d.direct || !d.terrains.length) return sansDonnees("parkings", c);
      var classes = O.classerTerrains(d.terrains, c.reponse.limite_s, c.maintenant);
      // Aucun taux a jour : le dernier connu, barre, avec son age
      var r = classes.rempli || classes.terrains.filter(function (t) { return connu(t.taux); })[0];
      if (!r) {
        return { titre: TITRES.parkings, valeur: INCONNU, libelle: "Aucun taux à jour", cadran: { valeur: null, max: 100 },
          etat: ["neutre", "Remplissage inconnu"] };
      }
      var lu = { titre: majuscule(r.type), valeur: formater(r.taux), unite: "%", libelle: r.nom, cadran: { valeur: r.taux, max: 100 } };
      if (r.perime) {
        lu.age = r.releve_a ? O.ilYA(r.releve_a, c.maintenant) : "aucune mesure à jour";
        lu.etat = ["neutre", "Taux périmé"];
        return lu;
      }
      var sans = classes.terrains.filter(function (t) { return t.perime || !connu(t.taux); }).length;
      if (sans) lu.note = sans + " sans taux à jour";
      lu.etat = saufInconnus(O.etatRemplissage(r) || ["neutre", "Remplissage inconnu"], lu.note);
      return lu;
    },

    temps_acces: function (d) {
      if (!d.terrains.length) return { titre: TITRES.temps_acces, message: "Aucun temps d'accès relevé" };
      var pire = O.classerAxes(d.terrains)[0];
      var retard = O.retardAxe(pire);
      var etat = O.etatAxe(pire);
      var sans = d.terrains.filter(function (t) { return O.etatAxe(t)[0] === "neutre"; }).length;
      var manque = sans ? compte(sans, "axe") + " non " + O.pluriel(sans, "évalué") : "";
      return { titre: TITRES.temps_acces, valeur: retard === "inconnu" ? INCONNU : retard, unite: "min",
        libelle: pire.terrain + ", " + O.sensAxe(pire), etat: saufInconnus(etat, manque),
        // Pire axe sans etat : aucun n'en a
        note: etat[0] !== "neutre" ? etat[1] + (manque && ", " + manque) : sans > 1 ? manque : etat[1] };
    },

    trafic: function (d) {
      var v = O.etatTrafic(d);
      var n = d.comptes.ACCIDENT;
      var sans = d.axes.suivis - d.axes.evalues;
      var note = v.note || O.nombre(n) + " " + O.pluriel(n, "accident");
      // Au calme, la note du bloc compte deja les axes sans reference
      if (d.verdict > 0 && sans > 0) note = (n > 0 ? note : "retards") + ", " + compte(sans, "axe") + " sans référence";
      return { titre: TITRES.trafic, valeur: v.mot, mot: true, etat: [v.teinte, v.mot], note: note };
    },

    fiches: function (d, c) {
      if (!connu(d.total)) return sansDonnees("fiches", c);
      var urgences = O.urgences.filter(function (u) { return d.urgences[u[0]] > 0; });
      return { titre: TITRES.fiches, valeur: formater(d.total), sous: O.pluriel(d.total, "ouverte"),
        note: urgences.length ? urgences.map(function (u) { return [u[1], O.nombre(d.urgences[u[0]]) + " " + u[0]]; })
          : "Aucune urgence",
        etat: urgences.length ? [urgences[0][1], urgences[0][0]] : null };
    },

    intrusions: function (d) {
      // Une seule ligne : ce qui attend d'abord, sinon ce qui surveille
      return { titre: TITRES.intrusions, valeur: formater(d.en_cours), sous: "en cours",
        note: d.a_traiter === 0 ? O.texteSurveillance(d.surveillance).replace(" sous surveillance", "")
          : "À traiter : " + O.aTraiter(d.a_traiter),
        etat: O.bilanIntrusions(d.en_cours, d.a_traiter, d.surveillance) };
    },

    timeline: function (d, c) {
      if (!d.elements) return sansDonnees("timeline", c);
      var p = O.evenementsAVenir(d.elements, c.maintenant)[0];
      if (!p) return { titre: TITRES.timeline, message: "Rien à venir" };
      return { titre: TITRES.timeline, valeur: O.dansCombien(p.debut, c.maintenant).replace(/^dans /, ""),
        quand: O.quandEvenement(p, c.maintenant), libelle: p.titre || "Sans titre", etat: null };
    },

    balises: function (d, c) {
      if (!d.groupes || !d.groupes.length) return sansDonnees("balises", c);
      var n = O.compterUnites(d.groupes);
      return { titre: TITRES.balises, valeur: formater(n.en_ligne), unite: "/\u00a0" + formater(n.total), sous: "en ligne",
        note: O.nombre(n.engagees) + " " + O.pluriel(n.engagees, "engagée") +
          (n.inconnues ? ", " + compte(n.inconnues, "inconnue") : ""), etat: null };
    }
  };

  // ------------------------------------------------------------------
  // Dessin
  // ------------------------------------------------------------------

  // Cadran : centre (50, 48), ouvert de 240 degres
  var CX = 50, CY = 48;

  function svg(tag, attributs) {
    var n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    Object.keys(attributs).forEach(function (a) { n.setAttribute(a, attributs[a]); });
    for (var i = 2; i < arguments.length; i++) n.append(arguments[i]);
    return n;
  }

  function point(rayon, degres) {
    var a = degres * Math.PI / 180;
    return (CX + rayon * Math.sin(a)).toFixed(2) + " " + (CY - rayon * Math.cos(a)).toFixed(2);
  }

  function arc(rayon, de, a, classe) {
    return svg("path", { class: classe,
      d: "M" + point(rayon, de) + "A" + rayon + " " + rayon + " 0 " + (a - de > 180 ? 1 : 0) + " 1 " + point(rayon, a) });
  }

  // L'aiguille part de sa position precedente, gardee sur le noeud
  function tourner(noeud, aiguille, degres) {
    var avant = noeud.dataset.angle;
    noeud.dataset.angle = degres;
    if (avant === undefined || Number(avant) === degres || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    aiguille.animate([{ transform: "rotate(" + avant + "deg)" }, { transform: "rotate(" + degres + "deg)" }],
      { duration: 500, easing: "ease-out" });
  }

  function dessinerCadran(noeud, c, teinte) {
    var n = svg("svg", { class: "eci-cadran", viewBox: "0 0 100 73", "aria-hidden": "true" });
    var mesure = connu(c.valeur) ? angle(c.valeur, 0, c.max) : null;
    if (c.seuils) {
      var bornes = [0].concat(c.seuils, c.max);
      ["ok", "vigilance", "danger", "critique"].forEach(function (t, i) {
        n.append(arc(44, angle(bornes[i], 0, c.max), angle(bornes[i + 1], 0, c.max), "eci-arc ecb-t-" + t));
      });
    } else {
      n.append(arc(44, -120, 120, "eci-arc eci-fond"));
      if (mesure > -120 && mesure !== null) n.append(arc(44, -120, mesure, "eci-arc ecb-t-" + teinte));
    }
    for (var i = 0; i <= 20; i++) {
      var a = i * 12 - 120;
      n.append(svg("path", { class: i % 2 ? "eci-trait eci-fin" : "eci-trait", d: "M" + point(i % 2 ? 37 : 35, a) + "L" + point(40, a) }));
      // Chiffres sur les echelles de 0 a 100 seulement ; masques si l'instrument est petit
      if (c.max === 100 && i % 4 === 0) {
        // Hors de l'arc, que l'aiguille ne couvre pas ; les deux bouts remontes
        // pour laisser la place au chiffre principal
        var ou = point(49, Math.max(-110, Math.min(110, a))).split(" ");
        n.append(svg("text", { class: "eci-chiffre-cadran", x: ou[0], y: ou[1], "text-anchor": a < 0 ? "end" : "start" }, String(i * 5)));
      }
    }
    if (mesure !== null) {
      var aiguille = svg("path", { class: "eci-aiguille", d: "M47.6 53L49.3 12L50.7 12L52.4 53Z" });
      aiguille.style.transform = "rotate(" + mesure + "deg)";
      n.append(aiguille);
      tourner(noeud, aiguille, mesure);
    } else delete noeud.dataset.angle;
    n.append(svg("circle", { class: "eci-moyeu", cx: CX, cy: CY, r: 4.5 }));
    return n;
  }

  // Rose : l'aiguille pointe vers ou va le vent, comme la fleche du bloc
  function dessinerVent(v) {
    var rose = svg("svg", { viewBox: "0 0 40 40", "aria-hidden": "true" }, svg("circle", { class: "eci-rose", cx: 20, cy: 20, r: 18 }));
    for (var i = 0; i < 4; i++) rose.append(svg("path", { class: "eci-trait", d: "M20 2V6", transform: "rotate(" + i * 90 + " 20 20)" }));
    rose.append(svg("path", { class: "eci-fleche", d: "M20 6L26 31L20 27L14 31Z", transform: "rotate(" + (v.deg + 180) + " 20 20)" }));
    return el("div", "eci-vent", rose, el("span", "", "Vent ", v.nom ? O.valeur(v.nom) : null));
  }

  function lampe(etat) {
    return el("span", "eci-lampe ecb-t-" + etat[0], O.icone(O.teintes[etat[0]]), el("span", "eci-lu", etat[1]));
  }

  function dessinerVoyants(teintes) {
    var n = el("div", "eci-voyants");
    teintes.slice(0, VOYANTS_MAX).forEach(function (t) {
      n.append(t === "fermee" ? O.icone("lock") : O.icone(O.teintes[t], "ecb-t-" + t));
    });
    if (teintes.length > VOYANTS_MAX) n.append(el("span", "", "+" + (teintes.length - VOYANTS_MAX)));
    return n;
  }

  function tete(titre, etat) {
    return el("h2", "eci-titre", el("span", "", titre), etat ? lampe(etat) : null);
  }

  // Instrument sans donnee : attente, refus, panne, ou mention de la source
  function annoncer(noeud, titre, texte, nomIcone) {
    delete noeud.dataset.angle;
    noeud.replaceChildren(tete(titre, null), O.message(texte, nomIcone));
  }

  // Chiffre qui remplit la largeur sans jamais la depasser : la feuille de style
  // le dimensionne d'apres son nombre de signes
  function chiffre(m) {
    var inconnu = m.valeur === INCONNU;
    // Une unite suit une mesure ; "/ 12" est elle-meme une mesure
    var unite = m.unite && !inconnu ? el("small", "", m.unite.charAt(0) === "/" ? O.valeur(m.unite) : m.unite) : null;
    var n = el("div", "eci-valeur" + (m.mot ? " eci-mot" : ""), el("span", inconnu ? "ecb-inconnu" : m.mot && m.etat[0] === "neutre" ? "" : "ecb-v", m.valeur), unite);
    n.style.setProperty("--n", m.valeur.length + (unite ? m.unite.length / 2 + .4 : 0));
    return n;
  }

  function note(n) {
    if (typeof n === "string") return n;
    var ligne = el("span", "eci-urgences");
    n.forEach(function (x) { ligne.append(el("span", "ecb-t-" + x[0], x[1])); });
    return ligne;
  }

  function dessiner(noeud, m) {
    if (m.message) return annoncer(noeud, m.titre, m.message, "do_not_disturb_on");
    var corps = el("div", "eci-corps" + (m.cadran ? " eci-a-cadran" : "") + (m.age ? " ecb-perimee" : ""),
      m.cadran ? dessinerCadran(noeud, m.cadran, m.etat ? m.etat[0] : "neutre") : null,
      m.ciel ? O.icone(m.ciel[0], "eci-ciel") : null,
      m.mot ? O.icone(O.teintes[m.etat[0]], "eci-ciel ecb-t-" + m.etat[0]) : null,
      chiffre(m),
      m.sous ? el("div", "eci-sous", m.sous) : m.quand ? el("div", "eci-sous", O.valeur(m.quand)) : null,
      m.voyants && m.voyants.length ? dessinerVoyants(m.voyants) : null);
    noeud.replaceChildren(tete(m.titre, m.mot ? null : m.etat), corps);
    if (m.vent) noeud.append(dessinerVent(m.vent));
    if (m.libelle) noeud.append(el("div", "eci-libelle", m.libelle));
    if (m.age) noeud.append(el("div", "eci-age ecb-alerte", O.icone("history"), el("span", "", m.age)));
    if (m.note) noeud.append(el("div", "eci-note", note(m.note)));
  }

  // radar : fourni par ecrans_radar.js
  var EcransInstruments = { lire: lire, titres: TITRES, angle: angle, formater: formater, annoncer: annoncer };
  Object.keys(lire).forEach(function (id) {
    EcransInstruments[id] = function (noeud, donnees, contexte) { dessiner(noeud, lire[id](donnees, contexte)); };
  });

  if (enNode) module.exports = EcransInstruments;
  else window.EcransInstruments = EcransInstruments;
})();
