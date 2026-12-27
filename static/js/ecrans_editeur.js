// ecrans_editeur.js - Editeur d'un ecran personnalise, dans la page "Mes ecrans".
//
//   EcransEditeur.ouvrir(ecran, hote)     hote : voir mes_ecrans.js
//   EcransEditeur.reprendre(hote)         rouvre un travail mis de cote avant une reconnexion
//   EcransEditeur.options[bloc] = function (conteneur, pose, changer) {}
//     reglages propres a un bloc : remplit `conteneur` quand ce bloc est choisi.
//     pose : { bloc, x, y, w, h, options }, a ne pas modifier ; changer(options)
//     remplace ses options. Sans entree ici, rien ne s'affiche et les options
//     enregistrees repartent telles quelles.
//
// L'apercu est celui de l'ecran affiche (EcransMoteur.creerApercu) a sa taille
// d'origine, reduit par transform : memes proportions, memes coupures de listes.
// Le placement vient d'EcransGrille, qui refuse ce que le serveur refuserait.
// Rien n'est enregistre sans le bouton. Donnees posees par textContent seulement.
(function () {
  "use strict";

  var enNode = typeof module === "object" && module.exports;
  var G = enNode ? require("./ecrans_grille.js") : window.EcransGrille;

  // ------------------------------------------------------------------
  // Enregistrement (fonctions pures)
  // ------------------------------------------------------------------

  // Memes champs, meme texte, quel que soit leur ordre
  function canonique(v) {
    if (Array.isArray(v)) return v.map(canonique);
    if (!v || typeof v !== "object") return v;
    return Object.keys(v).sort().map(function (c) { return [c, canonique(v[c])]; });
  }

  // Contenu d'un ecran ; l'ordre des blocs ne compte pas
  function cle(e) {
    return JSON.stringify([e.nom.trim(), e.grille, e.blocs.map(function (b) {
      return JSON.stringify([b.bloc, b.x, b.y, b.w, b.h, canonique(b.options)]);
    }).sort()]);
  }

  // Apres un refus pour version depassee : ce qu'est devenu l'ecran sur le serveur.
  // envois : contenus partis d'ici dont l'enregistrement n'est pas confirme
  function comparer(serveur, reference, envois, travail) {
    if (!serveur) return "supprime";
    var contenu = cle(serveur);
    if (envois.some(function (e) { return cle(e) === contenu; })) {       // seule la reponse s'etait perdue
      return contenu === cle(travail) ? "enregistre" : "renvoyer";
    }
    return contenu === cle(reference) ? "intact" : "modifie";
  }

  function apresEchec(code) {
    if (code === "reseau" || code === "inconnue") return "incertain";     // l'ecriture a pu avoir lieu
    if (["version_perimee", "ecran_inconnu", "bloc_non_autorise"].indexOf(code) >= 0) return "relire";
    return { nom_invalide: "nom", session: "session" }[code] || "refus";
  }

  // Le serveur garde un bloc sans droit s'il est deja enregistre (`existants`,
  // ecrans_perso.py) ; il refuse les autres, et tout bloc sorti de Cockpit
  function situationBloc(id, enregistres, catalogue, connus) {
    if (!connus[id]) return "inconnu";
    if (catalogue[id]) return "autorise";
    return G.trouver(enregistres, id) ? "sans_droit" : "a_retirer";
  }

  // ------------------------------------------------------------------
  // Gestes (fonctions pures) : cx, cy en cases depuis la position de depart
  // ------------------------------------------------------------------

  function borner(v, min, max) { return Math.max(min, Math.min(max, v)); }

  // { place visee, blocs (les memes si impossible), genants }
  function viserDeplacement(blocs, id, cx, cy, grille, petit) {
    var b = G.trouver(blocs, id);
    var d = G.dimensions(grille);
    var place = { x: borner(b.x + cx, 0, d.colonnes - b.w), y: borner(b.y + cy, 0, d.lignes - b.h), w: b.w, h: b.h };
    return { place: place, genants: petit ? [] : G.genants(blocs, id, place),
      blocs: petit ? G.echanger(blocs, id, place.x, place.y) : G.deplacer(blocs, id, place.x, place.y, grille) };
  }

  // Pourquoi cette taille est impossible : "minimum", "bord", les blocs qui genent, ou null
  function refusTaille(blocs, id, w, h, grille, min) {
    var b = G.trouver(blocs, id);
    var d = G.dimensions(grille);
    if (w < min.min_w || h < min.min_h) return "minimum";
    if (b.x + w > d.colonnes || b.y + h > d.lignes) return "bord";
    var genants = G.genants(blocs, id, { x: b.x, y: b.y, w: w, h: h });
    return genants.length ? genants : null;
  }

  // derniers : blocs a la derniere taille possible de ce geste, gardes en cas de refus
  function viserTaille(blocs, id, cx, cy, grille, min, derniers) {
    var b = G.trouver(blocs, id);
    var d = G.dimensions(grille);
    var w = borner(b.w + cx, min.min_w, d.colonnes - b.x);
    var h = borner(b.h + cy, min.min_h, d.lignes - b.y);
    var refus = refusTaille(blocs, id, w, h, grille, min);
    var apres = refus ? derniers : G.redimensionner(blocs, id, w, h, grille, min);
    var p = G.trouver(apres, id);
    return { place: { x: p.x, y: p.y, w: p.w, h: p.h }, blocs: apres, refus: refus };
  }

  function enumerer(noms) {
    return noms.length < 2 ? noms.join("") : noms.slice(0, -1).join(", ") + " et " + noms[noms.length - 1];
  }

  function occupent(noms) { return enumerer(noms) + (noms.length > 1 ? " occupent" : " occupe"); }

  if (enNode) {
    module.exports = { cle: cle, comparer: comparer, apresEchec: apresEchec, situationBloc: situationBloc,
      viserDeplacement: viserDeplacement, viserTaille: viserTaille, refusTaille: refusTaille, occupent: occupent };
    return;
  }

  // ------------------------------------------------------------------

  var O = window.EcransBlocs.outils;
  var el = O.el;
  var CONNUS = window.__ecranBlocs;        // tous les blocs, meme ceux dont le droit a ete retire
  var INFOS = Object.assign({}, CONNUS);   // plus ceux d'un ecran ancien, sortis de Cockpit : completer()
  // Taille d'origine de l'apercu et de son texte (--base, ecrans.css)
  var FORMATS = {
    tele: { l: 1920, h: 1080, base: 24 },
    ordinateur: { l: 1440, h: 900, base: 14.4 },
    petit: { l: 1024, h: 600, base: 22 }
  };
  var ETROIT = window.matchMedia("(max-width: 820px)");       // comme ecrans.css
  var SEUIL_PX = 5;                        // en dessous, on choisit le bloc sans le deplacer
  var BROUILLON = "cockpit-ecran-brouillon";
  var AIDE = "Cliquez sur un bloc de la liste pour l'ajouter, puis faites-le glisser pour le placer.";
  var DIRECTIONS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };

  function $(id) { return document.getElementById(id); }
  var page = $("ecr-editeur");
  var champNom = $("ecr-ed-nom");
  var question = $("ecr-question");
  var scene = $("ecr-scene");
  var options = {};

  var hote = null;
  var ecran = null;          // travail en cours ; null : editeur ferme
  var reference = null;      // dernier contenu connu du serveur
  var version = 0;           // celle de `reference`, et non celle de la liste
  var envois = [];           // contenus envoyes depuis `reference`, sans confirmation
  var choisi = null;         // id du bloc choisi
  var reglages = null;       // id du bloc dont les reglages sont affiches
  var envoi = false;
  var geste = null;
  var echelle = 1;

  function copie(x) { return JSON.parse(JSON.stringify(x)); }
  function petit() { return ecran.type === "petit"; }
  function pose(id) { return G.trouver(ecran.blocs, id); }
  function nomme(id) { return "« " + INFOS[id].label + " »"; }
  // Un envoi sans confirmation compte : le serveur l'a peut-etre, meme si l'on est revenu en arriere
  function modifie() { return ecran !== null && (envois.length > 0 || cle(ecran) !== cle(reference)); }
  function autorise(id) { return Boolean(hote.etat.catalogue[id]); }
  function situation(id) { return situationBloc(id, reference.blocs, hote.etat.catalogue, CONNUS); }

  function completer(e) {
    e.blocs.forEach(function (b) {
      if (!INFOS[b.bloc]) INFOS[b.bloc] = { label: "Bloc inconnu", icone: "help", min_w: 1, min_h: 1 };
    });
  }

  var AVIS = {
    sans_droit: "Vous n'avez plus accès à cette donnée. Le bloc peut rester ici sans rien montrer ; une fois retiré, vous ne pourrez plus le remettre.",
    a_retirer: "Vous n'avez pas accès à cette donnée. Retirez ce bloc pour pouvoir enregistrer.",
    inconnu: "Ce bloc n'existe plus dans Cockpit. Retirez-le pour pouvoir enregistrer."
  };

  function dire(texte, alerte) {
    var n = $("ecr-ed-message");
    n.textContent = texte;
    n.classList.toggle("ecr-ed-alerte", Boolean(alerte));
  }

  // ------------------------------------------------------------------
  // Apercu
  // ------------------------------------------------------------------

  var titre = el("div", "ecran-nom");
  var grille = el("div", "ecran-grille");
  var dalle = el("div", "ecran", el("div", "ecran-tete", titre), grille);
  var cible = el("div", "ecr-cible");
  scene.append(dalle);

  var apercu = window.EcransMoteur.creerApercu(grille, INFOS, function (code) {
    $("ecr-ed-panne").textContent = !code ? "" : "L'aperçu ne reçoit plus de données : " +
      (code === "reseau" ? "Cockpit ne répond pas. Nouvel essai automatique." : "votre session a expiré, ou votre accès a été retiré.");
  });

  function mettreALEchelle() {
    if (!ecran) return;
    var f = FORMATS[ecran.type];
    var zone = scene.parentElement;
    echelle = Math.min(zone.clientWidth / f.l, ETROIT.matches ? Infinity : zone.clientHeight / f.h);
    dalle.className = "ecran ecran-" + ecran.type;
    dalle.style.width = f.l + "px";
    dalle.style.height = f.h + "px";
    dalle.style.setProperty("--base", f.base + "px");
    dalle.style.setProperty("--e", echelle);
    dalle.style.transform = "scale(" + echelle + ")";
    scene.style.width = f.l * echelle + "px";
    scene.style.height = f.h * echelle + "px";
  }

  function boutonIcone(classe, icone, nom) {
    var b = el("button", classe, O.icone(icone));
    b.type = "button";
    b.setAttribute("aria-label", nom);
    b.title = nom;
    return b;
  }

  // Prise (tout le bloc), retrait et poignee de taille, poses une fois par noeud
  function equiper(id) {
    var noeud = apercu.noeud(id);
    if (noeud.querySelector(".ecr-prise")) return;
    var prise = el("button", "ecr-prise");
    prise.type = "button";
    prise.setAttribute("aria-describedby", "ecr-ed-clavier");
    prise.addEventListener("focus", function () { choisir(id); });
    prise.addEventListener("click", function () { choisir(id); });
    prise.addEventListener("keydown", function (e) { auClavier(e, id); });
    suivre(prise, id, false);
    var retirer = boutonIcone("ecr-retirer", "close", "Retirer " + INFOS[id].label);
    retirer.addEventListener("click", function () { enlever(id); });
    noeud.append(prise, retirer);
    if (petit()) return;
    // Au clavier : Maj + fleches sur la prise, ou les boutons du panneau
    var poignee = el("span", "ecr-poignee", O.icone("open_in_full"));
    poignee.title = "Tirer pour changer la taille";
    suivre(poignee, id, true);
    noeud.append(poignee);
  }

  // ------------------------------------------------------------------
  // Affichage de l'editeur
  // ------------------------------------------------------------------

  function position(b) {
    return "colonne " + (b.x + 1) + ", ligne " + (b.y + 1) + (petit() ? "" : ", " + b.w + " cases sur " + b.h);
  }

  // Passage oblige de tout changement : un geste en cours partait de l'etat d'avant
  function rafraichir() {
    annulerGeste();
    if (choisi && !pose(choisi)) choisi = null;
    apercu.montrer(ecran);
    ecran.blocs.forEach(function (b) {
      equiper(b.bloc);
      var noeud = apercu.noeud(b.bloc);
      noeud.classList.toggle("ecr-choisi", b.bloc === choisi);
      noeud.classList.toggle("ecr-sans-droit", !autorise(b.bloc));
      var prise = noeud.querySelector(".ecr-prise");
      prise.setAttribute("aria-label", INFOS[b.bloc].label + (CONNUS[b.bloc] && !autorise(b.bloc) ? ", accès retiré" : "") + ", " + position(b));
      prise.setAttribute("aria-pressed", String(b.bloc === choisi));
    });
    $("ecr-ed-vide").hidden = ecran.blocs.length > 0;
    dessinerCatalogue();
    dessinerPanneau();
    majEtat();
  }

  function dessinerCatalogue() {
    Array.prototype.forEach.call($("ecr-catalogue").children, function (li) {
      var b = li.firstElementChild;
      var place = Boolean(pose(b.dataset.bloc));
      b.classList.toggle("ecr-pose", place);
      b.lastElementChild.textContent = place ? "Sur l'écran" : "Ajouter";
    });
  }

  function construireCatalogue() {
    $("ecr-catalogue").replaceChildren.apply($("ecr-catalogue"), Object.keys(hote.etat.catalogue).map(function (id) {
      var b = el("button", "ecr-article", O.icone(INFOS[id].icone), el("span", "", INFOS[id].label), el("span", "ecr-article-etat"));
      b.type = "button";
      b.dataset.bloc = id;
      b.addEventListener("click", function () { ajouter(id); });
      return el("li", "", b);
    }));
  }

  function dessinerPanneau() {
    var b = choisi && pose(choisi);
    $("ecr-panneau").hidden = !b;
    var avis = b && AVIS[situation(choisi)];
    $("ecr-panneau-droit").hidden = !avis;
    $("ecr-panneau-droit").textContent = avis || "";
    if (b) {
      $("ecr-panneau-nom").textContent = INFOS[choisi].label;
      $("ecr-panneau-position").textContent = position(b);
      $("ecr-panneau-taille").hidden = petit();
    }
    if (reglages === choisi) return;       // un reglage en cours de saisie garde le focus
    reglages = choisi;
    var id = choisi;
    var zone = $("ecr-panneau-options");
    zone.replaceChildren();
    if (id && options[id]) {
      options[id](zone, b, function (nouvelles) {
        ecran.blocs = ecran.blocs.map(function (p) {
          return p.bloc === id ? Object.assign({}, p, { options: nouvelles }) : p;
        });
        rafraichir();
      });
    }
  }

  function majEtat() {
    var change = modifie();
    $("ecr-ed-etat").textContent = envoi ? "Enregistrement..." : change ? "Changements non enregistrés" : "Tout est enregistré";
    $("ecr-ed-etat").classList.toggle("ecr-ed-change", change && !envoi);
    $("ecr-ed-enregistrer").disabled = envoi;
    titre.textContent = ecran.nom;
  }

  // ------------------------------------------------------------------
  // Actions, communes a la souris, au doigt et au clavier
  // ------------------------------------------------------------------

  function choisir(id) {
    if (choisi === id) return;
    choisi = id;
    rafraichir();
  }

  function appliquer(blocs, texte) {
    ecran.blocs = blocs;
    rafraichir();
    dire(texte);
  }

  function ajouter(id) {
    choisi = id;
    if (pose(id)) {
      rafraichir();
      dire(nomme(id) + " est déjà sur l'écran. Un bloc n'y figure qu'une fois.");
      return;
    }
    var w = petit() ? 1 : INFOS[id].min_w;
    var h = petit() ? 1 : INFOS[id].min_h;
    var p = G.placeLibre(ecran.blocs, ecran.grille, w, h);
    if (!p) {
      choisi = null;
      rafraichir();
      dire(petit()
        ? "Toutes les cases sont prises. Retirez un instrument, ou choisissez une grille plus grande."
        : "Pas assez de place pour " + nomme(id) + " : il lui faut " + w + " cases sur " + h +
          " d'un seul tenant. Réduisez, déplacez ou retirez un bloc.", true);
      return;
    }
    appliquer(ecran.blocs.concat({ bloc: id, x: p.x, y: p.y, w: w, h: h, options: {} }), nomme(id) + " est ajouté.");
  }

  function enlever(id) {
    var droit = autorise(id);
    var dansLeBloc = apercu.noeud(id).contains(document.activeElement);
    var panneau = $("ecr-panneau").contains(document.activeElement);
    appliquer(ecran.blocs.filter(function (b) { return b.bloc !== id; }), nomme(id) + " est retiré.");
    if (!dansLeBloc && !panneau) return;
    // Le bouton utilise a disparu
    var suite = droit ? $("ecr-catalogue").querySelector('[data-bloc="' + id + '"]') : grille.querySelector(".ecr-prise");
    (suite || $("ecr-ed-enregistrer")).focus({ preventScroll: true });
  }

  function bouger(id, d) {
    var b = pose(id);
    var x = b.x + d[0], y = b.y + d[1];
    var dims = G.dimensions(ecran.grille);
    if (x < 0 || y < 0 || x + b.w > dims.colonnes || y + b.h > dims.lignes) {
      return dire(nomme(id) + " touche déjà le bord de l'écran.", true);
    }
    var apres = petit() ? G.echanger(ecran.blocs, id, x, y) : G.pousser(ecran.blocs, id, d[0], d[1], ecran.grille);
    if (apres === ecran.blocs) return dire("Pas de place libre de ce côté pour " + nomme(id) + ".", true);
    appliquer(apres, nomme(id) + " : " + position(G.trouver(apres, id)) + ".");
  }

  function tailler(id, d) {
    if (petit()) return dire("Sur un petit afficheur, chaque instrument occupe une case.", true);
    var b = pose(id);
    var refus = refusTaille(ecran.blocs, id, b.w + d[0], b.h + d[1], ecran.grille, INFOS[id]);
    if (refus) return dire(texteRefus(id, refus), true);
    var apres = G.redimensionner(ecran.blocs, id, b.w + d[0], b.h + d[1], ecran.grille, INFOS[id]);
    appliquer(apres, nomme(id) + " : " + position(G.trouver(apres, id)) + ".");
  }

  function texteRefus(id, refus) {
    if (refus === "minimum") return nomme(id) + " ne serait plus lisible en plus petit.";
    if (refus === "bord") return nomme(id) + " touche déjà le bord de l'écran.";
    return nomme(id) + " ne peut pas grandir davantage : " + occupent(refus.map(nomme)) + " déjà la place.";
  }

  function auClavier(e, id) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    var d = DIRECTIONS[e.key];
    if (d) (e.shiftKey ? tailler : bouger)(id, d);
    else if (e.key === "Delete" || e.key === "Backspace") enlever(id);
    else return;
    e.preventDefault();
  }

  function changerGrille(voulue) {
    var apres = G.changerGrille(ecran.blocs, voulue);
    if (!apres) {
      var d = G.dimensions(voulue);
      var cases = d.colonnes * d.lignes;
      var trop = ecran.blocs.length - cases;
      dire("Cette grille n'a que " + cases + (cases > 1 ? " cases" : " case") + " pour vos " + ecran.blocs.length +
        " instruments. Retirez-en " + trop + ", puis choisissez-la de nouveau.", true);
      cocherGrille();
      return;
    }
    var deplaces = apres.filter(function (b, i) { return b !== ecran.blocs[i]; });
    ecran.grille = voulue;
    appliquer(apres, deplaces.length ? "Grille changée. Déplacé pour tenir : " +
      enumerer(deplaces.map(function (b) { return nomme(b.bloc); })) + "." : "Grille changée.");
  }

  function cocherGrille() {
    Array.prototype.forEach.call(document.getElementsByName("ed-grille"), function (r) { r.checked = r.value === ecran.grille; });
  }

  // ------------------------------------------------------------------
  // Glisser : deplacer par la prise, changer la taille par la poignee
  // ------------------------------------------------------------------

  function suivre(source, id, taille) {
    source.addEventListener("pointerdown", function (e) {
      if (!e.isPrimary || e.button !== 0 || geste) return;
      if (taille) e.preventDefault();
      choisir(id);
      geste = { id: id, taille: taille, x: e.clientX, y: e.clientY, actif: false, vise: null, source: source, pointeur: e.pointerId };
      source.setPointerCapture(e.pointerId);
    });
    source.addEventListener("pointermove", function (e) { if (geste && geste.source === source && e.isPrimary) avancer(e); });
    source.addEventListener("pointerup", function (e) { if (geste && geste.source === source && e.isPrimary) finirGeste(true); });
  }

  // Sur le document : le bloc tenu peut disparaitre, et la poignee n'a pas le focus.
  // Apres un pointerup normal, le geste est deja fini
  ["pointercancel", "lostpointercapture"].forEach(function (nom) {
    document.addEventListener(nom, function (e) { if (geste && geste.pointeur === e.pointerId) annulerGeste(); });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || !geste) return;
    e.preventDefault();
    annulerGeste();
  });

  function avancer(e) {
    var dx = e.clientX - geste.x, dy = e.clientY - geste.y;
    if (!geste.actif && Math.max(Math.abs(dx), Math.abs(dy)) < SEUIL_PX) return;
    var b = pose(geste.id);
    var noeud = apercu.noeud(geste.id);
    var dims = G.dimensions(ecran.grille);
    var cadre = grille.getBoundingClientRect();
    var cx = Math.round(dx / (cadre.width / dims.colonnes));
    var cy = Math.round(dy / (cadre.height / dims.lignes));
    if (!geste.actif) {
      geste.actif = true;
      noeud.classList.add("ecr-en-main");
      grille.append(cible);
    }
    var vise = geste.vise = geste.taille
      ? viserTaille(ecran.blocs, b.bloc, cx, cy, ecran.grille, INFOS[b.bloc], geste.vise ? geste.vise.blocs : ecran.blocs)
      : viserDeplacement(ecran.blocs, b.bloc, cx, cy, ecran.grille, petit());
    if (!geste.taille) noeud.style.transform = "translate(" + dx / echelle + "px, " + dy / echelle + "px)";
    var place = vise.place;
    cible.style.gridColumn = (place.x + 1) + " / span " + place.w;
    cible.style.gridRow = (place.y + 1) + " / span " + place.h;
    cible.classList.toggle("ecr-refuse", !geste.taille && vise.genants.length > 0);
  }

  function annulerGeste() { if (geste) finirGeste(false); }

  function finirGeste(valider) {
    var g = geste;
    geste = null;
    if (g.source.hasPointerCapture(g.pointeur)) g.source.releasePointerCapture(g.pointeur);
    if (!g.actif) return;
    var noeud = apercu.noeud(g.id);
    if (noeud) {
      noeud.style.transform = "";
      noeud.classList.remove("ecr-en-main");
    }
    cible.remove();
    if (!valider) return dire("Geste annulé.");
    var v = g.vise;
    if (v.blocs !== ecran.blocs) appliquer(v.blocs, nomme(g.id) + " : " + position(G.trouver(v.blocs, g.id)) + ".");
    if (v.refus) dire(texteRefus(g.id, v.refus), true);
    else if (v.genants && v.genants.length) {
      dire("Pas de place ici pour " + nomme(g.id) + " : " + occupent(v.genants.map(nomme)) + " déjà cet endroit.", true);
    }
  }

  // ------------------------------------------------------------------
  // Questions : [valeur, texte, classe]. Rend la valeur choisie, "" pour Echap
  // ------------------------------------------------------------------

  function demander(titreQuestion, texte, choix) {
    $("ecr-question-titre").textContent = titreQuestion;
    $("ecr-question-texte").textContent = texte;
    $("ecr-question-choix").replaceChildren.apply($("ecr-question-choix"), choix.map(function (c) {
      var b = el("button", "ecr-btn " + (c[2] || ""), c[1]);
      b.value = c[0];
      return b;
    }));
    question.returnValue = "";
    question.showModal();
    return new Promise(function (repondre) {
      question.addEventListener("close", function () { repondre(question.returnValue); }, { once: true });
    });
  }

  // ------------------------------------------------------------------
  // Enregistrer : rend true si le travail est enregistre
  // ------------------------------------------------------------------

  function finEnvoi() {
    envoi = false;
    majEtat();
  }

  function refuserNom() {
    champNom.setAttribute("aria-invalid", "true");
    champNom.focus();
    dire(hote.message("nom_invalide"), true);
    return false;
  }

  function enregistrer() {
    if (envoi) return Promise.resolve(false);
    if (!ecran.nom.trim()) return Promise.resolve(refuserNom());
    if (!modifie()) {
      dire("Tout est déjà enregistré.");
      return Promise.resolve(true);
    }
    var envoye = copie(ecran);
    envois.push(envoye);
    envoi = true;
    majEtat();
    dire("Enregistrement en cours.");
    return hote.appeler("PUT", "/api/ecrans/" + encodeURIComponent(ecran.id),
      { version: version, nom: ecran.nom.trim(), grille: ecran.grille, blocs: ecran.blocs }).then(function (d) {
      hote.etat.version = d.version;
      hote.etat.ecrans = hote.etat.ecrans.map(function (e) { return e.id === d.ecran.id ? d.ecran : e; });
      return reussi(d.ecran, envoye);
    }, function (code) { return echouer(code, envoye); });
  }

  // Contenu du serveur a la version hote.etat.version : un envoi parti d'une version
  // plus ancienne ne peut plus aboutir
  function adopter(serveur) {
    reference = copie(serveur);
    version = hote.etat.version;
    envois = [];
  }

  function reussi(enregistre, envoye) {
    adopter(enregistre);
    if (cle(ecran) === cle(envoye)) {           // sinon : change pendant l'envoi, a garder
      ecran = copie(enregistre);
      champNom.value = ecran.nom;
    }
    finEnvoi();
    dire("Enregistré. Si cet écran est déjà affiché quelque part, il se met à jour en une minute environ.");
    return true;
  }

  function echouer(code, envoye) {
    var suite = apresEchec(code);
    // Refus certain : cet envoi n'est pas sur le serveur
    if (suite !== "incertain") envois = envois.filter(function (e) { return e !== envoye; });
    if (suite === "relire") {
      return hote.charger().then(function (relue) {
        if (relue) {
          construireCatalogue();
          rafraichir();
          return code === "bloc_non_autorise" ? expliquerDroit() : resoudre(envoye);
        }
        finEnvoi();
        dire((code === "bloc_non_autorise" ? hote.message(code) : "Vos écrans ont changé dans un autre onglet.") +
          " Cockpit n'a pas pu les relire : recommencez dans un instant. Votre travail reste affiché.", true);
        return false;
      });
    }
    finEnvoi();
    if (suite === "nom") return refuserNom();
    dire(suite === "session" ? "Votre session a expiré, rien n'est enregistré. Reconnectez-vous : vous retrouverez votre travail ici."
      : suite === "incertain" ? (code === "reseau" ? "Cockpit ne répond pas" : "Une erreur est survenue") +
        " : l'enregistrement n'est pas confirmé. Votre travail reste affiché, recommencez dans un instant."
      : hote.message(code) + " Rien n'est enregistré, votre travail reste affiché.", true);
    return false;
  }

  function surLeServeur() {
    return hote.etat.ecrans.filter(function (e) { return e.id === ecran.id; })[0];
  }

  // Droit retire depuis l'ouverture, sur un bloc pas encore enregistre
  function expliquerDroit() {
    finEnvoi();
    var fautifs = ecran.blocs.map(function (b) { return b.bloc; }).filter(function (id) { return situation(id) === "a_retirer"; });
    dire(fautifs.length ? "Vous n'avez plus accès à " + enumerer(fautifs.map(nomme)) + " : à retirer pour pouvoir enregistrer."
      : hote.message("bloc_non_autorise"), true);
    return false;
  }

  function resoudre(envoye) {
    var serveur = surLeServeur();
    var sort = comparer(serveur, reference, envois.concat(envoye), ecran);
    if (sort === "enregistre") return reussi(serveur, serveur);
    finEnvoi();
    if (sort === "renvoyer") {
      adopter(serveur);
      return enregistrer();
    }
    if (sort === "supprime") {
      dire("Cet écran a été supprimé dans un autre onglet : il ne peut plus être enregistré. " +
        "Votre travail reste affiché tant que vous ne quittez pas l'éditeur.", true);
      return false;
    }
    dire("Rien n'est enregistré pour l'instant.", true);
    var suite;
    if (sort === "intact") {
      adopter(serveur);
      suite = demander("Vos écrans ont changé ailleurs", "Un autre de vos écrans a été créé, modifié ou supprimé dans un autre onglet. Celui-ci n'a pas bougé : vous pouvez l'enregistrer sans rien écraser.",
        [["", "Continuer l'édition"], ["remplacer", "Enregistrer", "ecr-btn-principal"]]);
    } else {
      suite = demander("Cet écran a été modifié ailleurs", "Une autre version de « " + serveur.nom +
        " » a été enregistrée dans un autre onglet. Une seule des deux peut être gardée.",
        [["", "Continuer l'édition"], ["recharger", "Recharger l'autre version"], ["remplacer", "Garder la mienne", "ecr-btn-principal"]]);
    }
    return suite.then(function (choix) {
      if (choix === "recharger") {
        charger(serveur);
        dire("L'autre version est chargée.");
        return false;
      }
      if (choix === "remplacer") {
        adopter(serveur);
        return enregistrer();
      }
      return false;
    });
  }

  // ------------------------------------------------------------------
  // Ouvrir, quitter
  // ------------------------------------------------------------------

  // `serveur` : contenu a la version hote.etat.version ; `travail` : a reprendre par-dessus
  function charger(serveur, travail) {
    annulerGeste();
    adopter(serveur);
    ecran = copie(travail || serveur);
    completer(reference);
    completer(ecran);
    choisi = reglages = null;
    $("ecr-panneau-options").replaceChildren();
    champNom.value = ecran.nom;
    champNom.removeAttribute("aria-invalid");
    $("ecr-ed-grilles").hidden = !petit();
    cocherGrille();
    mettreALEchelle();
    construireCatalogue();
    rafraichir();
  }

  function ouvrir(aModifier, hoteDonne, travail) {
    hote = hoteDonne;
    $("ecr-accueil").hidden = true;
    page.hidden = false;
    ecran = aModifier;           // la mise a l'echelle depend du type
    charger(aModifier, travail);
    dire(AIDE);
    apercu.demarrer();
    page.focus();
  }

  function fermer() {
    var id = ecran.id;
    var incertain = envois.length > 0;       // la liste ignore peut-etre notre propre version
    annulerGeste();
    apercu.arreter();
    ecran = null;
    page.hidden = true;
    $("ecr-accueil").hidden = false;
    hote.revenir(id, incertain);
  }

  // Rend true si l'on peut quitter
  function peutQuitter() {
    if (envoi) {
      dire("Enregistrement en cours : patientez un instant.");
      return Promise.resolve(false);
    }
    if (!modifie()) return Promise.resolve(true);
    return demander("Quitter sans enregistrer ?", "Vos changements sur « " + (ecran.nom.trim() || reference.nom) + " » ne sont pas enregistrés.",
      [["", "Continuer l'édition"], ["perdre", "Quitter sans enregistrer", "ecr-btn-danger"], ["garder", "Enregistrer et quitter", "ecr-btn-principal"]])
      .then(function (choix) {
        if (choix === "garder") return enregistrer().then(function (fait) { return fait && !modifie(); });
        return choix === "perdre";
      });
  }

  // Session expiree : session_portail.js ne laisse plus rien partir de cette page.
  // Le travail attend le retour de la connexion, dans cet onglet seulement
  function mettreDeCote() {
    try {
      sessionStorage.setItem(BROUILLON, JSON.stringify({ ecran: ecran, reference: reference, version: version, envois: envois }));
      return true;
    } catch (e) { return false; }        // stockage refuse : la question habituelle
  }

  function reprendre(hoteDonne) {
    var garde = null;
    try {
      garde = JSON.parse(sessionStorage.getItem(BROUILLON));
      sessionStorage.removeItem(BROUILLON);
    } catch (e) { return; }
    if (!garde) return;
    if (!hoteDonne.etat.ecrans.some(function (e) { return e.id === garde.ecran.id; })) {
      // Supprime depuis, ou autre compte : ne pas nommer l'ecran
      window.showToast("warning", "Le travail mis de côté avant la reconnexion n'a pas pu être repris : cet écran n'existe plus sur votre compte.", 10000);
      return;
    }
    ouvrir(garde.reference, hoteDonne, garde.ecran);
    envois = garde.envois;
    version = garde.version;             // modifie entre-temps : conflit annonce a l'enregistrement
    majEtat();
    dire("Votre travail est de retour. Il n'est pas encore enregistré.", true);
  }

  $("ecr-ed-fermer").addEventListener("click", function () {
    peutQuitter().then(function (oui) { if (oui) fermer(); });
  });
  $("ecr-ed-enregistrer").addEventListener("click", function () { enregistrer(); });
  champNom.addEventListener("input", function () {
    ecran.nom = champNom.value;
    champNom.removeAttribute("aria-invalid");
    majEtat();
  });
  $("ecr-ed-grilles").addEventListener("change", function (e) { changerGrille(e.target.value); });
  $("ecr-panneau").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-action]");
    if (!b) return;
    var d = (b.dataset.pas || "0,0").split(",").map(Number);
    if (b.dataset.action === "bouger") bouger(choisi, d);
    else if (b.dataset.action === "tailler") tailler(choisi, d);
    else enlever(choisi);
  });

  // Lien suivi dans cet onglet (menu, reconnexion) : la question dans la page.
  // Le reste (fermeture, retour, rechargement) : beforeunload
  document.addEventListener("click", function (e) {
    var lien = e.target.closest && e.target.closest("a[href]");
    if (!lien || !modifie() || e.defaultPrevented || lien.target === "_blank" || e.ctrlKey || e.metaKey || e.shiftKey) return;
    e.preventDefault();
    function partir() {
      ecran = null;
      window.location.href = lien.href;
    }
    if (window.CockpitSession && window.CockpitSession.coupee() && mettreDeCote()) return partir();
    peutQuitter().then(function (oui) { if (oui) partir(); });
  });
  window.addEventListener("beforeunload", function (e) {
    if (!modifie()) return;
    e.preventDefault();
    e.returnValue = "";
  });
  new ResizeObserver(mettreALEchelle).observe(scene.parentElement);

  window.EcransEditeur = { ouvrir: ouvrir, reprendre: reprendre, options: options };
})();
